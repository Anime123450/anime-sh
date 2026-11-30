"""Load and persist config from TOML with env overrides."""

from __future__ import annotations

import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import Any, get_args, get_origin

from ..domain.errors import ConfigError
from .paths import config_dir
from .schema import Config


def config_path() -> Path:
    return config_dir() / "config.toml"


def _decode(path: Path) -> str:
    """The config file's text, or ``ConfigError`` when it is not UTF-8.

    utf-8-sig, not utf-8: Notepad writes a BOM by default on Windows, and a BOM
    made the whole config unreadable for anyone who edited the file with it.
    UTF-16 is the other thing Windows editors (and ``>`` redirection in Windows
    PowerShell 5) produce; that is not decodable as UTF-8 at all and used to
    escape as a bare ``UnicodeDecodeError`` traceback.
    """
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise ConfigError(f"could not read config at {path}: {e}") from e
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ConfigError(
            f"config at {path} is saved as UTF-16; re-save it as UTF-8 "
            "(Notepad: Save As > Encoding: UTF-8) or delete it to start over"
        )
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ConfigError(
            f"config at {path} is not valid UTF-8 ({e.reason} at byte {e.start}); "
            "re-save it as UTF-8"
        ) from e


def _read_raw(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return tomllib.loads(_decode(path))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"could not read config at {path}: {e}") from e


def load_config(path: Path | None = None) -> Config:
    """Merge TOML file (if present) with env vars and defaults.

    File values seed the model; ``ANIME_SH_*`` env vars override them because
    pydantic-settings applies env on top of explicitly-passed values.
    """
    path = path or config_path()
    file_values = _read_raw(path)
    try:
        return Config(**file_values)
    except Exception as e:  # pydantic ValidationError et al.
        raise ConfigError(f"invalid config at {path}: {e}") from e


def set_config_value(dotted_key: str, value: str, path: Path | None = None) -> Any:
    """Set ``section.field`` in the config file, validating before writing.

    The value is coerced to the field's declared type, the whole config is
    re-validated, and only then is the file rewritten. Returns the typed value.
    """
    path = path or config_path()
    section, _, field = dotted_key.partition(".")
    if not field or "." in field:
        raise ConfigError(f"key must be 'section.field' (got {dotted_key!r})")
    if section not in Config.model_fields:
        raise ConfigError(f"no such config section: {section!r}")
    sub_model = Config.model_fields[section].annotation
    if field not in getattr(sub_model, "model_fields", {}):
        raise ConfigError(f"no such setting: {section}.{field}")

    typed = _coerce(value, sub_model.model_fields[field].annotation)
    _reject_unknown_choice(dotted_key, typed)
    raw = _read_raw(path)
    text = _decode(path) if path.exists() else ""
    raw.setdefault(section, {})[field] = typed
    # Validate against the *section's* plain model, not the whole `Config`.
    # `Config` is a BaseSettings, so building one consults the environment -- and
    # a matching ANIME_SH_* variable would then supply the value that gets
    # validated while the bad one is what reaches the file. `anime config set
    # ui.theme drakula` reported success and left behind a config that refuses to
    # load. One field in one section is all this function changes, and the
    # sections are independent, so the section is the whole blast radius.
    try:
        sub_model(**raw[section])
    except Exception as e:
        raise ConfigError(f"{dotted_key}={value!r} is invalid: {e}") from e

    # Edit the text in place so comments, ordering and every table the user
    # wrote (including ones this code knows nothing about) survive; rewriting the
    # whole file from the parsed dict is what used to drop them. The result is
    # parsed again and must equal what was intended before it replaces anything.
    new_text = _edit_toml(text, section, field, typed) if text.strip() else _dump_toml(raw)
    try:
        reparsed = tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(
            f"could not safely edit {path} ({e}); set {dotted_key} by hand"
        ) from e
    if reparsed != raw:
        raise ConfigError(
            f"could not safely edit {path} without changing other settings; "
            f"set {dotted_key} by hand"
        )

    _write_atomic(path, new_text)
    return typed


_HEADER_RE = re.compile(r"^\s*\[\[?\s*([^\]]*?)\s*\]\]?\s*(#.*)?$")


def _is_header(line: str) -> bool:
    return bool(_HEADER_RE.match(line.rstrip("\r\n")))


def _header_name(line: str) -> str | None:
    m = _HEADER_RE.match(line.rstrip("\r\n"))
    if not m:
        return None
    name = m.group(1).strip()
    return name[1:-1] if len(name) >= 2 and name[0] == name[-1] and name[0] in "\"'" else name


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _edit_toml(text: str, section: str, field: str, value: Any) -> str:
    """Set ``[section] field = value`` in ``text``, touching nothing else.

    Replaces the existing assignment (keeping a trailing comment), or adds the
    key under the section header, or appends a new ``[section]`` table. The
    caller re-parses the result, so anything this mis-handles is caught rather
    than written.
    """
    eol = _eol(text)
    lines = text.splitlines(keepends=True)
    key_re = re.compile(rf"""^\s*(?:{re.escape(field)}|"{re.escape(field)}"|'{re.escape(field)}')\s*=""")
    start = next(
        (i for i, ln in enumerate(lines) if _header_name(ln) == section), None
    )
    if start is None:
        sep = "" if not text or text.endswith(("\n", "\r")) else eol
        gap = eol if text.strip() else ""
        return f"{text}{sep}{gap}[{section}]{eol}{field} = {_fmt(value)}{eol}"

    end = next((i for i in range(start + 1, len(lines)) if _is_header(lines[i])), len(lines))
    for i in range(start + 1, end):
        if not key_re.match(lines[i]):
            continue
        # The value may span lines (arrays); find the shortest span that parses.
        for j in range(i, min(end, i + 200)):
            chunk = "".join(lines[i : j + 1])
            try:
                old = tomllib.loads(chunk)
            except tomllib.TOMLDecodeError:
                continue
            comment = _trailing_comment(lines[j], old)
            tail = lines[j][len(lines[j].rstrip("\r\n")):] or eol
            indent = lines[i][: len(lines[i]) - len(lines[i].lstrip())]
            new = f"{indent}{field} = {_fmt(value)}{comment}{tail}"
            return "".join(lines[:i]) + new + "".join(lines[j + 1 :])
        break
    new = f"{field} = {_fmt(value)}{eol}"
    if not lines[start].endswith(("\n", "\r")):
        lines[start] += eol
    lines.insert(start + 1, new)
    return "".join(lines)


def _trailing_comment(line: str, parsed: dict[str, Any]) -> str:
    """The ``  # comment`` at the end of an assignment line, or ''."""
    body = line.rstrip("\r\n")
    for idx in (m.start() for m in re.finditer("#", body)):
        try:
            if tomllib.loads(body[:idx]) == parsed:
                gap = body[:idx][len(body[:idx].rstrip()):]
                return (gap or " ") + body[idx:]
        except tomllib.TOMLDecodeError:
            continue
    return ""


def _write_atomic(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` all at once, or not at all.

    Writing in place truncates first, so a crash, a full disk, or an antivirus
    lock mid-write left a half-written config that refused to load — the one
    failure a settings screen must never cause. The new content goes to a
    temporary file beside the target (same directory, so the replace stays on
    one filesystem) and only a successful ``os.replace`` makes it visible.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except OSError as e:
        tmp.unlink(missing_ok=True)
        raise ConfigError(f"could not write config at {path}: {e}") from e


# Settings typed as plain strings that nonetheless accept only a fixed set.
# They stay `str` in the schema so an old config file with an odd value still
# loads (playback falls back to a sane default) — but writing one is a typo, and
# a typo that silently changes behaviour is worse than an error.
_CHOICES: dict[str, tuple[str, ...]] = {
    "player.name": ("mpv", "vlc"),
    "playback.quality": ("best", "1080p", "720p", "480p", "360p", "worst"),
    "playback.audio": ("sub", "dub"),
    "ui.episodes": ("grid", "list", "compact"),
    "ui.density": ("comfortable", "compact"),
}


def choices_for(dotted_key: str) -> tuple[str, ...]:
    """The fixed values ``section.field`` accepts, or () for a free value."""
    return _CHOICES.get(dotted_key, ())


def _reject_unknown_choice(dotted_key: str, typed: Any) -> None:
    allowed = _CHOICES.get(dotted_key)
    if allowed and str(typed) not in allowed:
        raise ConfigError(
            f"{dotted_key} must be one of: {', '.join(allowed)} (got {typed!r})"
        )


def _coerce(value: str, annotation: Any) -> Any:
    """Coerce a CLI string to a config field's type."""
    origin = get_origin(annotation)
    if origin in (list, tuple) or annotation in (list, tuple):
        return [v.strip() for v in value.split(",") if v.strip()]
    # Unwrap Optional[...] to the concrete type.
    if origin is not None:
        args = [a for a in get_args(annotation) if a is not type(None)]
        annotation = args[0] if args else str
    if annotation is bool:
        low = value.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ConfigError(f"expected true/false, got {value!r}")
    if annotation is int:
        try:
            return int(value)
        except ValueError:
            raise ConfigError(f"expected an integer, got {value!r}") from None
    if annotation is float:
        try:
            return float(value)
        except ValueError:
            raise ConfigError(f"expected a number, got {value!r}") from None
    return value


def _dump_toml(data: dict[str, Any]) -> str:
    """Minimal TOML writer for the flat ``[section] key = value`` config shape."""
    lines: list[str] = []
    for section, values in data.items():
        if not isinstance(values, dict):
            continue
        lines.append(f"[{section}]")
        for key, val in values.items():
            lines.append(f"{key} = {_fmt(val)}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _fmt(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, (list, tuple)):
        return "[" + ", ".join(_fmt(v) for v in val) + "]"
    escaped = (
        str(val)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'
