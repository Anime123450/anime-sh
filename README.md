<div align="center">

# anime-sh

### Watch anime from your terminal.

Type a title. It finds a source, picks a mirror that works, and plays it in mpv.<br>
Providers, mirrors and resolvers are plumbing you never have to think about.

<sub>A personal project I started as a student.</sub>

[![PyPI](https://img.shields.io/pypi/v/anime-sh?logo=pypi&logoColor=white&label=PyPI)](https://pypi.org/project/anime-sh/)
[![Downloads](https://img.shields.io/pypi/dm/anime-sh?logo=python&logoColor=white&label=downloads)](https://pypi.org/project/anime-sh/)
[![Python](https://img.shields.io/pypi/pyversions/anime-sh?logo=python&logoColor=white)](https://pypi.org/project/anime-sh/)
[![CI](https://github.com/Anime123450/anime-sh/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/Anime123450/anime-sh/actions/workflows/ci.yml)
[![Providers](https://github.com/Anime123450/anime-sh/actions/workflows/canary.yml/badge.svg)](https://github.com/Anime123450/anime-sh/actions/workflows/canary.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

<img src="docs/img/home.svg" alt="anime-sh at 190 by 50: a one-row top bar, then a large cover-art panel for the highlighted show with its title, format, genres, airing status, progress bar, synopsis and a filled bar reading resume episode 8, and below it horizontal shelves of cover-art posters for Continue Watching and Favourites, each poster captioned with its title and how far through it you are" width="900" height="489">

</div>

---

## 🚀 One line, from nothing

Both of these work on a machine with nothing on it. No Python, no administrator,
no editing `PATH` by hand. mpv is installed alongside, because without it nothing
plays.

**Windows** — paste into a normal PowerShell, not an administrator one:

```powershell
irm https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.ps1 | iex
```

**macOS and Linux:**

```bash
curl -LsSf https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.sh | sh
```

Then run `anime`.

<details>
<summary><b>What those scripts do</b> — and how to check one before you run it</summary>

<br>

Piping a script off the internet into your shell deserves a look first. Both
take `--dry-run`, which prints every step and changes nothing:

```powershell
irm https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.ps1 -OutFile install.ps1
.\install.ps1 -DryRun
```

```bash
curl -LsSf https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.sh -o install.sh
sh install.sh --dry-run
```

They are [`install.ps1`](install.ps1) and [`install.sh`](install.sh) in this
repo, short enough to read in a minute.

**On Windows** it installs [Scoop](https://scoop.sh) if you do not have it, and
git if you do not have that (Scoop needs it to add buckets). It adds the
`extras` bucket (mpv lives there) and the anime-sh bucket, then installs
anime-sh and mpv. Scoop is per-user, so nothing prompts for administrator and
nothing is written outside your own profile.

**On macOS and Linux** it installs mpv with whatever package manager you already
have — Homebrew, apt, dnf, pacman, zypper or apk — then installs
[uv](https://docs.astral.sh/uv/) and installs anime-sh with it. uv brings its own
Python, so none needs to be on the system.

Both re-read `PATH` before finishing, so `anime` works in the window you ran them
from rather than only the next one. Both are safe to run twice: a second run
upgrades. Add `-WithFfmpeg` or `--with-ffmpeg` to also install ffmpeg, which only
`anime download` needs.

</details>

---

## 📖 Contents

[⚡ Install](#-install) · [🔌 PATH](#-will-anime-be-on-my-path) · [▶️ A minute with it](#%EF%B8%8F-a-minute-with-it) · [🎬 What you get](#-what-you-get) · [🚀 First run](#-first-run) · [⌨️ Keys](#%EF%B8%8F-keys) · [🎨 Themes](#-themes) · [🔗 AniList](#-linking-anilist-optional) · [📋 Commands](#-command-reference) · [⚙️ Config](#%EF%B8%8F-config) · [🩺 Troubleshooting](#-troubleshooting) · [🛠️ Develop](#%EF%B8%8F-develop)

---

## ⚡ Install

Prefer to drive your own package manager? Each of these is live.

| | Channel | Platform | Brings mpv | `anime` on `PATH` |
|---|---|---|---|---|
| 🥄 | **Scoop** | Windows | ✅ | ✅ straight away |
| 🍫 | **Chocolatey** | Windows | ✅ | ✅ after a new terminal |
| 🍺 | **Homebrew** | macOS · Linux | ✅ | ✅ straight away |
| 🐍 | **uv** | any | ❌ | ✅ via `uv tool update-shell` |
| 📦 | **pipx** | any | ❌ | ✅ via `pipx ensurepath` |
| 🐧 | **AUR** | Arch | ✅ | ✅ straight away |
| 🧱 | **Single `.exe`** | Windows | ❌ | ❌ you pick where it lives |

### 🥄 Scoop — the quickest route on Windows

```powershell
# Skip these two if you already have Scoop.
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
Invoke-RestMethod -Uri https://get.scoop.sh | Invoke-Expression

scoop bucket add extras
scoop bucket add anime-sh https://github.com/Anime123450/scoop-anime-sh
scoop install anime-sh
```

> Use a **normal** PowerShell. Scoop installs per-user and refuses to run
> elevated.
>
> The first line is what stops Windows refusing the second one with a message
> about running scripts being disabled. It applies to your account only, and
> `RemoteSigned` still requires downloaded scripts to be signed — it is what
> Microsoft ships on Windows Server. Answer `Y` when it asks.
>
> The `extras` bucket is not optional. mpv lives there, a fresh Scoop has only
> `main`, and anime-sh declares mpv as a dependency — so without that bucket the
> install stops on something it cannot resolve.

Scoop's shims directory went on your `PATH` when you installed Scoop, so `anime`
works immediately in the same window.

### 🍫 Chocolatey

```powershell
choco install anime-sh
```

mpv comes with it. For downloads, `choco install ffmpeg`.

> Chocolatey edits the machine `PATH`, which your current terminal read when it
> started. Open a new one.

### 🍺 Homebrew — macOS and Linux

```bash
brew install anime123450/anime-sh/anime-sh
```

Use the full name: Homebrew no longer loads a third-party tap's formulae until
they are trusted, so `brew tap` followed by a bare `brew install anime-sh` is
refused. The full name taps the repository and trusts this one formula.

mpv comes with it. For downloads, `brew install ffmpeg`.

> **This builds from source: 10–20 minutes.** Two CI runs of 0.2.89 measured
> 11m and 12m on macOS, 14m and 20m on Linux — runner speed is most of the
> spread. A tap carries no prebuilt bottles, so Homebrew builds anime-sh and any
> dependency it cannot pour — `pydantic-core` is Rust, and it is most of that
> time. Upgrades reuse what is already built.
>
> It used to be closer to an hour, almost all of it compiling `Pillow`; 0.2.89
> pours Homebrew's instead.
>
> If that is still unappealing, the one-liner at the top uses uv and finishes
> in seconds.

### 🐍 uv — any OS, no Python needed

uv is one standalone binary that brings its own Python, so this works on a
machine with no Python at all.

```bash
# 1. uv, and mpv
curl -LsSf https://astral.sh/uv/install.sh | sh    # macOS / Linux
brew install mpv                                   # or apt / dnf / pacman

# 2. anime-sh
uv tool install "anime-sh[tui]"

# 3. put it on PATH, once
uv tool update-shell
```

On Windows the same thing, with `winget install astral-sh.uv` and
`winget install shinchiro.mpv` for step 1.

> **Do not drop the `[tui]`.** Without it `anime` still installs and
> `anime --version` still answers, so a missing extra is easy to miss until the
> interface refuses to start.
>
> `uv tool update-shell` edits the right profile for your shell. Open a new
> terminal afterwards, or `export PATH="$HOME/.local/bin:$PATH"` for this one.

### 📦 pipx

```bash
pipx install "anime-sh[tui]"
pipx ensurepath
```

> pipx is itself a Python package, so it cannot be the *first* thing installed on
> a clean machine. Already have it? Then this is fine.

### 🐧 Arch

```bash
yay -S anime-sh    # or: paru -S anime-sh
```

<details>
<summary><b>Other ways in</b> — one file, no terminal, or from source</summary>

<br>

**Just the executable.** Every [release](https://github.com/Anime123450/anime-sh/releases)
carries `anime-sh-<version>-windows-x64.exe`, about 21 MB with Python and every
library inside it. Download it and run it; there is no install step. You still
need [mpv](https://mpv.io) on your `PATH`, and since you chose where the `.exe`
lives, putting that on `PATH` is yours to do as well.

**No terminal at all.** Download this repo as a ZIP, unzip, double-click
**`run-anime.bat`**. It installs what is missing and starts the app.

**From source:**

```bash
git clone https://github.com/Anime123450/anime-sh.git && cd anime-sh
uv sync --extra tui
uv run anime
```

</details>

---

## 🔌 Will `anime` be on my `PATH`?

Yes, with every method except the bare `.exe`. The longer answer earns its space,
because "command not found straight after installing" is the most common thing
people hit and it is almost never a broken install.

**Why it happens.** A program is found by searching the directories in `PATH`.
An installer adds its directory to the *stored* `PATH`, but a terminal reads that
value once, when it opens. Your terminal is still holding the old copy. The
install worked. The window has not heard about it.

| Installed with | What to do |
|---|---|
| One-line installer | Nothing. Both scripts re-read `PATH` before finishing. |
| Scoop | Nothing. The shims directory went on `PATH` with Scoop itself. |
| Chocolatey | Open a new terminal. |
| Homebrew | Nothing, as long as `brew` works in that shell. |
| uv | `uv tool update-shell` once, then a new terminal. |
| pipx | `pipx ensurepath` once, then a new terminal. |
| Bare `.exe` | Add its folder to `PATH`, or run it by full path. |

Repair the window you already have, without restarting it:

```powershell
# Windows
$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' +
            [Environment]::GetEnvironmentVariable('Path','User')
```

```bash
# macOS / Linux
export PATH="$HOME/.local/bin:$PATH"
```

> **Two copies?** Install with two managers and `anime` exists twice, with `PATH`
> order quietly deciding which runs — so upgrading one can look like it did
> nothing at all. `where.exe anime` on Windows, `which -a anime` on Unix, lists
> every match. The Windows one-line installer warns about this rather than
> silently adding a second.

### What you need alongside it

| | | Why | Required? |
|---|---|---|---|
| 🎥 | **[mpv](https://mpv.io)** | plays the video | **yes** — every package manager above brings it |
| ✂️ | **[ffmpeg](https://ffmpeg.org)** | saves downloads | only for `anime download` |
| 🐍 | **Python 3.11+** | runs the app | only for the uv, pipx and source installs |

**`anime doctor`** checks all of them and prints the exact command for whichever
package manager you actually have. **`anime doctor --streams`** goes further and
plays something through each provider from your own connection, which answers
"is it broken, or is it me?"

---

## ▶️ A minute with it

<div align="center">

<img src="docs/img/demo.svg" alt="anime-sh in use: the home screen with Continue Watching, typing a search, a show's episodes as a grid, and the same episodes as a list" width="900">

<sub>Home · search-as-you-type · a show's episodes, in two of the three layouts</sub>

</div>

Every frame is the real application, rendered and captured from the app itself.
Not a mockup of it.

---

## 🎬 What you get

| | |
|---|---|
| 🔎 **Forgiving search** | `atack on titan`, `dont toy with me` — it finds them anyway |
| 🎥 **Plays in mpv** | driven over JSON IPC, and your own mpv config still applies |
| ⏭️ **Skips intros and outros** | then rolls straight into the next episode, in the same window (`>` / `<` jump episodes) |
| 📚 **Remembers everything** | resume position, history and favourites, in a local database |
| 🔄 **AniList two-way sync** | finish an episode here and your phone knows |
| 🧩 **Multiple providers** | fanned out behind circuit breakers, so one site dying is not an outage |
| 🖼️ **Cover art in the terminal** | unicode block sextants, sharper again on Sixel or kitty |
| 🎨 **Nine themes** | previewed live as you arrow through them |
| 🧱 **Layouts that fit you** | episodes as a grid, a list or compact; two home densities |
| ⬇️ **Downloads** | ffmpeg-backed, resumable, played back offline automatically |
| 🎒 **Stocks up before you ask** | `prefetch` saves the next episode of everything you are watching |
| 📊 **Your year, wrapped** | streaks, top shows and busiest day, as a shareable SVG card |
| 🔌 **Plugin providers** | a provider is an entry point, so adding one needs no fork |

---

## 🚀 First run

```bash
anime            # the TUI
```

One show leads, large, at the top: its cover art beside what it is, how far into
the episode you got, when the next one airs, and what <kbd>Enter</kbd> will do.

Under it are shelves of cover art you walk sideways — Continue Watching,
Favourites, This Season, Trending. <kbd>&larr;</kbd> <kbd>&rarr;</kbd> move along
a shelf, <kbd>&uarr;</kbd> <kbd>&darr;</kbd> change shelves, and a digit jumps
straight to one. Whatever the cursor lands on becomes the show at the top, so
the detail is always for exactly one thing and never for all of them at once.
Each poster carries its own one line of state underneath — *ep 8 · 18%*,
*3 eps ready*, *ep 9 in 1d 4h*. The bottom row always says what the poster under
the cursor can do.

It fits what it is given. Posters stay 14 cells wide at every size, so a wider
terminal means *more* shows on a shelf rather than bigger ones; the panel at the
top grows its poster from 16 cells to 24 across the breakpoints, and drops out
below 30 rows, where the shelves need every row there is. <kbd>v</kbd> tightens
the spacing if you would rather have one more shelf than the air between them.

Covers are cached on disk after the first fetch, so every launch after the first
paints the whole wall in one frame. `anime cache info` says how much that is,
and `anime cache clear` takes it back.

### Or just say what you want to watch

```bash
anime frieren               # carries on from where you left off
anime one piece 1100        # that episode; e1100 and s2e5 work too
anime continue              # what you could watch next, and what airs when
```

No quotes, no flags. If you are four episodes into season 2, `anime attack on
titan` means season 2, episode 5; finish a season and it opens the next one. When
there is nothing to play yet it tells you when there will be.

Nothing you do to your library is final. `anime undo` (<kbd>u</kbd> in the app)
takes back a mark, a clear or a favourite, on AniList too. `anime export` saves
the whole library as one JSON file, and `anime import` adds one to another
machine without overwriting anything newer.

`anime --install-completion` teaches your shell the commands and the names of
your shows.

---

## ⌨️ Keys

| | Key | Does |
|---|---|---|
| 🕹️ | <kbd>←</kbd> <kbd>→</kbd> / <kbd>h</kbd> | move along a shelf |
| 🎚️ | <kbd>↑</kbd> <kbd>↓</kbd> / <kbd>j</kbd> <kbd>k</kbd> | move between shelves |
| ⤒ | <kbd>Home</kbd> / <kbd>End</kbd> | first / last poster on this shelf |
| ⤓ | <kbd>g</kbd> / <kbd>G</kbd> | first / last shelf |
| ↹ | <kbd>Tab</kbd> / <kbd>Shift</kbd>+<kbd>Tab</kbd> | next / previous shelf |
| 🔢 | <kbd>1</kbd> … <kbd>5</kbd> | Continue · Airing today · Favourites · This Season · Trending |
| ▶️ | <kbd>Enter</kbd> | open a show, or play the highlighted episode |
| 🔎 | <kbd>/</kbd> | search |
| ↩️ | <kbd>Esc</kbd> | clear the search, or go back |
| 💜 | <kbd>f</kbd> | add to favourites, or remove |
| ✅ | <kbd>w</kbd> | on a show: watched, up to this episode |
| ⏪ | <kbd>u</kbd> | undo the last mark or favourite |
| 📺 | <kbd>l</kbd> | your AniList list |
| 🎨 | <kbd>t</kbd> | theme picker |
| 🧩 | <kbd>p</kbd> | providers — which sources get searched |
| 🧱 | <kbd>v</kbd> | view — tighter shelves, or episode layout on a show |
| ⏭️ | <kbd>n</kbd> | next season, on a show |
| ❓ | <kbd>?</kbd> | every key, any time |
| 🎛️ | <kbd>Ctrl</kbd>+<kbd>P</kbd> | any show you watch, or anything the app can do, by name |
| 🚪 | <kbd>q</kbd> | quit |

---

## 🎨 Themes

Press <kbd>t</kbd>. Moving the cursor applies each theme to the whole app at
once, so you choose by looking at anime-sh rather than at a list of names.
<kbd>Enter</kbd> keeps it, <kbd>Esc</kbd> restores the one you arrived with.

Three are anime-sh's own — **midnight** (the default), **ember** and **paper** —
next to tokyo-night, nord, gruvbox, dracula, catppuccin-mocha and
solarized-light.

Cover art is drawn with unicode block sextants, so no special terminal is
required — a poster on a shelf is 14 cells wide and the one at the top is 24. On
Sixel or kitty terminals the large one sharpens to a true bitmap automatically.

---

## 🔗 Linking AniList (optional)

Everything works without an account. Linking one adds two-way sync: finish an
episode here and your phone knows, and `anime sync pull` brings in whatever you
have been watching elsewhere.

**anime-sh ships no API credentials, and there is no shared app to sign in
through.** You create your own client. It takes about a minute, and it means the
token belongs to you:

1. Open [AniList → Settings → Developer](https://anilist.co/settings/developer)
   and create a client.
2. **Name:** anything. **Redirect URL:** `https://anilist.co/api/v2/oauth/pin`
3. Link it:

```bash
anime auth login
```

It asks for the client id, then the secret (typed hidden, so it stays out of
your shell history). To script it, set `ANIME_SH_ANILIST_CLIENT_ID` and
`ANIME_SH_ANILIST_CLIENT_SECRET` (or pass `--client-id 12345 --secret YOUR_SECRET`;
a flag value ends up in your shell history, the environment does not). Use your
real values with no angle brackets; PowerShell rejects a bare `<`. The code or
token you paste afterwards is typed hidden too.

The token is saved as a plain JSON file in your own config directory. On Linux
and macOS it is created with `0600` permissions; on Windows there are no such
mode bits, and what keeps other accounts out is that the file lives under your
user profile. Either way it is not encrypted, so anyone who can read your
profile can read it. It goes nowhere but AniList, and `anime auth logout`
deletes it. Nothing about your
account is stored in this project.

---

## 📋 Command reference

<details>
<summary><b>Every command</b> — watch, discover, library, downloads, housekeeping</summary>

<br>

```bash
# ▶️  Watch
anime                          # the TUI
anime frieren                  # carry on from where you left off
anime one piece 1100           # a specific episode, also e1100 or s2e5
anime play frieren 18 --dub -q 1080p
anime resume                   # pick up the show you watched most recently
anime continue                 # what to watch next in every show you have going
anime sources "Frieren"        # every provider entry that matches
anime streams frieren 1        # every source measured: resolution, English subs, play order
anime next "Frieren"           # find and play the sequel

# 🔭  Discover
anime search "frieren"         # AniList search, no providers touched
anime trending
anime seasonal                 # defaults to the current season
anime calendar                 # what is airing, and when
anime random
anime recommend "Frieren"
anime related "Frieren"

# 📚  Library and tracking
anime history
anime stats                    # what you watched here, plus your tracker's total
anime wrapped                  # your year, with a shareable SVG card
anime favorite add "Frieren"
anime favorite ls
anime mark one piece 1100      # watched elsewhere, up to this episode
anime unmark frieren           # forget your progress in a show
anime undo                     # take back the last of those
anime export library.json      # everything of yours, as JSON
anime import library.json      # add it here, keeping whatever is newer

# 🔗  AniList
anime auth login               # asks for client id + secret
anime auth logout
anime list --status watching
anime rate "Frieren" 9
anime status "Frieren" completed
anime sync push                # episodes you finished  ->  AniList
anime sync pull                # AniList  ->  local library

# ⬇️  Downloads
anime download frieren 1-12
anime downloads                # what is already on disk
anime prefetch                 # next episode of everything you are watching

# 🎨  Appearance
anime themes

# 🧹  Housekeeping
anime doctor                   # player, ffmpeg, cover art, config, database, plugins
anime doctor --streams         # actually play through each provider
anime providers health         # circuit-breaker state per provider
anime config get ui.theme
anime config set ui.theme ember
anime --install-completion
```

</details>

---

## ⚙️ Config

In the app, **`,`** opens Settings: appearance, playback, sources and downloads
on tabs, saved as you change them. From a shell, `anime config set
ui.theme nord` (any `section.key value`) writes one and `anime config get` reads it back. Only keys you set are stored, so defaults can keep improving without
your file pinning them in place.

| Section | Keys |
|---|---|
| `player` | `name` (`mpv` or `vlc`), `vlc_path`, `args` (mpv only) |
| `playback` | `quality`, `audio`, `auto_next`, `skip_intro`, `skip_outro`, `prefer_downloads` |
| `providers` | `parallel`, `preferred`, `disabled`, `timeout_s`, `match_timeout_s`, `hianime_base` |
| `resolvers` | `disabled` |
| `ui` | `theme`, `episodes`, `density` |
| `downloads` | `dir` |

```bash
anime config set player.name vlc        # VLC instead of mpv: see docs/players.md
anime config set playback.audio dub
anime config set playback.quality 1080p
anime config set ui.episodes grid
anime config set downloads.dir ~/Videos/anime
```

Any of them can be set by environment variable instead, which is the easier
route for one-off runs and for scripts that should not touch your config file.
The name is `ANIME_SH_`, the section, two underscores, then the key — and it wins
over the file for that one setting, leaving the rest of your config alone.

```bash
ANIME_SH_PLAYBACK__AUDIO=dub anime play "Frieren"
ANIME_SH_UI__THEME=nord anime
```

When more than one of them sets the same thing, the winner is, highest
first: a flag on the command line, an environment variable, your config file,
the built-in default.

---

## 🩺 Troubleshooting

| | Symptom | What is going on |
|---|---|---|
| 🤔 | **`anime` not recognised right after installing** | The install worked; your shell has a stale `PATH`. See [PATH](#-will-anime-be-on-my-path). |
| 🎥 | **`doctor` says mpv not found** | Nothing plays without it. `doctor` prints the right command for your package manager, or use `scoop install mpv` / `brew install mpv` / `choco install mpvio`. |
| 🧊 | **A show will not play** | Plain `anime doctor` now carries a `provider health` line reading what the circuit breaker already learned on previous runs — it names any provider that is open or half-open and how many failures got it there, without touching the network. `anime doctor --streams` goes further and actually plays through each provider from your connection. A dead provider is normal and the fan-out routes past it; `anime providers health` shows the full counts. |
| 📄 | **Something failed and you want to report it** | `anime doctor` prints where the log is. `ANIME_SH_DEBUG=1 anime …` puts everything on screen as well. |
| 🔇 | **Dub not playing** | `anime config set playback.audio dub`, or pass `--dub` per run. Not every provider carries one. |
| 🐍 | **`pipx` or `pip` "not recognised"** | The wrong starting point on a clean machine — both *are* Python packages. Use the one-liner at the top, or scoop/choco. |
| 🖼️ | **Cover art looks blocky** | `anime doctor` — run on its own, not piped — says which renderer the TUI will use. `unicode blocks` with no complaint beside it means your terminal reported no Sixel or kitty graphics, and that fallback is doing its job. A ✗ saying textual-image *did not record a finished capability probe* means a bitmap was refused rather than drawn: reinstall with `uv tool install --force "anime-sh[tui]"`, and report the line if it survives that. `true bitmap` alongside a blocky poster is a bug worth reporting. `ANIME_SH_NO_GRAPHICS=1` forces the blocks. |
| 🧵 | **Cover art is sharp but slightly soft** | `doctor` also prints the character-cell size posters are scaled against. Posters are scaled to that size, so a wrong one has the terminal resampling the image. `10×20px` is the only reading that is ambiguous — it is both a real answer (Windows Terminal replies exactly that) and textual-image's fallback when nothing replies. If your cells are not that size, set `TEXTUAL_CELL_WIDTH` and `TEXTUAL_CELL_HEIGHT` to the real one. |
| 📺 | **Two `anime` commands** | Installed with two managers. `where.exe anime` or `which -a anime` finds both; remove the one you do not want. |

---

## 🛠️ Develop

```bash
git clone https://github.com/Anime123450/anime-sh.git && cd anime-sh
uv sync --extra dev --extra tui
uv run pytest -q          # the full suite
uv run lint-imports       # layering contracts
uv run anime
```

The architecture is layered, and the layering is enforced rather than
aspirational: `cli > tui > app > domain`, with `infra`, `providers` and
`resolvers` as adapters. `uv run lint-imports` fails the build when a layer
reaches somewhere it should not.

Providers and resolvers are found through entry points (`anime_sh.providers`,
`anime_sh.resolvers`), so a new one is just a package that declares one.

A nightly canary plays a real episode through every provider and opens an issue
when one breaks. It fails the run only when *nothing* can play, because a single
provider dying is the normal operating state here, and an alert that fires every
night is one nobody reads.

📄 [Architecture](docs/architecture.md) · [Writing a plugin](docs/plugins.md) · [Engineering standards](docs/ENGINEERING_STANDARDS.md) · [Contributing](CONTRIBUTING.md) · [Packaging](packaging/README.md)

The engineering standards are worth a read even if you never contribute — every
rule names the bug that caused it.

---

## ⚖️ Legal

anime-sh is a **client**, not a content library. It bundles no media, mirrors
nothing, and bypasses no DRM. Providers read public pages and are expected to
break; a broken provider is a degraded experience rather than an outage, and
provider plugins are separable from the core, so the project outlives any one of
them.

mpv and ffmpeg are declared as dependencies and never redistributed. Both are
GPL-licensed, and shipping their binaries inside an MIT release would carry
obligations that depending on them does not.

Not affiliated with AniList, mpv, or any provider.

---

<div align="center">

[Changelog](CHANGELOG.md) · [Releases](https://github.com/Anime123450/anime-sh/releases) · [Security](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md)

**[MIT](LICENSE)**

</div>
