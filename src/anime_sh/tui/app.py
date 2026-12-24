"""The Textual TUI — the second adapter onto the app services.

Bare ``anime`` launches this. It holds no domain logic: screens call the app
services (search, catalog, library, playback) and render domain models. To keep
the layering honest (the TUI and CLI are independent siblings), this receives
services by injection from the composition root — it never imports the CLI or a
concrete infra adapter; only app services and domain ports.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import Awaitable, Callable

from textual import work
from textual.app import App
from textual.binding import Binding
from textual.screen import Screen

from ..app.library import LibraryService
from ..app.playback import PlaybackService
from ..app.search import SearchService
from ..app.settings import SettingsService
from ..domain.events import event_kind
from ..domain.models import Anime, Audio
from ..domain.ports import MetadataSource
from .guard import guarded
from .palette import AnimeCommands, AnimePalette
from .screens.home import HomeScreen
from .themes import register as register_themes


@dataclass(slots=True)
class TuiServices:
    search: SearchService
    metadata: MetadataSource
    library: LibraryService
    playback: PlaybackService
    aclose: Callable[[], Awaitable[None]]
    # Optional AniList tracker — enables the My List screen when linked.
    tracker: object | None = None
    # Optional AniList sync service — lets the home screen pull remote progress
    # on launch so Continue Watching reflects other devices. None when unlinked.
    sync: object | None = None
    # Reads and writes settings with their sources. None means "the user's
    # config file, nothing overridden" — what a bare launch has anyway.
    settings: SettingsService | None = None
    # A PlayerProvider, when the composition root has one: lets Settings say
    # whether mpv and VLC are actually installed before you pick one.
    players: object | None = None
    # FranchiseService: the watch-order map and per-episode metadata for a
    # show's detail page. None when the wiring predates it.
    franchise: object | None = None


# There used to be a map from config theme names onto Textual's built-ins. It
# existed only because every entry was the identity, and it silently swallowed
# any name not in it — so a theme this app defines itself could never be applied
# from config at all. `themes.available` is the list now, and the config value is
# just a theme name.

#: Playback events shown as a warning toast rather than a plain one.
_WARN_KINDS = frozenset({"attempt_failed", "warning"})


class AnimeShApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "anime-sh"
    #: What Ctrl+P finds. Instead of the framework's commands, not beside them.
    COMMANDS = {AnimeCommands}

    # The descriptions are what Ctrl+P lists, so they say what happens.
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("/", "focus_search", "Search for a show"),
        Binding("l", "my_list", "My AniList list"),
        Binding("u", "undo", "Undo the last mark or favourite"),
        # One Settings screen with tabs. `t` and `p` predate it and still land
        # on the tab they always meant, so nobody's muscle memory breaks.
        Binding("comma", "settings", "Settings"),
        Binding("t", "settings('appearance')", "Change the theme"),
        # Which sources are searched was only reachable through
        # `anime providers enable|disable` — a thing you had to know existed,
        # and the setting most worth reaching when nothing will play.
        Binding("p", "settings('sources')", "Choose which sources are searched"),
        # priority so `?` opens help even while the search box has focus.
        Binding("question_mark", "help", "Show every key", priority=True),
        Binding("escape", "back", "Back", show=False),
    ]

    # A repeated failure is one fact, not two. A rate limit hit by the seasonal
    # load and again by whatever you typed next stacked two identical toasts over
    # the list, hiding the rows behind an error you had already read.
    #
    # "Repeated" means *the same toast is still on screen*, not "within N
    # seconds". A fixed window longer than the toast swallowed the second
    # failure of a retry after the first had already faded: Enter, nothing.
    _TOAST_TIMEOUT_S = 5.0  # Textual's own default when a caller gives none

    def __init__(
        self, services: TuiServices, *, theme: str = "sakura",
        audio: Audio = Audio.SUB,
    ) -> None:
        super().__init__()
        self.services = services
        self._wanted_theme = theme
        # `playback.audio` reached every CLI command and none of the TUI, which
        # hardcoded SUB — so setting it to "dub" changed `anime play` and left
        # the screen you actually watch from subbed.
        self.audio = audio
        # message -> monotonic time its toast leaves the screen
        self._live_toasts: dict[str, float] = {}

    def notify(self, message: str, **kwargs):  # type: ignore[override]
        """Drop a toast identical to one still on screen from moments ago.

        Plain text unless a caller says otherwise: Textual renders toasts as
        markup, so an exception message holding ``[/x]`` raised inside the
        markup parser (a crash) and a title like ``[Oshi no Ko]`` was read as a
        style tag and vanished. Nothing here sends markup on purpose.
        """
        kwargs.setdefault("markup", False)
        now = monotonic()
        self._live_toasts = {m: t for m, t in self._live_toasts.items() if t > now}
        if message in self._live_toasts:
            return None
        timeout = kwargs.get("timeout")
        if timeout is None:
            timeout = self._TOAST_TIMEOUT_S
        self._live_toasts[message] = now + timeout
        return super().notify(message, **kwargs)

    def get_default_screen(self) -> Screen:
        # HomeScreen is the base screen, so it's active as soon as the app runs.
        return HomeScreen()

    def on_mount(self) -> None:
        register_themes(self)
        if self._wanted_theme in self.available_themes:
            self.theme = self._wanted_theme
        # Playback status lines ("Episode 5/12 — trying HD-1…", "Next episode:
        # 6/12", "Skipped intro") surface as toasts.
        self.services.playback.set_on_event(self._on_playback_event)

    def _on_playback_event(self, msg: str) -> None:
        kind = event_kind(msg)
        self.notify(
            str(msg), timeout=3,
            severity="warning" if kind in _WARN_KINDS else "information",
        )
        # Only the events that can have changed watched/progress marks repaint
        # the list (an episode starting, finishing, or auto-next moving on).
        # Every other status line used to re-render the whole episode list, which
        # threw the cursor back to the next-unwatched row mid-playback.
        from .screens.detail import DetailScreen

        if getattr(msg, "changes_marks", False) and isinstance(self.screen, DetailScreen):
            self.screen.refresh_marks()

    async def on_unmount(self) -> None:
        self.services.playback.set_on_event(None)

    async def action_quit(self) -> None:  # type: ignore[override]
        await self.services.aclose()
        self.exit()

    def action_press_key(self, key: str) -> None:
        """Run a key as though it had been typed — what the bars click into.

        Textual's `Footer` does exactly this on mouse-down. Replacing it with a
        `Static` that only *looks* like a key strip took the behaviour away, and
        a row of keys that does not respond to a click is worse than no row: it
        invites the click and then ignores it.
        """
        self.simulate_key(key)

    def action_focus_search(self) -> None:
        """Open the search box and put the cursor in it.

        The box is hidden until asked for, so `/` has to reveal it before
        focusing — focusing a widget that is not displayed does nothing, which
        is what made the first version of this look like a dead key.
        """
        try:
            box = self.query_one("#search")
        except Exception:
            return
        box.display = True
        # The box takes a row; a short window's hero gives it back.
        getattr(self.screen, "relayout_hero", lambda: None)()
        box.focus()

    def action_command_palette(self) -> None:
        if not AnimePalette.is_open(self):
            # From the help sheet, which is what tells you about Ctrl+P, it
            # belongs to the page behind: that page's actions, and no sheet to
            # come back to after the show you chose.
            self._close_help()
            self.push_screen(AnimePalette())

    def library_changed(self) -> None:
        """Redraw whatever the current screen drew from the library."""
        getattr(self.screen, "library_changed", lambda: None)()

    @work(group="library-write")
    @guarded("Couldn't undo that")
    async def action_undo(self) -> None:
        undone = await self.services.library.undo(self.services.tracker)
        if undone is None:
            self.notify("Nothing to undo.")
            return
        label, remark = undone
        self.notify(f"Undone: {label}. {remark}".rstrip())
        self.library_changed()

    @work(group="library-write")
    @guarded("Couldn't change your favourites")
    async def toggle_favorite(self, anime: Anime) -> None:
        title = anime.title.preferred
        added = await self.services.library.toggle_favorite(anime)
        self.notify(f"Added {title} to your favourites" if added
                    else f"Removed {title} from your favourites · u undoes it")
        self.library_changed()

    def action_help(self) -> None:
        from .screens.help import HelpScreen

        # Bound with priority, so the sheet never sees the `?` that should close it.
        if not self._close_help():
            self.push_screen(HelpScreen())

    def _close_help(self) -> bool:
        """Close the help sheet if it is what you are looking at."""
        from .screens.help import HelpScreen

        if not isinstance(self.screen, HelpScreen):
            return False
        self.screen.dismiss()
        return True

    @property
    def settings_service(self) -> SettingsService:
        if self.services.settings is None:
            self.services.settings = SettingsService()
        return self.services.settings

    def action_settings(self, category: str | None = None) -> None:
        """Open Settings, or switch tab if it is already open.

        Never stacks a second copy: `p` pressed inside Settings moves to
        Sources rather than opening Settings over Settings.
        """
        from .screens.settings import SettingsScreen

        if isinstance(self.screen, SettingsScreen):
            if category is not None:
                self.screen.show_category(category)
            return
        self.push_screen(SettingsScreen(category or "appearance"))

    # The old entry points, kept for anything that still calls them by name.
    def action_providers(self) -> None:
        self.action_settings("sources")

    def action_themes(self) -> None:
        self.action_settings("appearance")

    def action_my_list(self) -> None:
        from .screens.mylist import MyListScreen

        if self.services.tracker is None:
            self.notify("Link AniList first: run `anime auth login`.",
                        severity="warning")
            return
        if not isinstance(self.screen, MyListScreen):
            self.push_screen(MyListScreen())

    def action_back(self) -> None:
        if len(self.screen_stack) > 1:  # keep the base HomeScreen
            self.pop_screen()


async def run_tui(
    services: TuiServices, *, theme: str = "sakura", audio: Audio = Audio.SUB
) -> None:
    """Entry point used by the CLI's bare ``anime`` command."""
    # Probe the terminal for a graphics protocol (Sixel/kitty) before Textual
    # takes over IO — that's the only window it works in. Enables sharp covers.
    from .coverart import prime_graphics

    prime_graphics()
    app = AnimeShApp(services, theme=theme, audio=audio)
    try:
        await app.run_async()
    finally:
        # Quitting with `q` closes the container itself, but every other way out —
        # Ctrl-C, a crash, the terminal going away — used to skip it, leaking HTTP
        # clients and leaving the database without a clean close. aclose is
        # idempotent, so doing it here covers all of them.
        await services.aclose()
