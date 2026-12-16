"""One real mpv window across several episodes (MpvPlayer.hold).

Short clips made with ffmpeg are served over a local HTTP server, so the test
also sees what mpv sends for each file: the headers of that episode's stream,
not the previous one's, and its subtitle. Runs wherever mpv and ffmpeg are on
PATH; nothing leaves the machine.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from anime_sh.domain.models import Stream, StreamKind, Subtitle
from anime_sh.infra.players import MpvPlayer

pytestmark = pytest.mark.skipif(
    shutil.which("mpv") is None or shutil.which("ffmpeg") is None,
    reason="needs mpv and ffmpeg on PATH",
)

HEADLESS = ["--vo=null", "--ao=null", "--force-window=no"]


class _Server:
    """Serves ``root`` on 127.0.0.1 and records each request's path and headers."""

    def __init__(self, root: Path) -> None:
        self.requests: list[tuple[str, dict[str, str]]] = []
        seen = self.requests

        class Handler(SimpleHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                super().do_GET()

            def log_message(self, format, *args):  # noqa: A002
                pass

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(root)))
        self.base = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()

    def headers_for(self, name: str) -> list[dict[str, str]]:
        return [h for p, h in self.requests if p.lstrip("/").startswith(name)]

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    root = tmp_path_factory.mktemp("held")
    for name in ("ep1", "ep2", "ep3"):
        subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=duration=3:size=160x90:rate=10",
             "-f", "lavfi", "-i", "sine=duration=3",
             "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
             "-shortest", str(root / f"{name}.mp4")],
            check=True, timeout=60,
        )
    (root / "ep2.srt").write_text("1\n00:00:00,000 --> 00:00:03,000\nhello\n", encoding="utf-8")
    server = _Server(root)
    yield server
    server.close()


def _session(player: MpvPlayer):
    s = player._session
    assert s is not None, "no held mpv window"
    return s


async def _until(handle, pred, timeout=20.0):
    async def run():
        async for ev in handle.events():
            if pred(ev):
                return ev
        return None
    return await asyncio.wait_for(run(), timeout)


async def test_episodes_share_one_mpv_process(media):
    player = MpvPlayer(extra_args=HEADLESS)
    async with player.hold():
        ep1 = Stream(url=f"{media.base}/ep1.mp4", kind=StreamKind.MP4,
                     headers={"Referer": "https://one.example/", "X-Token": "a,b"})
        h1 = await player.play(ep1, title="Show - Episode 1/3")
        first = await _until(h1, lambda ev: ev.position_s >= 1)
        assert first is not None and not first.eof
        proc = _session(player).proc
        await h1.stop()

        ep2 = Stream(url=f"{media.base}/ep2.mp4", kind=StreamKind.MP4,
                     headers={"Referer": "https://two.example/"},
                     subtitles=(Subtitle(url=f"{media.base}/ep2.srt", lang="en"),))
        h2 = await player.play(ep2, title="Show - Episode 2/3")
        end = await _until(h2, lambda ev: ev.eof)
        assert end is not None and end.reason == "eof"
        assert end.duration_s >= 2
        assert _session(player).proc is proc  # same window, never reopened
        assert proc.poll() is None
        await h2.stop()

    # The window closes when the run ends.
    await asyncio.to_thread(proc.wait, 10)
    assert player._session is None

    one = media.headers_for("ep1.mp4")
    two = media.headers_for("ep2.mp4")
    assert one and all(h.get("referer") == "https://one.example/" for h in one)
    assert one[0].get("x-token") == "a,b"  # a comma inside a header survives
    assert two and all(h.get("referer") == "https://two.example/" for h in two)
    assert all("x-token" not in h for h in two)  # episode 1's header is gone
    assert media.headers_for("ep2.srt")  # the subtitle was fetched


async def test_next_key_is_reported_and_window_survives(media):
    player = MpvPlayer(extra_args=HEADLESS)
    async with player.hold():
        h1 = await player.play(Stream(url=f"{media.base}/ep3.mp4", kind=StreamKind.MP4),
                               title="Show - Episode 3")
        await _until(h1, lambda ev: ev.position_s >= 1)
        proc = _session(player).proc
        # What pressing ">" in the window does.
        _session(player).send(["keypress", ">"])
        ev = await _until(h1, lambda ev: ev.reason == "next" or ev.eof)
        assert ev is not None and ev.reason == "next" and not ev.eof
        await h1.stop()
        h2 = await player.play(Stream(url=f"{media.base}/ep1.mp4", kind=StreamKind.MP4),
                               title="Show - Episode 4")
        assert await _until(h2, lambda ev: ev.position_s >= 1) is not None
        assert _session(player).proc is proc
        await h2.stop()


async def test_closing_the_window_ends_the_episode_and_next_play_reopens(media):
    player = MpvPlayer(extra_args=HEADLESS)
    async with player.hold():
        h1 = await player.play(Stream(url=f"{media.base}/ep1.mp4", kind=StreamKind.MP4),
                               title="Show - Episode 1")
        await _until(h1, lambda ev: ev.position_s >= 1)
        first = _session(player).proc
        _session(player).send(["quit"])  # the user closed the window
        ev = await _until(h1, lambda ev: ev.eof)
        assert ev is not None and ev.reason in ("quit", "disconnect")
        await h1.stop()
        h2 = await player.play(Stream(url=f"{media.base}/ep2.mp4", kind=StreamKind.MP4),
                               title="Show - Episode 2")
        assert await _until(h2, lambda ev: ev.position_s >= 1) is not None
        assert _session(player).proc is not first
        await h2.stop()


async def test_without_hold_each_play_is_its_own_process(media):
    player = MpvPlayer(extra_args=HEADLESS)
    h = await player.play(Stream(url=f"{media.base}/ep1.mp4", kind=StreamKind.MP4),
                          title="Show - Episode 1")
    end = await _until(h, lambda ev: ev.eof)
    assert end is not None and end.reason == "eof"
    await h.stop()
    assert player._session is None


async def test_a_stream_that_fails_leaves_the_window_for_the_next_one(media):
    player = MpvPlayer(extra_args=HEADLESS)
    async with player.hold():
        bad = await player.play(Stream(url=f"{media.base}/missing.mp4", kind=StreamKind.MP4),
                                title="Show - Episode 1")
        ev = await _until(bad, lambda ev: ev.eof)
        assert ev is not None and ev.reason == "error" and ev.error
        proc = _session(player).proc
        await bad.stop()
        good = await player.play(Stream(url=f"{media.base}/ep1.mp4", kind=StreamKind.MP4),
                                 title="Show - Episode 1")
        assert await _until(good, lambda ev: ev.position_s >= 1) is not None
        assert _session(player).proc is proc  # the fallback loaded into the same window
        await good.stop()


async def test_a_pause_does_not_carry_into_the_next_episode(media):
    # Pausing, then pressing ">": the next episode must play, not sit paused
    # at 0 s (which reads as a stream that never started). Volume carries on,
    # a subtitle delay tuned to the last source does not.
    player = MpvPlayer(extra_args=HEADLESS)
    async with player.hold():
        h1 = await player.play(Stream(url=f"{media.base}/ep1.mp4", kind=StreamKind.MP4),
                               title="Show - Episode 1")
        assert await _until(h1, lambda ev: ev.position_s >= 1) is not None
        session = _session(player)
        for name, value in (("pause", True), ("volume", 37), ("sub-delay", 0.4),
                            ("loop-file", "inf"), ("ab-loop-a", 0.5), ("ab-loop-b", 1.5)):
            session.send(["set_property", name, value])
        await h1.stop()
        h2 = await player.play(Stream(url=f"{media.base}/ep2.mp4", kind=StreamKind.MP4),
                               title="Show - Episode 2")
        # It plays out to its end: no pause, and no loop to keep it going.
        ev = await _until(h2, lambda ev: ev.eof, timeout=15)
        assert ev is not None and ev.reason == "eof"
        await h2.stop()
        state = {name: (await session.ask(["get_property", name], 3) or {}).get("data")
                 for name in ("volume", "sub-delay", "loop-file", "ab-loop-a")}
        assert state == {"volume": 37.0, "sub-delay": 0.0, "loop-file": False,
                         "ab-loop-a": "no"}
