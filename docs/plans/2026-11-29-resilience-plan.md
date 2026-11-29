# Resilience plan: playback that falls back to whatever works (2026-11-29)

Trigger: *Reborn as a Space Mercenary* ep 9 ended in "no source worked" while
anikoto (and, unseen, reanime and animepahe-ch) had a playable stream. Fixed
already on `fix/playback-fallback`: 81410b9 (narrow multi-audio HLS masters ->
megaplay starts in 5 s, not 12-46 s), 01c2d41 (auth login prompts, no `<...>`).

Three read-only reviews (providers/resolvers + live matrix, infra/config/CLI,
TUI) produced the findings below. IDs: F = playback/providers, B = infra/CLI,
TUI = Textual layer. Effort S/M.

## Live provider matrix (2026-11-29)

| provider | Frieren e1 | One Piece e1100 | Reborn e9 | Dandadan e1 | Kaiju No.8 e3 |
|---|---|---|---|---|---|
| hianime | live | live | live (9 eps) | live | live |
| anikoto | live | live | live (slow start, fixed) | live | live |
| animegg | live (probe 4 s) | live | no ep 9 | live | 0 cands (site gap) |
| reanime | live | live | **false negative** (anilist 0) | live | live |
| anizone | live | live | no ep 9 | live | **false negative** (recap won) |
| animepahe-ch | false negative | 0 cands | live (blogger) | **wrong ep** (ep1 = ep2 page) | 0 cands |
| zorotv | 0 cands | no ep | 0 cands | **wrong show** (wandance) | false negative |

## Shared contract (already on the base commit; do not redesign)

- `domain/errors.py`: `PlaybackAttempt(provider, host, outcome, detail)`,
  `ATTEMPT_OUTCOMES`, `NO_STREAM_REASONS`; `NoStreamsFound(msg, *, reason,
  attempts)` with `.summary()`; `NoDubAvailable(NoStreamsFound)`.
- `domain/events.py`: `PlaybackEvent(str)` with `.kind` in `EVENT_KINDS` and
  `.episode`; `.changes_marks` true for started/completed/next_episode.
  `event_kind(msg)` treats a plain str as "status". Messages are plain text.

## WS1 - fallback walk (app layer)

Files: `app/playback.py`, `app/providers.py`, `domain/health.py`,
`config/schema.py`, `config/defaults.toml`, `cli/container.py`, their tests.

- **F2** only the first `providers.parallel` (5) eligible providers are ever
  matched; with 7 providers, animepahe-ch/zorotv are never asked, and there is no
  second tier. Make the walk tiered: match tier 1, and when it is exhausted
  without a played stream, match the remaining eligible providers (and finally
  breaker-open ones, as a last resort) before giving up. `available_episodes`
  and the source picker should see every provider too.
- **F3** `_episodes()` has no deadline (HttpClient worst case ~45 s). Add
  `providers.episodes_timeout_s` (default 8, bounded per R12) -> outcome
  `episodes_failed`.
- **F8** breaker credit is wrong: success is recorded when a stream *resolves*,
  before mpv plays it; "listed the episode, 0 candidates" never counts as a
  failure. Record success only on a confirmed first frame, failure on
  start_timeout / player_error / no_candidates / unresolved. A *match* success
  must not wipe playback failures (no schema migration; e.g. matching may only
  close a half-open breaker, not reset the counter).
- **F14** resolve timeout wraps `resolver.resolve` only, not the probe; results
  are awaited in candidate order (head-of-line blocking). One deadline for
  resolve+probe; yield in preference order but never wait on a slow host when a
  later one is ready (take the best-ranked *finished* one).
- **F17** dedupe streams across hosts/providers by (url, audio_url) ->
  outcome `duplicate`, no confirm window spent.
- **F21 / TUI-09** carry attempts through the walk; raise `NoStreamsFound` with
  the right `reason` and `attempts`; raise `NoDubAvailable` only when dub was
  requested and no provider has a dub.
- **N1** last resort: if every stream failed with start_timeout, retry the
  best one once with a longer confirm window (60 s) before giving up.
- **N2** emit `PlaybackEvent` with proper kinds everywhere `_notify` is called.
- **F15** match timeouts: count a timeout as half a failure (or require 2 in a
  row) so a cold-start provider is not tripped for 600 s.

Accept: unit tests for each (fake providers/resolvers/player), including "top-5
all fail, 6th plays", "stream resolves but never starts -> next provider",
"0 candidates counts as failure", "duplicate URL skipped". Live: Reborn ep 9 and
Kaiju ep 3 play headless (`--vo=null --ao=null`).

## WS2 - providers and resolvers

Files: `providers/**`, `resolvers/**` (not `resolvers/hls_master.py`), tests.

- **F1** reanime drops search hits with anilist_id 0, and bakes 0 into the
  episode key. Accept them by title score; use `anime_id.anilist` as fallback.
- **F4** blogger_sites (animepahe-ch, zorotv) takes the episode number from
  `epl-num`, which is wrong (ep 1 -> episode-2 page). Prefer the href slug.
- **F5** search-term loops break on the first non-empty result before scoring
  (blogger_sites, anizone; check every provider). Run terms concurrently, merge,
  score, pick the best season match.
- **F6** 0.55 SequenceMatcher accepts unrelated short titles ("DAN DA DAN" ->
  wandance). Stricter rule for short titles.
- **F7** blogger_sites silently drops non-blogger iframes. Log them and emit
  them as candidates for the generic resolver where one can handle them.
- **F13** `_syncfetch` urlopen timeout 25 s > 10 s resolve deadline; threads
  outlive cancellation. Bound by the remaining deadline (<= 8 s).
- **F16** animegg: return [] fast when the mirror pane is missing; log it.
- **F18** megaplay key extraction: more patterns, explicit
  `ResolverError("megaplay key rotated")`; Referer from the candidate.
- **F19** contract test decrypting a recorded flixcloud fixture.
- **F20** `handles()` matches substrings of the whole URL; match hostnames.
- **F22** animepahe-ch misses Frieren: find out why, fix if cheap.

Accept: unit tests with HTML/JSON fixtures; the live matrix above re-run with
the false negatives / wrong-episode / wrong-show cells fixed or explained.

## WS3 - player pipeline (mpv, proxy, downloader)

Files: `infra/players/**`, `infra/proxy/**`, `infra/downloader/**`, tests.

- **B-01** Windows: reader thread blocks in `read(1)` on the same synchronous
  pipe handle that `_send()` writes to; `stop()` froze the loop 87-95 s against a
  stalled host. Use an overlapped pipe (Proactor `create_pipe_connection`) or at
  minimum: terminate the process first, sends best-effort with a 1 s bound.
- **B-02** cancelling `play()` after Popen leaks mpv (CancelledError is not
  caught). Kill on BaseException; make connect cancellable.
- **B-03** add `--ytdl=no` (404 took 6-18 s through yt-dlp, 0 s without).
- **B-04** add `--network-timeout=15`.
- **B-11** URL validation (http/https/local path) and `--` before the URL.
- **B-12** one `--http-header-fields-append` per header (commas split).
- **B-13** keep mpv's `file_error` text; disconnect with no progress = error.
- **F9** proxy may write a second response after headers went out; close
  instead. **F10** swallow ConnectionAborted in `handle_error` (tracebacks in
  the TUI). **F11** relay upstream 4xx/5xx as errors, not 200 garbage.
  **F12** `stop()` under lock, `server_close()`, reset `_base`, client last.
- **B-05** ffmpeg: `-rw_timeout`, reconnect flags, progress-stall watchdog.

Accept: tests for each; scratch repro: silent server -> `stop()` < 3 s,
cancel -> no orphan mpv, 404 -> failure < 2 s. Kill only processes you started.

## WS4 - TUI

Files: `tui/**`, tests.

- **TUI-03** (crash) `notify()` renders markup: `[/x]` in an exception kills the
  app; `[Oshi no Ko]` vanishes. Default `markup=False`.
- **TUI-01** failure toast: what was tried (`e.summary()`), always the
  "s pick source / Enter retry" hint, 15 s, no duplicated title.
- **TUI-02** refresh marks only on `PlaybackEvent.changes_marks`; keep the
  cursor on the episode the user chose.
- **TUI-04/05** availability: distinguish error vs empty vs still checking.
- **TUI-06** relayout cancels the populate worker (shared group).
- **TUI-07** second Enter while resolving: say so, don't silently restart.
- **TUI-08** source picker shows which sources list the episode.
- **TUI-09** auto-open picker only on `NoDubAvailable`.
- **TUI-10** workers without catch-alls can kill the app.
- **TUI-11** aired-but-unlisted episodes: allow "trying anyway".
- **TUI-12** mark write and mark refresh share an exclusive group.
- **TUI-13** cover caches unbounded; transient failures cached as missing.
- **TUI-14** repeat-toast suppression window longer than the toast.
- **TUI-15** "Marked as watched" shown when nothing was saved.

## WS5 - config, DB, auth, CLI hygiene

Files: `config/loader.py`, `infra/db/**`, `infra/tracker/**`, `cli/main.py`,
`cli/doctor.py`, `README.md`, `pyproject.toml`, tests.

- **B-06** `config set` drops comments/tables and can write an unloadable file:
  validate before an atomic replace; preserve structure (tomlkit if needed).
- **B-07** UTF-16 / BOM config -> ConfigError, not a traceback.
- **B-08** migration race between two processes: `BEGIN IMMEDIATE` + re-check.
- **B-09** doctor must not silently repair a corrupt DB and report OK.
- **B-10** corruption recovery deletes the -wal (newest progress); move it.
- **B-14** remaining `<placeholder>` examples (PowerShell trap).
- **B-15** hidden token paste, env vars for client id/secret.
- **B-16** atomic token write; non-dict JSON; README 0600 claim on Windows.
- **B-17** one-line errors for network/file errors; `show_locals=False`.
- **B-18** doctor cover-art check without the tui extra.
- **B-19** `uv_build` upper bound.
- CLI playback: render `PlaybackEvent`s escaped (`rich.markup.escape`) and
  print `e.summary()` on `NoStreamsFound`.

## Order and verification

WS1-WS3 in parallel (disjoint files, one worktree and branch each), then WS4
and WS5. Each branch: `uv run --all-extras pytest tests/unit tests/contract -q`,
`ruff check`, `lint-imports`, `mypy` on touched files. Merged result: full gate
again plus a live headless run of the fallback on the matrix titles.
