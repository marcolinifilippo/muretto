"""Loading of ``config.toml``.

The core only knows the sections it needs itself. Every other area declares a
frozen dataclass for its own section in its own folder and reads it with
``config.section("radio", RadioConfig)``: field defaults are the default values,
type hints are checked, unknown keys are rejected (they are usually typos), and a
``__post_init__`` that raises ``ValueError`` is the place for range checks.
"""

from __future__ import annotations

import dataclasses
import os
import tomllib
import types
import typing
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path("config.toml")
ENV_VAR = "MURETTO_CONFIG"

# A config key whose name contains one of these holds a secret: never log its value.
SECRET_MARKERS = ("key", "token", "secret", "password")

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


class ConfigError(Exception):
    """The configuration file is wrong. The message is meant for the user."""


@dataclass(frozen=True, slots=True)
class DriverConfig:
    name: str = "Driver"
    language: str = "it"
    # What to call the teammate the game names "Utente" (empty: leave the game's name).
    teammate_name: str = ""


@dataclass(frozen=True, slots=True)
class TelemetryConfig:
    host: str = "0.0.0.0"
    port: int = 20777
    publish_hz: float = 5.0  # how often state.updated is published
    ptt_action: int = 1  # the UDP Action (1-12) held to talk to the engineer
    recordings_directory: str = "recordings"
    # Save the raw packets to a recording in recordings_directory while muretto runs.
    save_recording: bool = False
    # Every packet is also sent as it is to these "host:port" addresses (another telemetry
    # program next to muretto). A destination that is not there never slows muretto down.
    forward: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError(f"port must be between 1 and 65535, got {self.port}")
        destinations = parse_destinations(self.forward)
        for host, port in destinations:
            if port == self.port and _same_host(host, self.host):
                raise ValueError(
                    f"forward {host}:{port} is the address muretto listens on: "
                    "every packet would come back to muretto"
                )
        if not 1 <= self.publish_hz <= 60:
            raise ValueError(f"publish_hz must be between 1 and 60, got {self.publish_hz}")
        if not 1 <= self.ptt_action <= 12:
            raise ValueError(f"ptt_action must be between 1 and 12, got {self.ptt_action}")


def parse_destination(text: str) -> tuple[str, int]:
    """Split "host:port" (IPv4 address or name). Raises ``ValueError`` if it is not one."""
    host, sep, port_text = text.strip().rpartition(":")
    host = host.strip()
    if not sep or not host or not port_text.strip().isdigit() or " " in host:
        raise ValueError(f"forward {text!r} must look like host:port, for example 127.0.0.1:20778")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError(f"forward {text!r}: the port must be between 1 and 65535")
    return host, port


def parse_destinations(items: list[str]) -> list[tuple[str, int]]:
    """The valid destinations of ``[telemetry] forward``, without repeats, in order."""
    found: list[tuple[str, int]] = []
    for item in items:
        destination = parse_destination(item)
        if destination not in found:
            found.append(destination)
    return found


_LOCAL = {"127.0.0.1", "localhost"}


def _same_host(destination: str, listening: str) -> bool:
    """True if packets sent to ``destination`` would arrive on the ``listening`` address."""
    destination, listening = destination.lower(), listening.lower()
    if destination == listening:
        return True
    return destination in _LOCAL and listening in _LOCAL | {"0.0.0.0", ""}


@dataclass(frozen=True, slots=True)
class LoggingConfig:
    level: str = "INFO"
    directory: str = "logs"

    def __post_init__(self) -> None:
        if self.level not in LOG_LEVELS:
            raise ValueError(f"level must be one of {', '.join(LOG_LEVELS)}, got {self.level!r}")


@dataclass(frozen=True, slots=True)
class Config:
    path: Path | None  # None when no file was found and defaults are in use
    driver: DriverConfig = field(default_factory=DriverConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    raw: Mapping[str, Any] = field(default_factory=dict, repr=False)  # repr=False: secrets

    def section[T](self, name: str, cls: type[T]) -> T:
        """Parse ``[name]`` into the dataclass ``cls``. A missing section gives defaults."""
        return parse_section(name, cls, self.raw.get(name, {}), self.path)

    def secrets(self) -> frozenset[str]:
        """Every secret value in the file, so the log can redact them."""
        found: set[str] = set()
        _collect_secrets(self.raw, found)
        return frozenset(found)


def resolve_path(explicit: Path | str | None = None) -> Path:
    """Where the config file is expected: argument, then environment, then ./config.toml."""
    if explicit is not None:
        return Path(explicit)
    return Path(os.environ.get(ENV_VAR) or DEFAULT_PATH)


def load_config(path: Path | str | None = None) -> Config:
    """Load the configuration. A missing file is not an error: defaults apply."""
    resolved = resolve_path(path)
    if not resolved.is_file():
        return Config(path=None)
    try:
        with resolved.open("rb") as handle:
            raw = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{resolved}: not valid TOML: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"{resolved}: cannot be read: {exc}") from exc
    return Config(
        path=resolved,
        driver=parse_section("driver", DriverConfig, raw.get("driver", {}), resolved),
        telemetry=parse_section("telemetry", TelemetryConfig, raw.get("telemetry", {}), resolved),
        logging=parse_section("logging", LoggingConfig, raw.get("logging", {}), resolved),
        raw=raw,
    )


def parse_section[T](name: str, cls: type[T], data: Any, path: Path | None = None) -> T:
    where = f"{path or DEFAULT_PATH}: [{name}]"
    if not isinstance(data, Mapping):
        raise ConfigError(f"{where} must be a table, found {_describe(data)}")
    hints = typing.get_type_hints(cls)
    known = [f.name for f in dataclasses.fields(cls)]  # type: ignore[arg-type]
    unknown = sorted(set(data) - set(known))
    if unknown:
        raise ConfigError(
            f"{where} unknown key {unknown[0]!r}. Valid keys: {', '.join(known) or '(none)'}"
        )
    for key, value in data.items():
        if not _matches(value, hints[key]):
            raise ConfigError(
                f"{where} {key} must be {_type_name(hints[key])}, found {_describe(value)}"
            )
    try:
        return cls(**data)
    except TypeError as exc:  # a required field (no default) is missing
        raise ConfigError(f"{where} {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"{where} {exc}") from exc


def _matches(value: Any, expected: Any) -> bool:
    origin = typing.get_origin(expected)
    if origin in (typing.Union, types.UnionType):
        return any(_matches(value, option) for option in typing.get_args(expected))
    if expected is type(None):
        return value is None
    if origin in (list, tuple):
        args = [a for a in typing.get_args(expected) if a is not Ellipsis]
        return isinstance(value, list) and all(
            any(_matches(item, arg) for arg in args) for item in value
        )
    if origin is dict:
        return isinstance(value, dict)
    if expected is bool:
        return isinstance(value, bool)
    if expected is int:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected is float:
        return isinstance(value, int | float) and not isinstance(value, bool)
    if expected is str:
        return isinstance(value, str)
    return True  # a type we do not check: leave it to the dataclass


def _type_name(expected: Any) -> str:
    names = {str: "a string", int: "an integer", float: "a number", bool: "true or false"}
    if expected in names:
        return names[expected]
    origin = typing.get_origin(expected)
    if origin in (typing.Union, types.UnionType):
        options = [a for a in typing.get_args(expected) if a is not type(None)]
        return " or ".join(_type_name(option) for option in options)
    if origin in (list, tuple):
        return "a list"
    if origin is dict:
        return "a table"
    return str(expected)


def _describe(value: Any) -> str:
    if isinstance(value, Mapping):
        return "a table"
    if isinstance(value, list):
        return "a list"
    return repr(value)


def _collect_secrets(node: Any, found: set[str], secret: bool = False) -> None:
    if isinstance(node, Mapping):
        for key, value in node.items():
            marked = secret or any(marker in str(key).lower() for marker in SECRET_MARKERS)
            _collect_secrets(value, found, marked)
    elif isinstance(node, list):
        for item in node:
            _collect_secrets(item, found, secret)
    elif secret and isinstance(node, str) and node:
        found.add(node)
