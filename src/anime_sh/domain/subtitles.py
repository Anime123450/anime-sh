"""Language preference for subtitle tracks."""

from __future__ import annotations

import re
from collections.abc import Sequence

from .models import Subtitle


_ALIASES = {
    "eng": "en",
    "english": "en",
    "jpn": "ja",
    "japanese": "ja",
    "fra": "fr",
    "fre": "fr",
}


def _language_code(value: str) -> str:
    token = re.split(r"[-_\s(]", value.strip().lower(), maxsplit=1)[0]
    return _ALIASES.get(token, token)


def player_language_tags(value: str | None) -> str:
    """Return the compact language list accepted by mpv/VLC player options."""
    code = _language_code(value or "")
    if not code:
        return ""
    # Both players recognize ISO 639-2 and common two-letter English codes.
    if code == "en":
        return "eng,en"
    return code


_FORCED_RE = re.compile(r"\b(forced|signs?|songs?)\b", re.IGNORECASE)
_SDH_RE = re.compile(r"\b(sdh|cc|hearing[- ]impaired)\b", re.IGNORECASE)


_FULL_RE = re.compile(r"\b(full|dialogue)\b", re.IGNORECASE)


def _describing_text(subtitle: Subtitle) -> str:
    """Where a host says what a track is. Several put the whole description in
    the language field and no label ("English (Signs & Songs)" as ``lang`` on
    flixcloud), so both are read."""
    return f"{subtitle.label or ''} {subtitle.lang or ''}"


def is_forced(subtitle: Subtitle) -> bool:
    """True for a signs-and-songs-only track (flagged, or named that way).
    "Full Subtitles (incl. songs)" is a dialogue track, not a forced one."""
    if subtitle.forced:
        return True
    text = _describing_text(subtitle)
    return bool(_FORCED_RE.search(text)) and not _FULL_RE.search(text)


def _kind(subtitle: Subtitle) -> int:
    """0 full dialogue track, 1 SDH/CC (dialogue plus sound cues), 2 forced."""
    if is_forced(subtitle):
        return 2
    if _SDH_RE.search(_describing_text(subtitle)):
        return 1
    return 0


def prioritize_subtitles(
    subtitles: Sequence[Subtitle], preferred_language: str | None
) -> tuple[Subtitle, ...]:
    """Put the requested language first, then the provider default, stably.

    Provider labels vary (``en-US``, ``eng``, ``English (US)``), so compare
    normalized primary language codes. If there is no match, retain the source's
    declared default rather than silently choosing an arbitrary language.

    Within a language, a full dialogue track beats an SDH/CC one, and a forced
    (signs and songs only) track goes last: AniZone lists "English - Forced"
    before "English", and picking it played whole episodes with no dialogue
    subtitles. The provider's default flag breaks ties between full tracks.
    """
    preferred = _language_code(preferred_language or "")

    def rank(item: tuple[int, Subtitle]) -> tuple[int, int, int, int]:
        index, subtitle = item
        if preferred and _language_code(subtitle.lang) == preferred:
            tier = 0
        elif subtitle.default:
            tier = 1 if preferred else 0
        else:
            tier = 2 if preferred else 1
        return (tier, _kind(subtitle), 0 if subtitle.default else 1, index)

    return tuple(subtitle for _, subtitle in sorted(enumerate(subtitles), key=rank))


# Machine-made dialogue tracks: English, and better than nothing, but a real
# subtitle track beats them ("English (Dubtitle(AI))" on flixcloud).
_MACHINE_RE = re.compile(r"\b(ai|dubtitles?|machine|auto[- ]?generated)\b", re.IGNORECASE)

# subtitle_fit scores, best first.
SUBS_FULL = 3       # a real dialogue track in the wanted language
SUBS_MACHINE = 2    # only a machine-made one in that language
SUBS_UNLISTED = 1   # no soft subtitles at all: possibly hardsubbed, unknown
SUBS_MISSING = 0    # subtitles, but none of them in the wanted language


def serves_language(subtitle: Subtitle, preferred_language: str | None) -> bool:
    """True when ``subtitle`` is a dialogue track in ``preferred_language``: the
    tracks :func:`subtitle_fit` counts. Signs-and-songs (forced) tracks don't."""
    preferred = _language_code(preferred_language or "")
    if not preferred or is_forced(subtitle):
        return False
    return preferred in (_language_code(subtitle.lang), _language_code(subtitle.label or ""))


def subtitle_fit(
    subtitles: Sequence[Subtitle], preferred_language: str | None, *, dubbed: bool = False
) -> int:
    """How well a stream's subtitle tracks serve someone who wants
    ``preferred_language`` -- one of the ``SUBS_*`` scores above.

    Signs-and-songs (forced) tracks don't count: a source whose only "English"
    is the forced track plays a whole episode with no dialogue subtitles. A
    stream with no soft tracks at all scores above one whose tracks are all in
    other languages, because the first may well be hardsubbed and the second is
    a softsub release that just doesn't have yours. Dubbed audio, or no
    preference, needs nothing: every stream scores full.
    """
    preferred = _language_code(preferred_language or "")
    if dubbed or not preferred:
        return SUBS_FULL
    if not subtitles:
        return SUBS_UNLISTED
    best = SUBS_MISSING
    for subtitle in subtitles:
        if not serves_language(subtitle, preferred):
            continue
        text = f"{subtitle.lang} {subtitle.label or ''}"
        best = max(best, SUBS_MACHINE if _MACHINE_RE.search(text) else SUBS_FULL)
    return best


_VTT_BLOCKS = ("NOTE", "STYLE", "REGION")


def repair_webvtt(text: str) -> str:
    """Drop blank lines that sit inside a cue's text.

    WebVTT ends a cue at the first blank line. Some providers put one inside a
    cue (a multi-line stat sheet, say); the line after it then reads as a cue
    with no timestamp, and mpv's parser abandons the rest of the file, so the
    subtitles stop partway through the episode. A blank line only ends a cue
    when what follows starts a new block: a timing line, a cue identifier
    followed by a timing line, or a NOTE/STYLE/REGION block. A well-formed file
    comes back unchanged.
    """
    if "\r\n" in text:
        text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    out: list[str] = []
    in_cue = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if "-->" in line:
            in_cue = True
        elif in_cue and not line.strip():
            j = i
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines):
                nxt = lines[j]
                after = lines[j + 1] if j + 1 < len(lines) else ""
                starts_block = (
                    "-->" in nxt or "-->" in after or nxt.startswith(_VTT_BLOCKS)
                )
                if not starts_block:
                    i = j  # blank line(s) inside the cue: drop them
                    continue
            in_cue = False
        out.append(line)
        i += 1
    return "\n".join(out)
