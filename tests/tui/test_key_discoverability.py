"""A key nobody can find out about may as well not exist.

`j`/`k`/`g`/`G` were added and then shipped documented nowhere: not in the footer
(bound with `show=False`, correctly — four more entries would crowd out the ones
that matter) and not in the `?` cheat-sheet either. The research this UI follows
calls for progressive disclosure — the universal keys in the footer, everything
else discoverable through `?` — and silently failing that is exactly the sort of
thing a test should refuse to let happen twice.
"""

from __future__ import annotations

from anime_sh.tui.app import AnimeShApp
from anime_sh.tui.cards import Shelf
from anime_sh.tui.screens.help import _HELP
from anime_sh.tui.screens.home import HomeScreen

# How a key is written in the cheat-sheet, where that differs from its binding
# name. `escape` reads as "Esc" to a person, not as the string Textual uses.
_AS_WRITTEN = {
    "escape": "Esc",
    "question_mark": "?",
    "slash": "/",
    # Textual names these in lower case; the sheet writes them the way a person
    # reads them off a keyboard.
    "tab": "Tab",
    "shift+tab": "Shift+Tab",
    # The arrows and the named keys, as they are printed on a keyboard. These
    # live on `Shelf` rather than on the screen, which is exactly why the guard
    # below reads both: the keys that actually move the cursor are the shelf's,
    # and for a while none of them were checked at all.
    "left": "←",
    "right": "→",
    "up": "↑",
    "down": "↓",
    "home": "Home",
    "end": "End",
    "pageup": "PgUp",
    "pagedown": "PgDn",
    "enter": "Enter",
    "comma": ",",
}


def _documented_keys() -> set[str]:
    """Every key the cheat sheet actually names, from its key column.

    Parsed out of the `[b $accent]…[/]` spans the sheet sets keys in, rather than
    searched for as a substring of the whole text. Substring matching made this
    guard useless for exactly the keys it most needed to cover: `"t" in _HELP`
    is true because of the word "within", so binding `t` to the theme picker and
    documenting it nowhere passed silently.
    """
    import re

    keys: set[str] = set()
    for span in re.findall(r"\[b \$accent\](.*?)\[/\]", _HELP):
        # A span can hold several keys — "↑ ↓", "j k", "g   G".
        keys.update(part for part in span.split() if part)
    return keys


def _documented(key: str) -> bool:
    return _AS_WRITTEN.get(key, key) in _documented_keys()


def test_every_key_the_home_screen_binds_is_in_the_cheat_sheet():
    """The regression test: j, k, g and G were bound and documented nowhere.

    `Shelf.BINDINGS` counts as the home screen's. The keys a person presses most
    — the arrows along a shelf and Enter to open — are bound on the widget, not
    on the screen, so a guard reading only `HomeScreen.BINDINGS` covers the
    jump digits and misses everything that does the work.
    """
    missing = [
        b.key for b in (*HomeScreen.BINDINGS, *Shelf.BINDINGS)
        if not _documented(b.key)
    ]
    assert not missing, f"bound on the home screen but absent from `?`: {missing}"


def test_every_key_shown_in_the_footer_is_also_in_the_cheat_sheet():
    """The footer is a reminder, not the documentation. Anything prominent
    enough to occupy footer space has to be explained somewhere."""
    missing = [
        b.key for b in AnimeShApp.BINDINGS
        if getattr(b, "show", False) and not _documented(b.key)
    ]
    assert not missing, f"in the footer but absent from `?`: {missing}"


def test_the_cheat_sheet_does_not_promise_keys_that_do_not_exist():
    """The other direction, and the one this project keeps getting wrong: a hint
    naming a key that does nothing is worse than no hint. `Esc` was documented
    as "back" while the home screen had nothing to go back to."""
    # The detail screen's keys count too. The sheet says "every key, any time",
    # and while this set held only the home screen and the app, a key documented
    # for the detail screen could name anything at all and nothing would notice.
    from anime_sh.tui.screens.detail import DetailScreen

    def _keys(bindings):
        # A BINDINGS list may hold `Binding` objects or bare tuples; the detail
        # screen uses both, and reading `.key` off a tuple is an AttributeError
        # rather than a missing key.
        return {b.key if hasattr(b, "key") else b[0] for b in bindings}

    bound = (
        _keys(HomeScreen.BINDINGS)
        | _keys(Shelf.BINDINGS)
        | _keys(AnimeShApp.BINDINGS)
        | _keys(DetailScreen.BINDINGS)
    )
    written = {_AS_WRITTEN.get(k, k) for k in bound}
    # Every single-character key the sheet marks up as a key must be real.
    import re

    for match in re.finditer(r"\[b \$accent\]([^\[]{1,5})\[/\]", _HELP):
        token = match.group(1).strip()
        if len(token) == 1 and token.isalpha():
            assert token in written, f"`?` documents {token!r}, which is not bound"


def test_the_vim_motions_are_kept_out_of_the_footer():
    """Deliberate: the footer holds the universal keys, and four motion entries
    would crowd out `q`, `/`, `l` and `?`. They live in `?` instead — that is
    what makes the cheat-sheet test above load-bearing rather than decorative."""
    motions = {"j", "k", "g", "G"}
    shown = {b.key for b in HomeScreen.BINDINGS if getattr(b, "show", False)}
    assert not (motions & shown)


def test_the_guard_itself_cannot_pass_on_a_coincidence():
    """This file's whole job is catching an undocumented key, and it silently
    stopped doing that: the check was `key in _HELP`, so any single letter
    appearing anywhere in the prose counted as documentation. `t` was bound to
    the theme picker, documented nowhere, and passed."""
    keys = _documented_keys()
    assert "t" in keys, "the theme key is missing from the cheat sheet"
    # A letter that appears in the prose but is bound to nothing must not read
    # as documented.
    assert "z" not in keys, (
        "the guard is matching prose again, not the sheet's key column"
    )
