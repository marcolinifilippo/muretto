"""The ``.mulap`` file: one lap trace, as gzip-compressed JSON.

The same file is used for the lap library and for sharing a lap with someone else.
The layout is described in docs/formats/mulap.md; ``VERSION`` goes up whenever a
reader of the old version could misread the new one.

Values are rounded before writing (see ``_DIGITS``): a lap read back equals the one
written to within that precision. Missing values are ``null``.
"""

from __future__ import annotations

import dataclasses
import enum
import gzip
import json
import os
import types
import typing
from pathlib import Path
from typing import Any

from muretto.core.types import ErsMode, LapContext, LapTrace, Wheels

FORMAT = "muretto-lap"
VERSION = 1
SUFFIX = ".mulap"
ORIGINS = ("recorded", "imported")

# Decimal places kept for each channel. Enough for the coach, small on disk.
_DIGITS: dict[str, int | None] = {
    "time_s": 3,
    "speed_kph": 1,
    "throttle": 3,
    "brake": 3,
    "steer": 3,
    "gear": None,
    "x_m": 2,
    "y_m": 2,
    "z_m": 2,
    "drs_open": None,
    "ers_store_pct": 1,
    "ers_mode": None,
    "ers_deployed_mj": 4,
    "ers_harvested_mj": 4,
    "tyre_surface_temp_c": 1,
    "wheel_slip_ratio": 4,
    "wheel_slip_angle_deg": 2,
    "wheel_lat_force_n": 0,
    "gap_ahead_s": 3,
    "safety_car": None,
}
# Channels every trace has; the others may be missing as a whole.
_REQUIRED = {"time_s", "speed_kph", "throttle", "brake", "steer", "gear"}
# Laps from other tools (F1Laps) may come without a trajectory: then every point of
# x, y and z is missing, and the coach says nothing about the line.
_POSITION = {"x_m", "y_m", "z_m"}
_WHEELS = ("tyre_surface_temp_c", "wheel_slip_ratio", "wheel_slip_angle_deg", "wheel_lat_force_n")
_WHEEL_ORDER = ("front_left", "front_right", "rear_left", "rear_right")


class LapFileError(Exception):
    """The file is not a lap muretto can read."""


@dataclasses.dataclass(frozen=True, slots=True)
class LapFile:
    trace: LapTrace
    origin: str  # "recorded" here, or "imported" from someone else
    saved_at: float  # Unix time


def write_lap(path: Path, trace: LapTrace, *, origin: str = "recorded", saved_at: float) -> None:
    """Write atomically: a reader never sees half a file."""
    if origin not in ORIGINS:
        raise ValueError(f"origin must be one of {ORIGINS}, got {origin!r}")
    document = {
        "format": FORMAT,
        "version": VERSION,
        "origin": origin,
        "saved_at": round(saved_at, 3),
        "step_m": trace.step_m,
        "points": len(trace),
        "context": _encode(trace.context),
        "channels": {name: _encode_channel(name, getattr(trace, name)) for name in _DIGITS},
    }
    data = gzip.compress(json.dumps(document, separators=(",", ":")).encode("utf-8"), mtime=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def read_lap(path: Path) -> LapFile:
    try:
        document = json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, EOFError, gzip.BadGzipFile, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise LapFileError(f"{path}: not a lap file ({exc})") from exc
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise LapFileError(f"{path}: not a lap file")
    if document.get("version") != VERSION:
        raise LapFileError(
            f"{path}: lap file version {document.get('version')}, this muretto reads {VERSION}"
        )
    try:
        points = int(document["points"])
        step_m = float(document["step_m"])
        channels = document["channels"]
        trace = LapTrace(
            context=_decode(LapContext, document["context"]),
            step_m=step_m,
            distance_m=tuple(i * step_m for i in range(points)),
            **{
                name: _decode_channel(name, channels.get(name))
                for name in _DIGITS
                if name not in _POSITION
            },
            **{name: _position(channels.get(name), points) for name in _POSITION},
        )
        origin = document["origin"]
        if origin not in ORIGINS:
            raise ValueError(f"unknown origin {origin!r}")
        return LapFile(trace=trace, origin=origin, saved_at=float(document["saved_at"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise LapFileError(f"{path}: damaged lap file ({exc})") from exc


# ------------------------------------------------------------------- channels


def _encode_channel(name: str, values: tuple[Any, ...] | None) -> list[Any] | None:
    if values is None:
        return None
    digits = _DIGITS[name]
    if name in _WHEELS:
        return [
            None if w is None else [round(getattr(w, side), digits) for side in _WHEEL_ORDER]
            for w in values
        ]
    if name == "ers_mode":
        return [None if v is None else v.value for v in values]
    if digits is None:
        return list(values)
    return [None if v is None else round(v, digits) for v in values]


def _position(values: list[Any] | None, points: int) -> tuple[float | None, ...]:
    if values is None:
        return (None,) * points
    return tuple(None if v is None else float(v) for v in values)


def _decode_channel(name: str, values: list[Any] | None) -> tuple[Any, ...] | None:
    if values is None:
        if name in _REQUIRED:
            raise ValueError(f"channel {name} is missing")
        return None
    if name in _WHEELS:
        return tuple(None if w is None else Wheels(*map(float, w)) for w in values)
    if name == "ers_mode":
        return tuple(None if v is None else ErsMode(v) for v in values)
    if name == "gear":
        return tuple(None if v is None else int(v) for v in values)
    if name in ("drs_open", "safety_car"):
        return tuple(None if v is None else bool(v) for v in values)
    return tuple(None if v is None else float(v) for v in values)


# ------------------------------------------------------------------- context


def _encode(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _encode(getattr(value, f.name)) for f in dataclasses.fields(value)}
    return value


def _decode(cls: type, data: dict[str, Any]) -> Any:
    """Build ``cls`` from ``data``, following the field types. Unknown keys are left out."""
    if not isinstance(data, dict):
        raise TypeError(f"{cls.__name__} must be an object")
    hints = typing.get_type_hints(cls)
    known = {f.name for f in dataclasses.fields(cls)}
    return cls(
        **{key: _decode_value(hints[key], value) for key, value in data.items() if key in known}
    )


def _decode_value(hint: Any, value: Any) -> Any:
    if value is None:
        return None
    if typing.get_origin(hint) in (typing.Union, types.UnionType):
        options = [a for a in typing.get_args(hint) if a is not type(None)]
        hint = options[0] if len(options) == 1 else hint
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        return hint(value)
    if isinstance(hint, type) and dataclasses.is_dataclass(hint):
        return _decode(hint, value)
    if typing.get_origin(hint) is tuple:
        return tuple(value)
    if hint is float:
        return float(value)
    if hint is int:
        return int(value)
    if hint is bool:
        return bool(value)
    return value
