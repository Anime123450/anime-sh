"""The hero — what the screen says about the row the cursor is on.

This started as a second list of upcoming episodes, which left a client for a
*visual* medium with no image on its main screen and no focal point anywhere. It
then became a narrow info strip, which was better but still read as a margin
note: 34 cells is not enough for a title and a synopsis, so it truncated the
first (`Skeleton Knight in Another World Se…`) and broke the second mid-word
(`Studi…`).

It is now the one part of the screen meant to be *looked at* rather than read:
a poster, the title at display weight, the facts that place the show, and a
single obvious thing to press. The schedule keeps the space underneath.

Pure functions over an already-loaded `Anime`. Like `upcoming`, this makes no
requests of its own; the one thing it cannot render from memory — the cover — is
fetched by the screen, cached, and debounced.

Line 0 is the title block (which may itself hold a wrapped second line) and line
1 is the facts, in that order and relied on as such: a panel that summarised a
show before it named one read as a paragraph that had lost its heading.
"""

from __future__ import annotations

from rich.cells import cell_len, set_cell_size

from .format import clean_synopsis, countdown, progress_bar
from .rows import fit

#: How wide the progress bar is allowed to get. Past this it stops reading as a
#: measure of one episode and starts reading as a divider.
_BAR_MAX = 24


def _wrap(text: str, width: int, limit: int) -> list[str]:
    """`text` broken to `width` cells over at most `limit` lines, the last one
    ellipsized if there is more. Wrapped on words, because a synopsis broken
    mid-word reads as damage rather than as an excerpt."""
    words, lines, line = text.split(), [], ""
    for word in words:
        candidate = f"{line} {word}".strip()
        if cell_len(candidate) <= width:
            line = candidate
            continue
        if line:
            lines.append(line)
        line = word
        if len(lines) == limit:
            break
    if line and len(lines) < limit:
        lines.append(line)
    if not lines:
        return []
    consumed = sum(len(part.split()) for part in lines)
    if consumed < len(words):
        # Make room for the ellipsis by dropping whole words. `fit` here cut a
        # line that already filled the width and added its own "…", so the
        # synopsis ended "...and ……".
        last = lines[-1]
        while cell_len(last) >= width and " " in last:
            last = last.rsplit(" ", 1)[0]
        if cell_len(last) >= width:  # one word wider than the line
            last = set_cell_size(last, width - 1)
        lines[-1] = last.rstrip(" ,;:") + "…"
    return lines


def title_block(anime, width: int, *, limit: int = 2) -> str:
    """The show's name at display weight, wrapped rather than truncated.

    A title is the one string on the panel worth spending a second row on. The
    previous version cut it — `Skeleton Knight in Another World Se…` — which is
    the one piece of text on screen that a reader cannot reconstruct from
    context.
    """
    body = _wrap(anime.title.preferred, width, limit) or [""]
    return "\n".join(f"[b $primary]{fit(line, width).rstrip()}[/]" for line in body)


def facts(anime) -> str:
    """The one-line identity: format, length, year, score."""
    bits = [anime.format.value]
    if anime.episode_count:
        bits.append("1 ep" if anime.episode_count == 1 else f"{anime.episode_count} eps")
    if anime.year:
        bits.append(str(anime.year))
    line = " · ".join(b for b in bits if b)
    if anime.average_score:
        colour = ("$success" if anime.average_score >= 75
                  else "$warning" if anime.average_score >= 60 else "$error")
        line += f"   [b $background on {colour}] ★ {anime.average_score}% [/]"
    return line


def status_chip(anime, *, completed: bool = False) -> str:
    """A shape plus a word for where the show is in its life.

    Both, never one: on a monochrome terminal a coloured dot alone says nothing,
    and the colour was doing all the work in the version before this.

    The tick belongs to the *viewer*: ``✓ completed`` means you finished it. A
    show that has simply stopped airing used to say "✓ complete" beside a 1%
    progress bar, which reads as a claim about you; it says "finished airing".
    """
    if completed:
        return "[b $success]✓ completed[/]"
    if anime.is_airing:
        return "[b $background on $success] ● airing [/]"
    name = anime.status.value
    return {
        "FINISHED": "[dim]○ finished airing[/dim]",
        "NOT_YET_RELEASED": "[dim]○ not yet aired[/dim]",
        "HIATUS": "[dim]○ on hiatus[/dim]",
        "CANCELLED": "[dim]○ cancelled[/dim]",
    }.get(name, "")


def action(anime, resume_episode: float | None, *, in_progress: bool) -> str:
    """What Enter does from here, named in the words the key press deserves.

    Set as a filled bar rather than a line of text. It is the only interactive-
    looking thing on the panel, and a screen that shows a resume percentage but
    never says how to act on it leaves the reader to guess — the action bar
    lists global keys, not what *this* row is offering.
    """
    if resume_episode is None:
        return "[b $foreground on $panel] ↵ open [/]"
    verb = "resume" if in_progress else "play"
    return f"[b $background on $accent] ▶  {verb} episode {resume_episode:g} [/]"


def _rows(block: list[str]) -> int:
    return sum(line.count("\n") + 1 for line in block)


def lines(anime, width: int, *, resume_episode: float | None = None,
          fraction: float = 0.0, synopsis_lines: int = 4,
          completed: bool = False, max_lines: int | None = None,
          facts_beside: bool = False) -> list[str]:
    """The hero block, as markup lines at most ``width`` cells wide.

    ``max_lines`` is the rows the hero has. A short window shrinks the hero
    rather than letting it push the first shelf's captions off the screen, so
    the block gives things up in order of what they are worth there: synopsis
    lines down to two, then the blank lines between stanzas, then the
    synopsis, the tags, and the progress bar. Title, facts, status and the
    action stay, because they are what the hero is for.

    ``facts_beside`` is set when the facts column is on screen. It carries the
    score, studio, year, episode count and next episode, so the prose leaves
    them out; both together printed five facts twice on one row of the screen.
    """
    width = max(12, width)
    head: list[str] = [title_block(anime, width)]
    if not facts_beside:
        head.append(facts(anime))

    # Genres are the fastest way to tell whether a show is for you, and the
    # panel has the room — it was showing a synopsis and no way to place it.
    # Studio sits with them because it answers the same "what kind of thing is
    # this" question a paragraph of plot does not.
    # Three genres and a studio is 40 cells, which overflowed a 34-cell hero and
    # cut the studio to `Studi…`. The studio is dropped from the join when it
    # will not fit whole: a truncated proper noun is worse than an absent one.
    tags = list(anime.genres[:3])
    if facts_beside:
        tags.insert(0, anime.format.value)
    elif anime.studio:
        if cell_len(" · ".join([*tags, anime.studio])) <= width:
            tags.append(anime.studio)
        elif cell_len(" · ".join([*tags[:2], anime.studio])) <= width:
            tags = [*tags[:2], anime.studio]
    tag_line = (f"[$secondary]{fit(' · '.join(tags), width).rstrip()}[/]"
                if tags else None)

    # Where the show is, and when the next one lands, on one line. These were
    # two separate stanzas with a blank between them, which spent three rows of
    # a panel that then had none left for the synopsis.
    chip = status_chip(anime, completed=completed)
    when = ""
    if (not facts_beside and anime.is_airing
            and anime.next_airing_episode and anime.next_airing_at):
        when = (f"[dim]Ep {anime.next_airing_episode} "
                f"{countdown(anime.next_airing_at)}[/dim]")
    status = f"{chip}   {when}".rstrip() if chip or when else None

    bar_line = None
    if fraction > 0:
        pct = round(fraction * 100)
        bar = progress_bar(fraction, max(8, min(_BAR_MAX, width - 7)), color="$primary")
        bar_line = f"{bar}  [b]{pct}%[/b]"

    # Prose only: tags, "(Source: …)" and "Notes:" tails stripped, brackets made
    # safe for markup (see `clean_synopsis`).
    clean = clean_synopsis(anime.synopsis)
    act = action(anime, resume_episode, in_progress=fraction > 0)

    def build(syn: int, gaps: bool, tags_: bool = True, bar_: bool = True) -> list[str]:
        out = list(head)
        if tags_ and tag_line:
            out.append(tag_line)
        body = [f"[dim]{line}[/dim]" for line in _wrap(clean, width, syn)] if clean and syn else []
        for block in ([status] if status else [], [bar_line] if bar_ and bar_line else [],
                      body, [act]):
            if block:
                out += ([""] if gaps else []) + block
        return out

    full = build(synopsis_lines, True)
    if max_lines is None or _rows(full) <= max_lines:
        return full
    tighter = [(n, True) for n in range(synopsis_lines - 1, 1, -1)]
    tighter += [(n, False) for n in range(max(synopsis_lines, 2), 1, -1)]
    candidates = [build(n, g) for n, g in tighter]
    candidates += [build(0, True), build(0, False), build(0, False, tags_=False),
                   build(0, False, tags_=False, bar_=False)]
    for block in candidates:
        if _rows(block) <= max_lines:
            return block
    return candidates[-1]


def render(anime, width: int, **kwargs) -> str:
    """`lines`, joined — what the hero's Static is given."""
    return "\n".join(lines(anime, width, **kwargs))
