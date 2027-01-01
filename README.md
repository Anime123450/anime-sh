<div align="center">

# anime-sh

**Watch anime from your terminal.**

`anime frieren` finds a source that works, opens your next episode in mpv,<br>
skips the opening and remembers where you stopped.

[![PyPI](https://img.shields.io/pypi/v/anime-sh?style=flat-square&label=PyPI&color=FF6FA8)](https://pypi.org/project/anime-sh/)
[![Python](https://img.shields.io/pypi/pyversions/anime-sh?style=flat-square&label=Python&color=FF6FA8)](https://pypi.org/project/anime-sh/)
[![Tests](https://img.shields.io/github/actions/workflow/status/Anime123450/anime-sh/ci.yml?branch=master&style=flat-square&label=tests)](https://github.com/Anime123450/anime-sh/actions/workflows/ci.yml)
[![Nightly playback check](https://img.shields.io/github/actions/workflow/status/Anime123450/anime-sh/canary.yml?style=flat-square&label=nightly%20playback)](https://github.com/Anime123450/anime-sh/actions/workflows/canary.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-FF6FA8?style=flat-square)](https://github.com/Anime123450/anime-sh/blob/master/LICENSE)

[Install](#install) · [Using it](#using-it) · [Keys](#keys) · [Themes](#themes) · [AniList](#anilist) · [Settings](#settings) · [Commands](#commands) · [Troubleshooting](#troubleshooting) · [Contributing](#contributing)

<img src="https://raw.githubusercontent.com/Anime123450/anime-sh/master/docs/img/home.png" width="900" alt="The anime-sh home screen. Frieren is highlighted, with its cover, progress and synopsis across the top, and a row of cover art for Continue Watching underneath.">

</div>

## What it does

- Finds shows even when you can't spell them. `atack on titan` works.
- Asks several sources at once, so one site going down doesn't end the evening.
- Plays in [mpv](https://mpv.io) or VLC, skips the opening when it knows where it is,
  and rolls into the next episode in the same window.
- Keeps your place in every show, and knows which season comes next.
- Syncs with AniList in both directions, if you link it.
- Draws cover art right in the terminal, as real images where the terminal can show them.
- Downloads episodes for offline. `anime prefetch` saves the next episode of the
  shows you're partway through, which is handy before a long train ride.

Your history and favourites stay on your machine, and you don't need an account.

## Install

One line. You don't need Python, and it installs the player (mpv) for you.

**Windows**, in a normal PowerShell window, not an administrator one:

```powershell
irm https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.ps1 | iex
```

**macOS and Linux:**

```bash
curl -LsSf https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.sh | sh
```

On a Mac, install [Homebrew](https://brew.sh) first, because that's where the script gets mpv.

Then run `anime`.

<details>
<summary>Want to read the script first?</summary>

<br>

Good habit. [`install.ps1`](https://github.com/Anime123450/anime-sh/blob/master/install.ps1)
and [`install.sh`](https://github.com/Anime123450/anime-sh/blob/master/install.sh) both have
a dry run that prints every step and changes nothing:

```powershell
irm https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.ps1 -OutFile install.ps1
powershell -ExecutionPolicy Bypass -File install.ps1 -DryRun
```

```bash
curl -LsSf https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.sh -o install.sh
sh install.sh --dry-run
```

On Windows it installs [Scoop](https://scoop.sh) and git if you don't have them, then
anime-sh and mpv, all inside your own user profile. On macOS and Linux it gets mpv from
the package manager you already use, then installs anime-sh with
[uv](https://docs.astral.sh/uv/), which brings its own Python.

Run it again any time to upgrade. Add `-WithFfmpeg` or `--with-ffmpeg` if you plan to
download episodes.

</details>

### With a package manager

| | Install | Includes mpv |
|---|---|---|
| Scoop (Windows) | the three lines below | yes |
| Chocolatey (Windows) | `choco install anime-sh` | yes |
| Homebrew (macOS, Linux) | `brew install anime123450/anime-sh/anime-sh` | yes |
| uv (any system) | `uv tool install "anime-sh[tui]"` | no |
| pipx (any system) | `pipx install "anime-sh[tui]"` | no |
| Single `.exe` (Windows) | [latest release](https://github.com/Anime123450/anime-sh/releases/latest), about 30 MB | no |

```powershell
scoop bucket add extras
scoop bucket add anime-sh https://github.com/Anime123450/scoop-anime-sh
scoop install anime-sh
```

A few things to know:

- Scoop needs the `extras` bucket because that's where mpv lives.
- Homebrew builds from source. That takes 10 to 20 minutes, so make some tea. Use
  the full name from the table, since Homebrew refuses the short one from a new tap.
- Keep the `[tui]` part with uv and pipx. Without it you get the commands but not the app.
- Where mpv isn't included, get it with `winget install shinchiro.mpv`,
  `brew install mpv` or your Linux package manager.
- [ffmpeg](https://ffmpeg.org) is only needed for downloads.

`anime doctor` checks all of this and prints the exact command for anything missing.

## Using it

```bash
anime                    # open the app
anime frieren            # play it from where you left off
anime one piece 1100     # that exact episode (s2e5 works too)
anime continue           # what you could watch next, and what airs when
```

You don't need quotes or flags. If you're four episodes into season 2,
`anime attack on titan` plays season 2, episode 5. Finish a season and it moves on to the
next one. If the next episode isn't out yet, it tells you when it will be.

<div align="center">

<picture>
<source media="(prefers-reduced-motion: reduce)" srcset="https://raw.githubusercontent.com/Anime123450/anime-sh/master/docs/img/home.png">
<img src="https://raw.githubusercontent.com/Anime123450/anime-sh/master/docs/img/demo.webp" width="900" alt="anime-sh in use: the home screen, a misspelled search that still finds Attack on Titan, its episodes, and trying on themes.">
</picture>

<sub>Real frames from the app, with a sample library.</sub>

</div>

The home screen is rows of covers: Continue Watching, Airing Today, Favourites, This
Season and Trending. The panel at the top describes whichever cover you're on and says what
<kbd>Enter</kbd> will do. Shows that are still airing have a countdown under them.

Marked the wrong episode? Press <kbd>u</kbd>. It puts things back, on AniList too.

### Keys

| Key | What it does |
|---|---|
| <kbd>←</kbd> <kbd>→</kbd> <kbd>↑</kbd> <kbd>↓</kbd> | move along a row, or between rows |
| <kbd>1</kbd> to <kbd>5</kbd> | jump straight to a row |
| <kbd>Enter</kbd> | play or open whatever is highlighted |
| <kbd>/</kbd> | search |
| <kbd>Esc</kbd> | clear the search, or go back |
| <kbd>f</kbd> | add to favourites, or remove |
| <kbd>w</kbd> | on a show, mark it watched up to this episode |
| <kbd>u</kbd> | undo the last mark or favourite |
| <kbd>s</kbd> | on a show, pick the source yourself |
| <kbd>n</kbd> <kbd>o</kbd> | on a show, next season, or everything related |
| <kbd>l</kbd> | your AniList list |
| <kbd>v</kbd> | change the layout: tighter rows at home, grid or list on a show |
| <kbd>,</kbd> | settings (<kbd>t</kbd> goes straight to themes, <kbd>p</kbd> to sources) |
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | find one of your shows, or any action, by name |
| <kbd>?</kbd> | every key |
| <kbd>q</kbd> | quit |

<kbd>h</kbd> <kbd>j</kbd> <kbd>k</kbd> <kbd>g</kbd> <kbd>G</kbd> work too, if your fingers live in vim.

## Themes

<div align="center">

<img src="https://raw.githubusercontent.com/Anime123450/anime-sh/master/docs/img/themes.png" width="900" alt="The same home screen in the four themes made for anime-sh: sakura, midnight, ember and paper.">

</div>

There are ten. Four were made for anime-sh: sakura (the default), midnight, ember and
paper. The other six are tokyo-night, nord, gruvbox, dracula, catppuccin-mocha and
solarized-light.

Press <kbd>t</kbd> and move through the list. The whole app changes as you go, so you can
pick by looking.

## AniList

This is optional. Once it's linked, finishing an episode here updates your list, and
whatever you watched elsewhere shows up here.

anime-sh ships no API keys, so you make your own client. It takes about a minute:

1. Open [AniList → Settings → Developer](https://anilist.co/settings/developer) and
   create a client. Any name will do.
2. Set the redirect URL to `https://anilist.co/api/v2/oauth/pin`.
3. Run `anime auth login` and paste the client id and secret when it asks.
4. Approve it in the browser, then paste the code it shows you.

The secret and the code are hidden as you paste them, and none of it lands in your shell
history. The token is saved as a plain
file in your config folder. It isn't encrypted, so anyone who can read your user profile
can read it. `anime auth logout` deletes it.

For scripts, set `ANIME_SH_ANILIST_CLIENT_ID` and `ANIME_SH_ANILIST_CLIENT_SECRET` instead.

## Settings

Press <kbd>,</kbd> in the app. Changes are saved as you make them. From a shell:

```bash
anime config set ui.theme nord
anime config set playback.audio dub
anime config set playback.quality 1080p
anime config set player.name vlc
```

<details>
<summary>Every setting</summary>

<br>

| Setting | Default | What it does |
|---|---|---|
| `player.name` | `mpv` | `mpv` or `vlc` ([how they differ](https://github.com/Anime123450/anime-sh/blob/master/docs/players.md)) |
| `player.args` | none | extra arguments for mpv |
| `player.vlc_path` | none | where VLC is, if it isn't found on its own |
| `playback.quality` | `best` | `best`, `1080p`, `720p`, `480p` or `worst` |
| `playback.audio` | `sub` | `sub` or `dub` |
| `playback.subtitle_lang` | `en` | preferred subtitle language |
| `playback.auto_next` | on | play the next episode when one ends |
| `playback.skip_intro` | on | skip openings |
| `playback.skip_outro` | off | skip endings |
| `playback.prefer_downloads` | on | use the downloaded file when there is one |
| `providers.preferred` | none | sources to try first |
| `providers.disabled` | none | sources to leave out |
| `providers.parallel` | `5` | how many sources to ask at once |
| `providers.timeout_s` | `8` | seconds to wait for a source |
| `providers.episodes_timeout_s` | `8` | seconds to wait for its episode list |
| `providers.match_timeout_s` | `4` | seconds to wait when matching a title |
| `providers.hianime_base` | none | use a different address for that source |
| `resolvers.disabled` | none | video hosts to leave out |
| `ui.theme` | `sakura` | any theme from the list above |
| `ui.episodes` | `grid` | `grid`, `list` or `compact` |
| `ui.density` | `comfortable` | `comfortable` or `compact` |
| `downloads.dir` | `~/Videos/anime` | where downloads go |

Any of these can also be an environment variable: `ANIME_SH_`, the section, two
underscores, then the key.

```bash
ANIME_SH_PLAYBACK__AUDIO=dub anime frieren
```

A command line flag beats an environment variable, which beats your config file.

</details>

## Commands

Everything in the app is a command too. `anime --help` lists them all.

<details>
<summary>The full list</summary>

<br>

```bash
# Watch
anime play frieren 18 --dub -q 1080p
anime resume                   # the show you watched most recently
anime continue                 # what to watch next in every show you have going
anime next "Frieren"           # find and play the sequel
anime sources "Frieren"        # every source that has it
anime streams frieren 1        # measure each source: resolution, English subtitles

# Discover
anime search "frieren"
anime trending
anime seasonal                 # this season, unless you name another
anime calendar                 # what airs, and when
anime recommend "Frieren"
anime related "Frieren"        # prequels, sequels, side stories, movies
anime random

# Your library
anime history
anime stats
anime wrapped --year 2026      # your year in anime (--out card.svg makes a card to share)
anime favorite add "Frieren"
anime favorite ls
anime mark one piece 1100      # already watched up to here
anime unmark frieren           # forget your progress in a show
anime undo                     # take back the last mark, unmark or favourite
anime export library.json      # everything of yours, as JSON
anime import library.json      # add it on another machine, keeping whatever is newer

# AniList
anime auth login
anime sync pull                # AniList to here
anime sync push                # here to AniList
anime list --status watching
anime rate "Frieren" 9
anime status "Frieren" completed

# Downloads
anime download frieren 1-12
anime downloads                # what is already on disk
anime prefetch                 # the next episode of up to five shows you're watching

# Upkeep
anime doctor --streams         # play something through every source
anime providers ls             # your sources, and which are on
anime providers health         # which ones have been failing
anime config get ui.theme
anime cache info               # how much space saved covers take
anime cache clear
anime --install-completion     # tab completion, including the names of your shows
```

</details>

## Troubleshooting

Start with `anime doctor`. If a show won't play, `anime doctor --streams` tries every
source from your own connection, so you can tell whether the problem is them or you.

| Problem | What to do |
|---|---|
| `anime` isn't recognised right after installing | Open a new terminal. The old one still has the old `PATH`. With uv, run `uv tool update-shell` first. With pipx, run `pipx ensurepath`. |
| mpv not found | Nothing plays without it. `anime doctor` prints the install command for your system. |
| A show won't play | Sources break and come back all the time. Press <kbd>s</kbd> on the show to pick another one. |
| No dub | Set `playback.audio` to `dub`, or pass `--dub`. Not every source has one. |
| Covers look blocky | Your terminal can't show images, so covers are drawn with block characters. A terminal with Sixel or kitty graphics shows the real thing. `anime doctor` says which you're getting. |
| Covers look soft | `anime doctor` prints the cell size it measured. If it's wrong, set `TEXTUAL_CELL_WIDTH` and `TEXTUAL_CELL_HEIGHT`. |
| Upgrading changes nothing | You probably have two copies. `where.exe anime` on Windows or `which -a anime` elsewhere lists them. Remove one. |
| Something else | `anime doctor` shows where the log is, and `ANIME_SH_DEBUG=1` prints more. Then [open an issue](https://github.com/Anime123450/anime-sh/issues/new/choose). |

## Contributing

Reports of shows that won't play are the most useful thing you can send, because sources
change without warning. A nightly job tries a real episode on three of the sources and
opens an issue when one breaks, but it can't check everything.

To work on the code:

```bash
git clone https://github.com/Anime123450/anime-sh.git && cd anime-sh
uv sync --extra dev --extra tui
uv run pytest -q
uv run anime
```

Sources and video hosts are plugins found through entry points, so you can add one without
forking. The code is split into layers, and `uv run lint-imports` fails the build when one
reaches somewhere it shouldn't.

More reading: [architecture](https://github.com/Anime123450/anime-sh/blob/master/docs/architecture.md),
[writing a plugin](https://github.com/Anime123450/anime-sh/blob/master/docs/plugins.md),
[contributing](https://github.com/Anime123450/anime-sh/blob/master/CONTRIBUTING.md),
[packaging](https://github.com/Anime123450/anime-sh/blob/master/packaging/README.md),
[changelog](https://github.com/Anime123450/anime-sh/blob/master/CHANGELOG.md) and
[security](https://github.com/Anime123450/anime-sh/blob/master/SECURITY.md). The
[engineering standards](https://github.com/Anime123450/anime-sh/blob/master/docs/ENGINEERING_STANDARDS.md)
are worth a look even if you never send a patch, because each rule names the bug that caused it.

## Legal

anime-sh is a client, not a content library. It bundles no media, mirrors nothing and
bypasses no DRM. Sources are plugins that read public pages, and they are separate from the
core. mpv and ffmpeg are dependencies and are never redistributed here. anime-sh is not
affiliated with AniList, mpv or any source.

What the app stores on your computer and what it sends, and to whom, is in the
[privacy policy](https://github.com/Anime123450/anime-sh/blob/master/PRIVACY.md).

Released under the [MIT license](https://github.com/Anime123450/anime-sh/blob/master/LICENSE).

<div align="center">

<sub>Made by [Animesh](https://github.com/Anime123450).</sub>

</div>
