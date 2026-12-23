"""Ctrl+P: every show you are watching and everything the screen can do, by name.

Ctrl+P used to open the framework's own palette, which offered a screenshot, a
theme and a list of keys: nothing about anime. This one reads the bindings of
the screen you are on, so a new key with a description is in here by itself.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from typing import NamedTuple

from textual.binding import Binding
from textual.command import CommandPalette, DiscoveryHit, Hit, Hits, Provider

from ..domain.models import Anime
from ..domain.next_up import NextUp, State, next_up
from ..domain.timing import clock, countdown
from .shell import KEY_LABELS


class AnimePalette(CommandPalette):
    def __init__(self) -> None:
        super().__init__(placeholder="A show you watch, or something to do…",
                         id="--command-palette")


class _Command(NamedTuple):
    name: str
    help: str
    run: Callable[[], Awaitable[None] | None]


def _standing(up: NextUp) -> str:
    """Where you are in a show, in a line."""
    if up.state is State.RESUME:
        return f"Resume episode {up.episode:g} at {clock(up.last.position_s)}"
    if up.state is State.WAITING:
        return f"Episode {up.episode:g} " + (countdown(up.airs_at) if up.airs_at else "to come")
    return f"Episode {up.episode:g} is ready"


class AnimeCommands(Provider):
    async def startup(self) -> None:
        self._commands = [*await self._shows(), *self._keys()]

    async def _shows(self) -> list[_Command]:
        library = self.app.services.library
        commands, seen = [], set()
        try:
            for item in await library.continue_watching(limit=100):
                up = next_up(item.anime, [item.progress])
                seen.add(item.anime.id)
                commands.append(self._open(item.anime, _standing(up), up.episode))
            commands += [self._open(f.anime, "Favourite") for f in await library.favorites()
                         if f.anime.id not in seen]
        except Exception as e:  # a busy database costs you shortcuts, not the palette
            self.app.log.warning(f"palette: {e}")
        return commands

    def _open(self, anime: Anime, about: str, episode: float | None = None) -> _Command:
        from .screens.detail import DetailScreen

        def run() -> None:
            self.app.push_screen(DetailScreen(anime, resume_episode=episode))

        return _Command(anime.title.preferred, about, run)

    def _keys(self) -> list[_Command]:
        # Our own bindings, not the framework's ("Copy selected text"), and of
        # those the ones with a description: moving a cursor needs no name.
        commands = [
            _Command(
                binding.description, f"Key: {KEY_LABELS.get(binding.key, binding.key)}",
                functools.partial(self.app.run_action, binding.action, node),
            )
            for node in (self.screen, self.app)
            for binding in Binding.make_bindings(type(node).BINDINGS)
            if binding.description
        ]
        return [*commands,
                _Command("Save a screenshot", "As an SVG", self.app.deliver_screenshot)]

    async def discover(self) -> Hits:
        for name, about, run in self._commands:
            yield DiscoveryHit(name, run, help=about)

    async def search(self, query: str) -> Hits:
        matcher = self.matcher(query)
        for name, about, run in self._commands:
            if (score := matcher.match(name)) > 0:
                yield Hit(score, matcher.highlight(name), run, help=about)
