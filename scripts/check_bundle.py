"""Prove a built anime.exe opens its full-screen app, the way a person runs it.

    uv run --with pywinpty python scripts/check_bundle.py dist/bundle/anime.exe

`anime --version` and `anime providers ls` both pass on an exe with no Textual
inside it, and that is the exe that shipped from v0.2.66 to v0.2.92: bare
`anime` printed "reinstall with the tui extra" and `anime doctor` crashed. So
this checks the two things a person who just installed it actually does:

1. `anime doctor` (the installer's last step) imports the terminal UI and
   reports cover art as OK, rather than crashing or reporting it missing.
2. Bare `anime` in a real console (ConPTY, the same pseudo-console Windows
   Terminal uses) takes over the screen, rather than printing help.

Windows only: the exe is a Windows build and ConPTY is a Windows API.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Textual switches to the alternate screen as it starts. Nothing else anime-sh
# prints does, so seeing it means the app really launched.
ALT_SCREEN = "\x1b[?1049h"
# What bare `anime` prints when it cannot import the app: the exe's wording,
# and the pip/uv wording that releases up to v0.2.92 printed from the exe too.
FALLBACKS = ("missing its full-screen app", "needs its extra dependencies")
LAUNCH_TIMEOUT_S = 60.0


def _isolated_env(home: Path) -> dict[str, str]:
    """An environment whose config, data and cache live under ``home``.

    platformdirs reads Windows folders through the shell API, not %APPDATA%, so
    pointing those variables elsewhere does nothing. ``WIN_PD_OVERRIDE_*`` is
    its own override. Without it, running this on a real PC would open (and
    possibly migrate) that person's watch history.
    """
    env = dict(os.environ)
    for name in ("LOCAL_APPDATA", "APPDATA"):
        env[f"WIN_PD_OVERRIDE_{name}"] = str(home / name)
    env["ANIME_SH_NO_GRAPHICS"] = "1"  # no terminal capability probe to wait on
    return env


def check_doctor(exe: Path, env: dict[str, str]) -> str | None:
    proc = subprocess.run(
        [str(exe), "doctor"], env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
        check=False,  # its exit code covers providers and the database; this checks the UI
    )
    out = proc.stdout + proc.stderr
    if "Traceback" in out:
        return f"`anime doctor` crashed:\n{out}"
    line = next((ln for ln in out.splitlines() if "] cover art:" in ln), None)
    if line is None:
        return f"`anime doctor` printed no cover-art line:\n{out}"
    if "[OK  ]" not in line:
        return f"`anime doctor` says the terminal UI is not usable:\n{line.strip()}"
    print(f"ok  doctor: {line.strip()}")
    return None


def check_launch(exe: Path, env: dict[str, str]) -> str | None:
    from winpty import PtyProcess

    proc = PtyProcess.spawn([str(exe)], env=env, dimensions=(40, 140))
    seen = ""
    try:
        deadline = time.monotonic() + LAUNCH_TIMEOUT_S
        while time.monotonic() < deadline:
            if not proc.isalive():
                break
            try:
                seen += proc.read(4096)
            except EOFError:
                break
            if ALT_SCREEN in seen:
                print("ok  bare `anime` opened the full-screen app")
                return None
            if any(marker in seen for marker in FALLBACKS):
                break
        else:
            return f"bare `anime` did not open the app within {LAUNCH_TIMEOUT_S:g}s"
        return "bare `anime` did not open the app. It printed:\n" + seen[-2000:]
    finally:
        if proc.isalive():
            proc.terminate(force=True)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    exe = Path(argv[0]).resolve()
    if not exe.is_file():
        print(f"no such file: {exe}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="anime-sh-bundle-") as home:
        env = _isolated_env(Path(home))
        failures = [msg for msg in (check_doctor(exe, env), check_launch(exe, env)) if msg]
    for msg in failures:
        print(f"FAIL {msg}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
