"""The mpv command line: what is passed, in what order, and what is refused."""

from __future__ import annotations

import pytest

from anime_sh.domain.errors import PlayerError
from anime_sh.domain.models import Stream, StreamKind, Subtitle
from anime_sh.infra.players.mpv import MpvPlayer, check_media_url


def _args(stream: Stream, extra: list[str] | None = None, **kw) -> list[str]:
    return MpvPlayer(extra_args=extra)._build_args("mpv", stream, "T", 0, "/tmp/x.sock", **kw)


def _hls(url: str = "https://cdn.example/ep.m3u8", **kw) -> Stream:
    return Stream(url=url, kind=StreamKind.HLS, **kw)


def test_ytdl_is_off_by_default_and_the_user_can_turn_it_back_on():
    """B-03: with yt-dlp in the path a plain 404 took 6-18 s to be reported
    (0 s without). It goes before player.args, so a user's own setting wins."""
    args = _args(_hls(), extra=["--ytdl=yes"])
    assert "--ytdl=no" in args
    assert args.index("--ytdl=no") < args.index("--ytdl=yes")


def test_a_stalled_host_is_given_up_on_after_15_seconds_not_60():
    """B-04: mpv's default network timeout is 60 s."""
    args = _args(_hls(), extra=["--network-timeout=5"])
    assert "--network-timeout=15" in args
    assert args.index("--network-timeout=15") < args.index("--network-timeout=5")


def test_mpv_is_told_to_buffer_the_whole_episode():
    """A 120 s cap left a two-minute buffer that a long CDN slow spell drained.
    No time cap short of a day, and byte caps a full 1080p episode fits in."""
    args = _args(_hls())
    assert "--cache=yes" in args
    assert "--cache-secs=86400" in args
    assert "--demuxer-readahead-secs=86400" in args
    assert "--demuxer-max-bytes=3GiB" in args
    assert "--demuxer-max-back-bytes=1GiB" in args


def test_the_users_own_buffer_settings_still_win():
    args = _args(_hls(), extra=["--cache-secs=60", "--demuxer-max-bytes=200MiB"])
    assert args.index("--cache-secs=86400") < args.index("--cache-secs=60")
    assert args.index("--demuxer-max-bytes=3GiB") < args.index("--demuxer-max-bytes=200MiB")


def test_the_url_follows_a_double_dash_and_is_last():
    """B-11: a bare positional that starts with '-' is parsed as an option."""
    url = "https://cdn.example/ep.m3u8"
    args = _args(_hls(url), extra=["--vo=null"])
    assert args[-2:] == ["--", url]
    assert args.index("--vo=null") < args.index("--")


@pytest.mark.parametrize("url", [
    "-o=/tmp/x", "--script=evil.lua", "--include=evil.conf",
    "edl://!new_stream;%1%x", "ytdl://abc", "file:///c:/windows/win.ini",
    "lavf://x", "javascript:alert(1)", "", "   ", "http://", "https:///path",
    "https://ok.example/a\n--script=evil.lua",
])
def test_urls_that_are_not_http_or_a_real_file_are_refused(url):
    """B-11: a URL is untrusted provider text; only http(s) and an existing local file play."""
    with pytest.raises(PlayerError):
        check_media_url(url)
    with pytest.raises(PlayerError):
        _args(_hls(url))


@pytest.mark.parametrize("url", [
    "https://cdn.example/ep.m3u8?a=1&b=2", "HTTP://CDN.example/x.mp4",
    "http://127.0.0.1:51234/s?u=abc&r=&t=tok",  # the local de-obfuscating proxy
])
def test_http_urls_are_accepted(url):
    assert check_media_url(url) == url


def test_an_existing_local_file_is_accepted_even_when_named_like_an_option(tmp_path, monkeypatch):
    f = tmp_path / "-weird name.mp4"
    f.write_bytes(b"x")
    monkeypatch.chdir(tmp_path)
    assert check_media_url("-weird name.mp4") == "-weird name.mp4"
    assert _args(_hls("-weird name.mp4"))[-2:] == ["--", "-weird name.mp4"]
    assert check_media_url(str(f)) == str(f)


def test_each_header_is_its_own_option_so_commas_survive():
    """B-12: `--http-header-fields=a: b,c: d` splits on commas, so a cookie or
    an Accept list became two broken headers."""
    s = _hls(headers={
        "Referer": "https://ref.example/", "User-Agent": "UA/1",
        "X-One": "a,b, c: d", "Cookie": "k=v; j=w",
    })
    args = _args(s)
    assert "--http-header-fields-append=X-One: a,b, c: d" in args
    assert "--http-header-fields-append=Cookie: k=v; j=w" in args
    assert not any(a.startswith("--http-header-fields=") for a in args)
    assert "--referrer=https://ref.example/" in args
    assert "--user-agent=UA/1" in args
    assert not any("Referer" in a and "http-header" in a for a in args)


def test_malformed_headers_are_dropped_not_passed_through():
    s = _hls(headers={"X-Bad": "v\r\nInjected: 1", "Bad:Name": "v", "": "v", "X-Ok": "1"})
    fields = [a for a in _args(s) if a.startswith("--http-header-fields-append=")]
    assert fields == ["--http-header-fields-append=X-Ok: 1"]


def test_secondary_inputs_with_unsupported_urls_are_skipped():
    """An audio/subtitle URL is as untrusted as the stream's; a bad one costs the
    extra track, not the episode."""
    s = _hls(
        audio_url="edl://!x",
        subtitles=(Subtitle("file:///c:/secret.vtt", "en", default=True),),
    )
    args = _args(s)
    assert not any(a.startswith(("--audio-file=", "--sub-file=")) for a in args)
    ok = _hls(audio_url="https://cdn.example/a.m3u8",
              subtitles=(Subtitle("https://subs.example/en.vtt", "en", default=True),))
    args = _args(ok)
    assert "--audio-file=https://cdn.example/a.m3u8" in args
    assert "--sub-file=https://subs.example/en.vtt" in args


def test_a_whole_master_plays_its_top_variant():
    """mpv's own pick only ever went lower than the quality setting chose."""
    args = _args(_hls())
    assert "--hls-bitrate=max" in args
    # still overridable: player.args come after
    args = _args(_hls(), extra=["--hls-bitrate=min"])
    assert args.index("--hls-bitrate=max") < args.index("--hls-bitrate=min")
