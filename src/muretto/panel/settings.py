"""Read and write ``config.toml`` for the settings page.

Writing goes through ``tomlkit`` so the comments of the file stay, and nothing reaches the
disk before the result has been checked with the same loaders ``muretto run`` uses.
Secrets (see ``schema.is_secret``) are never returned: the page only learns whether one
is set, and can replace it or clear it.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit

from muretto.core.config import ConfigError, load_config
from muretto.panel.schema import Field, Section, build_schema, example_path

REDACTED = "[REDACTED]"


class SettingsError(Exception):
    """The change cannot be saved. The message is meant for the user, in Italian."""


@dataclass(frozen=True, slots=True)
class SaveResult:
    changed: list[str]  # "section.key" of every value that changed
    restart_run: bool
    restart_panel: bool
    backup: str | None
    reload_run: bool = False  # only [aids] changed: a running ``run`` can read it again
    reload_voice: bool = False  # the running engineer can change voice by itself


def _section_classes() -> dict[str, type]:
    from muretto.aids.config import AidsConfig
    from muretto.coach.config import CoachConfig
    from muretto.conversation.config import ConversationConfig, LLMConfig
    from muretto.dashboard.config import DashboardConfig
    from muretto.discord.config import DiscordConfig
    from muretto.panel.config import PanelConfig
    from muretto.radio.config import AudioConfig, RadioConfig
    from muretto.report.config import ReportConfig
    from muretto.setup.config import SystemConfig
    from muretto.strategy.config import StrategyConfig

    return {
        "radio": RadioConfig,
        "audio": AudioConfig,
        "conversation": ConversationConfig,
        "llm": LLMConfig,
        "strategy": StrategyConfig,
        "coach": CoachConfig,
        "aids": AidsConfig,
        "report": ReportConfig,
        "dashboard": DashboardConfig,
        "discord": DiscordConfig,
        "system": SystemConfig,
        "panel": PanelConfig,
    }


def validate_file(path: Path) -> None:
    """Load ``path`` as ``muretto run`` would. Raises ``ConfigError``."""
    from muretto.conversation.config import load_providers

    config = load_config(path)
    for name, cls in _section_classes().items():
        parsed = config.section(name, cls)
        if name == "llm":
            load_providers(parsed, config)  # type: ignore[arg-type]


def _unwrap(node: Any) -> Any:
    """A plain Python value from a tomlkit node."""
    return node.unwrap() if hasattr(node, "unwrap") else node


class SettingsStore:
    def __init__(self, path: Path, example: Path | None = None) -> None:
        self.path = path
        self.example = example or example_path()
        self.schema: list[Section] = build_schema(self.example.read_text(encoding="utf-8"))

    # --------------------------------------------------------------------- read

    def _text(self) -> str:
        source = self.path if self.path.is_file() else self.example
        return source.read_text(encoding="utf-8")

    def _raw(self) -> dict[str, Any]:
        try:
            return tomllib.loads(self._text())
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(f"config.toml non e' un TOML valido: {exc}") from exc

    @staticmethod
    def _lookup(raw: Mapping[str, Any], section: str) -> Mapping[str, Any]:
        node: Any = raw
        for part in section.split("."):
            node = node.get(part, {}) if isinstance(node, Mapping) else {}
        return node if isinstance(node, Mapping) else {}

    def secrets(self) -> set[str]:
        """Every secret value in the file: used to scrub messages, never returned."""
        found: set[str] = set()
        for section in self.schema:
            table = self._lookup(self._raw(), section.name)
            for field in section.fields:
                value = table.get(field.key)
                if field.kind == "secret" and isinstance(value, str) and value:
                    found.add(value)
        return found

    def values(self) -> dict[str, dict[str, Any]]:
        raw = self._raw()
        out: dict[str, dict[str, Any]] = {}
        for section in self.schema:
            table = self._lookup(raw, section.name)
            values: dict[str, Any] = {}
            for field in section.fields:
                value = table.get(field.key, field.default)
                if field.kind == "secret":
                    values[field.key] = {"set": bool(value)}
                elif field.kind == "id":
                    values[field.key] = str(value)
                else:
                    values[field.key] = value
            out[section.name] = values
        return out

    # -------------------------------------------------------------------- write

    def _coerce(self, section: str, field: Field, value: Any) -> Any:
        where = f"{section}.{field.key}"
        kind = field.kind
        if kind == "bool":
            if isinstance(value, bool):
                return value
        elif kind == "int":
            if isinstance(value, float) and value.is_integer():
                return int(value)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        elif kind == "id":
            if isinstance(value, str) and value.strip().isdigit():
                return int(value.strip())
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        elif kind == "float":
            if isinstance(value, int | float) and not isinstance(value, bool):
                return float(value)
        elif kind in ("str", "choice", "device", "voice"):
            if isinstance(value, str):
                if kind == "choice" and value not in field.choices:
                    raise SettingsError(f"{where}: scegli uno tra {', '.join(field.choices)}")
                return value
        elif kind == "list" and isinstance(value, list) and all(isinstance(i, str) for i in value):
            bad = [i for i in value if field.choices and i not in field.choices]
            if bad:
                raise SettingsError(f"{where}: valori non validi: {', '.join(bad)}")
            return value
        raise SettingsError(f"{where}: il tipo del valore non e' giusto")

    def save(self, changes: Mapping[str, Mapping[str, Any]], running: bool = False) -> SaveResult:
        """Apply ``changes`` ({section: {key: value}}) if the result loads.

        Raises ``SettingsError`` when it does not, and then nothing is written.

        A secret is replaced by a string, cleared by ``{"clear": true}``, and kept when it
        is absent or ``null``.
        """
        fields = {(s.name, f.key): f for s in self.schema for f in s.fields}
        doc = tomlkit.parse(self._text())
        current = self._raw()
        changed: list[str] = []
        for section, table in changes.items():
            if not isinstance(table, Mapping):
                raise SettingsError(f"{section}: formato non valido")
            for key, value in table.items():
                field = fields.get((section, key))
                if field is None:
                    raise SettingsError(f"{section}.{key}: campo sconosciuto")
                if field.kind == "secret":
                    if value is None:
                        continue
                    if isinstance(value, Mapping) and value.get("clear") is True:
                        value = ""
                    elif not isinstance(value, str):
                        raise SettingsError(f"{section}.{key}: il tipo del valore non e' giusto")
                    elif not value:
                        continue  # an empty box means "leave it as it is"
                else:
                    value = self._coerce(section, field, value)
                before = self._lookup(current, section).get(key, field.default)
                if field.kind == "id":
                    before = int(before)
                if value == before:
                    continue
                self._set(doc, section, key, value)
                changed.append(f"{section}.{key}")
        if not changed:
            return SaveResult([], False, False, None)

        text = tomlkit.dumps(doc)
        old_secrets = self.secrets()
        new_secrets = {
            v
            for s in self.schema
            for f in s.fields
            for v in [self._lookup(tomllib.loads(text), s.name).get(f.key)]
            if f.kind == "secret" and isinstance(v, str) and v
        }
        self._check(text, old_secrets | new_secrets)
        backup = self._write(text)
        live = ("radio.voice_it", "radio.voice_en", "radio.voice_rate")
        others = [c for c in changed if c not in live and not c.startswith(("panel.", "aids."))]
        return SaveResult(
            changed=changed,
            restart_run=running and bool(others),
            restart_panel=any(c.startswith("panel.") for c in changed),
            backup=backup,
            reload_run=running and not others and any(c.startswith("aids.") for c in changed),
            reload_voice=running and not others and any(c in live for c in changed),
        )

    @staticmethod
    def _set(doc: Any, section: str, key: str, value: Any) -> None:
        node = doc
        for part in section.split("."):
            if part not in node:
                node[part] = tomlkit.table()
            node = node[part]
        node[key] = value

    def _check(self, text: str, secrets: set[str]) -> None:
        """Load ``text`` with the real loaders, in a temporary file next to the target."""
        directory = self.path.parent if self.path.parent.is_dir() else Path(tempfile.gettempdir())
        handle, name = tempfile.mkstemp(prefix=".config-check-", suffix=".toml", dir=directory)
        os.close(handle)
        probe = Path(name)
        try:
            probe.write_text(text, encoding="utf-8", newline="\n")
            validate_file(probe)
        except ConfigError as exc:
            message = str(exc).replace(str(probe), "config.toml")
            for secret in sorted(secrets, key=len, reverse=True):
                message = message.replace(secret, REDACTED)
            raise SettingsError(message) from exc
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(f"il risultato non e' un TOML valido: {exc}") from exc
        finally:
            probe.unlink(missing_ok=True)

    def _write(self, text: str) -> str | None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        backup: str | None = None
        if self.path.is_file():
            backup_path = self.path.with_name(self.path.name + ".bak")
            shutil.copyfile(self.path, backup_path)
            backup = backup_path.name
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, self.path)
        return backup
