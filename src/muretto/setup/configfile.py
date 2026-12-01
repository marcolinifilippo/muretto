"""Edit ``config.toml`` as text, so the comments of the example file are kept."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path

_SECTION = re.compile(r"^\s*\[([^\[\]]+)\]\s*(#.*)?$")

Value = str | bool | int | float


def literal(value: Value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    return json.dumps(value, ensure_ascii=False)


def set_value(text: str, section: str, key: str, value: Value) -> str:
    """Return ``text`` with ``key = value`` in ``[section]``, replacing or adding it."""
    lines = text.splitlines()
    new_line = f"{key} = {literal(value)}"
    start: int | None = None
    end = len(lines)
    for index, line in enumerate(lines):
        match = _SECTION.match(line)
        if not match:
            continue
        if start is not None:
            end = index
            break
        if match.group(1).strip() == section:
            start = index
    if start is None:
        suffix = ["", f"[{section}]", new_line]
        return "\n".join([*lines, *suffix]).lstrip("\n") + "\n"
    key_line = re.compile(rf"^\s*{re.escape(key)}\s*=")
    last_key = start
    for index in range(start + 1, end):
        if key_line.match(lines[index]):
            lines[index] = new_line
            return "\n".join(lines) + "\n"
        if lines[index].strip() and not lines[index].lstrip().startswith("#"):
            last_key = index
    lines.insert(last_key + 1, new_line)
    return "\n".join(lines) + "\n"


def apply(text: str, edits: Mapping[tuple[str, str], Value]) -> str:
    for (section, key), value in edits.items():
        text = set_value(text, section, key, value)
    tomllib.loads(text)  # a broken result must never reach the disk
    return text


def base_text(target: Path, example: Path | None = None) -> str:
    """Current file if it exists, else the example file, else nothing."""
    if target.is_file():
        return target.read_text(encoding="utf-8")
    candidates = [example] if example else []
    candidates += [target.with_name("config.example.toml"), _project_root() / "config.example.toml"]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return ""


def write(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]
