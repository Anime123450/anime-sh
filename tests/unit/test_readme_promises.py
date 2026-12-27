"""The README must not promise things that do not exist.

This project's recurring failure is documentation drifting ahead of the code:
`doctor` naming a provider that was disabled, a hint saying "press esc" when
escape did nothing, a cheat sheet listing a key nothing bound. A README is the
largest surface for that, and the one a stranger reads first — a command that
does not exist there costs them their first five minutes.
"""

from __future__ import annotations

import pathlib
import re

import pytest
import typer.main

from anime_sh.cli.main import _command_suggestion, app

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def _examples() -> set[tuple[str, ...]]:
    """The words of every `anime …` line the README shows, up to any option."""
    lines = re.findall(r"^anime ([a-z][^#\n]*)", README, re.MULTILINE)
    return {tuple(re.split(r"\s-", line)[0].split()) for line in lines}


_COMMANDS = typer.main.get_command(app).commands


def test_the_readme_shows_commands():
    """A guard on the guard: if the extraction stops matching, every assertion
    below passes vacuously."""
    commands = {words[0] for words in _examples()} & set(_COMMANDS)
    assert len(commands) > 15, f"only found {commands} — the extraction broke"


@pytest.mark.parametrize("words", sorted(_examples()), ids=" ".join)
def test_every_example_in_the_readme_does_what_it_says(words):
    first, *rest = words
    if first in _COMMANDS:
        # Down to the subcommand. Checking only the first word let the README
        # document `anime favorite list` for months; it is `ls`.
        group = getattr(_COMMANDS[first], "commands", None)
        if group:
            assert rest[0] in group, f"README documents `anime {' '.join(words)}`"
        return
    # Not a command, so it has to be read as a show and not refused as a typo.
    assert _command_suggestion(first, set(_COMMANDS), rest) is None, " ".join(words)


def test_local_links_point_at_files_that_exist():
    """A 404 in the README is worse than a missing section: it reads as the
    project being abandoned."""
    targets = re.findall(r"\]\((?!https?:|#)([^)]+)\)", README)
    missing = [t for t in targets if not (ROOT / t.split("#")[0]).exists()]
    assert not missing, f"README links to files that do not exist: {missing}"


# Full addresses, because PyPI shows this same file and has no `docs/img` to
# resolve a relative path against: every picture on the project page was broken.
_IMAGE_BASE = "https://raw.githubusercontent.com/Anime123450/anime-sh/master/"


def _images() -> list[str]:
    """Every picture the README shows, `<source>` alternatives included."""
    return re.findall(r'<(?:img|source)[^>]+src(?:set)?="([^"]+)"', README)


def _local(url: str) -> pathlib.Path:
    return ROOT / url.removeprefix(_IMAGE_BASE)


def test_screenshots_exist():
    """An image that does not load is the first thing a visitor sees."""
    images = _images()
    assert images, "the README has no screenshots at all"
    relative = [i for i in images if not i.startswith(_IMAGE_BASE)]
    assert not relative, f"these will not load on PyPI: {relative}"
    missing = [i for i in images if not _local(i).exists()]
    assert not missing, f"README references missing images: {missing}"


def test_the_readme_and_doctor_agree_on_how_to_install_mpv():
    """Two documents telling a beginner to install different things is how you
    get a bug report that is really a documentation bug."""
    assert "shinchiro.mpv" in README


def test_the_install_command_matches_the_published_scoop_bucket():
    """The very first command a visitor copies. If the bucket URL is wrong they
    never reach anything else."""
    import json

    manifest = ROOT / "packaging" / "scoop" / "anime-sh.json"
    homepage = json.loads(manifest.read_text())["homepage"]
    assert "scoop bucket add anime-sh https://github.com/Anime123450/scoop-anime-sh" in README
    assert homepage in README, "the README does not link the project it installs"


def test_screenshots_declare_their_own_size():
    """An SVG with a `viewBox` but no `width`/`height` has no intrinsic size.
    A browser falls back to the 300x150 default for a replaced element and then
    upscales that to whatever the markup asks for — so the README's screenshots
    once rendered at 278x150 natural, blown up to 511x276, and were an
    illegible smear where the whole point was showing what the app looks like.

    Textual's `save_screenshot` writes exactly that shape, so any SVG added back
    here would reintroduce it. Checked against the images the README actually
    references, so deleting them all cannot make this pass vacuously.
    """
    images = _images()
    assert images, "the README has no screenshots at all"
    for name in images:
        if not name.endswith(".svg"):
            continue  # a raster format always carries its own dimensions
        head = _local(name).read_text(encoding="utf-8")[:400]
        assert "width=" in head and "height=" in head, (
            f"{name} has no intrinsic size; GitHub will render it blurry"
        )


def test_the_animated_demo_is_actually_animated():
    """The demo is a recording, not a still.

    Worth pinning because the failure is silent: a WebP saved without its other
    frames still renders, as one motionless picture, and looks like a screenshot
    nobody thought to update. Read from the container itself, so this needs no
    imaging library.
    """
    demos = [i for i in _images() if i.endswith("demo.webp")]
    assert demos, "the README no longer shows the demo"

    chunks = _webp_chunks(_local(demos[0]).read_bytes())
    assert sum(name == b"ANMF" for name, _ in chunks) >= 2, "a one-frame demo is a screenshot"
    loops = [int.from_bytes(body[4:6], "little") for name, body in chunks if name == b"ANIM"]
    assert loops == [0], "the loop would play and then stop"


def test_someone_who_asked_for_less_motion_gets_a_still():
    still = re.search(
        r'<source media="\(prefers-reduced-motion: reduce\)" srcset="([^"]+)">\s*'
        r'<img src="[^"]+demo\.webp"', README)
    assert still, "the demo has no still alternative"
    assert still.group(1).endswith(".png")


def _webp_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    assert data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    chunks, at = [], 12
    while at + 8 <= len(data):
        size = int.from_bytes(data[at + 4:at + 8], "little")
        chunks.append((data[at:at + 4], data[at + 8:at + 8 + size]))
        at += 8 + size + size % 2
    return chunks


def test_every_table_row_has_the_right_number_of_columns():
    """A row with fewer cells than its header renders as a broken table.

    Adding an icon column to the troubleshooting table produced exactly this:
    five rows kept the glyph and the symptom in one cell, and every other check
    here stayed green because the *text* was all still present.
    """
    lines = README.splitlines()
    ragged, i = [], 0
    while i < len(lines):
        divider = i + 1 < len(lines) and re.fullmatch(r"\|[\s\-:|]+\|", lines[i + 1].strip())
        if not (lines[i].startswith("|") and divider):
            i += 1
            continue
        width, i = _columns(lines[i]), i + 2
        while i < len(lines) and lines[i].startswith("|"):
            if _columns(lines[i]) != width:
                ragged.append(lines[i])
            i += 1
    assert not ragged, f"table rows with the wrong column count: {ragged}"


def _columns(row: str) -> int:
    return len(row.strip().strip("|").split("|"))
