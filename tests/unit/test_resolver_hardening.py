"""Resolver fail-fast and host-matching fixes (F13, F18, F20).

Offline: ``urlopen`` is faked, fetch callbacks are fixtures.
"""

from __future__ import annotations

import asyncio
import json
import urllib.request

import pytest

from anime_sh.domain.errors import ResolverError
from anime_sh.domain.models import Audio, StreamCandidate
from anime_sh.resolvers import _syncfetch
from anime_sh.resolvers.animegg import AnimeggResolver
from anime_sh.resolvers.blogger import BloggerResolver
from anime_sh.resolvers.filemoon import FilemoonResolver
from anime_sh.resolvers.flixcloud import FlixcloudResolver
from anime_sh.resolvers.mp4upload import Mp4UploadResolver
from anime_sh.resolvers.streamwish import StreamwishResolver
from anime_sh.resolvers.vidtube import VidtubeResolver
from anime_sh.resolvers.vidtube import crypto as mega
from anime_sh.resolvers.zoko import ZokoResolver

from .aes_testkit import aes_cbc_encrypt


def _c(url: str, host: str = "x", **headers) -> StreamCandidate:
    return StreamCandidate(host=host, url=url, audio=Audio.SUB, headers=headers)


# --------------------------------------------------------------------------- #
# F20: handles() compares the hostname, not a substring of the URL
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("resolver", "good", "lookalikes"),
    [
        (FlixcloudResolver, "https://flixcloud.cc/e/abc?v=1",
         ["https://evil.example/?u=https://flixcloud.cc/e/a", "https://notflixcloud.cc/e/a",
          "https://flixcloud.evil.com/e/a"]),
        (VidtubeResolver, "https://megaplay.buzz/stream/s-2/1/sub",
         ["https://evil.example/megaplay.buzz/stream/s-2/1/sub", "https://xmegaplay.buzz/x"]),
        (Mp4UploadResolver, "https://www.mp4upload.com/embed-x.html",
         ["https://evil.example/mp4upload.com", "https://notmp4upload.com/embed-x.html"]),
        (StreamwishResolver, "https://streamwish.to/e/a",
         ["https://evil.example/streamwish/e/a", "https://streamwish.evil.com/e/a"]),
        (FilemoonResolver, "https://filemoon.sx/e/a",
         ["https://evil.example/e/filemoon", "https://filemoon.evil.com/e/a"]),
        (ZokoResolver, "https://zokoanime.video/x",
         ["https://evil.example/?zokoanime.video", "https://notzokoanime.video/x"]),
        (AnimeggResolver, "https://www.animegg.org/embed/147208",
         ["https://evil.example/animegg.org/embed/1", "https://animegg.org.evil.com/embed/1",
          "https://www.animegg.org/series/x"]),
        (BloggerResolver, "https://www.blogger.com/video.g?token=a",
         ["https://evil.example/blogger.com/video.g?token=a", "https://noblogger.com/video.g"]),
    ],
)
def test_handles_matches_the_host_not_the_url_text(resolver, good, lookalikes):
    r = resolver(http=object()) if resolver is not FlixcloudResolver else resolver()
    assert r.handles(_c(good))
    for url in lookalikes:
        assert not r.handles(_c(url)), url


def test_blogger_wrapper_page_is_still_claimed():
    r = BloggerResolver(http=object())
    assert r.handles(_c("https://zorotv.ba/wp-content/themes/x/player/?source=blogger&url=abc"))
    assert not r.handles(_c("https://zorotv.ba/wp-content/themes/x/player/?source=embed&url=abc"))


def test_subdomains_of_a_family_host_are_claimed():
    assert VidtubeResolver(http=object()).handles(_c("https://cdn.vidwish.live/stream/s-2/1/sub"))
    assert FlixcloudResolver().handles(_c("https://fetch9.flixcloud.cc/e/a"))


# --------------------------------------------------------------------------- #
# F13: blocking fetches are bounded
# --------------------------------------------------------------------------- #
class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"ok"


def test_a_plain_fetch_is_capped_at_the_per_fetch_timeout(monkeypatch):
    seen: list[float] = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: seen.append(timeout) or _Resp())
    assert _syncfetch.urllib_fetch("https://x.test/", {}) == (200, "ok")
    assert seen == [_syncfetch.FETCH_TIMEOUT_S]
    assert _syncfetch.FETCH_TIMEOUT_S <= 8.0  # the app resolves inside ~10 s


def test_fetches_inside_a_budget_share_it(monkeypatch):
    # A fake clock: real sleeps of 0.3 s against a 0.5 s budget overslept on a
    # loaded macOS runner and spent the whole budget before the second fetch.
    now = [1000.0]
    monkeypatch.setattr(_syncfetch, "time", type("Clock", (), {"monotonic": staticmethod(lambda: now[0])}))
    seen: list[float] = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: seen.append(timeout) or _Resp())
    with _syncfetch.fetch_budget(0.5):
        _syncfetch.urllib_fetch("https://x.test/a", {})
        now[0] += 0.3
        _syncfetch.urllib_fetch("https://x.test/b", {})
        assert seen[0] <= 0.5 and seen[1] < seen[0]
        now[0] += 0.25
        with pytest.raises(TimeoutError):
            _syncfetch.urllib_fetch("https://x.test/c", {})  # budget gone: no request made
    assert len(seen) == 2
    _syncfetch.urllib_fetch("https://x.test/d", {})  # budget is scoped to the block
    assert seen[-1] == _syncfetch.FETCH_TIMEOUT_S


async def test_the_budget_follows_the_resolver_into_its_worker_thread(monkeypatch):
    seen: list[float] = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout: seen.append(timeout) or _Resp())
    res = FlixcloudResolver()

    def fake_resolve(url, fetch):
        fetch(url, {})
        return {"url": "https://m/master.m3u8", "headers": {}, "playlist_key_b64": "k", "subtitles": []}

    monkeypatch.setattr("anime_sh.resolvers.flixcloud.resolver.crypto.resolve", fake_resolve)
    await res.resolve(_c("https://flixcloud.cc/e/a", host="flixcloud"))
    assert seen and seen[0] <= _syncfetch.RESOLVE_BUDGET_S


async def test_a_fetch_that_times_out_is_a_resolver_error(monkeypatch):
    def boom(req, timeout):
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(ResolverError, match="flixcloud"):
        await FlixcloudResolver().resolve(_c("https://flixcloud.cc/e/a", host="flixcloud"))


# --------------------------------------------------------------------------- #
# F18: megaplay key rotation
# --------------------------------------------------------------------------- #
OLD_KEY, OLD_IV = mega.SOURCE_ENC_KEY, mega.SOURCE_ENC_IV
NEW_KEY, NEW_IV, NEW_SECRET = "rotated-key-0123", "rotated-iv-45678", "new-cdn-secret-xyz"


def _encrypt(key: str, iv: str, obj: dict) -> str:
    ct = aes_cbc_encrypt(mega._pad(key, 32), mega._pad(iv, 16), json.dumps(obj).encode())
    return mega._b64u_encode(ct)


def test_the_test_cipher_matches_fips_197():
    # FIPS-197 C.3 (AES-256): single block, zero IV so CBC == ECB for block 1.
    key = bytes(range(32))
    pt = bytes.fromhex("00112233445566778899aabbccddeeff")
    ct = aes_cbc_encrypt(key, bytes(16), pt)[:16]
    assert ct.hex() == "8ea2b7ca516745bfeafc49904b496089"


def test_the_test_cipher_roundtrips_through_the_shipped_decryptor():
    obj = {"file": "https://x/y.m3u8", "n": list(range(40))}
    out = mega._aes_decrypt(_encrypt(OLD_KEY, OLD_IV, obj), OLD_KEY, OLD_IV)
    assert out == obj


EMBED = "https://megaplay.buzz/stream/s-2/1/sub"
MASTER = "https://cdn.example/" + "a" * 32 + "/" + "b" * 32 + "/master.m3u8"


def _fetcher(js: str, page_scripts: str):
    def fetch(url, headers):
        if url == EMBED:
            return 200, page_scripts
        if url.endswith(".js"):
            return 200, js
        return 404, ""

    return fetch


@pytest.mark.parametrize(
    "js",
    [
        f'const SOURCE_ENC_KEY="{NEW_KEY}",SOURCE_ENC_IV="{NEW_IV}",CDN_TOKEN_SECRET="{NEW_SECRET}";',
        f"var SOURCE_ENC_KEY = '{NEW_KEY}'; var SOURCE_ENC_IV = '{NEW_IV}';",
        f'window.cfg={{sourceEncKey:"{NEW_KEY}",sourceEncIv:"{NEW_IV}",cdnTokenSecret:"{NEW_SECRET}"}};',
        f'x.SOURCE_ENC_KEY= "{NEW_KEY}"; x.SOURCE_ENC_IV ="{NEW_IV}";',
    ],
)
@pytest.mark.parametrize("script_src", ["/lib/e1-player.min.js", "/assets/player.9f3a.js", "lib/p.js"])
def test_rotated_constants_are_found_under_other_spellings_and_paths(js, script_src):
    enc = _encrypt(NEW_KEY, NEW_IV, {"file": MASTER})
    page = f'<html><script src="{script_src}"></script></html>'
    out = mega.decrypt_sources({"enc": enc}, EMBED, _fetcher(js, page))
    assert out["file"].startswith(MASTER)


def test_undiscoverable_rotation_is_an_explicit_rotation_error():
    enc = _encrypt(NEW_KEY, NEW_IV, {"file": MASTER})
    page = '<script src="/lib/e1-player.min.js"></script>'
    with pytest.raises(mega.MegaplayKeyRotated):
        mega.decrypt_sources({"enc": enc}, EMBED, _fetcher("// nothing here", page))


class _Http:
    def __init__(self, enc: str):
        self.enc, self.referers = enc, []

    async def get_text(self, url, *, params=None, headers=None):
        self.referers.append((headers or {}).get("Referer"))
        return '<div data-id="777"></div><script src="/lib/e1.js"></script>'

    async def get_json(self, url, *, params=None, headers=None):
        return {"enc": self.enc, "tracks": []}

    async def aclose(self):
        return None


async def test_resolver_says_key_rotated_when_it_is():
    http = _Http(_encrypt(NEW_KEY, NEW_IV, {"file": MASTER}))
    r = VidtubeResolver(http=http)
    r._fetch = lambda url, headers: (200, "<script src='/lib/e1.js'></script>") if url == EMBED else (200, "//none")
    with pytest.raises(ResolverError, match="megaplay key rotated"):
        await r.resolve(_c(EMBED))


async def test_resolver_uses_the_candidates_referer_when_it_has_one():
    enc = _encrypt(OLD_KEY, OLD_IV, {"file": MASTER})
    for headers, want in [({"Referer": "https://hianime.at/"}, "https://hianime.at/"),
                          ({"referer": "https://other.test/"}, "https://other.test/"),
                          ({}, "https://anikototv.to/")]:
        http = _Http(enc)
        r = VidtubeResolver(http=http)
        r._fetch = lambda url, headers: (200, "")
        [s] = await r.resolve(_c(EMBED, **headers))
        assert http.referers == [want]
        assert s.url.startswith(MASTER)


async def test_resolver_wraps_fetch_failures():
    http = _Http(_encrypt(NEW_KEY, NEW_IV, {"file": MASTER}))
    r = VidtubeResolver(http=http)

    def refuse(url, headers):
        raise ConnectionError("refused")

    r._fetch = refuse
    with pytest.raises(ResolverError, match="megaplay"):
        await r.resolve(_c(EMBED))
    assert not asyncio.iscoroutine(refuse)
