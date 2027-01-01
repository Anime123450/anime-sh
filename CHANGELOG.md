# Changelog

All notable changes to anime-sh. Format loosely follows Keep a Changelog.

## [Unreleased]

### Added
- **A privacy policy**, in `PRIVACY.md`: what the app keeps on your computer, what it
  sends, and how to delete it.

### Changed
- **The README is rewritten**, shorter, with new pictures of the app as it looks
  now: the home screen, a recorded demo and the four themes made for it.

### Fixed
- **`anime cache clear` always takes the cover pictures.** With nothing else cached it
  said the cache was empty and left them on disk.
- **The sample settings file names the right default theme.** It still said
  `tokyo-night`; the app has started in `sakura` for a while.
- **Pictures load on PyPI.** They were relative links, which only GitHub can
  follow, so the project page showed broken images.
- **The README no longer sends Arch users to the AUR.** It said to run
  `yay -S anime-sh`, but no such package has been published there. The one-line
  installer and `uv` are the ways in on Arch until it is.

## [0.2.95] - 2026-12-25

### Added
- **Say the show, no quotes and no flags.** `anime one piece 1100` plays that
  episode; `anime frieren` carries on from where you left off. `e1100`, `s2e5`,
  `season 2` and a year (`hunter x hunter 1999`) are understood, and "mob psycho
  100" is still a title. Every command that takes a title reads it the same way.
- **The season you are in is the one you mean.** Four episodes into season 2,
  "attack on titan" is season 2. After a finale it is the next season.
- **`anime undo`, and `u` in the app.** Takes back a mark, a clear or a
  favourite, on AniList as well. Marking in the app no longer asks first.
- **`anime export` and `anime import`.** Your progress, history and favourites as
  one JSON file. Importing never deletes and never replaces something newer.
- **Favourites from inside the app.** The shelf was there, but only the command
  line could put anything on it. Press `f`.
- **Ctrl+P finds your shows** and everything the app can do, by name. It used to
  open the framework's own palette.
- **Tab completes your shows** as well as commands, after
  `anime --install-completion`. `anime --help` is grouped by what you want to do.
- **A log file** for bug reports. `anime doctor` says where it is.

### Changed
- **Episodes start in about half the time.** `anime <title>` waited 5 to 10
  seconds for every provider to list every episode, only to print the list. Now
  it does that when the list would explain something.
- **With nothing on the go, the app opens on Trending.** It opened on Airing
  today, which for a newcomer was a row of names they had never heard of.
- **`1` to `5` count the shelves you can see**, from the top. An empty shelf is
  hidden but used to keep its number, so on a first launch `1` and `3` did
  nothing.
- **Marking what you have already watched says so** instead of "Marked". With
  `--json`, `marked` lists the episodes that changed rather than all of them.

### Fixed
- **"demon slayer" plays Demon Slayer.** It played Onigiri, a 2016 short with that
  phrase among its aliases. "evangelion", "slime", "fate" and "hunter x hunter"
  had the same problem. 25 real queries are now a test.
- **With no connection, the app no longer ignores the keyboard.** Every key,
  `q` included, was typed into the hidden search box until something loaded. It
  now says what is wrong, retries by itself, and `r` retries at once.
- **`continue` and `resume` no longer offer an episode that has not aired.** They
  say when it does, and `resume` picks something you can watch.
- **`anime mark --force` really lowers your AniList progress.** It said "synced"
  and changed nothing.
- **"No provider has it" is only said when every provider answered.** Otherwise
  the message names the ones that did not.
- **`favorite rm` and `unmark` act on the season you have**, not on the best match
  for the words, which could be one you never touched.
- **Marking keeps the dates of episodes you really watched**, and is saved in one
  step instead of one per episode.
- **"This season" is the one on the air.** In December, March, June and September
  it was the next one, whose 20 most popular shows had not begun.
- **The cursor stays where you can see it.** Page Up, Page Down, Home and End
  scrolled the page and left the cursor behind, so Enter opened something that was
  not on screen. Now they move the cursor, in every list. On the home page it also
  follows the mouse wheel, one click selects the card you clicked, and adding a
  favourite no longer pushes the shelf you are on out of the window.
- **A long show no longer freezes the app.** Opening ONE PIECE stopped it for 16
  to 22 seconds in all, changing the layout for 16 more, and each arrow key laid
  out every episode again. Now opening it costs about 2 seconds, in short pieces,
  and the keys answer at once.
- **Watched episodes are dim.** Their numbers, the ○ beside the rest and the ones
  you cannot play were meant to be the quietest text on the page, and came out the
  brightest.
- **Settings and "Seasons & related" use the whole window.** Both lists stopped at
  ten lines, however tall it was.
- **The key that closes the help does only that.** `?` and then `q` quit the app.
  In a short window the help now scrolls, and says so.
- While searching, the panel at the top describes the first result rather than
  the last show you looked at. A show with no announced length lists the episodes
  that have aired straight away. Internal warnings stay out of the terminal.

## [0.2.94] - 2026-12-23

### Changed
- **One mpv window for a whole run.** Episodes play one after another in the same
  window instead of closing and reopening it. In the window, `>` or `Enter` goes
  to the next episode and `<` to the previous one.
- **Playback starts sooner.** Each provider's streams are compared as soon as its
  own search answers, and the audio playlist and keys are fetched before mpv asks
  for them. AniZone segments now arrive in parallel pieces, and a connection that
  stalls is dropped after 6 seconds.
- **The home and detail screens say each thing once.** With the facts column on
  screen, the text beside the poster no longer repeats the score, studio, year,
  episode count and next episode. On the detail screen the score and the next
  episode share a line, and "current" in the franchise list is no longer cut off
  by a long title.
- **The franchise panel shows only when there is a franchise.** On a standalone
  show it was a heading over a third of a wide screen of nothing.

### Fixed
- **The home screen no longer opens blank.** The band at the top, a third of the
  screen, could stay empty until an arrow key was pressed. It now shows the
  selected show as soon as the shelf fills.
- **A source whose subtitle file is missing no longer wins.** Sources were scored
  by the subtitles they list, so one whose English file returned 404 could be
  picked, and the episode played without subtitles.
- A focused list no longer sits on a paler slab below its last row.
- Selecting a show AniList has no full record for no longer crashes the preview.
- **The Homebrew instructions work again.** Homebrew now refuses to load
  formulae from a tap nobody has trusted, so `brew tap` followed by
  `brew install anime-sh` failed. The README installs by the full name,
  `brew install anime123450/anime-sh/anime-sh`, which trusts only this formula.

- **The AUR package builds again.** Arch moved to uv_build 0.13, and every
  published sdist pins `uv_build<0.13`, so `makepkg` stopped at "Unmet
  dependencies" on every weekly build from 2026-11-16 on. The PKGBUILD now
  skips that pre-check, which is safe because the package build itself still
  has to succeed. It is also back in step with releases (0.2.83 → 0.2.93), and
  `python-curl_cffi` is now optional, as it has been on PyPI since 0.2.84.

## [0.2.93] - 2026-12-10

### Fixed

- **The Windows exe opens the full-screen app.** The standalone exe (what
  scoop, chocolatey and `install.ps1` install) was built without the `tui`
  extra, so it never contained Textual. That has been true since the exe was
  first published in v0.2.66. On a fresh PC, bare `anime` said "Reinstall with
  the tui extra: `uv tool install --force 'anime-sh[tui]'`", which is a command
  for a uv install nobody using the exe has. `anime doctor`, the installer's
  last step, crashed on `No module named 'textual'`. The build now installs the
  extra (`scripts/build_bundle.sh`). CI builds the exe on every pull request,
  runs `anime doctor` and bare `anime` in a real console, and fails unless the
  app opens. Verified on v0.2.92's published exe, which fails both checks.
- **Repair advice matches how anime-sh was installed.** The exe now says to
  rerun the PowerShell installer instead of giving a uv or pip command. Copies
  installed with uv or pip still get the `uv tool install --force` line.
- **`install.ps1` works on a PC without git.** Scoop refuses to add a bucket
  without git ("Git is required for buckets"), and a fresh Windows does not
  have it. The installer now installs git through Scoop first.
- **Proxied streams no longer stall while the cache says it has data.** Sources
  that go through the local proxy (reanime and other obfuscated hosts) were
  fetched one segment at a time, behind mpv's own requests. A single segment the
  CDN sat on stopped the whole episode: one measured run held at 0:05 for 91 s,
  and mpv's `--network-timeout` never applies to the proxy's requests. One
  connection also delivered less than the video's bitrate on reanime's CDN, so
  the buffer drained however deep it was allowed to be. The proxy now reads
  ahead: it keeps 24 segments in flight on six connections in front of the one
  mpv last asked for. A segment mpv is waiting on that has not arrived after 8 s
  gets a second request racing the first. Every attempt has a 60 s limit, and
  server errors are retried. Nothing is fetched until a playlist is actually
  played.
- **mpv buffers the whole episode.** It used to read 20 s ahead and stop at
  120 s, so a CDN slow spell longer than two minutes still reached the screen.
  It now keeps reading until it has the entire episode (`--cache-secs` and
  `--demuxer-readahead-secs` at 86400). The byte caps are 3 GiB ahead and 1 GiB
  behind; a 24-minute 1080p episode is about 0.5-0.7 GiB. Rewinding never
  refetches. The bandwidth is spent up front, which is the point. `player.args`
  still overrides any of it.
- **The picture no longer drops to 360p mid-episode.** Masters whose audio is
  muxed into the video variants (hianime, anikoto and most others) used to
  reach the player whole, and VLC's adaptive logic chose the resolution: it
  starts low and steps down whenever its bandwidth estimate dips. Every master
  is now pinned to the one variant the quality setting asks for, picked by its
  measured height and bandwidth rather than its label. A master that carries
  its own subtitle renditions stays whole (one variant would lose them) and the
  players are told to hold the top bitrate: mpv `--hls-bitrate=max`, VLC
  `--adaptive-logic=highest`.
- **The best source plays, not the fastest.** Every provider labels its streams
  `unknown`, so the first to answer won -- often a 720p mirror, or a host with
  only Arabic and Indonesian subtitles while another had 1080p and a real
  English track. Each tier's providers are now compared concurrently: every
  stream is measured (the tallest height its master declares, the subtitle
  languages it and its master carry) and played best first. Subtitles in your
  language come first, then resolution, then the better subtitle track. The
  comparison ends as soon as a source has 1080p and proper English subtitles,
  stops waiting 2 s after one meets the bar, and never holds the first frame
  past 15 s. The rest stay queued as fallbacks in the same order.
- **"Signs & Songs" and machine-made tracks no longer count as English
  subtitles.** Hosts such as flixcloud put the whole description in the
  language field (`English (Signs & Songs)`), which the forced-track check
  never read. A source with only a signs track, or only `Dubtitle(AI)`, now
  ranks below one with a full track, and the player defaults to the full one.

- **A segment is no longer fetched twice when mpv asks for it just as its
  read-ahead is about to start.** The urgent fetch was only counted once its
  thread ran, so the queued one could start too.

### Added

- **`anime streams <title> -e N`** measures every source for an episode -- its
  real resolution and whether it has subtitles in your language -- and lists
  them in the order `anime play` would try them (`--json` too). Nothing is
  played and no provider is marked down.
- **The status line says what was picked**: `Playing episode 3 from anizone --
  1080p · English subs`.
- **A warning when the best is short of what you asked for** (`No source has
  English subtitles for episode 3`, `Best available ... is 720p`), so a lower
  picture doesn't look like a bug.
- **Binge consistency**: with sources otherwise equal, the next episode plays
  from the host the previous one played from (same encode, same subtitle
  styling).
- **The source picker shows each source's quality** beside "has it" once
  measured (`1080p · English subs`).

## [0.2.92] - 2026-10-04

### Changed

- **The home screen is cover art now, not a list.** 0.2.91 tidied the old
  screen without changing what it was: stacked vertical lists with an
  information panel down the right-hand side. Rows are an efficient way to show
  a database, and anime is not a database -- the poster *is* the metadata, and
  you recognise a show from a thumbnail faster than from its name in a column.

  What replaces it: one show large at the top, a 24-cell poster beside
  everything known about it, ending in a filled bar naming what Enter does --
  and below that, horizontal shelves of 14-cell posters, each captioned with its
  title and the one piece of state that matters (`ep 8 . 18%`, `3 eps ready`,
  `ep 9 in 1d 4h`). The panel at the top follows the cursor, so the detail is on
  screen for exactly one show and never for all of them at once. Left and right
  walk a shelf, up and down change shelves, `1`-`4` jump to one, and about
  eleven posters fit across at 190 columns.

  Gone with the lists: the navigation rail (twenty columns repeating what the
  shelf headings say, where a shelf is measured in posters), the shelf caps and
  the `z` that expanded them (a shelf holds everything it is given and scrolls,
  so nothing is hidden), and the "Coming up" schedule panel -- the countdown it
  carried is on the Continue Watching posters themselves, and `anime calendar`
  still prints the full week.

  Still there: `v` for tighter spacing, which buys two rows a shelf and is worth
  more now than it was over rows. Nothing about searching, playback, history,
  progress, AniList sync or the providers changed -- this is the presentation
  layer only. The reasoning, including the two arguments the previous design got
  wrong, is written down in `docs/DESIGN.md`.

### Added

- **Cover art is cached on disk.** Covers lived in memory only and were
  re-fetched from scratch on every launch, which was tolerable when one poster
  was on screen and is not when there are fifty. They go in `covers/` under the
  cache directory, keyed by the image URL rather than by the show -- a cover
  replaced upstream gets a new URL and so a new file, instead of the old picture
  being served forever out of an entry that looks perfectly valid. `anime cache
  info` counts them and says how much space they take; `anime cache clear` takes
  it back.

  The first paint reads them synchronously, before the shelf is laid out, so on
  every launch after the first the whole wall appears in one frame rather than
  filling in one HTTPS round trip at a time. Misses go out six at a time, each
  fetched once per show however many shelves show it, and a fetch that *fails*
  is recorded like any other -- a show whose poster 404s used to send a fresh
  request on every pass, silently, since nothing appeared either way.

### Fixed

- **The cursor could stop on a poster nobody could see.** This Season hides the
  shows already in Continue Watching, and `display = False` takes a card out of
  the layout but not out of its parent's children -- so the shelf's cursor could
  land on one, at which point the arrow key appeared to do nothing while the
  panel at the top changed to a show that was not on screen.


## [0.2.91] - 2026-10-03

### Changed

- **The TUI has been redesigned.** The old home screen put four lists on the
  screen at equal weight, so nothing led and Trending never appeared above the
  fold; it repeated the words "new episode" on thirteen consecutive rows, cut
  ten of eighteen titles, and spent three forty-cell rules on headers carrying
  one integer each. What replaces it: a one-row top bar that says which section
  you are in, a numbered nav rail, four shelves whose heights are divided out of
  the terminal by weight so Continue Watching visibly leads, a hero column that
  follows the cursor, and a bottom bar that lists what the *highlighted row* can
  do rather than the same six global keys everywhere. `z` gives one shelf the
  whole screen; `1`-`4` jump straight to one. Shelf labels count what they are
  not showing -- "10 of 18" -- and a caught-up row says how many episodes are
  waiting (`+6`) instead of saying "new episode" again.

  Searching is now a mode: the box is hidden until `/`, and entering it drops
  the nav rail and the broadcast schedule, swaps `tab next shelf` for `esc
  back`, and gives the hero the room the shorter list frees. The detail screen
  lost its `round` border box and the title it was printing twice; help is
  keys-only and can no longer overflow the screen. Nothing about searching,
  playback, history, progress, AniList sync or the providers changed -- this is
  the presentation layer only.

  The reasoning is written down in `docs/DESIGN.md`, and
  `scripts/tui_shots.py` renders any screen at any terminal size for inspection.

### Fixed

- **`anime history` answered in UTC.** The timestamps are stored UTC and the
  table printed them raw, so an episode finished at 22:08 was listed as 16:38 --
  and anything watched during the evening east of UTC was filed under the
  previous day. Every other view of that column already converts; `anime
  wrapped` buckets its days in local time on purpose, on the grounds that a
  streak broken by a timezone is a wrong answer about someone's habits. The
  plainest view of the same column was the one still answering in UTC. The
  `--json` output keeps its offset, so a program can still convert for itself.

- **`anime calendar` was a day offset from your own.** The window comes from
  `date.today()` and is printed back in local time, so both ends mean your
  calendar day -- but it was cut at UTC midnight, sliding the whole window by
  your UTC offset. At +05:30 `anime calendar --days 1` asked for 05:30 today to
  05:30 tomorrow: on a live schedule 3 of the 27 rows it returned were actually
  *tomorrow* (listed under a heading that said "next 1d"), and everything airing
  in the first five and a half hours of the day was missing outright. Whichever
  way the offset points, one edge drops real episodes. The window now follows
  local midnight, and the regression test forces a non-UTC zone because in UTC
  -- where CI runs -- the two are the same instant and the bug cannot be
  reproduced at all.

- **The newest episode of an airing show was treated as not out yet.**
  `next_airing_episode` is the first episode *not* released, so five readers each
  worked out what had aired by subtracting one from it, inline. That is only true
  while its air time is still ahead, and nothing refetches the cached `anime` row
  on the Continue Watching path -- so for as long as a show went unopened after
  its episode dropped, every one of them kept believing a schedule that had come
  true. Continue Watching called it "caught up", which it draws dimmed and sorts
  below the rows you can act on, so the one episode the screen exists to surface
  was the one it hid; auto-next halted an episode short of what was sitting
  there; `anime play 12` refused episode 12 as unaired; and the browse lists
  undercounted the season by one.

  The boundary now lives in one place, `Anime.aired_through`, which reads the
  date instead of assuming it. A countdown also stops calling a past timestamp
  "airing now" once it is more than a broadcast slot old -- three weeks stale
  read exactly like three minutes early -- and a projected air date is no longer
  offered at all when the anchor it would be derived from has already passed.

- **A show AniList rejected was reported as a routine skip.** `anime sync push`
  counts a rejected show and keeps going, deliberately -- so that count is the
  only signal a failure ever produces, and it shared both a field and the word
  "skipped" with the entries there was simply nothing to send for. On a synced
  library that read `Pushed 61 show(s) to AniList (18 skipped)` whether two shows
  had been refused or none had. Rejections are counted separately now and say
  what to do about them; the routine count is no longer in the same clause, and
  no longer wears a word that implies something went wrong.

- **Guessing a command name started playing a random show.** `anime <query>` is
  sugar for `anime play <query>`, guarded by a list of words that name a concept
  but not a command. `anime upcoming` was not on it -- the command is `anime
  calendar` -- so it searched AniList for "upcoming", took the top hit, and
  began playing episode 1 of Pokemon, writing a history row and a progress row
  for a show nobody had asked for. Had it played to the end it would have been
  pushed to AniList.

  The list has the obvious schedule words now, but hand-maintaining it was the
  real problem, so every group's subcommands are read off the app instead:
  `anime push`, `anime login`, `anime health` and fifteen others were all
  one-word searches a moment ago. A group gaining a subcommand can no longer
  reopen the hole. A wrong guess now costs an error message and exit 2, and the
  message still says how to search for the word if that is what you meant.

## [0.2.90] - 2026-10-02

### Fixed

- **`anime sync push` told AniList you had finished episodes you were part-way
  through.** A tracker entry's `progress` counts episodes *done*, and this sent
  the furthest progress row per show without asking whether that episode was
  finished -- so the one episode you are in the middle of, the only row that is a
  position rather than a count, was the one being reported. On a real library it
  was about to claim episode 1 watched for a show 1% in, and three episodes
  watched for one where nothing had been finished and episode 3 was half way
  through. It now sends the furthest *finished* episode, and a show with nothing
  finished is left alone rather than rounded up.

  This also lost data on the way back: `pull` writes the tracker's answer with no
  position, so pushing while part-way through an episode and pulling afterwards
  overwrote where you had stopped with zero. Those episodes then read as finished
  and `resume` moved past them.

- **`anime stats` counted your AniList list as time spent in anime-sh.** It led
  with every episode marked finished by any route and put local hours on the
  next line, so the two divided to six minutes an episode: of 142 "finished"
  episodes on a real library, 115 had come from an AniList pull and 27 from
  `anime mark`, and none had been watched here. It now opens with what anime-sh
  did -- `39 episodes watched here · 14.5 hours · 47 sessions` -- and names the
  wider total separately, only when there is a gap to explain. `stats --json`
  gained `episodes_here`.

- **"Episodes played here" counted sittings, not episodes.** Watching something
  a second time added another episode to the total, so 47 sittings over 39
  episodes read as 47 episodes in both `anime wrapped` and the new stats line.
  Distinct episodes and sessions are now separate numbers and both are shown.
  `anime wrapped` already carried the careful wording about imported totals;
  `stats` had been left behind, which is how one library came to be described in
  two sets of numbers that could not both be true.

### Changed

- **A Homebrew install takes 10-20 minutes instead of the better part of an
  hour.** Pillow was being compiled from its sdist and that was 32 of the 43
  minutes, every other dependency finishing in seconds beside it. Homebrew has a
  bottled `pillow`, so the formula pours it and moves the venv to `python@3.13`,
  which is what that bottle is built for. The same step had just overrun the
  tap's 75-minute CI ceiling on a slower runner, with the formula otherwise
  byte-identical to one that had passed the day before.

- **The provider canary counts hosts you could fall back to, not labels.**
  anikoto offers `HD-1`, `Vidstream-1` and `Vidstream-2`, and all three are
  megaplay.buzz, so `3 hosts, 0 of 3 resolved` read like three independent
  chances missed — something to wait out. It now says `3 labels for 1 host
  (megaplay.buzz)`, against hianime's `4 labels for 3 hosts`. Both providers lost
  megaplay the same day; hianime had somewhere else to go and anikoto did not,
  which is the fact the line was leaving out.

## [0.2.89] - 2026-10-02

### Fixed

- **`anime resume` replayed the episode you had just finished.** Continue Watching
  is keyed to the *furthest* episode you have reached and deliberately keeps
  finished ones — that is what holds a show in the list while a season is still
  airing and you are waiting on the next episode. So the top row usually names an
  episode you have already watched, and `resume` played that number
  unconditionally: it reopened the episode you finished and announced it "at 0s",
  instead of playing the one waiting. It now plays the episode you stopped
  part-way through if there is one, and otherwise the next.

- **`anime continue` showed a finished episode as `0%`.** It printed a percentage
  of an episode with no recorded position, so an episode watched to the end and
  one never opened both read as untouched — for the state that means the exact
  opposite. It now names the episode to watch and says `ready`, and the real
  percentage only where you genuinely stopped mid-episode. `continue --json` gained
  `next_episode` and `completed`, without which a script could not tell those
  cases apart either.

  The TUI was always right about this: it works out per row whether to offer
  "resume", "up next" or "caught up". The CLI reimplemented half of it, so the
  screen and the command disagreed about the same database. The rule now lives on
  the progress record itself, with a test that the two agree — if they drift again,
  Continue Watching would draw a progress bar for an episode `resume` skips.

  The help text for both commands, and the README's one-liners, said "started but
  not finished". That was never what this listed.

- **An episode with no recorded duration keeps its place.** mpv can be closed
  before it ever reports how long the file is, which leaves a real position with
  nothing to measure it against. "How far in are you" and "which episode do you
  open" are separate questions, and answering the second with the first sent such
  a row to the *next* episode, discarding the minutes it had. Those rows now
  resume where you stopped; `continue` shows `resume` in place of a percentage it
  cannot honestly give, and Continue Watching draws no bar. The four places that
  each decided this for themselves — `resume`, `continue`, the home rail and
  `next_unwatched` — now all ask the one rule.

## [0.2.88] - 2026-10-02

### Fixed

- **A provider that cannot play anything no longer reads as healthy.** `anime
  doctor` reported `providers: anikoto, hianime` while anikoto's circuit breaker
  sat half-open on three straight failures and the provider could not play a
  single episode. That check answers which plugins *load*, which is a different
  question — but doctor output is what goes into a bug report, so a new
  `provider health` line now reads the breaker state the app has already written
  down and names any provider that is open or half-open, with the failure count
  that got it there. It contacts nothing; `anime doctor --streams` remains the
  check that actually plays through each provider. One dead provider is not
  treated as a fault, because that is the normal operating state here and the
  fan-out routes around it — a permanently red doctor is one nobody reads. It
  fails only when no provider is left with a closed breaker, which is the case
  where the next play has nowhere to go. A database that cannot be opened is
  reported as "not recorded yet" rather than as a verdict, so a fresh install is
  never told its providers are broken.

- **A resolver that cannot open an encrypted playlist said the response was
  empty.** anikoto's three stream hosts are all megaplay, and megaplay stopped
  serving its playlist in the clear: the reply still carries subtitles and
  intro/outro marks but puts the stream behind an `enc` blob whose key is not in
  the payload. The resolver reported `getSources returned no file`, which reads as
  a failed or truncated response and sends an investigation looking for one — the
  envelope is intact, only the contents are shut. It now says that, and the
  genuinely-empty case stays distinguishable. Decrypting it is deliberately not
  attempted: a per-build key is the road this project does not take, and the
  candidate simply stays unresolvable so the fan-out moves on to a provider that
  works.

- **The provider canary threw away the reason every host refused.** It caught each
  resolver's exception and continued, so the status line read `0 of 3 resolved —
  nothing playable`: a count, with the cause only ever in an exception nobody
  kept, and finding it meant re-running the whole provider walk by hand with the
  `except` clause removed. It now carries the first refusal into the line it
  already prints. A resolver returning an empty list raises nothing, so that case
  is named separately rather than appearing as silence.

## [0.2.87] - 2026-10-02

### Fixed

- **Cover art was the unicode-block fallback on every install, however capable
  the terminal.** The bitmap path refuses to draw unless textual-image has already
  finished asking the terminal what it supports — if that query fires once the TUI
  owns the keyboard, the terminal's reply arrives as key presses and the app types
  at itself. It checked for "already asked" by looking for a cached result on
  textual-image's `get_cell_size`. textual-image 0.14 batched its graphics,
  cell-size and device-attributes queries into a single `probe_terminal` and
  remembers the answer there, leaving `get_cell_size` a delegate that never
  records one again — so the check answered "still pending" forever, on every
  terminal, and the fallback it exists to protect became the only path. Both
  names are read now, rather than branching on a version number: the version is a
  claim about the library, the cached answer is the fact. Nothing failed while this
  was true, which is why it lasted: the lockfile resolves an older textual-image
  than a real install does, so the whole test suite passed against a version
  nobody had. CI now installs the built package into a clean environment — the one
  place the newest dependency is resolved — and fails there if no name it knows
  records a finished probe, naming the ones it looked for.

- **`anime doctor` reported `true bitmap — sharp` while every poster was blocks.**
  The TUI needs two things to draw a bitmap: a graphics protocol, and a finished
  capability probe. Doctor checked only the first. A check that confidently
  describes something the app will not do is worse than no check — it is what sent
  the first investigation of this after the wrong cause entirely. It now applies
  both, and a refused bitmap is reported as a fault with the reinstall that fixes
  the usual cause, rather than as a terminal preference.

- **`anime doctor` said a terminal had not answered a query it had answered.** The
  character-cell size was reported as `assumed — this terminal did not answer
  CSI 16 t` whenever it came out as 10x20. That is textual-image's fallback, but it
  is also a real answer: Windows Terminal replies with exactly 10x20, so the line
  was a flat untruth on the most common terminal anime-sh runs in. The two cases
  cannot be told apart after the fact, so the reading is now named as ambiguous
  instead of guessed at. The advice was the same either way, and a diagnostic
  stating a fact it did not establish is the failure this line exists to catch.

- **Two tests for the cover-art probe had quietly stopped testing anything.** One
  asserted that every terminal query is asked before the app starts, by reading the
  cached result under its pre-0.14 name — the same mistake the app was making,
  written down as a passing test. The other measured how long the terminal is given
  to answer by intercepting the per-query function 0.14 no longer calls, so it
  collected an empty list and compared nothing. Both now ask the property rather
  than one library version's name for it.

- **The TUI hung at launch, at a full core, when its input was redirected.** The
  capability probe reads the terminal's reply one byte at a time, in a loop that
  ends when the reply is complete. A read that times out raises and ends it; a
  read that returns *nothing* does not — the loop appends an empty string and goes
  round again, forever, with no timeout able to help because nothing is waiting.
  Reached whenever output is a real terminal but input cannot carry the reply
  back: redirected from `NUL` or `/dev/null`, an exhausted pipe, or a parent
  process that did not pass a console on. `anime home < NUL` never drew a frame.
  An empty read now ends the probe the same way a timed-out one does, which is the
  same conclusion — this terminal is not answering — so covers fall back to
  unicode blocks and the app starts. `isatty` could not have been the guard:
  Windows reports `NUL` as a terminal, because it is a character device.

## [0.2.86] - 2026-10-02

### Added

- **One-line installers for Windows and for macOS/Linux.** `install.ps1` and
  `install.sh` take a machine with nothing on it to a working `anime` command:
  they install the package manager if it is missing, install mpv, install
  anime-sh, and put it on `PATH` for the window you ran them from as well as the
  next one. Both take `--dry-run`, both are safe to run twice, and the Windows
  one warns rather than silently adding a second copy when `anime` is already
  installed by something else.

- **`anime doctor` reports how cover art will be drawn.** Which renderer the TUI
  will reach for — a true bitmap or the unicode-block fallback — and, for a
  bitmap, the character-cell size it will be scaled against and whether that was
  measured or assumed. The difference between the two renderers is plainly
  visible and its cause is not, so without this line a soft poster is a bug
  report with nothing underneath it. It reports a pipe as a pipe rather than as a
  verdict: redirecting doctor's output skips the probe instead of answering it,
  and piping doctor into a bug report is the common case.

### Changed

- **WinGet is no longer an install route.** The submission was declined under
  the repository's content policy 2.2: it asked for publicly verifiable
  documentation that the bundled AniKoto / AniZone / HiAnime integrations are
  authorised by those providers and the content rights holders. There is none,
  so the submission was withdrawn rather than claim otherwise. The alternative
  offered — removing the provider and resolver layer from the published package
  — would take `play`, `sources`, `download` and `prefetch` with it, leaving a
  binary that cannot play an episode under a name that says it can. The README
  no longer advertises a `winget install` command that will not resolve, and
  `packaging/README.md` records the reasoning so this is not retried as though
  it were a manifest problem. Windows installs come from Scoop and Chocolatey.

### Fixed

- **A show that had finished airing still had a "next episode".** The cached
  metadata never clears `next_airing_episode` once a season ends, so a show kept
  the last pending episode it ever had — and three readers believed it. The worst
  of them, `has_aired`, treats anything at or past that number as unreleased: a
  twelve-episode show cached while episode 10 was pending reported 10, 11 and 12
  as not yet aired, so `play` and `prefetch` refused the last quarter of a season
  that finished months ago. Auto-next stopped at the same stale boundary, which
  quietly ended the queue after episode 8. And two formatters counted down to a
  date in the past. Only reachable when the show came from the local cache rather
  than a live fetch — offline, or a Continue Watching row painted straight from
  the database. A schedule only describes a show that is airing, so it is now
  handed back only for one, which retires it in every reader at once.

- **`ANIME_SH_*` environment variables were ignored.** Precedence is documented
  as CLI flag, then environment, then config file, then defaults. It was not that
  order: the file is handed to the settings model as constructor arguments, which
  the settings library ranks *above* the environment — so a variable did nothing
  for any setting the file also mentioned, which is most of them once
  `config set` has written one. It failed silently, with no error and no warning,
  for exactly the setting you were most likely trying to override. The variables
  now win over the file, per setting, so overriding `ui.theme` leaves
  `ui.episodes` as the file set it. Documented in the README, which had never
  mentioned them at all. Related: `config set` validated against the merged
  settings, which read the environment, so with a matching variable set the value
  that got validated was not the one being written — `anime config set ui.theme`
  with a typo reported success and left a config that refused to load.

- **A provider's "Show S2" was not matched to AniList's "Show Season 2".** The
  function that reads a season number out of a title understood four spellings of
  the marker; the one that strips those markers before comparing *which show* a
  title names stripped three. The missing one was the `S2` / `S02` shorthand, so
  two titles for the same season agreed on the season number and were then ruled
  different shows, because `s2` survived as a word its "Season 2" spelling did not
  carry. That filtered the right source out — and when the season filter is left
  with nothing it falls back to an unfiltered, similarity-ranked list, which can
  hand back a different season. Which is the failure the filter exists to
  prevent: episodes playing from one season while progress is written against
  another. Both functions now read one list of markers.

- **`anime doctor` named an mpv it would never launch.** It located the player
  with a plain PATH lookup, which on Windows finds `mpv.COM` — the console build.
  Playback does not use that one: it deliberately switches to the `mpv.exe` beside
  it, because the console build can attach to the parent terminal and never open a
  video window. So doctor named the single binary that cannot be the cause of the
  symptom people run doctor about, and doctor output is what goes into a bug
  report. Both now resolve through one function.

- **Cover art rendered as unicode blocks instead of a bitmap.** textual-image
  chooses its renderer once, at import, from a capability probe that allowed the
  terminal a tenth of a second per byte to answer — and a probe that times out is
  indistinguishable from a terminal that has no Sixel or kitty graphics. The TUI's
  own terminal-draining code already recorded Windows Terminal answering slower
  than that, so the same terminal on the same machine drew a crisp poster one
  launch and a blocky one the next, decided by how busy the machine was. The
  budget is now widened while the capability imports run and put straight back
  afterwards: half a second for the device-attributes query, which every terminal
  answers and which is the one that decides Sixel, and a fifth of a second for the
  kitty and cell-size queries, which an unsupporting terminal leaves to time out
  and so would be charged for in full.

- **Auto-next never advanced on a show with no announced episode total.** AniList
  leaves the episode count null for a currently-airing show whose full run has
  never been announced — One Piece and its kind, which is exactly what people sit
  down and binge. The gate tested that field before the airing schedule and so
  answered "there is no next episode" from episode 1 onwards. The schedule goes
  first now, which it should have anyway: the count is the *planned* total and runs
  ahead of what has actually been released. `anime prefetch` already got this
  right, so it would download the episodes auto-next then refused to play.

- **One rate-limited query could roll your AniList list backwards.** A push
  refuses to lower your progress, which needs knowing where the list already is —
  fetched once and cached per process. A *failed* fetch was cached too, as an
  empty list, which reads as "this show is not on your list" and takes the guard
  out of the path entirely. The tracker lives as long as the process and a binge
  is a push per episode, so a single rate limit on the first episode left every
  later push blind, and a blind push sends whatever episode just finished:
  rewatching a show you had completed reset it. A failed read is no longer cached,
  so the next push asks again.

- **A download longer than about four and a half minutes died on its own progress
  output.** ffmpeg ends each progress report with a carriage return so the next
  one overwrites it, and only the very last report ends with a newline — so
  reading its stderr line by line, which splits on newlines, saw one line that
  never terminated. asyncio gives up on that once it passes 64 KiB, which at the
  measured rate of about 118 bytes twice a second lands four and a half minutes
  in. Worse than a crash: the cleanup treats it as an unfinished download and
  deletes the partial file, so an episode that was downloading perfectly well was
  thrown away by the output saying so. Reading in chunks and splitting on carriage
  returns as well as newlines also makes those reports reachable for the first
  time — nothing had ever seen one, which is why this looked fine.

- **A migration that failed halfway could not be retried, and the app never
  started again.** The version a migration file gets recorded under is written
  only after the whole file has run, and the runner used `executescript`, which is
  not one transaction — it commits as it goes, and SQLite commits each schema
  change on its own. So a file whose second statement failed left the first one
  applied and durable with no version recorded, and the next startup replayed it,
  where adding a column that is already there raises. Migrations run as part of
  opening the database, which every command does, so this was not a failed
  migration but an install that could never be opened again. The trigger is not a
  typo, which CI would catch: it is a later statement failing on one person's
  data, an I/O error partway through, or the process being killed between two
  schema changes. Each file and its version row now run in one transaction, so a
  migration either lands completely or leaves no trace. Related: a migration that
  raised left its database connection open with nothing able to close it, which
  kept the process alive and, on Windows, kept the file open while a recovery
  might be renaming it.

## [0.2.85] - 2026-10-01

### Security

- **The local HLS proxy would fetch any URL it was asked to.** It takes the URL
  to fetch from its own query string, so while an episode was playing it was a
  forwarding proxy on loopback with no door on it: another process on the
  machine could point it at a router page, a cloud metadata endpoint or
  anything else that trusts localhost, with a `Referer` of its choosing, and
  read the response back. The random port was never a control — enumerating
  listening ports is not an obstacle. Proxied URLs now carry a per-process
  secret and anything without it gets a 404.

  What that does and does not buy, plainly: it shuts out anyone who has only
  found the port, which covers the scanning and browser-originated cases
  entirely. It does not shut out a local user who can read your process list,
  because the proxied URL is handed to mpv as a command-line argument and the
  token rides along in it. Closing that means keeping the URL out of argv,
  which is a larger change.

### Fixed

- **The shipped default tried the provider that cannot play anything first.**
  `providers.preferred` defaulted to `["anizone", "anikoto"]`, which only
  restated the built-in priorities — so the order lived in two places, and a
  provider's `priority` was dead code for anyone who had not edited their
  config. That stopped being merely redundant when anikoto's hosts moved to an
  encrypted payload: demoting it changed nothing, and every default install
  kept reaching for it before the provider that works. A fresh install has an
  empty breaker, so it paid for that on its first few plays. The default is now
  empty, the built-in priorities are the single source of truth, and anikoto
  ranks below hianime until it can play again. Nothing is written to your
  config file by default, so this reaches existing installs too.

- **Watching a special reported it as ordinary progress.** Episode numbers like
  5.5 and 13.5 are real — hianime parses them straight off the page — and the
  AniList push called `int()` on the episode, so finishing special 5.5 told
  AniList you had finished episode 5, inventing two episodes you never watched.
  The push already documented itself as sending "only whole-numbered episodes";
  it just truncated instead of refusing. `anime mark --single` had a guard for
  this, but it lived in that one command. A special is something you watched,
  not a position in the season, and AniList's progress field can only express
  the latter, so it is no longer pushed at all.

- **The providers badge was permanently red over an expected casualty.** The
  nightly canary failed its run whenever any single provider was unhealthy, and
  anikoto's hosts moved to an encrypted payload and are not coming back — so
  every night went red on a project that works, which is how a badge stops
  meaning anything. The workflow's own comment already said a broken provider
  is the normal operating state and should be reported rather than failed on;
  it just did not do that. Probes now report and open their tracking issue
  without failing the run, and the aggregate step is the gate: it fails only
  when *no* provider can play anything, which is the question a user actually
  has. A run that checked nothing now fails too, so a canary that has quietly
  stopped checking cannot keep reporting green. The aggregate also merges what
  the probe matrix already found instead of hitting every site a second time,
  halving the nightly traffic sent to these providers.

- **Rewatching one episode rolled your AniList progress back to it.** AniList
  sets progress to whatever you send, lower numbers included, and playback
  pushed the episode it had just finished without regard for what the list
  already said. So finishing episode 3 of a show you had completed reported you
  as three episodes in. `anime mark --single` already guarded against this
  shape, but the guard was local to that one command, so playback and
  `sync push` kept doing it. A push now refuses to move an entry backwards.
  Equal is not backwards — re-pushing the finale is how a list stuck at
  Watching gets corrected — and a rewatch started on AniList resets progress to
  zero, so it still counts up normally.

- **A brief network drop could leave search dead for ten minutes.** Losing your
  connection fails every provider at once, and once they had all tripped their
  breakers `resolve_sources` returned nothing for the whole cooldown without
  making a single request — so the app looked broken long after the connection
  came back. Skipping a dead provider is only a win because another one is
  still standing; with all of them open there is nothing to fall back to, and
  the search returns nothing either way. It now probes anyway when nothing is
  eligible, which closes the breakers as soon as the connection returns. A
  single healthy provider is still enough to keep the dead ones skipped.

- **Syncing progress to AniList rewrote statuses you had set yourself.** A push
  sent "COMPLETED if this is the finale, else CURRENT" without ever reading what
  the entry already said, so a show you had dropped, paused or were rewatching
  came back as Watching the moment anything pushed progress for it — and
  `sync push` did that across the whole library in one go. Two consequences
  beyond the wrong label: a rewatch ended this way skips AniList's repeat
  counter, and a finished show whose episode count is missing from the local
  cache could not be recognised as finished, so it was reopened on every single
  push. A push now reads your current statuses once (a status-only query, not
  the full list) and changes one thing only: reaching the known finale of a
  show you were watching completes it.

- **`providers.timeout_s` only reached half of what it names.** It was wired to
  the candidate-listing step; the match step kept a hardcoded four seconds. So
  raising it on a slow connection changed nothing that mattered — matching runs
  first, on every search, and a provider cut off there contributes nothing for
  the longer budget to be spent on.

  Matching and listing genuinely want different budgets, so they are now two
  settings rather than one doing double duty: `providers.match_timeout_s`
  defaults to the four seconds it always used, and both are documented with
  what they cover.


- **The TUI ignored `playback.audio`.** Every CLI command read it — `play`,
  `download`, `sources`, `prefetch` — and the full-screen app, which is what
  plain `anime` opens, passed `Audio.SUB` as a literal. So
  `anime config set playback.audio dub` changed the CLI and left the screen you
  actually watch from playing subs.

  The source picker had the same gap from the other direction: it listed sub
  entries for a dub viewer, who then played from one of them.

  The preference now reaches the app the same way the theme does, and
  `_launch_tui` reads it with the identical expression every other command
  uses, so the two cannot drift apart again.


- **`prefetch` reported a failure for every show you were caught up on.**
  Continue Watching deliberately keeps a show whose latest episode you have
  finished — that is how it tells you what you are waiting for — so `prefetch`
  asked providers for next week's episode, which does not exist yet.

  Those are now counted as "not aired yet" rather than failures. It matters
  beyond the wording: a library that was entirely up to date reported nothing
  but errors and exited 2, which is enough to break the shell alias or cron
  entry this command was written to live in.


- **A sequel written "… S2" read as season 1, so it could be offered as a
  source for its own prequel.** `season_number` understood "Season 2", "2nd
  Season" and trailing roman numerals, but not the `S2` shorthand AniList uses
  for some titles — "Full-Time Magister S2" among them.

  The consequence is the one the season filter exists to prevent: the sequel
  passes the same-season check, gets offered as a source for season 1, and you
  watch season 2's episodes while progress is written against season 1's
  AniList id.

  The pattern is anchored at the end and needs a word boundary before the S, so
  a title that merely contains one — "Yu-Gi-Oh! 5Ds", digits-then-s — is
  untouched. Checked against twenty real titles for false positives.


- **A single `mark` could name an episode that does not exist, and the tracker
  would believe it.** `mark --single` skipped every ceiling check, so
  `anime mark "Frieren" -e 99999 --single` was accepted on a 28-episode show.

  That is not just an odd local row. `sync push` sends the *furthest* episode
  per show, so the next push set AniList to 99999 for that title — the same
  shape of damage this project has done once already, reachable through one
  mistyped number.

  A single mark is now bounded too. The ceiling is deliberately generous,
  because a single mark legitimately can exceed a known total: AniList's count
  lags an airing season and specials are sometimes numbered past the finale.
  Episode 0 still works, so does the finale, so does a count that has gone
  stale — 99999 does not.


- **`stats` and `wrapped` disagreed about the same library, and neither said
  what it counted.** On a real library they read *"137 episodes finished across
  76 shows"* and *"46 episodes · 15 shows"*. Both said "episodes", which makes
  one of them look broken. Two separate defects were hiding in that:

  `stats` paired "episodes finished" with a count of every show that had *any*
  progress. Those 137 episodes spanned 59 shows; the other 17 were started and
  abandoned. It now reads "137 episodes finished across 59 shows (of 76
  started)", which is a true sentence, and `--json` gains `shows_completed`
  without changing what `shows` has always meant.

  `wrapped` counts playback sessions, because hours, streaks and the busiest
  day cannot be computed from anything else — a progress row records neither a
  duration nor when you watched. It now says "episodes played here" and, when
  the two differ, prints the wider marked total alongside, so the smaller
  headline reads as a different question rather than a wrong answer.

## [0.2.84] - 2026-09-18

### Changed

- **curl-cffi is an optional extra now, not part of every install.** It is a C
  extension that fetches a libcurl-impersonate binary while it builds, and
  nothing in the project turns it on: `HttpClient(impersonate=...)` is the only
  way in, no bundled provider passes it, and anizone explicitly does not — with
  a comment explaining the cold-start cost. It was weight in every install and
  in the standalone `.exe`, and the hardest single thing to package for Homebrew
  and the AUR.

  A plugin that wants browser-TLS impersonation installs
  `anime-sh[impersonate]`. Without it, asking for impersonation fails with that
  sentence rather than an ImportError three frames down.

### Added

- **Homebrew and AUR packaging.** Three of the four install channels were
  Windows-only; everyone else was told to install Python first.
  `brew tap Anime123450/anime-sh && brew install anime-sh` covers macOS and
  Linux, and `packaging/aur/` carries a PKGBUILD for Arch.

  Both are generated rather than hand-maintained — the formula pins a sha256
  for 31 transitive dependencies, and the PKGBUILD's two fields are exactly the
  ones that go wrong silently. Both generators download the real sdist and hash
  what they actually received rather than trusting a published digest.

  Neither can be built on Windows, so CI is the verification: the tap's own repo
  installs the formula from source on macOS and Linux, and a new workflow here
  builds the Arch package in a container, installs it, and checks `.SRCINFO`
  still matches the PKGBUILD.

## [0.2.83] - 2026-09-18

### Added

- **`anime wrapped`** — your watching, summed up: episodes, hours, shows, top
  titles and genres, longest streak, biggest day, and a month-by-month shape.
  `-o card.svg` writes a self-contained card you can drop into a message or a
  README; `--year` narrows it; `--json` is there for scripts.

  The counting is pure and lives in the domain, because every interesting case
  is an edge case: a binge is one day however many episodes it was, a streak
  spans a month boundary, and dates are read in *local* time — a 01:00 UTC
  session is the previous evening for much of the world, and a streak that
  breaks on a timezone is a wrong answer about someone's habits.

  The card carries no script and no external fonts. GitHub strips scripted SVG,
  and that is exactly the kind of place this file is meant to be pasted.

### Added

- **`anime prefetch`** — download what you are about to watch next, before you
  need it. It walks Continue Watching and saves the next unwatched episode of
  each show; `-n 3` stocks three each, `--dry-run` shows what it would take.

  A part-watched episode counts as the next one you want — you stopped in the
  middle of it — and it never runs past the finale of a show whose length is
  known. Episodes already on disk are skipped, so running it twice costs
  nothing and it is safe in a shell alias. One show's provider being down does
  not cost you the rest.

  The argument for it is the week this shipped: a downloaded episode needs no
  provider, no resolver and no network, and it was the only thing still working
  the day every CDN was down.

### Added

- **`anime doctor --streams`** — "can I actually watch right now?" It resolves a
  real episode through every installed provider, from your machine, and names
  the CDN that answered:

  ```
  [DEAD] stream anikoto: found the show, but no host played
  [OK  ] stream hianime: playable via hls.1embed.buzz (1.5s)

  You can watch right now — working: hianime.
  ```

  The nightly status badge cannot answer this for you — it runs from a
  datacenter IP, where anizone serves a Cloudflare interstitial it never shows a
  home connection. When your machine and the badge disagree, your machine is the
  one that matters.

  It never fails the command: a dead provider is the normal operating state, not
  a broken install. It also goes through the app's own resolve path rather than
  a copy of it, because a diagnostic that takes a different route to the answer
  can pass while the thing it diagnoses is broken.

### Fixed

- **A dead CDN was handed to the player instead of being skipped.** The
  pre-flight probe treated every 5xx as "might be transient, let mpv try". But
  Cloudflare's 520-527 are not the origin answering badly, they are Cloudflare
  saying it could not reach the origin at all — and on 17/09/2026 hianime's CDN
  answered 522 for every episode of every show. Nothing behind that edge was
  serving media, so the fan-out should have moved on; instead mpv was handed a
  URL that could not play while a working provider sat one place behind it.
  Those statuses now count as dead. A plain 5xx still does not.

- **The circuit breaker never heard whether anything actually played.** Only
  *matching* fed it, so a provider whose hosts had all gone dead stayed healthy
  for ever and kept sorting first. anikoto spent five days from 13/09/2026 like
  that — matching instantly, resolving nothing — and every single play paid the
  full fan-out into it before falling through to a provider that worked.

  Playback outcomes now feed the same breaker, so a provider that cannot produce
  a stream demotes itself and recovers on its own when its hosts come back.
  Not carrying a show is still a miss, not a failure. Measured on a warm
  library: 6.7s to start an episode, down to 4s.

### Tooling

- **The canary called a provider healthy while nothing it offered could be
  played.** anikoto spent five days serving 28 episodes across two hosts,
  resolving none of them, and every nightly run reported *"All checked providers
  healthy"*. Any resolve failure was being written off as host flakiness — true
  of one host among several, false when it is all of them.

  There is now a `degraded` status for "the read path works, nothing watchable
  came out of it": every host failed to resolve, no installed resolver handles
  the hosts on offer, or a stream resolved and then would not load. It exits
  non-zero and opens the tracking issue, the same as a hard failure, because
  from where a viewer sits there is no difference.

- **"Playable" meant a resolver returned a URL, not that the URL served
  anything.** The canary now fetches what it resolves. On the day this was
  written hianime resolved perfectly while every playlist behind it answered
  HTTP 522 — its CDN was down — and the old check called that a healthy
  provider.

- **hianime could never open a tracking issue.** The workflow's alerting matrix
  still listed only `anizone` and `anikoto`; the job that did check hianime
  swallows its own failures. It is in the matrix now.

- **A live test followed AniList's search ranking onto the wrong show.** It
  looked up "Frieren: Beyond Journey's End" by title; AniList began returning a
  spin-off first, and the test reported a hianime regression that did not exist.
  It pins the AniList id instead — which show is meant was never the thing under
  test.

## [0.2.82] - 2026-09-10

### Fixed

- **Only `play` survived an AniList outage.** It already fell back to your
  local library to identify a show, but `sources`, `download`, `favorite add`
  and `favorite rm` asked AniList directly, so on a day AniList was down
  `anime play Frieren` worked and `anime sources Frieren`, one command over,
  failed on the same show. All four now use the same fallback.

  `search` gained one too: a title search answers from the shows on this
  machine, with a notice on stderr so `--json` stays parseable. Filtered
  browsing (`--genre`, `--year`, …) deliberately does not; it is a question
  about AniList's whole catalogue, and "the shows you happen to have watched" is
  a wrong answer to it, not a degraded one.

  Left alone on purpose: `next`, `recommend` and `related` need AniList's
  relations after identifying the show, so an offline identity gains them
  nothing; `mark` writes to AniList; and `unmark` clears progress with no
  confirmation, which is not something to do on a best guess.

- **The error said where, not why.** AniList explained its outage in the
  response body — *"The AniList API has been temporarily disabled due to severe
  stability issues."* — and the HTTP client threw the body away, so you saw
  `POST https://graphql.anilist.co -> 403`. Errors now carry the status and
  body, and AniList's own sentence is what gets shown. It also says
  *unavailable* rather than *unreachable*: the server was answering fine, it had
  just switched its API off.

## [0.2.81] - 2026-09-10

### Added

- **A third provider: HiAnime** (hianime.at), plus the `zoko` resolver that
  plays it. It is the same family as anikoto but a shorter road to a stream —
  three requests instead of four, with the embed URL arriving base64'd in the
  markup rather than behind another token exchange. Its catalogue is deep
  (One Piece lists all 1177 episodes) and both sub and dub resolve.

  Its routes are `/api/theme/…`, not the `/ajax/…` the rest of the family uses;
  those 404 here. They were read off the site's own player rather than guessed,
  after route-guessing produced six 404s in a row.

  Not every server is playable: HD-1 and Vidstream-2 answer with an encrypted
  blob, which this project decided years ago is not a maintenance burden worth
  carrying. They are still emitted as candidates — deciding what is playable is
  the resolver chain's job, and the fan-out makes an unresolvable candidate
  harmless. ZokoAnime carries the load, on every title tried, in both audios.

- **The zoko resolver recovers its decoding key instead of hardcoding it.** The
  player config is XOR'd with a short repeating key; because the plaintext is
  JSON beginning `{"download_url"`, the key falls out of the payload itself. A
  hardcoded key would be one silent site update away from every episode failing.
  The tests build payloads with keys the code has never seen.

### Changed

- Title matching moved to `providers/_matching.py`, shared by both
  HiAnime-family providers. The ranking heuristics — particularly the
  airing-status inversion that stops a finished spin-off outranking the show you
  asked for — were tuned against real mismatches, and a second copy would drift.

## [0.2.80] - 2026-09-08

### Fixed

- **The canary blamed the providers for someone else's outage.** It resolves a
  show through AniList before it ever contacts a provider, and a failure in that
  lookup fell through to the provider's verdict. When AniList disabled its own
  public API on 07/09/2026 the nightly run filed *"anikoto provider is failing"*
  and *"anizone provider is failing"* against a repo whose providers were both
  fine, two mornings running.

  The identity lookup is a precondition of the probe, not part of it: failing it
  means the provider was never reached, so it cannot be a verdict on the
  provider. It now reports `blocked` — the status that already existed for "this
  is the environment, not a regression" — which exits 0 and files nothing.

  This is the failure mode the `blocked` status was invented for. A canary that
  cries wolf is worse than no canary: it trains everyone to ignore the one alert
  that would have mattered.

## [0.2.79] - 2026-09-08

### Added

- **A provider picker on `p`.** Which sources anime-sh may search was only
  reachable through `anime providers enable|disable` — a thing you had to know
  existed, and the setting most worth reaching when nothing will play. It is in
  the footer now, beside the theme picker.

  Shows every installed provider highest-priority first, which is the order they
  are actually tried in, with a glyph rather than only a colour so the on/off
  state survives a terminal without one. `Enter` or `space` toggles; the choice
  is written to `providers.disabled`.

  Two things it refuses to do. It will not let you turn off the last provider —
  a configuration with none enabled cannot find a single episode, and that is
  better refused as a choice than discovered later as "no sources". And it opens
  even when a plugin fails to import, because the picker is where you would go
  to turn that plugin off.

  The hint says "applies next launch", which is the truth: the provider list is
  resolved once, when the container is built.

## [0.2.78] - 2026-09-08

### Fixed

- **The home screen went blank when AniList went down, and did not say why.**
  On 08/09/2026 AniList disabled its own public API — `403`, with the message
  "The AniList API has been temporarily disabled due to severe stability
  issues". Continue Watching kept working because it reads the local database;
  Airing This Season and Trending went empty, with a heading, no count, and a
  blank plate underneath.

  The failure *was* announced, once, in a toast — which is gone by the time
  anyone looks. What is left reads as "nothing is trending", not as "we could
  not reach AniList". A section that fails to load now says **unavailable** in
  its heading and hides its empty plate, and keeps saying so: another worker
  finishing afterwards used to overwrite the heading with an ordinary empty one.

- **The cache threw away the last good answer at the worst possible moment.**
  `KvCache.get` deleted an entry when it noticed the TTL had passed — and the
  read that discovers an entry is stale is the read that is about to ask the
  upstream. If the upstream is down, that deleted row was the only copy left.

  Expired entries are kept now (the write-cadence sweep and `cache purge` still
  bound the file), and when a fetch fails the last known value is served if it
  expired less than seven days ago. Past that it is not served: stale and wrong
  become the same thing eventually, and a month-old trending list is a lie with
  a timestamp on it. Nothing stale is written back, so the real value takes over
  the moment the upstream answers again.

## [0.2.77] - 2026-09-06

### Fixed

- **The detail screen kept the poster's column even when there was no poster.**
  `#detail-cover` is a fixed 34 cells, reserved before the image is fetched so
  the metadata does not jump sideways when the art lands. Every way that fetch
  can fail — a show with no cover URL, an unreachable host, no Pillow to decode
  with — returned early and left the reservation standing, so the panel sat
  indented past an empty gutter a third of the screen wide with nothing in it.

  The column is taken back once there is definitely nothing to show. It is still
  held while the fetch is in flight, so a cover that does arrive still does not
  make the metadata jump.

## [0.2.76] - 2026-09-06

### Added

- **A compact home density, on `v`.** Every section spends four rows on chrome —
  the heading, the plate's padding above and below its rows, and the gap to the
  next heading — plus three for the search box. On a 34-row laptop terminal that
  is most of the screen before a single show appears.

  Compact closes the vertical padding and flattens the search box's border.
  Measured on a 34-row terminal with the same library: **19 body rows becomes
  23**, and where comfortable reached Trending's heading, compact reaches the end
  of Trending's rows.

  The plate keeps its *sideways* padding. What makes a background change read as
  a surface rather than a highlight is that the tint does not stop flush against
  the text, and sideways is where that reads — so compact buys rows without
  giving up the layering the whole screen is built on.

  `v` means the same thing on both screens now: home density here, episode layout
  on a show. Also `anime config set ui.density compact`.

- `?` and the README list `v`, and `n` (next season), which was bound on the
  detail screen and documented nowhere.

## [0.2.75] - 2026-09-06

### Added

- **Episode layouts — `grid`, `list` and `compact`, switched with `v`.** There is
  no arrangement that suits everyone: a twelve-part season reads best as a block,
  a four-figure series wants the tightest grid it can get, and some people would
  rather have one episode per line with its state spelled out, which is what this
  screen looked like before the grid. So it is a setting now, remembered across
  runs like the theme.

  | layout | ONE PIECE's 1175 episodes |
  |---|---|
  | `grid` | 18 across, 66 rows |
  | `compact` | 23 across, 52 rows |
  | `list` | one per line, each carrying its own state |

  Also settable with `anime config set ui.episodes list`, and an unknown name is
  refused where it is typed rather than silently falling back to the default.

### Fixed

- **The episode grid was strung across the whole window.** `grid_size_columns`
  sets how many columns a Textual grid has, not how wide they are — the grid
  shares its full width between them. Twelve columns on a 190-column terminal
  came out fifteen cells wide holding five cells of content, so a twelve-episode
  season sat with its numbers fourteen spaces apart and the season unreadable as
  a group.

  Columns are a fixed number of cells now, and no longer capped at twelve, so a
  wide terminal gets more of them rather than wider ones.

- `?` now lists `n` (next season), which has been bound on the detail screen and
  documented nowhere. The guard that keeps the cheat sheet honest only knew about
  the home screen and the app, so any detail-screen key could have named anything
  at all without anything noticing; it covers all three now.

## [0.2.74] - 2026-09-05

### Changed

- **The browse lists' episode column says what its numbers are.** A season list
  showing `7/11`, `8/12`, `9/14` reads as November, December and September
  before it reads as episode counts — and it sat in the same column as the
  finished-show branch's `12 eps`, so one column carried two grammars for one
  kind of fact. It now reads `7/11 eps`.

  The unit is appended only when it fits the column, which is exactly where the
  ambiguity lives: `1139/1140` is nobody's idea of a date, and spending four
  cells to say so would truncate the number instead — on the one row where the
  count is the interesting part.

### Fixed

- **A notification no longer lands on top of the Coming Up rail.** Textual docks
  toasts bottom-*right*, which is where Region C sits; a toast is 60 cells wide
  and the rail is barely more than half that, so "Synced 74 from AniList"
  covered the next three days of schedule outright. They now appear in the other
  corner, over the tail of the browse lists — rows that are still there when the
  toast fades, and scrollable besides.

- Chocolatey's `mpvio` dependency now declares a minimum version, which is the
  one Guideline the community repository's validator raised that was a real
  claim about the package. The floor is the version actually tested against.

## [0.2.73] - 2026-09-02

### Fixed

- **An interrupted download left a truncated episode that anime-sh then trusted
  forever.** ffmpeg wrote straight to the final path, so pressing Ctrl-C,
  closing the terminal, or letting a TUI worker be cancelled left a partial
  `.mp4` sitting exactly where `local_path` looks for a finished episode.

  From that point on the episode was skipped by every later `anime download`
  ("already downloaded, skipping"), preferred by playback over the real stream,
  and shown as on-disk in the episode grid. The existing integrity check deletes
  a *bad* file, but an abandoned download never reaches it — it is the failure
  mode that check's own note calls worse than an outright failure.

  The download is now written to a scratch file beside the destination and moved
  into place only after it has been verified, with `os.replace`, so there is no
  instant at which the destination is a half-written file. Anything that
  survives a hard kill is named `.part.mp4`, which `local_path` does not
  recognise — the worst case is a stray file, never a corrupt episode passed off
  as a complete one.

## [0.2.72] - 2026-09-02

### Added

- **A Chocolatey package.** `choco install anime-sh` installs the standalone
  executable and pulls mpv in with it, the same deal as Scoop and WinGet. ffmpeg
  stays optional, because it is only needed by `anime download` and the Windows
  build is several hundred megabytes.

  The mpv dependency is **`mpvio`**, not the package named `mpv`: that one is
  titled "[Deprecated] mpv" on the community repository, says in its own
  description that it is deprecated in favour of `mpvio`, and is pinned to a
  2024 build. Depending on the obvious name would have quietly installed a stale
  player.

  The version and checksum are generated from the built artifact by
  `scripts/make_manifests.py`, like the other two channels — Chocolatey verifies
  the checksum at install time, so a wrong one fails for every user and the fix
  is another moderated submission.

  The release now builds the package and **installs it** on a clean Windows
  runner, then runs `anime --version` and checks mpv actually landed. Packing
  only proves the XML parses; it proves nothing about the download URL, the
  checksum, the shim, or whether the dependency exists under the name we chose.

## [0.2.71] - 2026-09-02

### Fixed

- **Opening a very long show froze the screen.** ONE PIECE's 1175 episode cells
  were built and mounted in one go: nothing on screen for 3.8 seconds, and the
  app answered nothing for all of it. Building the cells turns out to be nearly
  free — 0.09s — so the entire cost was Textual mounting them, which meant the
  only real lever was mounting fewer at a time.

  They now go up in chunks, yielding to the event loop between them: the first
  cells appear in **0.3s** and the screen stays answerable while the rest fill
  in. Every episode is still there, the grid and its keys are unchanged, and a
  normal-length show still mounts in a single batch.

  The cursor is placed as soon as its own cell exists rather than after the whole
  grid, so on a show you are 1090 episodes into, the episode you came to play is
  selected almost immediately.

  The episode list is also no longer built twice over. It renders once from
  AniList's planned count and again from what the provider actually has; the
  second render used to queue behind the first, so a long show mounted a thousand
  cells only to clear them and mount them again. A render now stops as soon as a
  newer one arrives — which is why the whole grid also finishes sooner than it
  used to (2.8s against 3.8s), despite doing the same work in smaller pieces.

## [0.2.70] - 2026-09-02

### Fixed

- **An interrupted `anime sync push` could leave finished shows sitting at a low
  episode on AniList.** It sent one request per local progress row rather than
  one per show. A tracker entry holds a single number, so pushing rows 1, 2, 3 …
  28 for one show just set that entry over and over, landing on 28 — the same
  end state as sending only 28, for as many requests as the show has episodes.

  The cost was not only waste. Every intermediate request set the entry *below*
  where you actually are, so a push that stopped partway — a dropped connection,
  a rate limit that outlasted its retries — left the account reading whatever
  episode it had reached. Now it sends the furthest episode per show, one
  request each, so a show is all-or-nothing.

  On a real library that is 76 requests instead of 152, which also matters
  because AniList caps requests per minute and a large push was capable of
  hitting that cap by itself.

- `anime sync push` reported the number of rows it had sent as the number of
  "show(s)" it had synced. It now counts shows, which is what it was already
  claiming to count.

### Security

- **The AniList token was written to disk with default permissions and made
  private a moment later.** `save_token` wrote the file and *then* chmod-ed it
  0600, so on Linux and macOS there was a window in which an access token sat
  on disk readable by every user on the machine. The file is now created 0600,
  before the token goes into it. The chmod stays, because it is what repairs a
  file an older build left loose. On Windows the mode was never meaningful
  either way — there the file is protected by living under your AppData.

## [0.2.69] - 2026-08-31

### Fixed

- **`anime mark` could silently destroy your AniList progress.** It *sets*
  progress rather than advancing it, so marking below where you already were
  overwrote the higher number with no warning and no undo. Marking a special
  numbered 5.5 on a finished 28-episode show reported episode 5 to AniList and
  dropped the entry from "completed" back to "watching".

  Three separate faults, all found by running the command with odd numbers and
  then checking what had actually changed on the account:

  - `--single` now never touches AniList. It means "this one episode"; AniList
    only understands "N episodes finished", and sending one as the other is a
    category error that a float episode number makes obvious.
  - A catch-up that would *lower* your AniList progress is refused, naming both
    numbers, unless you pass `--force`. Checked before anything is written, so
    refusing leaves nothing half-done.
  - The confirmation reports the episodes actually written rather than the
    number you asked for. The two were allowed to differ, and the message
    believed the request - which is how it came to print "episodes 1-0 watched".

- **`anime mark -e 0` marked nothing and said it had.** `1..0` is an empty
  range, so no rows were written, yet the command reported success and pushed
  the 0 to AniList. Zero or less is now refused for a catch-up. A `--single`
  mark of episode 0 is still allowed, because some shows really do number a
  prologue that way.

- **`anime mark -e 99999` ran for six minutes and left 99,971 junk rows behind.**
  Progress is one committed write per episode, and the episode count was never
  checked against the show. A catch-up past the end of a show is now refused and
  names the real length; when the length is unknown, as on an ongoing series,
  the ceiling is 2000 - well past One Piece, and short of a typo.

- **`anime download -e 1-999999999` allocated gigabytes before touching the
  network.** The range is expanded into one list entry per episode up front, so
  an unbounded one is an out-of-memory bug rather than a slow download. Ranges
  are now capped at 2000 episodes, counted across the whole selector rather than
  per token, and the refusal says how many episodes were actually asked for.

- **`anime download -e -5` went looking for episode minus five.** `-5` parsed as
  the number, and `1--5` as a range starting at -5. Negative episodes are
  refused; episode 0 still works, because some shows number a prologue that way.

- A refused episode selector now says why. The specific reason was being
  swallowed for one generic line about the format, which made a rejected range
  look like a syntax error.

- **`--limit 0` printed thirty rows and `history --limit -1` printed
  everything.** Non-positive counts were passed straight through: AniList
  ignores one and returns a full page, and SQLite reads `LIMIT -1` as *no*
  limit, so the flag quietly did the opposite of what it said in both
  directions. Every `--limit` now has a floor of 1, and `--days` is bounded to a
  year — 9999 used to reach AniList and come back a 400.

## [0.2.68] - 2026-08-31

### Fixed

- **The checksum published beside the Windows executable named a file that was
  not in the release**, so nothing ever verified against it. The binary was
  hashed as `anime.exe` and only renamed to `anime-sh-<version>-windows-x64.exe`
  at upload time, and `sha256sum` writes the name it hashed into the file.

  Scoop's excavator reads that file to learn the hash of a new version and looks
  inside it for the published filename. It never matched, so every automatic
  update fell back to downloading the whole 21 MB executable and hashing it
  itself - which works, but means the manifest recorded a hash of whatever it
  had just downloaded, cross-checked against nothing. Verified against a real
  `scoop checkver -u` run, before and after.

  The binary now gets its release name before it is hashed, and the checksum
  ships as `anime-sh-<version>-windows-x64.exe.sha256`.

- **`scoop install anime-sh` could not work on a machine that had just installed
  Scoop.** The manifest declared `mpv` as a dependency, and `mpv` is not in
  Scoop's `main` bucket - it is in `extras`, which a fresh Scoop does not have.
  The install aborted with `Couldn't find manifest for 'mpv'` and no indication
  of which bucket was missing, on precisely the clean machine the README's
  instructions are written for.

  The dependency is now `extras/mpv`, so Scoop names the bucket it needs, and
  the README adds `extras` before it can come up. Verified by installing from
  the manifest rather than by reading it.

## [0.2.67] — 2026-08-30

### Fixed

- **Tab now moves between sections, which is what it was documented to do.**
  Both the README and the `?` sheet said "next section"; Textual's default focus
  chain walks every focusable widget instead. On this screen that meant Tab also
  landed on the body and the Coming Up rail — scroll containers that take focus,
  draw no cursor, and turn the arrow keys into panel scrolling. Three presses
  behaved as described and the fourth left you somewhere with nothing selected
  and no way to tell why.

  It cycles the lists that are on screen and have rows in them, wraps round at
  the end, and `Shift+Tab` goes back the other way. Empty and hidden sections are
  skipped — landing on Favorites before you have starred anything, or on a browse
  list hidden behind search results, is landing nowhere.

- The installation instructions on a machine without Scoop were incomplete: they
  opened with `scoop bucket add`, which needs Scoop. Both of Scoop's own
  quickstart lines are included now, verbatim — including the execution-policy
  one, without which Windows refuses the install with a message about running
  scripts being disabled.

## [0.2.66] — 2026-08-30

### Added

- **Every release now carries a standalone Windows executable.** One file,
  about 30 MB, with Python and every dependency inside it —
  `anime-sh-<version>-windows-x64.exe` on the release page, with its checksum
  beside it. The build existed before but had to be run by hand and was never
  published; it is built, *verified* and attached automatically now.

  The verification matters: a bundle missing its package metadata builds
  perfectly, runs, and reports version `0.0.0+unknown` with no providers — an
  app that cannot play anything, released green. The release now runs the
  executable and refuses to publish one that cannot see its own plugins.

- **Package manifests for WinGet and Scoop**, in `packaging/`, plus
  `scripts/make_manifests.py` to fill in the version, URL and checksum from the
  built artifact. Those are the two fields that must never be typed by hand: get
  either wrong and every install fails on a checksum mismatch.

### Changed

- **`anime doctor` now says how to fix what it found.** "mpv: not found on PATH"
  is a diagnosis, not help — especially for someone who downloaded a single
  executable precisely so they would not have to think about this. It now names
  a package manager you actually have (`winget` / `scoop` / `choco` / `brew`),
  and the package name that manager really publishes.
- The packaging notes said the bundle was 145 MB and that one build flag was
  load-bearing. Both were out of date; re-measured and re-checked, and corrected.

## [0.2.65] — 2026-08-30

### Fixed

- **anime-sh still opened the theme picker by itself on launch.** The previous
  release fixed half of it.

  `textual-image` asks the terminal two separate questions, and only one of them
  is asked when the cover-art module is first loaded. The other — the cell-size
  query, whose reply ends in the literal character `t` — is deferred until the
  *bitmap* rendering path is used. Since posters started appearing on the home
  screen, that happens a moment after launch, with the app already reading the
  keyboard: the terminal's reply arrives as key presses, and the last one opens
  the theme picker.

  Clearing the keyboard buffer beforehand could never have helped, because the
  question had not been asked yet. Both questions are now asked before the app
  starts. And if either somehow is not, the bitmap path declines rather than
  asking mid-run — a slightly softer poster is a far better outcome than the app
  typing at itself.

## [0.2.64] — 2026-08-30

### Fixed

- **anime-sh opened the theme picker by itself on every launch.** Nothing was
  wrong with the picker — it was simply the first thing ever bound to `t`, and
  a `t` was arriving on its own.

  The cover-art code asks the terminal for its cell size with `CSI 16 t` and
  waits a tenth of a second for a reply that ends in the literal character `t`.
  Windows Terminal answers more slowly than that, by which point the probe has
  already swallowed the `ESC [` that marked the reply as a reply — so the rest
  of it (`6;20;10t`) lands after the app has started, with nothing left to
  identify it, and is read as key presses.

  Anything left over from the probe is now cleared before the app starts. It
  stops as soon as it has swallowed the reply's terminator, so a terminal that
  answers costs a few milliseconds and only one that never answers waits.

### Added

- **`anime themes`** — lists the themes and marks the one in use; `--set` to
  change it, `--json` for scripts. The picker inside the app is still the good
  way to choose, because it previews live; this is for naming what is available
  without launching it, or setting it from a dotfile.

### Changed

- **The preview panel places a show before it summarises one.** Genres and the
  studio sit under the title now: they answer "is this for me" faster than a
  paragraph of plot, and the panel had the room.
- An unknown theme name given to `anime themes --set` is refused with a sentence
  and the list of real ones, instead of a raw validation error with a link to
  pydantic's website attached.

## [0.2.63] — 2026-08-30

### Added

- **Themes, and a picker to change them.** Press `t`. Moving the cursor applies
  the theme to the whole app straight away, so you are choosing by looking at
  anime-sh rather than at a list of names; Enter keeps the one you are on and
  saves it, and Escape puts back the one you arrived with, so browsing costs
  nothing.

- **Three new themes**, and a light one at last:

  - **midnight** (the new default) — deep blue-black, teal, with a warm amber
    accent that is the only warm thing in the palette, so the focused row is
    findable at a glance rather than by reading.
  - **ember** — warm and dark, amber with a cool accent for the same reason in
    reverse.
  - **paper** — light. Terminals get used in daylight, and every option here was
    previously dark, which made "change the theme" a choice between four
    variations on the same brightness.

  Textual's own themes are still offered alongside them.

### Changed

- The default theme is now **midnight** rather than tokyo-night.

### Fixed

- **`config set ui.theme <typo>` used to report success and change nothing.**
  The value was looked up in a table and, on a miss, the default was quietly
  left in place — which is indistinguishable from the setting not working. A
  theme name is validated now, and an unknown one is rejected with the list of
  real ones. This also means a theme this app defines itself can finally be set
  from the config file; the old table only knew Textual's.

## [0.2.62] — 2026-08-30

### Added

- **The right-hand panel now shows the show your cursor is on — with its
  poster.** It was a second list of upcoming episodes and nothing else, which
  left the home screen as three lists beside a fourth, with no focal point and
  not one image on it — in a client for a visual medium.

  It leads with the highlighted show: cover art, what the show is, how far
  through the episode you are, when the next one airs, a few lines of synopsis,
  and what pressing Enter will actually do. The schedule keeps the space
  underneath.

  The art renders as unicode block sextants, so it needs nothing but a
  truecolor terminal; where a real graphics protocol is available (Sixel, kitty,
  iTerm) it uses that instead and comes out sharper.

  Posters are fetched only for the row you *stop* on — holding an arrow key
  walks the cursor through a dozen rows a second, and a request per row would be
  the launch-time rate-limit storm again with a new trigger. Each is fetched at
  most once, including the ones that fail.

### Changed

- **Section headings are anchored.** A heading now runs a rule out to the edge
  of the rows beneath it and puts the count at the far end, so it reads as the
  lid of its section and the count is in the same place every time instead of
  floating wherever the name happens to stop.

## [0.2.61] — 2026-08-30

### Changed

- **The home screen has been redesigned.** It had become a wall of text: four
  sections set in the same weight on one flat background, with the loudest thing
  on screen — bright orange headings — carrying the least information.

  - **The rows sit on a plate now.** Depth comes from three tiers of background
    rather than from boxes, which would have cost two terminal rows per section
    to say what a shade of colour says for free. The stylesheet had been setting
    the screen itself to the *middle* tier, so there was nowhere left to go up
    and everything came out the same colour.
  - **Every section shares one column grid.** Each list used to size itself to
    its own titles, which put Continue Watching's episode column at 76 and
    Airing This Season's at 70, with Trending somewhere else again — three grids
    stacked down one screen, so there was no vertical line for the eye to
    follow.
  - **Titles lead and metadata recedes.** The episode number is set one step
    down from the title it belongs to, and "new episode" — the same three words
    repeated down eight consecutive rows — no longer competes with the names
    beside it.
  - **Headings are structure, not decoration.** They are set in the foreground
    colour; the accent is reserved for one thing only, which is where the
    keyboard is.
  - **The rail has a shape.** A single hairline was separating it from the rows,
    which read as a leftover strip rather than a panel. Its days are set apart
    from its episodes, and it grows with the terminal instead of stopping at 42
    columns.

- The resume bar's fill ends in a half-width tip. Whole cells gave a seven-cell
  bar seven positions, which cannot tell 18% from 25% — both rounded to one
  cell, so the one row on screen whose job is to say *how far in* drew the same
  bar for two different places in an episode.

### Fixed

- **Rows could be drawn wider than the widget holding them, losing their last
  column silently.** The width available to a row was computed from a constant
  that tried to mirror paddings living in the stylesheet, and the real figure is
  not even fixed — a list long enough to scroll gives up two columns to its
  scrollbar and a short one does not. When it was wrong the row overflowed its
  label, Textual wrapped the overflow onto a second line, and a one-line row
  height hid it: "new episode" rendered as "new". Rows are measured from the
  widget now, and cut to the narrowest list on the screen.

## [0.2.60] — 2026-08-30

### Changed

- **Continue Watching keeps only the episodes you can actually play.** The rows
  for shows you are caught up on — dimmed, unplayable, carrying nothing but a
  countdown to the next episode — were saying exactly what the Coming Up rail
  says, grouped by day and easier to read. Six of twenty rows were on screen
  twice at once. Dimming them was already an admission they are not actionable;
  now that something else says it better, they leave the list.

  They stay when the rail is not there to take them: below 120 columns there is
  no rail at all, and a show airing beyond the rail's week-long horizon never
  reaches it. In both cases the dimmed row is the only countdown on screen.

- **A wide terminal is spent instead of left empty.** On a 200-column window the
  rows stopped at 96 cells and the rail sat at a fixed 42, leaving 54 empty
  columns between two regions that were *both* ellipsizing titles — the list cut
  four of them, and the rail cut every single one at 27 characters.

  The rail grows with the terminal now, and takes the width the rows turn out
  not to need, so the leftover ends up at the edge as a margin instead of in the
  middle as a gutter. The rows' own measure cap no longer trims titles a wide
  terminal has room to print. The title column follows the bulk of a list's
  titles rather than its longest, so one very long name cannot push the episode
  column far to the right of where the short ones end.

  Measured at 200 columns: the gap between the two regions falls from 54 columns
  to 20, the rail's room for a title goes from 27 characters to 53, and one row
  is ellipsized where four were.

- My List sizes its rows to their contents too, like every list on the home
  screen.

### Fixed

- Rows were being measured against the width of the *terminal* while living in a
  column the rail had already shortened. On a 120-column terminal that laid out
  96-cell rows inside a 78-cell body — wider than the thing holding them.

## [0.2.59] — 2026-08-29

### Added

- **Episodes you already have are marked in the grid.** A small `⤓` beside the
  number, and "· on disk" on the detail line beneath — so you can see at a
  glance what is watchable with no network. It is asked of the playback service
  rather than the filesystem, so the mark and the thing that actually plays
  cannot disagree; a screen claiming an episode is available offline while
  playback goes to the network would be worse than not marking it at all.

  Being on disk is independent of having watched it, so it gets a slot of its
  own rather than sharing the state glyph — and the slot is a space when empty,
  so every cell stays the same width and the grid keeps its columns.

### Changed

- **The synopsis no longer runs to the full width of the terminal.** At 1fr it
  reached 112 columns on a 150-column window, well past the 45–75 characters a
  line of prose is comfortably read at. It is capped at 80 now — the rows beside
  it have always capped themselves at a measure for the same reason, and this
  was the one place that did not.

## [0.2.58] — 2026-08-29

### Changed

- **Episodes are a grid.** The detail screen listed one episode per line — 28
  stacked rows for Frieren on a 150-column terminal, and 1175 for ONE PIECE,
  which is not a list anyone can use. A list of numbers is the one thing that
  genuinely wants to tile, and tiling it turns 28 rows into three.

  Each cell is a state glyph and the number, right-aligned to a common width so
  9 and 1175 sit in the same grid without ragging the columns. The sentence that
  used to live in the row — the air countdown, "not on this source", the
  progress bar — moved to a line beneath the grid describing whichever episode
  the cursor is on. Nothing was dropped to make room.

- **The cursor moves like a grid.** Up and Down (and `j`/`k`) step a whole row;
  Left and Right step a single episode. It clamps at the edges rather than
  wrapping, which in a grid would throw the cursor corner to corner instead of
  moving it a step.

- **The facts line on the detail screen is spaced like the genres line below
  it** — `TV · Finished · 28 eps` rather than `TV  ·  Finished  ·  28 eps`. They
  read as one block and were set two different ways.

## [0.2.57] — 2026-08-29

### Fixed

- **The `?` cheat-sheet documents the keys the app actually has.** `j`, `k`, `g`
  and `G` were added in 0.2.55 and appeared nowhere — not in the footer (kept out
  deliberately, four motion entries would crowd out `q`, `/`, `l` and `?`) and not
  in the help either, so the only way to find them was to read the source. The
  sheet is now grouped into *Move* and *Act*, and a test refuses to let a bound
  key go undocumented again — or the reverse, a documented key that isn't bound.

### Changed

- **Italic is no longer used anywhere in the interface.** It is not one of the
  four text treatments the rest of the UI keeps to, and a fair number of
  terminals render it as reverse video or drop it silently. The two places that
  used it — an alternate title on the detail screen, and the search term in the
  no-matches notice — are dim instead.

## [0.2.56] — 2026-08-29

### Added

- **A "Coming Up" rail on wide terminals.** Rows cap themselves at a readable
  measure, so on a 190-column window the list stopped around column 96 and the
  right-hand half of the screen was empty. That space now shows the one thing the
  rows cannot: episodes of the shows you are watching that **have not aired yet**,
  grouped by the day they land, in local time, dimmed so they never compete with
  the list you actually act on.

  It appears at 120 columns and widens at 160 — below that the rows alone fill
  the window and a rail would be taking space from them, so a small terminal is
  exactly as it was.

  Built entirely from show data Continue Watching has already loaded: **it makes
  no requests of its own**, and it ticks with the same one-minute timer that
  updates the countdowns.

## [0.2.55] — 2026-08-29

### Fixed

- **The TUI opens with the keyboard on a list, not in the search box.** Arrow
  keys did nothing on launch and no row was selected. `on_mount` did try to focus
  a browse list, but at that point every list is still empty — focusing an empty
  one does not stick, and the rows arrive later from workers that clear and
  rebuild the list. The attempt sat in a bare `try/except`, so it failed
  silently and the comment above it described behaviour the app did not have.

  Focus is now taken once a section actually has rows, and settles on Continue
  Watching rather than whichever worker returned first — sections finished
  loading in a different order each launch, so the keyboard landed somewhere
  different every time. Once you move, or start typing a search, nothing touches
  focus again.

- **The selected row is visible again.** Textual marks it with `-highlight`, one
  dash; the stylesheet said `--highlight`, so the rule matched nothing and had
  never styled anything. A dead CSS selector raises no error and renders no
  complaint.

### Added

- **Vim motions in the TUI: `j` / `k` to move, `g` / `G` for top and bottom.**
  Bound on the screen rather than globally, so typing a title containing those
  letters into the search box still types them.

- **The focused list is now distinguishable from the others.** Each list keeps
  its own cursor so you do not lose your place moving between sections, but only
  the focused one gets the full-strength bar and an accent stripe down its left
  edge. The stripe is a shape, not just a colour, so the distinction survives a
  monochrome terminal.

## [0.2.54] — 2026-08-28

### Fixed

- **A sequel named by subtitle is no longer offered as a source for its
  prequel.** Season matching read the number out of a title, so
  "Attack on Titan Season 2" was correctly told apart from "Attack on Titan" —
  but "Attack on Titan: **Final Season**" was not, because it carries no number
  and read as season 1, exactly like the show it continues. The same held for
  "JoJo's Bizarre Adventure: Stone Ocean", "Demon Slayer: Entertainment District
  Arc" and "Made in Abyss: The Golden City of the Devouring Sun" — four of seven
  real cases checked.

  Since providers rank a sequel's near-identical title first, the wrong season
  could be picked automatically: you watched one season while your progress was
  written against another. This is the identity-spine failure described in
  §1.1 of the engineering standards, reached by a route the original fix did not
  cover.

  Titles that merely differ in *wording* — "Attack on Titan" against "Shingeki
  no Kyojin", or a "(Dub)" tag — are deliberately still accepted. Only a title
  whose words are a strict superset of the other's counts as a different entry,
  because rejecting the rest would throw away legitimate matches to fix a
  narrower problem.

## [0.2.53] — 2026-08-28

### Fixed

- **A search that matches nothing now says so.** Searching hides Continue
  Watching, This Season and Trending to make room for results, so a query
  AniList could not match left the whole screen blank under a "Results" heading
  — with no way to tell whether it was still loading, had broken, or simply had
  no answer. AniList's search is strict about word boundaries, so this was not a
  rare state. It now names what was searched for and suggests what to try.

- **`esc` closes a search.** It was bound app-wide to "go back", which on the
  home screen has nothing to pop and so did nothing at all — the only way out of
  a search was to select the box and delete it by hand.

## [0.2.52] — 2026-08-28

### Added

- **`anime cache info`** — how many entries are cached, how many have gone
  stale, what the file costs on disk, and how much of that is free space waiting
  to be reclaimed. "3 entries, 1.5 MB" looks broken until you can see that 1.4 MB
  of it is empty.

- **`anime cache prune`**, the new name for `cache purge`: drop the entries that
  have expired, and nothing you are still using. `cache purge` still works and
  points at the new name.

### Changed

- **`anime cache clear` says what it is about to throw away, and asks.** `clear`
  and `purge` are synonyms in English, and neither name said which one discarded
  data you were still using. Rather than swap their meanings — which would
  silently change what an existing `cache clear` does in someone's script — the
  safe operation got an unambiguous name and the destructive one now reports
  how many entries are still current before doing anything. `--yes` skips the
  prompt.

- **Clearing the cache gives the disk space back.** `DELETE` leaves the freed
  pages inside the SQLite file, and in WAL mode a `VACUUM` alone just moves them
  into `cache.db-wal`, so an emptied 1.5 MB cache stayed 1.5 MB — reporting
  "cleared" beside an unchanged file size. Pruning deliberately still does not
  do this: it also runs as housekeeping after ordinary cache writes, where a
  VACUUM would be absurd.

## [0.2.51] — 2026-08-27

### Fixed

- **`anime config set` no longer refuses a value that starts with `--`.**
  `anime config set player.args "--cache=yes"` failed with
  `No such option: --cache`, because the *value* was parsed as an option of
  anime-sh's own. `player.args` is the one setting whose values always begin
  with `--`, so the most likely use of the command was the broken one. The
  `anime config set -- player.args "..."` escape still works; it is simply no
  longer required.

### Changed

- **`anime downloads` now describes the disk, not just the database.** The
  download table is written when an episode is fetched and never revisited, so
  an episode you deleted to free space was still listed as `done` — exactly when
  you are trying to work out where your disk went. Each row now shows its file
  size, a deleted file reads `gone from disk` instead of `done`, and the listing
  ends with how many files are actually present and what they add up to.
  `--json` gains `on_disk` and `size_bytes`.

## [0.2.50] — 2026-08-27

### Fixed

- **Playback no longer stalls on a connection with bandwidth to spare.** Three
  causes, all on the path every anikoto episode takes:

  - **mpv was given no buffering settings at all**, so it ran on its default
    `--demuxer-readahead-secs=1`. One second of lookahead, for a stream arriving
    in multi-second segments, means any upstream hiccup is a visible stall.
    anime-sh now starts mpv with 20 s of readahead and a 120 s cache. Anything in
    `player.args` is still applied afterwards and still wins.

  - **The de-obfuscating proxy downloaded each segment whole before sending a
    single byte.** Every anikoto segment arrives PNG-disguised and has to pass
    through it, so this added a full segment's download to every segment's
    latency. Stripping the decoy header only needs the first ~96 KB, so the rest
    is now relayed as it arrives. A response the proxy cannot frame — no
    `Content-Length` — still falls back to the old buffered path rather than
    guessing a length.

  - **The proxy spoke HTTP/1.0**, which closes the socket after every response,
    so mpv paid a fresh TCP handshake for every segment of the episode. It is
    HTTP/1.1 with keep-alive now.

## [0.2.49] — 2026-08-26

### Fixed

- **`doctor` and `providers ls` no longer report a provider you switched off as
  though it were in use.** Both read the installed plugins and ignored
  `providers.disabled` in your config, so with `disabled = ["anizone"]` doctor
  printed `providers: anizone, anikoto` — naming a provider that nothing would
  ever call. That is the exact question `doctor` exists to answer for a bug
  report, and it answered it wrongly.

  Disabled plugins are still *listed*, because hiding them turns "why is anizone
  never used?" into a mystery, but they are now marked as disabled.

- **`doctor` no longer reports a healthy install when nothing can play.** With
  every provider disabled or none installed, it printed "anime-sh core looks
  healthy" and exited 0. Providers and resolvers are now critical checks: no
  active provider means no episode can ever be found, which is precisely the
  situation the command is for.

### Added

- **`anime providers enable <name>` and `anime providers disable <name>`.**
  Switching a provider off previously meant restating the whole list by hand
  (`anime config set providers.disabled "a,b"`), where a slip silently disables
  one you meant to keep. The name is checked against what is actually installed,
  so a typo is refused rather than written to the config to do nothing for ever,
  and disabling your last provider is refused outright.

### Changed

- **Commands only build what they use.** Every command constructed the entire
  object graph first — an HTTP client, a plugin scan, an mpv lookup, an AniList
  tracker — so `anime continue`, which reads two SQLite tables, paid for all of
  it. Measured by modules loaded, on a fixed machine:

  | | before | after |
  |---|---|---|
  | `continue`, `stats`, `history` | 588 | 335 |
  | `downloads` | 588 | 341 |
  | `search`, `trending` | 588 | 469 |
  | `play` | 588 | 580 |

  `play` is unchanged on purpose: it genuinely needs all of it. `httpx` is no
  longer imported at all for the library and download-listing commands.

## [0.2.48] — 2026-08-26

### Added

- **Offline playback actually works offline now.** 0.2.47 let a downloaded
  episode play from disk without touching a provider — but naming the show
  still went to AniList, so an episode sitting on your drive was unplayable on
  a train purely because nobody could look its title up.

  When AniList cannot be reached, `anime play` falls back to the shows already
  saved on this machine. That is exactly the right set: every show you have
  played or downloaded is in there, which is the same set that could have a
  file waiting.

  ```
  AniList is unreachable (transport error: All connection attempts failed)
  Using your local library: BOCCHI THE ROCK!
  ▶ BOCCHI THE ROCK! — Episode 1 (sub)
  Playing your download — no provider needed.
  ```

  Verified with HTTP and HTTPS pointed at a dead port, against a real library
  and a real download, with the resume position preserved.

  A title you have never touched still reports the real network error rather
  than a vague "no anime found" — the fallback looks on your machine first, it
  does not swallow the outage.

## [0.2.47] — 2026-08-26

### Added

- **Episodes you have downloaded now play from disk.** Downloads were
  write-only: you could fetch an episode and anime-sh would still stream it
  from the internet the next time you asked for it — slower, dependent on a CDN
  that may since have died, and impossible without a connection.

  `anime play` now prefers a copy you already have. No provider fan-out, no
  resolver, no network: it says *"Playing your download — no provider needed"*
  and starts. Verified with HTTP and HTTPS pointed at a dead port — it plays.
  (The title lookup still reads AniList, so a show whose metadata was never
  cached will not resolve offline; anything you have played before will.)

  Progress, resume position, intro skipping, auto-next and AniList sync all
  behave exactly as they do when streaming, because the local file is
  introduced as an ordinary stream candidate that simply happens to be first.
  Watch history records it as `downloads` rather than crediting whichever
  provider originally fetched it.

  Files count whether or not anime-sh has a record of them. `anime download`
  skips an episode it finds on disk without writing a database row, and
  anything downloaded before this release has no row either, so a lookup keyed
  only on the downloads table would have missed nearly every file anyone
  actually has.

- **`anime play --stream`** fetches from a provider even when a local copy
  exists — for when the file on disk is the suspect. `playback.prefer_downloads`
  in the config turns the whole behaviour off.

## [0.2.46] — 2026-08-26

### Changed

- **The CLI starts in a third of the time.** `anime version` took ~665 ms
  because `cli/main.py` imported the container, the config schema, `asyncio`
  and `importlib.metadata` at module level — the entire application constructed
  before it could print one line. A command that prints a version string, or
  the shell asking for tab-completions, paid for httpx and pydantic every time.

  | | before | after |
  |---|---|---|
  | `anime version` | 665 ms | **245 ms** |
  | `anime --help` | ~700 ms | **303 ms** |

  Commands that do real work import what they need when they need it, so they
  are no slower — the cost moved rather than grew. What remains at startup is
  typer and rich, which having a CLI at all costs.

## [0.2.45] — 2026-08-26

### Fixed

- **One rate limit no longer disables fuzzy search for the rest of the session.**
  Typing `fri` for *Frieren* or `onepiece` for *One Piece* matches against a
  local popularity index, built on first need from ten AniList catalog pages
  fetched at once. AniList rate-limits below ten concurrent requests, so a
  failure there was the normal outcome, not an exceptional one — and two
  separate pieces of code treated it as permanent:

  - one failed page threw away the nine that had succeeded, discarding 450
    usable titles because the tenth was refused;
  - the caller then stored that failure as *"there is no index"*, and the
    fast-path check returned it unconditionally ever after, so no retry was
    ever attempted.

  Together, a single bad minute silently switched off fuzzy search until the app
  was restarted, with nothing shown to say so. Pages that arrive are now kept
  (they are popularity-ordered, so what survives is the part that matters most),
  a partial catalog is used for the session without being cached for the day,
  and a failed build is retried rather than remembered as an answer.

- **Importing the domain layer no longer builds the entire CLI.** `anime_sh`'s
  package `__init__` imported the CLI eagerly, and that module runs on any
  access to the package — so reading a dataclass out of `anime_sh.domain.models`
  loaded typer, pydantic, rich and httpx: 531 modules and 672 ms. It is 85
  modules and 62 ms now. `import-linter` could not catch this, because the
  declared import lived in `__init__.py` rather than in `domain/`, so all three
  architecture contracts passed while the runtime disagreed. A test now asserts
  the layering in a subprocess, where `sys.modules` is still honest.

  This does not speed up `anime <command>`, which loads the CLI either way;
  startup cost there is still open.

## [0.2.44] — 2026-08-26

### Changed

- **The home screen is a grid.** Rows used to be a title glued to its metadata
  with two spaces, so where "which episode am I on" appeared depended entirely
  on how long the title was. With titles running from "BLACK TORCH" to "Rich
  Girl Caretaker: I'm Secretly the Caregiver of the Most Popular Girl in This
  Rich Kid School", the answer landed in a different column on every line and
  finding it meant reading each row to its end.

  Every row now has fixed columns — state, title, episode, status — so the eye
  travels down one column instead of across forty lines:

  ```
  ▸  The King's Avatar        Ep 2       ━━━━━──  68%
  ●  The Ogre's Bride         Ep 8/12    new episode
  ○  Slime Season 4           Ep 20      in 4d 0h
  ```

  Widths come from the terminal, not from constants: the layout drops its least
  load-bearing column rather than wrapping in a narrow shell, and caps its
  measure rather than sprawling across a 200-column one. Titles are measured in
  terminal cells, so a Japanese title stays aligned with everything else.

- **Continue Watching is ordered by what you can act on.** The episode you are
  part-way through leads, then episodes waiting unwatched, then shows you are
  caught up on — dimmed, at the bottom. A half-watched episode previously sat
  below three shows that merely had a new episode out.

- **State reads as shape before it reads as words.** `▸` resume, `●` an episode
  waiting, `○` caught up and nothing to do.

### Fixed

- **Launching no longer rate-limits itself.** The home screen fired one AniList
  query per Continue-Watching row — twenty at once — on top of seasonal,
  trending and the AniList sync. AniList rate-limits well below that, so a
  normal launch earned a 429, and because the limiter is shared the next thing
  you typed failed too: *"Search failed: AniList is rate-limiting requests: rate
  limited — try again in about 41s"*, twice, stacked over the list.

  Almost none of those requests could return anything new. A show that has
  finished airing has no schedule left to change, and a show whose next episode
  is still in the future already has everything the row needs — the countdown
  ticks locally. Only rows whose next episode has aired since they were cached
  are refreshed, a few at a time. A real library that previously made twenty
  requests on launch now makes **none**.

- **A repeated error no longer stacks a second toast** over the rows behind it.

- **`anime` no longer says the same thing twice** in a rate-limit message. It
  read "AniList is rate-limiting requests: rate limited — try again in about
  41s".

- **A show you are already watching no longer appears twice.** Four titles were
  listed in both Continue Watching and Airing This Season, with different
  metadata in each, which read as two different shows.

- **Section counts are real counts.** Both headers read "20" because both had
  simply hit their fetch limit — a number that looked like data.

## [0.2.43] — 2026-08-24

### Fixed

- **A mistyped command is no longer searched for as if it were a show.**
  `anime <anything>` is sugar for `anime play <anything>`, which is the point of
  the tool — but it also meant that anything anime-sh did not recognise became a
  search. `anime plugins` went off to resolve a stream for a show called
  "plugins"; `anime serach frieren` searched for a show called "serach". You got
  provider fan-out and a "nothing playable" error instead of "no such command".

  anime-sh now recognises two kinds of near-miss and says so instead:

  - **Words that name a real concept here but are not commands** — `plugins`,
    `server`, `update`, `install`, `help`, `watch`. These are guesses rather
    than typos and are listed explicitly, because `plugins` is no closer to a
    real command name than an actual anime title is.
  - **Typos of real commands** — `serach` → `search`, `donwload` → `download`,
    `provider` → `providers`.

  Every message names what to run instead, and says how to force the search
  anyway (`anime play "plugins"`) in case you really did mean a show by that
  name.

  The threshold for "that's a typo" was chosen by measurement, not by feel:
  one-word anime titles reach at most 0.67 similarity against the command list
  (`bleach` against `search`), while real typos start around 0.80. A test pins
  that gap, so lowering the threshold to catch one more typo fails the build
  rather than quietly making `anime bleach` stop playing Bleach.

## [0.2.42] — 2026-08-24

### Fixed

- **A download that lost part of the episode was recorded as complete.** When a
  host drops an HLS segment mid-transfer, ffmpeg retries it, gives up, skips it
  and carries on to the end. It reports that at *warning* level and leaves the
  exit code at 0 — and anime-sh ran ffmpeg at `-loglevel error`, so nothing was
  printed at all. The only success criterion was the exit code, so a file
  missing a third of its runtime went into your downloads folder marked
  **done**. Reproduced by removing one segment of a three-segment playlist:
  exit 0, no output, 4.04 seconds of video where 6.06 were expected.

  anime-sh now asks ffmpeg for warnings, treats a skipped segment as a failed
  download, and deletes the partial file instead of leaving it to be mistaken
  for a good one. A partial episode is worse than a failed one — a failure
  retries, whereas a file sitting in the folder marked done is trusted, watched
  halfway, and only then discovered to be truncated.

  Downloads are also verified with `ffprobe` before being reported as finished:
  a file with no playable stream, or zero duration, is discarded with an error
  saying the host most likely returned an error page instead of the stream.

  A file is only ever deleted on a *positive* finding of damage. If `ffprobe`
  itself cannot be run — missing, broken, or too slow to answer — that is a
  verdict about `ffprobe`, not about your download, and the file is kept. The
  first version of this check did not draw that line, and a verified-good file
  was destroyed in testing by a prober that merely misbehaved.

## [0.2.41] — 2026-08-24

### Fixed

- **Every project link on the PyPI page was a 404.** `[project.urls]` pointed at
  `github.com/animesh/anime-sh` — the wrong account — and the docs link added a
  `main` branch that does not exist. Homepage, Repository, Issues and
  Documentation now resolve, and a Changelog link was added beside them.
- **CI had never run on a push to the default branch.** The `ci` workflow
  triggered on `push: branches: [main]` while the default branch is `master`, so
  every green run in this repository's history came from a pull request. A
  branch protection rule built on that would have been guarding nothing.
- **Releases are now published to GitHub, not only to PyPI.** PyPI had moved
  from 0.2.1 to 0.2.40 while the repository's Releases page still showed 0.2.1;
  the release workflow uploaded the wheel and stopped. It now cuts the matching
  GitHub Release with the notes taken verbatim from this file, and attaches the
  built sdist and wheel.

### Added

- **A packaging job in CI.** It builds the wheel, installs it into a clean venv,
  runs the console script, and loads every declared provider and resolver entry
  point. Tests run from the source tree and structurally cannot catch a module
  missing from the wheel or a broken entry point.
- **Release-tag guards.** A tag whose version disagrees with `pyproject.toml`,
  or that has no section in this changelog, now fails the release before
  anything is uploaded rather than after.
- **Python 3.13 in the test matrix.** It was advertised in the trove classifiers
  and never tested.
- **`scripts/changelog_section.py`** — extracts one version's notes from this
  file, so the tag, the changelog and the release page cannot drift apart.
  It writes UTF-8 regardless of what the console claims to be: this changelog
  describes provider request flows with real `→` arrows, and Python piped on
  Windows picks cp1252 and dies encoding them — which made the first run report
  "no section" for the nine versions that contain one. A release backfill
  driven by that output would have silently skipped exactly the versions whose
  notes are worth reading.
- **Issue and pull request templates**, a `SECURITY.md` with the actual threat
  boundary (provider HTML, subprocess arguments, generated filenames, the
  loopback proxy, the AniList token), a `CODE_OF_CONDUCT.md`, `CODEOWNERS`, and
  a monthly Dependabot schedule for actions and dependencies.

## [0.2.40] — 2026-08-01

### Fixed

- **Downloads of two long-titled seasons no longer overwrite each other.** The
  length cap added in 0.2.37 truncated titles from the end — which is exactly
  where the season marker lives — so "…Rich Kid School" and
  "…Rich Kid School Season 2" produced the same folder *and* file name, and
  downloading one silently replaced the other's episodes. Truncated names now
  carry a short digest of the full title, so distinct shows stay distinct.
  Titles short enough to keep whole are unchanged.

### Changed

- Corrected the search module's documentation, which still claimed results were
  returned in AniList's order "with no reordering". They have been re-ranked
  locally since 0.2.34.

## [0.2.39] — 2026-08-01

### Removed

- **The `cryptography` dependency.** It existed for AllAnime's source
  decryption, and AllAnime was removed in July — so every install has been
  pulling a large native package that nothing imports. Verified: a clean
  install no longer contains it, and both providers still work (anizone's TLS
  impersonation comes from `curl-cffi`, which stays).
- **The `discord` extra.** It installed `pypresence` for a Rich Presence
  feature that was never implemented, so `pip install anime-sh[discord]` cost
  you a dependency and gave you nothing. Also dropped from `[all]`.

### Added

- **`CONTRIBUTING.md`** — the enforced architecture rules, the identity-spine
  invariant, and what a provider or resolver has to satisfy.

## [0.2.38] — 2026-08-01

### Changed

- **The command reference now lists every command.** `calendar`, `random`,
  `seasonal`, `sources` and `unmark` shipped undocumented — findable only
  through `--help`, and invisible on the PyPI page.

## [0.2.37] — 2026-08-01

### Fixed

- **The metadata cache prunes itself.** Expired entries were only dropped when
  that exact key was read again, and a cache keyed by search query is mostly
  keys nobody types twice — a real install was found at 55 rows of which 53 were
  already expired. Nothing swept them except the manual `anime cache purge`.
  Writes now sweep on a fixed cadence.
- **Download names are safe on every platform.** Titles become a folder *and* a
  file name, and three gaps remained: Windows refuses reserved device names
  (`CON`, `NUL`, `COM1`…), a leading dash makes the path look like a flag to any
  tool receiving it, and long light-novel titles push the path toward Windows'
  260-character limit — a 96-character title already reaches 229 with the
  default folder, so a deeper `downloads.dir` tips it over mid-download.

## [0.2.36] — 2026-07-31

### Fixed

- **Obscure exact-title matches no longer bury the show you meant.** A 89-view
  short whose romaji title is literally "JoJo" outranked JoJo's Bizarre
  Adventure (470,000 views), because an exact title beat a prefix match no
  matter what. Ranking is now a blend — match strength, exactness and
  popularity all bounded — so a huge popularity gap can overcome a small
  exactness edge, while "Nisekoi:" still beats the more popular "Nisekoi".
- **Synonym matches rank below real titles.** AniList synonyms are
  crowd-sourced aliases, and treating them as equal to a show's own name is what
  let those obscure entries score a perfect match.

## [0.2.35] — 2026-07-31

### Fixed

- **A UTF-8 BOM no longer breaks your config.** Notepad writes one by default on
  Windows, so editing `config.toml` there made the app refuse to start with
  "could not read config".
- **`providers.parallel` must be at least 1.** A zero or negative value sliced
  the provider list down to nothing, so every playback attempt silently found no
  sources at all.
- **ffmpeg failures report a sane exit code.** Windows reports a negative status
  as 32-bit unsigned, so an ordinary failure read as "ffmpeg exited 4294967291".

- **One rate limit no longer poisons the whole session.** After a 429, every
  later request failed too — and each rejected request still spends the server's
  quota, so retrying through a limit is what keeps you inside it. The client now
  remembers the back-off window and fails fast and locally until it passes,
  telling you roughly how long is left.
- **Sequels written with Unicode roman numerals were read as season 1.** AniList
  titles some sequels "… Academy Ⅱ" (U+2162, not the letters I-I), which an
  ASCII pattern can't see — so such a sequel could still be offered as a source
  for its own prequel. Titles are NFKC-folded before parsing.
- **Fullwidth queries matched nothing.** Normalisation stripped every non-ASCII
  character, so "ＮＡＲＵＴＯ" folded away to an empty query.
- **An exact title now outranks a more popular near-match.** "Nisekoi:" and
  "Nisekoi" (and "Kaguya-sama: Love is War?" / "…War") differ only by
  punctuation, which folding erases, so the more popular season won whichever
  one you typed. Validated across 500 real titles: every show now ranks first
  for its own title (was 496/500).

## [0.2.34] — 2026-07-31

### Fixed

- **Search results are ranked, not just passed through.** When AniList returned
  anything at all, its ordering was used as-is — so "Your Name" put a soft-drink
  commercial above the film, and "JoJo" put a one-off short above the series.
  Results are now scored against what you typed, with popularity breaking ties.
  No extra requests: it re-orders rows already fetched.
- **A rate limit no longer freezes the app.** 0.2.28 taught the client to honour
  `Retry-After`, and AniList's is 60 seconds — so a search could sit silent for
  a full minute (measured: 61s). Interactive requests now give up after 5s and
  say "AniList is rate-limiting requests right now — wait a moment and try
  again"; batch work like `sync push` still waits out the window.
- **A malformed record no longer loses the whole search.** AniList occasionally
  returns a partial media row; reading its id raised a bare `KeyError` out of
  the entire call. Bad rows are skipped and the good results come back.
- **`config set` rejects values it doesn't understand.** `playback.quality` and
  `playback.audio` are plain strings in the schema, so a typo saved happily and
  then silently played at the wrong quality (an unknown target falls back to
  1080p). Loading an existing config stays lenient.

## [0.2.33] — 2026-07-31

### Fixed

- **Auto-play picks the right season too.** 0.2.32 tied the *source picker* to
  the season you opened, but playing without choosing a source by hand went
  through a separate path that still took whatever the provider ranked first —
  and a sequel's title is nearly identical to its prequel's, so that was
  regularly the wrong season. Both paths now agree.

## [0.2.32] — 2026-07-31

### Fixed

- **A sequel is no longer offered as a source for its prequel.** Provider
  searches return neighbouring seasons too, and nothing filtered them out — so
  opening season 1 listed season 2's entry as a source for it. Picking that (the
  season you were actually watching) played season 2's episodes while progress
  was recorded against season 1's AniList id. Everything downstream followed from
  that: the wrong show sat in Continue Watching, its episode list showed
  "4/12 available", and the remaining episodes looked unreleased. Sources are
  now matched to the season of the show you opened.

### Removed

- **The year badge in Continue Watching.** It was papering over the mis-matching
  above; with sources tied to the right season it is just noise.

## [0.2.31] — 2026-07-31

### Fixed

- **A source that stops early no longer looks like an unaired show.** Opening a
  12-episode season on a source that only carries 4 showed the rest as
  "not aired yet" — on a season that finished airing in 2025. Those episodes had
  aired; the chosen source just didn't have them. They now say
  "not on this source — press Esc to switch", and an episode that genuinely
  hasn't aired still shows its countdown.
- **The screen no longer offers an episode the source hasn't got.** The resume
  pin from Continue Watching skipped the availability check, so the call to
  action read "Play Episode 5 · up next" (with the cursor parked on it) while
  the list below marked episode 5 unavailable — pressing Enter could only fail.
- **Running out of episodes on a source now says so**, instead of leaving the
  action line blank, and points at Esc to pick another source.

## [0.2.30] — 2026-07-31

### Changed

- **Continue Watching says how many episodes a show has.** A finished season you
  are partway through now reads `up next · Ep 5 of 12`. On its own, `up next ·
  Ep 5` looks identical to an airing show's awaited next episode — which is how
  a 2025 season sitting above its 2026 sequel gets mistaken for a release that
  hasn't happened yet.
- **The year badge is parenthesised** — `From Old Country Bumpkin to Master
  Swordsman (2025)`. Bare, it read as part of the title.

## [0.2.29] — 2026-07-31

### Fixed

- **Errors and Ctrl-C no longer print a traceback.** The CLI called into its
  command framework unguarded, so a bad config file surfaced as a Python stack
  trace and pressing Ctrl-C during a search or download looked like a crash.
  Known failures now print their message (exit 2) and an interrupt exits quietly
  (exit 130).

## [0.2.28] — 2026-07-31

### Fixed

- **A background failure no longer takes the whole app down.** Continue
  Watching, the episode list, the watched-marks refresh and cover loading all
  ran unguarded in their workers, so a momentarily busy database or a provider
  hiccup raised straight out and crashed the TUI with a traceback — this is what
  killed the app on launch when the database was locked. Each now degrades to a
  message (or silently, for decoration) and leaves the rest usable.
- **Providers and resolvers are closed on shutdown.** Six of them build their own
  HTTP client and nothing ever closed them, so every run leaked those
  connections. The ports already declared `aclose()`; the implementations were
  missing and the container never called them.
- **Auto-next stops at the last aired episode.** `episode_count` is AniList's
  *planned* total, so for a currently-airing show it runs ahead of what has been
  released. Finishing the newest episode rolled straight into one that doesn't
  exist yet, then failed to find a stream for it.
- **Being rate-limited no longer fails the request outright.** A 429 fell
  through to the generic "4xx → give up" path with no retry, so brisk browsing
  or a large `anime sync push` walked straight into a hard failure against
  AniList's per-minute cap. 429s are retried now, waiting the server's own
  `Retry-After` when it sends one.
- **A rejected row no longer aborts `sync push`.** One bad media id (or a rate
  limit that outlasted its retries) ended the whole run and lost every row still
  queued behind it. Failures are counted as skipped and the push continues.
- **Abandoning a download no longer leaves ffmpeg running.** Cancelling a
  download (quitting, Ctrl-C) left the ffmpeg child alive and still writing to
  the destination file after anime-sh had exited. The child is now killed with
  its parent.
- **Quitting any way other than `q` now shuts down cleanly.** Ctrl-C, a crash or
  the terminal going away skipped the container's shutdown entirely, leaking
  clients and leaving the database without a clean close. Shutdown is idempotent
  and now runs from the TUI's own exit path.

## [0.2.27] — 2026-07-30

### Fixed

- **"Couldn't load this season / trending: database is locked".** Opening a
  database was a check-then-act race across an await: the home screen fans out
  around twenty metadata fetches at once, every one of them found no connection
  yet, and each opened its own. Those extra connections then fought over
  SQLite's single writer lock — so a background AniList sync writing ~70 rows
  made whatever else was loading fail outright. First-connect is serialized now,
  so there is exactly one connection per database.

  The same race is the likeliest source of the repeated database corruption:
  the surplus connections were never closed by ``close()``, leaving the file
  open while a recovery could be renaming and replacing it underneath them.
- **Brief write contention no longer fails a read.** Connections now set
  ``busy_timeout``, so a query waits out a busy writer instead of erroring.

## [0.2.26] — 2026-07-30

### Fixed

- **Seasons of the same show can be told apart.** Two entries reading
  "…Master Swordsman" and "…Master Swordsman II" sat next to each other in
  Continue Watching with nothing to distinguish them, so it was easy to open —
  and track progress against — last year's season instead of the one currently
  airing. Rows whose titles overlap now carry their year.
- **A show you're caught up on no longer offers an unaired episode.** The
  airing schedule wasn't stored locally, so a Continue Watching row painted from
  the cache had no idea when the next episode lands and said "up next · Ep N"
  until a live AniList fetch corrected it — and stayed wrong offline or when
  that fetch failed. The schedule is cached now (migration 0002), so the first
  paint shows the real countdown.

### Changed

- When a database is damaged beyond repair, the log now names the backup file
  holding your previous library, instead of only saying a backup was kept.

## [0.2.25] — 2026-07-30

### Fixed

- **Database recovery no longer discards your most recent watches.** When the
  local database is damaged (it can happen on Windows when another process
  touches the file mid-write), the self-heal rebuilds it from what's still
  readable. It used to abandon a whole table the moment a scan hit a corrupt
  page — and since the newest rows sit at the end of the table, that quietly
  reverted recent watch history and progress. The salvage now walks each table
  by row id and skips only the damaged rows, keeping everything that follows —
  so a bad page early in the file can't cost you the history after it.
- **A transient lock is no longer mistaken for corruption.** The integrity probe
  only triggers the (destructive) rebuild on genuine "malformed"/"not a
  database" errors now, not on a passing "database is locked" hiccup.

## [0.2.24] — 2026-07-30

### Fixed

- **Episode list no longer doubles after a series auto-completes.** Finishing a
  season fired several workers that re-rendered the episode list at the same
  time; their clear+append interleaved and the list showed every episode twice.
  Rendering is now serialized so only one rebuild runs at a time.

## [0.2.23] — 2026-07-30

### Fixed

- **The AniList sync no longer demotes shows you just watched here.** Continue
  Watching now orders by your local play history — which the sync never touches —
  so a show you watched on this device stays on top, instead of the sync bumping
  other shows above it by their AniList timestamps. (A missing AniList updatedAt
  also no longer gets stamped "now", which was inflating recency every sync.)

## [0.2.22] — 2026-07-30

### Fixed

- **Continue Watching refreshes when you return to Home.** After watching a show
  and pressing Esc, the list kept showing the state from launch — it only loaded
  once, on startup. It now rebuilds when you come back from a show, so what you
  just watched moves to the top and reflects your latest progress.

## [0.2.21] — 2026-07-30

### Fixed

- **App failed to launch with "database is locked" (regression in 0.2.20).** The
  new corruption self-heal opened a second connection to probe the database
  right before the main one, and on Windows that probe held the WAL lock long
  enough to break the real connection. The integrity check now runs on the main
  connection itself — no second connection, no lock.

## [0.2.20] — 2026-07-30

### Fixed

- **A corrupt database now self-heals instead of silently freezing the app.** If
  the SQLite file is damaged (a bad index from a crash/AV/disk hiccup), writes
  quietly fail on the bad pages and nothing updates — progress, Continue
  Watching, everything looks stuck. On launch the app now integrity-checks the
  DB and, if corrupt, salvages the rows into a rebuilt file (keeping the original
  as a `.corrupt-*` backup), so it recovers on its own.

## [0.2.19] — 2026-07-30

### Fixed

- **Continue Watching stays ordered by what you most recently watched.** The
  AniList pull stamped each show with the entry's (often older) updatedAt,
  overwriting the fresh timestamp from a show you just watched here and sinking
  it down the list. Progress recency now never moves backward, so the last thing
  you watched stays at the top.

## [0.2.18] — 2026-07-30

### Fixed

- **The cursor and "play next" line now advance after you finish an episode.**
  Opening a show from Continue Watching pinned the cursor to the episode you
  came to resume — and it stayed pinned there even after you finished it. The
  pin now drops once that episode is watched, so the highlight rolls on to the
  next one live.

## [0.2.17] — 2026-07-29

### Fixed

- **Watched ✓ marks now update live during auto-next.** Finishing an episode
  while the next one auto-plays kept the list frozen until the whole run ended
  (you had to leave and re-open the screen). The detail screen now refreshes its
  marks on each playback event, so a completed episode ticks over immediately.

## [0.2.16] — 2026-07-29

### Fixed

- **Watched ticks now update the moment you finish an episode.** mpv plays in
  its own window while the app idles in the background, so the refreshed marks
  never got painted until you left and re-opened the screen; the detail screen
  now forces a repaint when playback returns.
- **Cover art no longer blinks.** The resize handler was re-mounting the image
  and forcing a full repaint on every stray event; it now re-mounts only on a
  real size change, which also fixes covers that intermittently failed to show.

## [0.2.15] — 2026-07-29

### Added

- **A clear message when mpv isn't installed.** Playing an episode without the
  player used to fail with a cryptic error; it now says exactly what to install
  (scoop/brew/apt) and to run `anime doctor` — the most common first-run wall.

## [0.2.14] — 2026-07-29

### Added

- **A clear "what to do next" line on the detail screen** — "▶ Resume Episode 7 · 26%" / "▶ Start Episode 1" / "▶ Play Episode N" above the list, so the primary action is obvious.
- **Counts on the home sections** — "Continue Watching  14", "Trending  20".

### Fixed

- **The "needs extra deps" hint showed the wrong command.** Rich markup ate the
  `[tui]`, so it read `pip install anime-sh` (no extra) — the exact trap. It now
  shows the correct `anime-sh[tui]` install (uv and pip).

## [0.2.13] — 2026-07-29

### Changed

- **Slimmer progress bars.** The bars used solid block glyphs that read chunky;
  they now use thin horizontal rules (heavy = filled, light = track) for a sleek
  line instead of a thick block.

## [0.2.12] — 2026-07-29

### Fixed

- **Cover art no longer smears when you resize/maximize the window.** A Sixel
  bitmap doesn't reflow on its own, so resizing left stale pixels and a broken
  layout; the detail screen now re-mounts the cover and repaints on resize.
- **Narrower overall-progress bar** on the detail screen — it was too wide.

## [0.2.11] — 2026-07-29

### Added

- **Crisp cover art via graphics protocols.** On a terminal that supports Sixel
  (Windows Terminal ≥ 1.22), kitty, or iTerm2, the detail-screen poster now
  renders as a true bitmap instead of unicode blocks. Falls back to the block
  render everywhere else; set `ANIME_SH_NO_GRAPHICS=1` to force the fallback.

### Changed

- **Slimmer Continue Watching bars.** The little progress bars were too wide;
  trimmed so they sit neatly after the "Ep N · %".

## [0.2.10] — 2026-07-29

### Added

- **Mini progress bars in Continue Watching.** A show you're partway through now
  shows a little bar next to its "Ep 7 · 26%", matching the detail screen.
- **Loading spinners** on the This-Season and Trending sections, so the home
  screen shows it's working instead of looking empty while they fetch.

## [0.2.9] — 2026-07-29

### Changed

- **Continue Watching appears instantly.** It used to sit blank on launch while
  a dozen metadata lookups ran; now it paints from the local cache immediately
  and fills in airing countdowns in the background.
- **Smaller cover art.** The poster on the detail screen no longer dominates the
  view — it's a tidy accent beside the metadata (and reads a touch sharper).
- **Richer progress line.** The detail bar now shows episodes left and a rough
  time-to-finish, e.g. `6/12 · 50% · 6 left · ~2h`.

## [0.2.8] — 2026-07-29

### Fixed

- **AniList sync now marks every episode you've watched.** Pulling your list
  recorded only a single "up to episode N" row, so a show you'd watched 6
  episodes of elsewhere showed no ✓ marks at all. Watching is linear, so the
  furthest finished episode now implies every earlier one is watched — episodes
  1–N light up ✓, while a half-watched later episode keeps its own progress.

### Added

- **Progress bars on the detail screen.** An overall "watched X/Y · %" bar under
  the header, and per-episode mini-bars for anything in progress. Episodes now
  read at a glance: ✓ watched, ▸ in-progress (with bar), ▶ up-next, ○ unwatched.

## [0.2.7] — 2026-07-29

### Added

- **Cross-device progress.** When an AniList account is linked, the home screen
  pulls your list in the background on launch, so episodes watched on your phone
  or the web now show up in Continue Watching automatically.

### Changed

- **Sharper cover art again.** Covers now render with 2×3-pixel *sextant* cells
  (50% more vertical detail than 0.2.6's 2×2 quadrants), so posters read cleaner.
  A truecolor terminal is all that's needed; see the README for the even-sharper
  Sixel option.

### Removed

- **The AllAnime provider.** Its streams came from third-party embed hosts that
  were frequently geo/ISP-blocked, and its source crypto rotated every few days —
  an unsustainable upkeep for a source that rarely played. anikoto + anizone
  cover the same catalog.

## [0.2.6] — 2026-07-28

### Changed

- **Much sharper cover art.** 0.2.5's half-block render was only one pixel wide
  per character — coarse and blurry. Covers now use 2×2-pixel quadrant cells
  (double the horizontal detail) coloured by the *least-error* two-colour split
  of each cell, so edges stay crisp and smooth areas stay smooth instead of
  muddy. Rendered larger, too. Posters are now clearly legible.

## [0.2.5] — 2026-07-28

### Fixed

- **The detail screen refreshes after you watch.** Finishing an episode now
  updates its ✓ in place — no more leaving and re-opening the show to see what
  you've watched.
- **Every show renders full detail.** A show opened from Continue Watching or
  favorites used to show a sparse card (often no description, no airing info, no
  studio/score) because it rendered a cached row. The detail screen now
  re-fetches the show fresh on open, so the synopsis, schedule, studio and score
  are always there.

### Changed

- **Sharper cover art.** Covers now render as truecolor half-blocks — every
  pixel keeps its own colour instead of being averaged into muddy 2-colour
  blocks — at higher resolution. Much more legible posters.
- **Unreleased episodes show a countdown.** Instead of a flat "not available
  yet", an episode that hasn't aired shows when it will (`airs in 4d 3h`),
  projected weekly from the known schedule.
- Detail header polish: the alternate (romaji) title, cleaner genre line, and a
  longer synopsis.

## [0.2.4] — 2026-07-28

### Fixed

- **Continue Watching now keeps shows you're between episodes on.** It used to
  list a show only while an episode was *half-watched* — so the moment you
  finished the latest released episode, the show vanished until you started the
  next one. Shows you've caught up on (waiting for the next episode) disappeared
  entirely. Now a show stays in Continue Watching from when you start it until
  you've actually finished the whole series.

### Changed

- Continue Watching rows now describe where you are: **resume** a half-watched
  episode (`Ep 4 · 50%`), **up next** when the next episode is already out
  (`up next · Ep 6`), or **caught up** — greyed, with a countdown — when you're
  waiting on a still-airing show (`caught up · Ep 6 in 2d 3h`). Watchable shows
  sort above the ones you're waiting on; fully-finished series drop off.

## [0.2.3] — 2026-07-28

### Fixed

- **Clearing the search box no longer flashes stale results.** Emptying the
  field (backspace / select-all-delete) now cancels any search still in flight
  and drops late-arriving results for a query you've already cleared, instead of
  slamming random matches back onto the home screen.
- **Continue Watching now shows reliably.** The section was populated by a
  background worker that never re-showed it after the home screen hid it on
  load, so it often stayed invisible even when you had shows in progress. It now
  appears whenever you have something to continue.

### Added

- **"Caught up" state in Continue Watching.** For a show that's still airing,
  once you've watched the latest aired episode the row greys out and shows a live
  countdown to the next one (`caught up · Ep 6 in 2d 3h`). Shows you can actually
  watch stay bright and sort to the top; the ones you're waiting on sink to the
  bottom.

## [0.2.2] — 2026-07-28

### Fixed

- **Search no longer misses obvious titles.** AniList's search is strict
  whole-word matching, so common words (`the`, `a`), mid-word fragments (`fri`),
  and de-spaced spellings (`onepiece`) returned *nothing* — `the` came back
  empty even though dozens of titles contain it. Search now layers a local,
  day-cached snapshot of the most popular anime over AniList and matches it by
  prefix / substring / squashed-equality / fuzzy across every title field
  (romaji, english, native, synonyms). `the` → the popular shows that contain
  it, `fri` → *Frieren*, `onepiece` → *One Piece*, `one p` → *One Punch Man* /
  *One Piece*.

### Changed

- The forgiving fallback now also de-glues punctuation and camelCase
  (`ReZero` → `Re Zero`, `Dr.Stone` → `Dr Stone`) when retrying against AniList.
- The fast path is untouched: a query AniList answers is still returned in its
  own relevance order, with no extra requests and no index build — so nothing
  regresses for a query that already worked. The index is built lazily only when
  AniList returns nothing, memoised per run, and degrades to the old behaviour if
  it can't be fetched.

## [0.2.1] — 2026-07-24

Docs/metadata patch — republishes so the PyPI project page carries the corrected
README (0.2.0's page was built before the fix, and PyPI versions are immutable).

### Changed

- README leads with `uv tool install "anime-sh[tui]"`; added PyPI / Python /
  license badges. No code changes.

## [0.2.0] — 2026-07-24

Discovery, reliability, and a search that understands what you meant — the first
release on PyPI (`uv tool install "anime-sh[tui]"`).

### Added

- **Forgiving search** — when AniList's strict search returns nothing, retry with
  apostrophes restored (`dont` → `don't`) and the query's distinctive words, then
  fuzzy-rank the results against what you typed. `atack on titan` now finds it.
- **Discovery** — `anime recommend "<title>"` (AniList recommendations) and
  `anime related "<title>"` (prequels, sequels, side stories, movies).
- **Universal intro/outro skip** — AniSkip fills op/ed timestamps in when a
  provider ships none, so auto-skip works on every source.
- **Batch/season downloads** — `anime download -e 1-12` (and `1,3,5`), resumable
  (skips episodes already on disk) and robust to a single-episode failure.
- **Cached catalog** — AniList responses cached in a disposable `cache.db`;
  repeat browses are instant and recently-seen pages render offline.
  `anime cache clear` / `purge`.
- **Third provider** — AniZone (clean, un-obfuscated HLS with soft English subs).
- `providers.preferred` now orders the fan-out; `anime --version`; shell
  completion (`anime --install-completion`).

### Changed

- **Faster, more reliable playback** — a provider's candidate hosts are resolved
  concurrently (a slow/dead host no longer blocks the rest), and each resolved
  stream is pre-flighted so a dead CDN is dropped before the player is launched.
- **Reliable `--dub`** — AniZone (sub-only) no longer shadows dub requests, so the
  fan-out reaches a dub-capable provider.
- Browse commands (`trending`/`seasonal`/`calendar`) degrade gracefully instead
  of dumping a traceback when AniList is unreachable.
- Dropped config settings that were never wired (`resolvers.preferred_hosts`,
  `[tracking]`, `downloads.concurrency`).

### Fixed

- anikoto playback: de-obfuscation keys off the resolver, not a rotating CDN
  hostname, so it survives the CDN moving (nekostream → kotocdn → …).
- AllAnime: restored stream discovery after the mkissa.to crypto rewrite.

## [0.1.0] — unreleased

First end-to-end release. The full path — search → provider fan-out → resolver
fallback → mpv — works, with two live providers and a keyboard-driven TUI.

### Added

- **Domain core** — immutable models keyed on the AniList identity spine,
  `Protocol` ports, pure ranking, and a pure circuit-breaker state machine.
  Layering (`cli > tui > app > domain`) enforced in CI by import-linter.
- **Metadata** — AniList GraphQL source: search, trending, seasonal, airing
  schedule.
- **Providers** — AllAnime (ani-cli protocol: persisted-query + AES-CTR
  `tobeparsed` + XOR) and anikoto (HiAnime-family), both discovered via entry
  points. Parallel fan-out with per-provider timeouts and **persisted circuit
  breakers** + health-based reordering.
- **Resolvers** — AllAnime clock, mp4upload, the megaplay family
  (vidtube/megaplay.buzz/vidwish), and a generic HLS/MP4 passthrough, tried as a
  fallback chain.
- **Player** — mpv over JSON IPC (Windows named-pipe / Unix socket), with resume,
  automatic intro/outro skip, and auto-play-next.
- **Library** — SQLite, split into a sacred store (progress, history, favorites,
  cached metadata) and a disposable cache; numbered migrations from day one.
- **Downloads** — `anime download` via ffmpeg (stream copy) with DB tracking.
- **TUI** — bare `anime` launches a Textual app: search-as-you-type,
  continue-watching, trending → episodes → play.
- **CLI** — `search`, `play`, `trending`, `seasonal`, `calendar`, `random`,
  `continue`, `resume`, `history`, `favorite`, `download`, `downloads`,
  `providers`, `config`, `doctor` — all scriptable with `--json`.
- **Ops** — a nightly canary that probes each provider, publishes
  `provider-status.json`, and files a deduped issue on breakage; a registry-wide
  plugin contract suite; a PyPI trusted-publishing release workflow.

### Known limitations

- Some streaming hosts actively obstruct downloads (cross-origin segment
  redirects that strip the referer); those play but don't download.
- AniList write-sync and Discord Rich Presence are stubs for a later release.
