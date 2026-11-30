"""Terminal cover-art rendering — optional, always graceful.

Renders a cover image with unicode **block sextants** (U+1FB00 range): each
character cell packs a 2×3 pixel grid, coloured by the least-error two-colour
split of its six pixels. That's 50% more vertical detail than a 2×2 quadrant
cell and 3× a plain ``▀`` half-block, so posters read noticeably sharper while
still needing nothing but a truecolor terminal (no Sixel/kitty protocol).

For terminals that *do* support a graphics protocol (Sixel on Windows Terminal
≥ 1.22, kitty, iTerm2) a true bitmap is sharper still — see the README's cover-art
note — but that is opt-in; this path is the universal default.

Pillow is an optional dependency (the ``[tui]`` extra). Every entry point returns
``None`` rather than raising if Pillow is missing or an image can't be decoded, so
the detail screen simply omits the art and never breaks.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from contextlib import contextmanager

from rich.text import Text

log = logging.getLogger(__name__)


class BoundedCache:
    """A small least-recently-used mapping.

    The in-memory cover caches used to be plain dicts: ``_covers`` and
    ``_banners`` on the home screen grew by one entry (a poster's bytes) for
    every show the session ever browsed, and the render caches evicted
    oldest-*inserted* rather than least-recently-*used*, so the poster you kept
    returning to was the first to go.
    """

    __slots__ = ("_d", "maxsize")

    def __init__(self, maxsize: int = 256) -> None:
        self._d: OrderedDict = OrderedDict()
        self.maxsize = maxsize

    def __contains__(self, key) -> bool:
        return key in self._d

    def __len__(self) -> int:
        return len(self._d)

    def __getitem__(self, key):
        value = self._d[key]
        self._d.move_to_end(key)
        return value

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def __setitem__(self, key, value) -> None:
        self._d[key] = value
        self._d.move_to_end(key)
        while len(self._d) > self.maxsize:
            self._d.popitem(last=False)

    def pop(self, key, *default):
        return self._d.pop(key, *default)

    def clear(self) -> None:
        self._d.clear()


#: Seconds to leave a cover alone after a *transient* failure (timeout, network
#: error, 5xx) before asking again. Not forever: that was how one dropped
#: connection at launch left a poster blank until the app restarted.
COVER_RETRY_S = 30.0


def _graphics_disabled() -> bool:
    """Escape hatch: set ``ANIME_SH_NO_GRAPHICS=1`` to force the unicode-block
    render (e.g. if a terminal mishandles Sixel)."""
    import os

    return bool(os.environ.get("ANIME_SH_NO_GRAPHICS"))


#: The character the probe's reply ends with — ``CSI 16 t``. Seeing it consumed
#: means the whole answer is out of the buffer and there is nothing left to wait
#: for, which is what lets the drain finish early on a terminal that answers.
#:
#: Only ever fires on textual-image 0.13 and earlier, where the cell-size query
#: is the last one asked and can time out mid-reply. On 0.14 the probe reads
#: through the primary DA (`ESC [ ? … c`), which comes after this, so the buffer
#: is already empty and the early exit is unreachable — measured 0 characters
#: dropped. Left matching ``t`` rather than widened to ``c``: there is nothing
#: there to match either way, and ``t`` is the key that actually caused the bug.
_PROBE_TERMINATOR = "t"


def drain_terminal_replies(budget_s: float = 0.2, poll_s: float = 0.02) -> int:
    """Discard whatever the capability probe left sitting in stdin.

    The probe asks the terminal for its cell size with ``CSI 16 t`` and waits
    ``0.1s`` for a reply ending in the literal character ``t``. When the terminal
    answers more slowly than that — Windows Terminal does — two things have
    already gone wrong: the probe has consumed and discarded the ``ESC [`` that
    opened the reply, and the rest of it is still in the buffer. Textual then
    starts, reads ``6;20;10t``, and, with no escape prefix left to mark it as a
    terminal response, delivers it as **key presses**.

    The last of those is ``t``. Which is how anime-sh opened its theme picker on
    every launch: nothing was wrong with the picker, it was simply the first
    thing ever bound to that key. `textual_image`'s own docstring calls the
    mechanism "a bit flaky" and notes the lost first character.

    Polls rather than sleeping once, and stops as soon as it has swallowed the
    terminator — so a terminal that answers costs a few milliseconds, and only
    one that never answers pays the whole budget. A fixed sleep had to be long
    enough for the slowest terminal and charged every launch for it.

    **On textual-image 0.14 this is pure insurance and costs the full budget.**
    Measured on Windows Terminal, 02/10/2026: probe 0.09s, then 0.205s of draining
    that discarded nothing, twice over. 0.14 reads until the primary DA, which
    comes *after* the cell-size reply, so it consumes its own answer to the end
    and leaves an empty buffer.

    Making it conditional on "the probe finished" was tried and is wrong, which is
    worth writing down because it looks obviously right: on 0.12/0.13 the probe
    records itself as finished *even when it timed out mid-reply* — that is the
    whole original bug — so the leftovers and the completion flag coexist there,
    and skipping the wait would put the theme picker back on every py3.11 launch.
    Telling the two apart needs a version branch, which this module deliberately
    refuses (see `_PROBE_MARKERS`). 0.2s against the app typing at itself is a
    trade worth making.

    Returns how many characters were discarded, so a caller can tell whether it
    did anything.
    """
    import sys
    import time

    stdin = sys.__stdin__
    if stdin is None or not stdin.isatty():
        return 0
    deadline = time.monotonic() + budget_s
    dropped = 0
    while True:
        try:
            chunk = _read_pending()
        except Exception:
            # Never let tidying up stop the app from starting.
            return dropped
        dropped += len(chunk)
        if _PROBE_TERMINATOR in chunk:
            return dropped
        if time.monotonic() >= deadline:
            return dropped
        time.sleep(poll_s)


def _read_pending() -> str:
    """Whatever is on stdin right now, without blocking."""
    import sys

    if sys.platform == "win32":
        import msvcrt

        out = []
        while msvcrt.kbhit() and len(out) < 4096:
            out.append(msvcrt.getwch())
        return "".join(out)

    import os
    import select

    fd = sys.__stdin__.fileno()
    out = []
    while select.select([fd], [], [], 0)[0] and len(out) < 64:
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        out.append(chunk.decode("utf-8", "replace"))
    return "".join(out)


#: How long to let the terminal take over each byte of a capability reply.
#:
#: **Applies to textual-image 0.13 and earlier only** — that is py3.11 installs,
#: which the lock still resolves to 0.12.0. 0.14 batches the queries into one
#: `probe_terminal` with its own 2.0s budget and never calls the function these
#: widen, so `_patient_probes` is a no-op there. The numbers below were measured
#: against 0.12/0.13 and do not describe a 0.14 launch, which measures 0.09s of
#: probing on Windows Terminal. Worth saying because this looks like the knob to
#: reach for when launch latency is the question, and on a modern install it does
#: nothing at all.
#:
#: textual-image hardcodes 0.1s, and `drain_terminal_replies` above already
#: records this terminal answering slower than that. A probe that times out is
#: indistinguishable from "this terminal has no Sixel", so the library quietly
#: picks half-cell rendering, `graphics_protocol_active` says no, and the poster
#: drops to the block render — sharp one launch and blocky the next, decided by
#: how busy the machine was.
#:
#: The budget is *per byte* and the read stops at the end of the reply, so this
#: is free for the query it matters for: device attributes is answered by every
#: terminal, so a slow one gets its answer in and a quick one still returns at
#: once. Nothing waits the full budget here.
_PROBE_TIMEOUT_S = 0.5

#: …but the kitty and cell-size queries are *not* answered by every terminal, and
#: an unanswered probe waits out its whole budget. Giving those 0.5s too took a
#: silent terminal from 0.53s of priming to 1.73s, measured — a second and a half
#: charged for a feature it does not have. At 0.2s the same terminal costs 1.14s,
#: and that is the floor for the worst case there is: every real terminal answers
#: device attributes, so it is only the two optional queries that can ever wait.
_QUIET_PROBE_TIMEOUT_S = 0.2

#: The end marker of the device-attributes reply — `ESC [ ? … c`, the query whose
#: answer decides whether Sixel is on offer. Matching on it is how the two
#: budgets above are told apart. If the library ever changes the sequence this
#: stops matching and every probe takes the smaller rise, which is the safe way
#: to be wrong: still better than the 0.1s that caused this, never slower.
_DEVICE_ATTRIBUTES_END = "c"


@contextmanager
def _patient_probes():
    """Widen textual-image's per-byte probe timeout for the capability imports.

    The library takes its timeout from the call site, with no way to configure
    it, and the decision is made once at import time — so this has to be in place
    *before* the import, and is put back straight after. Scoped to priming on
    purpose: that is the one moment anime-sh owns the terminal and can afford to
    wait.
    """
    try:
        from textual_image import _terminal
    except Exception:
        yield  # not installed; nothing to widen and nothing to restore
        return

    original = _terminal.capture_terminal_response

    def patient(start_marker, end_marker, timeout=None):
        # `None` means the library deliberately wants no timeout; leave it.
        if timeout is not None:
            floor = (_PROBE_TIMEOUT_S if end_marker == _DEVICE_ATTRIBUTES_END
                     else _QUIET_PROBE_TIMEOUT_S)
            timeout = max(timeout, floor)
        return original(start_marker, end_marker, timeout)

    _terminal.capture_terminal_response = patient
    try:
        yield
    finally:
        _terminal.capture_terminal_response = original


@contextmanager
def _bounded_probe_reads():
    """Make "the reply can never arrive" end the probe instead of spinning.

    textual-image reads the terminal's answer one byte at a time, in a loop that
    ends when the answer is complete. A read that *times out* raises and ends it.
    A read that returns **nothing** does not: the loop appends an empty string and
    goes round again, forever, at a full core — and no timeout helps, because
    nothing is waiting.

    Which is what happens when stdout is a console but stdin cannot deliver the
    reply. `anime home < NUL` hangs at launch and never draws a frame; measured
    at 50,000 empty reads a second. Both of the library's backends get there:
    Windows reads an exhausted handle straight through, and POSIX `select`
    reports EOF as readable before `os.read` returns b"".

    `isatty` is no defence — Windows reports NUL as a terminal, because it is a
    character device. The empty read is the fact, so that is what this reads.
    """
    try:
        from textual_image import _terminal
    except Exception:
        yield  # not installed; nothing to guard and nothing to restore
        return

    original = _terminal.read

    def bounded(fd, length, timeout=None):
        got = original(fd, length, timeout)
        if not got:
            # The library already reads a timeout as "this terminal is not
            # answering", which is the right conclusion here too — and it is
            # caught at the call site, so this degrades to block covers.
            raise TimeoutError("stdin is at end of input; no reply can arrive")
        return got

    _terminal.read = bounded
    try:
        yield
    finally:
        _terminal.read = original


def prime_graphics() -> None:
    """Trigger textual-image's terminal-capability probe.

    It queries the terminal (sends an escape, reads the reply), which only works
    *before* Textual starts its own IO threads — so the CLI calls this once at
    launch. A no-op if disabled, textual-image isn't installed, or the probe
    fails.

    Always followed by `drain_terminal_replies`, including when the probe raises:
    a probe that failed is *more* likely to have left half an answer behind, not
    less.
    """
    if _graphics_disabled():
        return
    try:
        # Two separate round-trips to the terminal, and both have to happen
        # here.
        #
        # Importing `renderable` asks whether Sixel/kitty are supported.
        # Importing `widget` is what asks for the **cell size** — `CSI 16 t`,
        # the query whose reply ends in the literal character `t`. That one is
        # deliberately deferred by the library, and priming only `renderable`
        # left it to fire later, from `graphics_cover_widget`, which now runs
        # when the first poster paints on the home screen — with Textual already
        # reading stdin. The reply arrived as key presses and the trailing `t`
        # opened the theme picker on every launch.
        #
        # Both imports are cheap after the first; what matters is that the
        # questions are asked while we still own the terminal — and that it is
        # given long enough to answer them (see `_patient_probes`).
        with _patient_probes(), _bounded_probe_reads():
            import textual_image.renderable  # noqa: F401
            import textual_image.widget  # noqa: F401  (runs the cell-size query)
    except Exception as e:
        log.debug("graphics priming failed, covers will use blocks: %r", e)
    finally:
        drain_terminal_replies()


def graphics_protocol_active() -> bool:
    """True when a *pixel* graphics protocol (Sixel / kitty / iTerm) was detected,
    so a true-bitmap cover will render — sharp, unlike the unicode-block fallback.
    Relies on :func:`prime_graphics` having run first."""
    if _graphics_disabled():
        return False
    try:
        from textual_image.renderable import Image
        return any(p in (Image.__module__ or "") for p in ("sixel", "tgp", "iterm"))
    except Exception:
        return False


#: Where textual-image remembers that it has already asked the terminal. Which
#: function holds it has moved: 0.13 and earlier cache on `get_cell_size`, while
#: 0.14 batched the TGP, cell-size and device-attributes queries into one
#: `probe_terminal` and caches there — leaving `get_cell_size` a thin delegate
#: that never gains `_result` again. Reading only the old name answered "still
#: pending" forever on 0.14, so `graphics_cover_widget` refused every bitmap and
#: every terminal got unicode blocks however good its graphics were. The repo's
#: lock resolves 0.12/0.13, so the suite passed while a real `uv tool install`
#: resolved 0.14 and drew blocks.
#:
#: Both names are checked rather than branching on a version number, because the
#: version is a claim about the library and the marker is the fact itself.
_PROBE_MARKERS = ("probe_terminal", "get_cell_size")


def _terminal_questions_all_answered() -> bool:
    """True when nothing textual-image might ask the terminal is still pending.

    The deferred question is the capability probe, the cell size among it, which
    `prime_graphics` triggers before Textual starts. This is the check that we are
    not about to trigger it *after*, when the reply arrives as key presses
    instead.

    Belt and braces on purpose. Three times now one of these queries has turned
    out to fire later, or to be remembered somewhere else, than expected — and
    the symptom looks nothing like a graphics bug either way.

    A library exposing neither marker answers False, which costs sharpness and
    keeps the app from typing at itself. That is the right way round to be wrong.
    """
    try:
        from textual_image import _terminal
    except Exception:
        return False
    return any(
        hasattr(getattr(_terminal, name, None), "_result") for name in _PROBE_MARKERS
    )


#: What an opaque cover reports as its background to textual-image's Sixel cache.
_PINNED_BACKGROUND = (0, 0, 0, 255)


def pin_sixel_background() -> bool:
    """Stop textual-image re-encoding an opaque poster when its tint changes.

    The Sixel widget caches its encoded bitmap keyed on, among other things,
    the background colour behind it, but that colour is only ever used to
    composite *transparent* pixels. Covers are converted to RGB, so they have
    none. Selecting a card or focusing a shelf changes the tint behind its
    posters, which threw away every cached bitmap on that shelf: about 45 ms of
    re-encoding per poster, over a second per shelf change on a real library.
    Pinning the colour for opaque images keeps the cache valid; images with an
    alpha channel still get the real one. Returns whether the pin is in place.
    """
    try:
        from textual_image.widget import sixel as sx
    except Exception:
        return False
    impl = getattr(sx, "_ImageSixelImpl", None)
    original = getattr(impl, "_get_background_rgba", None)
    if impl is None or original is None:
        return False
    if getattr(impl, "_anime_sh_pinned", False):
        return True

    def _background(self):
        image = getattr(self, "image", None)
        if getattr(image, "mode", None) == "RGB":
            return _PINNED_BACKGROUND
        return original(self)

    impl._get_background_rgba = _background

    # textual-image keeps one encoding per widget, so a hero poster revisited
    # by moving back along a shelf was re-encoded (~150 ms) every time. Keep
    # recent encodings keyed by the exact pixels being encoded, so a hit is
    # always byte-for-byte what a fresh encode would produce.
    encode = impl._image_to_sixels
    done: dict = {}

    def _image_to_sixels(self, image, sixel_options=None, background=None):
        try:
            key = (image.mode, image.size, hash(image.tobytes()), repr(sixel_options), background)
        except Exception:
            return encode(self, image, sixel_options, background)
        hit = done.get(key)
        if hit is None:
            hit = encode(self, image, sixel_options, background)
            if len(done) >= _SIXEL_CACHE_MAX:
                done.pop(next(iter(done)))
            done[key] = hit
        return hit

    impl._image_to_sixels = _image_to_sixels
    impl._anime_sh_pinned = True
    return True


#: Encoded Sixel bitmaps kept for reuse: a full screen of posters plus heroes.
_SIXEL_CACHE_MAX = 160


def graphics_cover_widget(data: bytes, width_cells: int):
    """A textual-image widget that renders the cover as a real bitmap at
    ``width_cells`` wide, or None if that isn't possible (caller falls back to
    the unicode-block render)."""
    if not _terminal_questions_all_answered():
        # Importing `textual_image.widget` is what asks the terminal for its
        # cell size. Doing that from here means asking while Textual owns
        # stdin, and the reply comes back as key presses. A slightly softer
        # poster is a much better outcome than the app typing at itself.
        log.debug("bitmap cover refused: the capability probe is not recorded as done")
        return None
    try:
        import io

        from PIL import Image as PILImage
        from textual_image.widget import Image

        pin_sixel_background()
        img = PILImage.open(io.BytesIO(data)).convert("RGB")
        widget = Image(img)
        widget.styles.width = width_cells
        widget.styles.height = "auto"
        return widget
    except Exception as e:
        # Falling back silently is what made the last two breaks here so
        # expensive to find: the only symptom was a softer picture, which looks
        # like a deliberate design choice rather than a library that moved.
        log.debug("bitmap cover failed, falling back to blocks: %r", e)
        return None


_BANNER_CACHE = BoundedCache(32)


#: The share of the banner's width, from the left, that eases in from the
#: panel colour. It was 0.42, which on Skeleton Knight S2 ghosted the one face
#: in the picture; a fifth is enough to take the hard edge off.
BANNER_FADE = 0.2


def _fade(t: float) -> float:
    """Opacity at ``t`` of the way across the banner: a smoothstep over the
    fade, then full (0.82, so the banner stays a backdrop)."""
    t = min(1.0, t / BANNER_FADE)
    return 0.82 * t * t * (3 - 2 * t)


def _skin(rgb: tuple[int, int, int]) -> bool:
    """Light, warm, and red over green over blue: anime skin, near enough.
    Pink hair fails on blue; white, grey and sky fail on the red-blue gap."""
    r, g, b = rgb
    return r > 170 and r > g > b and 12 < r - b < 90 and g - b > 4


def banner_window(img, cw: int) -> int:
    """Left edge of the ``cw``-pixel-wide crop of ``img`` that shows its subject.

    An AniList banner is 1900x400 and the hero's backdrop is about half as
    wide for its height, so half the picture goes. The middle half kept
    Skeleton Knight S2's hair and staff and cut the face at the far left. The
    window that keeps the most edge detail is the subject's, near enough: a
    face, a figure, lettering. Edges alone pick hair and props, which have
    more of them than a face, so skin tone weighs as much as all the edges
    together. Neither counts under the fade, so the subject lands clear of
    the faded edge, and a flat picture, with nothing to find, keeps its
    middle.
    """
    from PIL import ImageFilter

    w, h = img.size
    middle = (w - cw) // 2
    if cw >= w:
        return 0
    gw = 200
    scale = gw / w
    small = img.convert("L").resize((gw, max(3, round(h * scale))))
    edges = small.filter(ImageFilter.FIND_EDGES)
    px, (_, gh) = edges.load(), edges.size
    # Skip the outer rows and columns: FIND_EDGES marks the border itself.
    edge = [sum(px[x, y] for y in range(1, gh - 1)) if 0 < x < gw - 1 else 0
            for x in range(gw)]
    rgb = img.convert("RGB").resize((gw, gh)).load()
    skin = [sum(1 for y in range(gh) if _skin(rgb[x, y])) for x in range(gw)]
    te, ts = sum(edge) or 1, sum(skin) or 1
    cols = [e / te + s / ts for e, s in zip(edge, skin)]
    k = max(1, round(cw * scale))
    # Detail under the fade counts for nothing: half-faded, a face is a ghost.
    weights = [1.0 if i >= k * BANNER_FADE else 0.0 for i in range(k)]
    scores = [sum(c * wt for c, wt in zip(cols[x:x + k], weights))
              for x in range(gw - k + 1)]
    best = max(scores)
    if best <= 0:
        return middle
    # Ties (and near-ties, within half a percent) go to the window nearest
    # the middle, so a picture with detail all over keeps its centre.
    near = [x for x, s in enumerate(scores) if s >= best * 0.995]
    x = min(near, key=lambda x: abs(x / scale - middle))
    return max(0, min(w - cw, round(x / scale)))


def faded_banner(data: bytes, cols: int, rows: int,
                 bg: tuple[int, int, int]) -> bytes | None:
    """A wide image cropped to exactly ``cols`` x ``rows`` cells, faded into ``bg``.

    Fills the hero's right side. The crop keeps the middle of the picture at the
    cell grid's aspect (a terminal cell is about twice as tall as wide), so
    `render_cover` and the bitmap widget both come back exactly ``rows`` tall.
    The left edge eases from the panel colour into the picture so the prose
    beside it doesn't sit against a hard edge, and the whole image is dimmed a
    little so it stays a backdrop. Returns PNG bytes, or None if unreadable.
    """
    if cols <= 0 or rows <= 0:
        return None
    key = (hash(data), cols, rows, bg)
    if key in _BANNER_CACHE:
        return _BANNER_CACHE[key]
    out = None
    try:
        import io

        from PIL import Image

        img = Image.open(io.BytesIO(data)).convert("RGB")
        w, h = img.size
        want = 2 * rows / cols  # height / width of the cell grid, in pixels
        if h / w > want:  # too tall: keep a band a little above the middle
            ch = max(1, round(w * want))
            top = max(0, min(h - ch, round((h - ch) * 0.4)))
            img = img.crop((0, top, w, top + ch))
        else:
            cw = max(1, round(h / want))
            left = banner_window(img, cw)
            img = img.crop((left, 0, left + cw, h))
        pw, ph = cols * 8, rows * 16
        lanczos = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
        img = img.resize((pw, ph), lanczos)
        panel = Image.new("RGB", (pw, ph), bg)
        mask = Image.new("L", (pw, 1))
        for x in range(pw):
            mask.putpixel((x, 0), round(255 * _fade(x / pw)))
        img = Image.composite(img, panel, mask.resize((pw, ph)))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        out = buf.getvalue()
    except Exception as e:
        log.debug("banner render failed: %r", e)
    _BANNER_CACHE[key] = out
    return out


#: An AniList cover is 460x650, and every other source's is close enough.
#: `render_cover` keeps the aspect itself, so this is only needed to work out
#: how many rows an image *will* come back as before it has arrived — which is
#: the whole of reserving space for one.
COVER_ASPECT = 650 / 460


def cover_rows(cols: int) -> int:
    """Rows a ``cols``-wide cover will render as.

    The same arithmetic `render_cover` does, named once. It was written out by
    hand in two places — the card and the hero — and the hero's copy was pinned
    to the widest band, so on a 120-column terminal the hero reserved seventeen
    rows for a fourteen-row poster and left three of them blank between the
    poster and the first shelf.
    """
    # A terminal cell is about twice as tall as it is wide, and each cell is a
    # 2x3 pixel block, so the halving is the cell shape rather than the image's.
    return max(1, round(COVER_ASPECT * cols / 2))


def _cover_path(url: str):
    """One file per image URL, named by its digest.

    A digest rather than the URL itself because AniList cover URLs carry query
    strings and a path depth no filesystem wants — and rather than the AniList
    id because the id is not what was fetched. A show whose cover is replaced
    upstream gets a new URL and therefore a new file, instead of serving the old
    picture forever out of a correctly-named entry.
    """
    import hashlib

    from ..config.paths import covers_dir

    return covers_dir() / hashlib.sha256(url.encode()).hexdigest()[:32]


def cached_cover(url: str) -> bytes | None:
    """The cover already on disk, or None. Cheap enough to call while composing.

    This is the half that makes a wall of posters bearable: a dozen covers is a
    dozen HTTPS round trips on every launch otherwise, and they are the same
    dozen every time.
    """
    try:
        return _cover_path(url).read_bytes() or None
    except OSError:
        # Missing is the common case, and reads the same as unreadable here.
        return None


def _store_cover(url: str, data: bytes) -> None:
    try:
        path = _cover_path(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written beside and moved into place. A half-written cover is a broken
        # image, and `render_cover` would answer None for it on every launch
        # from then on without ever retrying the fetch.
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    except OSError:
        pass  # a cover that fails to cache still renders this run


#: URLs the server said it has no image for (404/410/empty). Only these are
#: "missing"; a timeout or a 5xx says nothing about the image.
_KNOWN_MISSING = BoundedCache(256)


def cover_known_missing(url: str) -> bool:
    """Whether the last fetch of ``url`` got a real "no such image" answer, as
    opposed to failing for a reason that may pass (offline, timeout, 5xx)."""
    return url in _KNOWN_MISSING


async def fetch_cover(url: str) -> bytes | None:
    """Cover bytes, from disk if they are there and the network if not.

    Returns None on any failure (offline, 404, …). Never raises: a cover is
    decoration, and the screen it belongs to has to come up without it. Ask
    :func:`cover_known_missing` afterwards to tell a real 404 from a failure
    worth retrying.
    """
    if (hit := cached_cover(url)) is not None:
        return hit
    try:
        import httpx

        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            resp = await client.get(url)
            if resp.status_code == 200 and resp.content:
                _store_cover(url, resp.content)
                _KNOWN_MISSING.pop(url, None)
                return resp.content
            if resp.status_code in (404, 410) or (
                    resp.status_code == 200 and not resp.content):
                _KNOWN_MISSING[url] = True
    except Exception as e:
        # The URL may contain sensitive query parameters; log the failure class,
        # not the request URL or the exception's rendered request details.
        log.debug("cover fetch failed (%s)", type(e).__name__)
    return None


def _build_sextants() -> list[str]:
    """Glyph per 6-bit mask (bit0 top-left, bit1 top-right, bit2 mid-left,
    bit3 mid-right, bit4 bottom-left, bit5 bottom-right).

    Patterns that already have a dedicated block glyph reuse it (empty → space,
    left/right column → half blocks, full → █); the rest map into the contiguous
    ``BLOCK SEXTANT`` range starting at U+1FB00."""
    special = {0: " ", 21: "▌", 42: "▐", 63: "█"}
    table: list[str] = []
    offset = 0
    for mask in range(64):
        if mask in special:
            table.append(special[mask])
        else:
            table.append(chr(0x1FB00 + offset))
            offset += 1
    return table


_SEXTANTS = _build_sextants()


def _mean(pixels: list[tuple[int, int, int]]) -> tuple[int, int, int]:
    n = len(pixels)
    return (
        sum(p[0] for p in pixels) // n,
        sum(p[1] for p in pixels) // n,
        sum(p[2] for p in pixels) // n,
    )


def _sqerr(pixels: list[tuple[int, int, int]], c: tuple[int, int, int]) -> int:
    return sum((p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2 + (p[2] - c[2]) ** 2
               for p in pixels)


#: For each of the 64 sextant masks, which of the six pixels are foreground.
_MASK_FG = tuple(tuple(i for i in range(6) if m & (1 << i)) for m in range(64))
_MASK_BG = tuple(tuple(i for i in range(6) if not m & (1 << i)) for m in range(64))


def _group(idx, r, g, b, q):
    """Mean colour (floored, as `_mean`) and squared error of the pixels ``idx``.

    Uses sum(x^2) - 2*m*sum(x) + n*m^2 per channel, which is exactly
    `_sqerr(pixels, _mean(pixels))` without walking the pixels twice."""
    n = len(idx)
    sr = sg = sb = sq = 0
    for i in idx:
        sr += r[i]; sg += g[i]; sb += b[i]; sq += q[i]
    mr, mg, mb = sr // n, sg // n, sb // n
    err = sq - 2 * (mr * sr + mg * sg + mb * sb) + n * (mr * mr + mg * mg + mb * mb)
    return (mr, mg, mb), err


def _best_cell(cell: list[tuple[int, int, int]]) -> tuple[str, tuple, tuple]:
    """Pick the sextant glyph + foreground/background pair that best matches a
    2×3 pixel block. Trying every two-colour split (rather than a fixed
    brightness threshold) keeps smooth areas smooth and snaps real edges sharp.

    Same answer as the original per-mask `_mean`/`_sqerr` scan, about 5x
    faster: the hero cover is re-rendered whenever the cursor moves."""
    r = [p[0] for p in cell]
    g = [p[1] for p in cell]
    b = [p[2] for p in cell]
    q = [p[0] * p[0] + p[1] * p[1] + p[2] * p[2] for p in cell]
    best_err = None
    best = (" ", cell[0], cell[0])
    for mask in range(64):
        fgi = _MASK_FG[mask]
        bgi = _MASK_BG[mask]
        if fgi:
            fg, e1 = _group(fgi, r, g, b, q)
        else:
            fg, e1 = None, 0
        if bgi:
            bg, e2 = _group(bgi, r, g, b, q)
        else:
            bg, e2 = None, 0
        err = e1 + e2
        if best_err is None or err < best_err:
            best_err = err
            best = (_SEXTANTS[mask], fg or bg, bg or fg)
    return best


#: Rendered covers by (bytes hash, cols). Moving along a shelf repaints the hero
#: with covers it has already drawn; rendering is pure, so reuse is safe.
_COVER_CACHE_MAX = 256
_COVER_CACHE = BoundedCache(_COVER_CACHE_MAX)


def render_cover(data: bytes, cols: int = 48) -> Text | None:
    """Render image bytes to a sextant-block :class:`rich.text.Text`, ``cols``
    wide, aspect-preserved. Each character cell is a 2×3 pixel block coloured by
    the least-error two-colour split of its six pixels. None if unrenderable
    (missing Pillow / bad image). Results are cached; the returned Text is
    copied so a caller that styles it can't change the cached one."""
    key = (hash(data), cols)
    if key in _COVER_CACHE:
        hit = _COVER_CACHE[key]
        return hit.copy() if hit is not None else None
    art = _render_cover(data, cols)
    _COVER_CACHE[key] = art
    return art.copy() if art is not None else None


def _render_cover(data: bytes, cols: int) -> Text | None:
    try:
        import io

        from PIL import Image
    except Exception:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None

    w, h = img.size
    if w == 0 or h == 0:
        return None
    # Terminal cells are ~twice as tall as wide; each cell is 2 wide × 3 tall px.
    # rows = aspect * cols / 2 keeps the poster's proportions on screen.
    rows = max(1, round((h / w) * cols / 2))
    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", None)
    size = (cols * 2, rows * 3)
    img = img.resize(size, resample) if resample else img.resize(size)
    px = img.load()

    text = Text()
    for cy in range(rows):
        for cx in range(cols):
            x, y = cx * 2, cy * 3
            cell = [
                px[x, y], px[x + 1, y],
                px[x, y + 1], px[x + 1, y + 1],
                px[x, y + 2], px[x + 1, y + 2],
            ]
            glyph, fg, bg = _best_cell(cell)
            text.append(glyph, style=f"rgb({fg[0]},{fg[1]},{fg[2]}) on rgb({bg[0]},{bg[1]},{bg[2]})")
        if cy + 1 < rows:
            text.append("\n")
    return text
