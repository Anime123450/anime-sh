"""Split an HLS master playlist into "one video variant + one audio track".

Why this exists: some hosts (ZokoAnime among them) publish a master playlist
with every dub as a separate ``EXT-X-MEDIA:TYPE=AUDIO`` rendition — 15 of them
on a 2026 episode — beside four video variants. Handed the master, ffmpeg (and
so mpv) opens and probes every one of those playlists before the first frame:
31 s measured, against a 25 s "did it start?" window, so the episode was
abandoned as unplayable although every URL in it worked. Opening the chosen
variant with the chosen audio as a second input started in under 8 s.

Pure and offline so it is unit-testable. It lives in the domain because two
layers use it: the zoko resolver splits its own masters, and playback splits
any other master after the stream is resolved (see
``PlaybackService._single_variant``), which the app layer may not import a
resolver to do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

from .models import Quality, Subtitle

_ATTR_RE = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')
_HEIGHTS = (
    (2160, Quality.Q2160),
    (1080, Quality.Q1080),
    (720, Quality.Q720),
    (480, Quality.Q480),
    (360, Quality.Q360),
)


@dataclass(frozen=True, slots=True)
class Variant:
    url: str
    quality: Quality
    audio_url: str | None
    # Measured, not labelled: the RESOLUTION height (or one read off the URI)
    # and the declared BANDWIDTH. 0 when the playlist doesn't say. Picking by
    # these rather than by ``quality`` alone means a master whose variants carry
    # no resolution still yields its richest variant, not its first.
    height: int = 0
    bandwidth: int = 0


def _attrs(line: str) -> dict[str, str]:
    body = line.split(":", 1)[1] if ":" in line else ""
    return {k: v.strip('"') for k, v in _ATTR_RE.findall(body)}


def _height(attrs: dict[str, str], uri: str) -> int:
    height = 0
    res = attrs.get("RESOLUTION", "")
    if "x" in res:
        try:
            height = int(res.split("x", 1)[1])
        except ValueError:
            height = 0
    if not height:
        m = re.search(r"(?<!\d)(2160|1080|720|480|360)(?:p)?(?!\d)", uri)
        height = int(m.group(1)) if m else 0
    return height


def _bandwidth(attrs: dict[str, str]) -> int:
    try:
        return int(attrs.get("BANDWIDTH") or attrs.get("AVERAGE-BANDWIDTH") or 0)
    except ValueError:
        return 0


def quality_for_height(height: int) -> Quality:
    """The :class:`Quality` tier a pixel height belongs to."""
    for floor, quality in _HEIGHTS:
        if height >= floor - 40:  # 1072, 714 etc. still count as the tier
            return quality
    return Quality.UNKNOWN


def _quality(attrs: dict[str, str], uri: str) -> Quality:
    return quality_for_height(_height(attrs, uri))


def _pick_audio(renditions: list[dict[str, str]], prefer_lang: str | None):
    if not renditions:
        return None
    if prefer_lang:
        want = prefer_lang.lower()
        for r in renditions:
            if r.get("LANGUAGE", "").lower().startswith(want):
                return r
    for r in renditions:
        if r.get("DEFAULT", "").upper() == "YES":
            return r
    return renditions[0]


def split_master(
    text: str, base_url: str, *, prefer_lang: str | None = None,
    include_muxed: bool = False,
) -> list[Variant]:
    """The master's video variants, each paired with one audio rendition.

    Returns ``[]`` when there is nothing to split — not a master playlist, or
    (unless ``include_muxed``) no separate audio renditions.

    ``include_muxed`` also splits a master whose audio is muxed into the
    variants, each variant then standing alone (``audio_url`` None). Playback
    asks for that so the player gets exactly one resolution: handed the whole
    master, VLC's adaptive logic starts low and switches down whenever the
    bandwidth estimate dips, which is the "it drops to 360p" bug. A muxed master
    that carries its own subtitle renditions is still left whole, because one
    variant on its own would lose them.

    ``prefer_lang`` is an ISO-639 prefix ("en" for dub); otherwise the
    playlist's DEFAULT=YES rendition, which is the original-language track.
    """
    if "#EXTM3U" not in text or "#EXT-X-STREAM-INF" not in text:
        return []
    groups: dict[str, list[dict[str, str]]] = {}
    lines = [ln.strip() for ln in text.splitlines()]
    has_subtitles = False
    for line in lines:
        if line.startswith("#EXT-X-MEDIA:"):
            a = _attrs(line)
            if a.get("TYPE") == "AUDIO" and a.get("URI"):
                groups.setdefault(a.get("GROUP-ID", ""), []).append(a)
            elif a.get("TYPE") == "SUBTITLES" and a.get("URI"):
                has_subtitles = True
    if not groups and (not include_muxed or has_subtitles):
        return []

    variants: list[Variant] = []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        if not line.startswith("#EXT-X-STREAM-INF:"):
            continue
        uri = next((ln for ln in lines[i + 1:] if ln and not ln.startswith("#")), None)
        if not uri:
            continue
        a = _attrs(line)
        video_url = urljoin(base_url, uri)
        if video_url in seen:
            continue
        seen.add(video_url)
        audio = _pick_audio(groups.get(a.get("AUDIO", ""), []), prefer_lang)
        variants.append(
            Variant(
                url=video_url,
                quality=_quality(a, uri),
                audio_url=urljoin(base_url, audio["URI"]) if audio else None,
                height=_height(a, uri),
                bandwidth=_bandwidth(a),
            )
        )
    return variants


def master_heights(text: str) -> list[int]:
    """Every variant height a master declares, tallest first ([] if none)."""
    if "#EXT-X-STREAM-INF" not in text:
        return []
    lines = [ln.strip() for ln in text.splitlines()]
    heights: set[int] = set()
    for i, line in enumerate(lines):
        if line.startswith("#EXT-X-STREAM-INF:"):
            uri = next((ln for ln in lines[i + 1:] if ln and not ln.startswith("#")), "")
            h = _height(_attrs(line), uri)
            if h:
                heights.add(h)
    return sorted(heights, reverse=True)


def subtitle_renditions(text: str, base_url: str) -> list[Subtitle]:
    """Subtitle tracks the master itself carries (``TYPE=SUBTITLES``).

    Used to *score* a source -- a master with an English rendition has English
    subtitles even when the resolver listed no external file -- never handed to
    a player, which reads them from the master on its own.
    """
    found: list[Subtitle] = []
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("#EXT-X-MEDIA:"):
            continue
        a = _attrs(line)
        if a.get("TYPE") != "SUBTITLES" or not a.get("URI"):
            continue
        name = a.get("NAME") or None
        found.append(
            Subtitle(
                url=urljoin(base_url, a["URI"]),
                lang=a.get("LANGUAGE") or name or "",
                label=name,
                default=a.get("DEFAULT", "").upper() == "YES",
                forced=a.get("FORCED", "").upper() == "YES",
            )
        )
    return found
