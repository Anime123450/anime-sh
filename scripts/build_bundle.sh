#!/usr/bin/env bash
# Build the standalone Windows executable: anime-sh with Python and every
# dependency inside it, for people who have no Python. This is the file scoop,
# chocolatey and the one-line installer put on a machine.
#
# One script, called by both the release workflow and CI, so the build that
# pull requests prove is the build that ships.
#
# `--extra tui` is the line this script exists to keep. `uv run` installs only
# the core dependencies, and `--collect-all textual` collects nothing, without
# a warning anyone reads, when Textual is not installed. Every exe from v0.2.66
# to v0.2.92 was built that way: bare `anime` told people to reinstall with
# `uv tool install 'anime-sh[tui]'`, a command for a tool they did not have, and
# `anime doctor` crashed on `No module named 'textual'`.
set -euo pipefail

uv run --extra tui --with pyinstaller python -m PyInstaller --onefile --name anime --console \
  --collect-all textual --collect-all textual_image --collect-all rich \
  --collect-all typer --collect-all pydantic \
  --collect-all aiosqlite --collect-all platformdirs \
  --collect-submodules anime_sh --collect-data anime_sh \
  --copy-metadata anime-sh \
  --distpath dist/bundle --workpath build/pyi --specpath build/pyi \
  --noconfirm packaging/launcher.py
