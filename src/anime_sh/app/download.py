"""DownloadService — resolve an episode's stream and save it to disk.

Reuses the exact same resolve path as playback (so downloads benefit from the
provider fan-out and resolver fallback), then hands the stream to a Downloader.
The show's metadata is cached so ``anime downloads`` renders titles offline.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterable

from ..domain.models import Anime, Audio, DownloadStatus
from ..domain.ports import DownloadStore, Downloader, Library
if TYPE_CHECKING:  # `from __future__ import annotations` keeps these as strings
    # Import-only-for-typing on purpose. PlaybackService is no longer touched at
    # runtime here (the factory is discriminated by `callable`), and importing it
    # eagerly pulled the whole resolve chain in just to *list* downloads.
    from .playback import PlaybackService


class DownloadService:
    def __init__(
        self,
        *,
        playback: PlaybackService | Callable[[], PlaybackService],
        downloader: Downloader,
        store: DownloadStore,
        library: Library,
        download_dir: "str | Path | Callable[[], str | Path]" = "~/Videos/anime",
        stream_proxy=None,
    ) -> None:
        # Either the service itself, or a zero-argument factory for it. Only
        # `download()` needs playback; `history()` reads the store alone. Taking
        # a factory lets `anime downloads` list what you have without building
        # the resolve chain, a player and a plugin scan it will never call.
        self._playback_source = playback
        self._downloader = downloader
        self._store = store
        self._library = library
        # A path, or a zero-argument callable returning the currently configured
        # one (the TUI's Settings can change it while the app runs). Read once
        # per job: a job writes where it started, and the next job — and every
        # "is this on disk?" check after the change — uses the new folder.
        self._dir_source = download_dir
        # Same reasoning as `playback`: the proxy is only consulted while a
        # download is actually running, and building one eagerly dragged the
        # HTTP stack into `anime downloads`.
        self._stream_proxy_source = stream_proxy

    @property
    def _stream_proxy(self):
        source = self._stream_proxy_source
        if callable(source):
            source = source()
            self._stream_proxy_source = source
        return source

    @property
    def _playback(self) -> PlaybackService:
        """The playback service, resolving a factory on first use.

        Discriminates on `callable`, not `isinstance(source, PlaybackService)`:
        this layer talks to ports and is handed duck-typed doubles in tests, so
        an isinstance check rejects a perfectly good stand-in. A service object
        is not callable; a factory is.
        """
        source = self._playback_source
        if callable(source):
            source = source()
            self._playback_source = source  # resolve once, then reuse
        return source

    @property
    def _dir(self) -> Path:
        source = self._dir_source
        if callable(source):
            try:
                source = source()
            except Exception:
                # An unreadable config must not break listing or playback's
                # "on disk?" check; fall back to where downloads go by default.
                source = "~/Videos/anime"
        return Path(source).expanduser()

    def available(self) -> bool:
        return self._downloader.available()

    def destination(
        self, anime: Anime, episode: float, *, root: Path | None = None
    ) -> Path:
        show = _safe(anime.title.preferred)
        return (root or self._dir) / show / f"{show} - E{episode:g}.mp4"

    def local_path(self, anime: Anime, episode: float) -> Path | None:
        """Where this episode already sits on disk, or None.

        The single authority for "do I have this one?". The download command
        skips on it and playback prefers it, and those two answering differently
        is how you get an episode that download calls finished and playback goes
        to the network for.
        """
        dest = self.destination(anime, episode)
        return dest if dest.is_file() else None

    def on_disk(self, anime: Anime, episodes: Iterable[float]) -> set[float]:
        """Which of these `local_path` would find, looking the folder up once.

        That is a setting, read from the file each time so that a change applies.
        Asked for an episode at a time it was the config parsed 1,180 times to
        list ONE PIECE, and the app frozen for four seconds, at every repaint.
        """
        root = self._dir
        folder = self.destination(anime, 1, root=root).parent
        if not folder.is_dir():
            return set()
        # Then only the files that are there: asking after all 1,180 took 0.14 s.
        there = {name.rpartition(" - E")[2] for name in os.listdir(folder)}
        return {n for n in episodes if f"{n:g}.mp4" in there
                and self.destination(anime, n, root=root).is_file()}

    async def download(
        self, anime: Anime, episode: float, *, audio: Audio = Audio.SUB,
        on_line: Callable[[str], None] | None = None,
    ) -> Path:
        root = self._dir  # this job's folder, fixed before anything slow happens
        resolved = await self._playback.resolve(anime, episode, audio=audio)
        stream = (
            self._stream_proxy.rewrite(resolved.stream)
            if self._stream_proxy else resolved.stream
        )
        await self._library.save_anime(anime)
        dest = self.destination(anime, episode, root=root)

        download_id = await self._store.add(anime.id, episode, str(dest))
        await self._store.set_status(download_id, DownloadStatus.DOWNLOADING)
        try:
            await self._downloader.download(stream, dest, on_line=on_line)
        except Exception:
            await self._store.set_status(download_id, DownloadStatus.FAILED)
            raise
        await self._store.set_status(download_id, DownloadStatus.DONE, path=str(dest))
        return dest

    async def history(self, *, limit: int = 50):
        return await self._store.list(limit=limit)


_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# Names Windows refuses to create a file under, whatever the extension.
_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"{stem}{i}" for stem in ("com", "lpt") for i in range(1, 10)
}

# Anime titles run long — a 96-character light-novel title already puts the
# default download path at 229 of Windows' 260-character limit, and the path is
# used twice (folder and file). A deeper downloads.dir tips it over, and the
# failure surfaces as a bare OSError mid-download.
_MAX_COMPONENT = 80


def _safe(name: str) -> str:
    """Filesystem-safe file/dir name, on every platform we target."""
    cleaned = _ILLEGAL.sub("", name).strip().rstrip(".")
    # A leading dash makes the name look like a flag to any tool we hand the
    # path to (ffmpeg reads a bare "-i" as an option, not a file).
    cleaned = cleaned.lstrip("-").strip()
    if len(cleaned) > _MAX_COMPONENT:
        # What distinguishes two seasons of a long-titled show is the *end* of
        # the title, which is precisely what truncation throws away — plain
        # truncation gave "…Season 2" and "…Season 3" the same folder AND file
        # name, so downloading one silently overwrote the other. Keep the length
        # bound, but make the result unique to the full title.
        digest = hashlib.sha1(cleaned.encode("utf-8")).hexdigest()[:6]
        head = cleaned[: _MAX_COMPONENT - len(digest) - 1].strip().rstrip(".")
        cleaned = f"{head}-{digest}"
    if cleaned.split(".")[0].lower() in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned or "anime"
