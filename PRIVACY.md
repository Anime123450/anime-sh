# Privacy policy

_Last updated: 1 January 2027. Applies to the anime-sh app on Windows, macOS and Linux._

anime-sh runs on your computer. There is no anime-sh account and no anime-sh server.
The app has no analytics, telemetry, ads or crash reporting, and nothing it stores is
sent to the developer.

It does keep some data on your computer, and it talks to other services to do its job.
This page lists both.

## What is stored on your computer

| What | File | Why |
|---|---|---|
| Watch history, progress, favourites, the list of your downloads, and details of those shows | `anime.db` | to resume where you stopped and show your library |
| AniList access token and client id, only if you link AniList | `anilist_token.json` | to sync your list |
| Your settings | the config file (`anime config path` shows it) | to remember them |
| Search results, episode lists and cover pictures | `cache.db`, `covers` | to load faster |
| A log of errors, which can include show titles and web addresses | `anime-sh.log` | to find out what went wrong |

They are in these folders:

| System | Folders |
|---|---|
| Windows | `%LOCALAPPDATA%\anime-sh` |
| macOS | `~/Library/Application Support/anime-sh` and `~/Library/Caches/anime-sh` |
| Linux | `~/.config/anime-sh`, `~/.local/share/anime-sh` and `~/.cache/anime-sh` |

Subtitle files may also be kept in your system's temporary folder. Videos you download go
to the folder set in `downloads.dir`, which is `~/Videos/anime` unless you change it.

None of these files are encrypted. Anyone who can read your user profile can read them,
including the AniList token. anime-sh never sees your AniList password. Your AniList
client secret is used once, when you log in, and is not saved.

## What is sent, and to whom

Every service below sees your IP address, as any website does when you visit it.

- **AniList** (`anilist.co`) gets your searches and the shows you open, whether or not you
  link an account. Cover pictures come from the addresses AniList gives.
- **AniList, if you link an account.** The app sends your access token with each sync
  request. It reads your profile name and id and your anime list, including when you open
  the app. It sends the show, episode number and status when you finish or mark an
  episode, undo a mark, or run `anime sync push`, and the status or score when you
  set one.
- **Jikan** (`api.jikan.moe`) may get a show's MyAnimeList id, to look up episode titles.
- **AniSkip** (`api.aniskip.com`) may get a show's MyAnimeList id, the episode number and
  its length, to find the opening and ending.
- **Streaming sources and video hosts** get the titles you look for and the episodes you
  open, play or download. `anime providers ls` lists the sources. They are independent sites
  that the developer doesn't run or control, and some requests to them are made by your
  video player or by ffmpeg.

Your AniList token is sent only to AniList. Each of these services has its own privacy
policy, and what they do with a request is up to them.

Plugins written by other people can store or send other data. This page covers only what
ships with anime-sh.

## Your choices

- **Don't link AniList.** It is optional. Watching, downloading and your
  local history work without it.
- **Unlink it.** `anime auth logout` deletes the saved token from your computer. To cancel
  the access itself, remove the app in your AniList account settings. What was already
  synced stays on AniList until you delete it there.
- **Turn off a source** with `anime providers disable <name>`.
- **Clear the cache** with `anime cache clear`.
- **Delete everything** by closing the app and deleting the folders listed above, the
  `anime-sh-subs` folder and any `anime-sh-sub-` files in your system's temporary folder,
  and the videos in your downloads folder. Uninstalling anime-sh may leave them behind.

The developer holds none of your data, so there is nothing to ask for or to delete on
that side.

## Changes and questions

Changes to this page are published here, and the
[file's history](https://github.com/Anime123450/anime-sh/commits/master/PRIVACY.md) shows
every version. For questions, open an
[issue](https://github.com/Anime123450/anime-sh/issues). Issues are public, so leave out
your token and anything else private.
