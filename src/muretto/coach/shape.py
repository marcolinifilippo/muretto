"""How each corner of the map is made, in words a driver uses.

For every corner of the map, measured on the lap the map comes from: the direction
(from the steering at the slowest point), the gear there, the kind (hairpin, chicane,
slow, medium, fast, almost flat), what comes just before and just after it ("after the
hairpin", "at the end of the long straight") and the name the corner is known by, when
it has one (``data/corner_names.json``). Radio, tools and the minimap all read these
fields, so a corner is described the same way everywhere.

A value that cannot be measured is None: a lap with no steering has no direction, a lap
with no gear no gear. The model is told never to describe a corner the tools did not.
"""

from __future__ import annotations

import json
import math
import re
import statistics
from dataclasses import replace
from functools import cache
from pathlib import Path

from muretto.coach.corners import Corner, CornerMap, CornerShape, Neighbour
from muretto.core.types import LapTrace

NAMES = Path(__file__).parent / "data" / "corner_names.json"

# Kinds of corner, by the slowest speed (km/h). One table, tuned on the laps of Shanghai,
# Sakhir, Losail and Abu Dhabi.
HAIRPIN_MAX_KPH = 100.0  # and the car turns HAIRPIN_TURN_DEG or more
HAIRPIN_TURN_DEG = 110.0
HAIRPIN_NO_HEADING_KPH = 65.0  # without the position of the car, only a very slow corner
SLOW_MAX_KPH = 110.0
MEDIUM_MAX_KPH = 170.0
FAST_MAX_KPH = 240.0  # from here on, the corner is almost flat out
CHICANE_GAP_M = 120.0  # two opposite corners this close (apex to apex) make a chicane
CHICANE_MAX_KPH = 200.0
CHICANE_TURN_DEG = 90.0  # and neither turns the car more than this: else they are two corners
LONG_STRAIGHT_M = 600.0
STRAIGHT_M = 250.0  # a gap this short is not a straight: the next corner "follows"
FULL_THROTTLE = 0.95
STEER_MIN = 0.03  # less is a straight (steering from -1 to 1)
GEARS = {1: "1st", 2: "2nd", 3: "3rd"}

KINDS = ("hairpin", "chicane", "slow", "medium", "fast", "almost_flat")
KIND_TEXT = {
    "hairpin": "hairpin",
    "chicane": "chicane",
    "slow": "slow",
    "medium": "medium-speed",
    "fast": "fast",
    "almost_flat": "almost flat-out",
}


def with_shapes(corners: CornerMap, trace: LapTrace, track_name: str | None) -> CornerMap:
    """The map with the shape of each corner, measured on ``trace`` (the lap it was made from)."""
    if not corners.corners:
        return corners
    found = corners.corners
    count = len(found)
    length = corners.track_length_m
    directions = [_direction(trace, c.apex_m) for c in found]
    gears = [_gear(trace, c.apex_m) for c in found]
    turns = [_heading_change(trace, c.apex_m, length) for c in found]
    kinds = [_kind(c, turn) for c, turn in zip(found, turns, strict=True)]
    for k in range(count):  # a chicane: two corners the other way round, close together
        after = (k + 1) % count
        gap = (found[after].apex_m - found[k].apex_m) % length
        if (
            after != k
            and gap <= CHICANE_GAP_M
            and directions[k] is not None
            and directions[after] is not None
            and directions[k] != directions[after]
            and found[k].min_speed_kph < CHICANE_MAX_KPH
            and found[after].min_speed_kph < CHICANE_MAX_KPH
            and all(t is None or t <= CHICANE_TURN_DEG for t in (turns[k], turns[after]))
        ):
            kinds[k] = kinds[after] = "chicane"
    exits = [_exit_m(trace, c, found[(k + 1) % count], length) for k, c in enumerate(found)]
    shaped = []
    for k, corner in enumerate(found):
        before_k, after_k = (k - 1) % count, (k + 1) % count
        before = _neighbour(
            found,
            kinds,
            before_k,
            k,
            gap=(corner.entry_m - exits[before_k]) % length,
            apart=(corner.apex_m - found[before_k].apex_m) % length,
        )
        after = _neighbour(
            found,
            kinds,
            after_k,
            k,
            gap=(found[after_k].entry_m - exits[k]) % length,
            apart=(found[after_k].apex_m - corner.apex_m) % length,
        )
        shape = CornerShape(
            direction=directions[k],
            gear=gears[k],
            kind=kinds[k],
            heading_change_deg=turns[k],
            before=before,
            after=after,
            name=name_of(track_name, corner.label),
        )
        shaped.append(replace(corner, shape=shape))
    return replace(corners, corners=tuple(shaped))


def _window(trace: LapTrace, at_m: float, back_m: float, ahead_m: float) -> range:
    step = trace.step_m
    first = max(0, round((at_m - back_m) / step))
    last = min(len(trace) - 1, round((at_m + ahead_m) / step))
    return range(first, last + 1)


def _direction(trace: LapTrace, apex_m: float) -> str | None:
    """Which way the wheel is turned at the slowest point: the sign of the three strongest
    inputs within 25 m (the slowest point is rarely exactly in the middle of the corner)."""
    steers = [trace.steer[i] for i in _window(trace, apex_m, 25.0, 25.0)]
    strongest = sorted((v for v in steers if v is not None), key=abs, reverse=True)[:3]
    if not strongest:
        return None
    steer = statistics.mean(strongest)
    if abs(steer) < STEER_MIN:
        return None
    return "right" if steer > 0 else "left"


def _gear(trace: LapTrace, apex_m: float) -> int | None:
    """The lowest gear within 10 m of the slowest point: the one the corner is taken in."""
    values = [trace.gear[i] for i in _window(trace, apex_m, 10.0, 10.0)]
    gears = [v for v in values if v is not None and v > 0]
    return min(gears) if gears else None


def _position(trace: LapTrace, at_m: float, length: float) -> tuple[float, float] | None:
    index = round((at_m % length) / trace.step_m)
    if not 0 <= index < len(trace):
        return None
    x, z = trace.x_m[index], trace.z_m[index]
    return None if x is None or z is None else (x, z)


def _heading_change(trace: LapTrace, apex_m: float, length: float) -> float | None:
    """How many degrees the car turns between 100 m before the slowest point and 100 m after."""
    points = [_position(trace, apex_m + d, length) for d in (-100.0, -40.0, 40.0, 100.0)]
    if any(p is None for p in points):
        return None
    a, b, c, d = points  # type: ignore[misc]
    before = math.atan2(b[1] - a[1], b[0] - a[0])
    after = math.atan2(d[1] - c[1], d[0] - c[0])
    turn = abs(math.degrees(after - before)) % 360.0
    return round(360.0 - turn if turn > 180.0 else turn, 1)


def _kind(corner: Corner, turn: float | None) -> str:
    speed = corner.min_speed_kph
    if turn is not None and speed < HAIRPIN_MAX_KPH and turn >= HAIRPIN_TURN_DEG:
        return "hairpin"
    if turn is None and speed < HAIRPIN_NO_HEADING_KPH:
        return "hairpin"
    if speed < SLOW_MAX_KPH:
        return "slow"
    if speed < MEDIUM_MAX_KPH:
        return "medium"
    if speed < FAST_MAX_KPH:
        return "fast"
    return "almost_flat"


def _exit_m(trace: LapTrace, corner: Corner, following: Corner, length: float) -> float:
    """Where the car is back on full throttle after the corner (the next entry if never)."""
    step = trace.step_m
    start = round(corner.apex_m / step)
    limit = round(((following.entry_m - corner.apex_m) % length) / step)
    for offset in range(limit + 1):
        i = (start + offset) % len(trace)
        throttle, brake = trace.throttle[i], trace.brake[i]
        if throttle is not None and throttle >= FULL_THROTTLE and (brake or 0.0) < 0.05:
            return corner.apex_m + offset * step
    return following.entry_m


def _neighbour(
    corners: tuple[Corner, ...],
    kinds: list[str],
    other: int,
    this: int,
    *,
    gap: float,
    apart: float,
) -> Neighbour:
    if other == this or gap >= LONG_STRAIGHT_M:
        return Neighbour("long_straight", round(gap))
    if gap >= STRAIGHT_M:
        return Neighbour("straight", round(gap))
    return Neighbour("corner", round(apart), corners[other].label, kinds[other])


@cache
def _names() -> dict[str, dict[str, str]]:
    return json.loads(NAMES.read_text(encoding="utf-8"))["tracks"]


def name_of(track_name: str | None, label: str) -> str | None:
    """The name a corner is known by, from the official turns in its label ("12-13")."""
    table = _names().get(track_name or "")
    if not table or not re.fullmatch(r"\d+(-\d+)?", label):
        return None
    ends = [int(n) for n in label.split("-")]
    found: list[str] = []
    for number in range(ends[0], ends[-1] + 1):
        name = table.get(str(number))
        if name and name not in found:
            found.append(name)
    return " / ".join(found) or None


def match_corner(corners: tuple[Corner, ...], asked: str) -> Corner | None:
    """The corner a driver means by "15", "turn 12", "curva 13b", "Copse" or "alla 6"."""
    text = re.sub(r"^(turn|corner|curva|la|alla|dov'è la)\s+", "", asked.casefold()).strip()
    for corner in corners:
        if corner.label.casefold() == text:
            return corner
    for corner in corners:
        name = corner.shape.name if corner.shape else None
        if name and text and text in name.casefold():
            return corner
    if re.fullmatch(r"\d+", text):
        wanted = int(text)
        for corner in corners:
            ends = [int(n) for n in re.findall(r"\d+", corner.label)]
            if len(ends) == 2 and ends[0] <= wanted <= ends[1]:
                return corner
    return None


# ----------------------------------------------------------------- the words


def ordinal_gear(gear: int | None) -> str | None:
    if gear is None:
        return None
    return GEARS.get(gear, f"{gear}th")


def shape_key(corner: Corner) -> str | None:
    """ "left_2": the short form for the radio, translated by ``[terms.shape]`` of the catalog."""
    shape = corner.shape
    if shape is None or shape.direction is None or shape.gear is None:
        return None
    return f"{shape.direction}_{min(shape.gear, 8)}"


def short_form(corner: Corner) -> str | None:
    """ "the left in 2nd gear", for the model; None when the corner has no direction or gear."""
    shape = corner.shape
    if shape is None or shape.direction is None or shape.gear is None:
        return None
    return f"the {shape.direction} in {ordinal_gear(shape.gear)} gear"


def fields(corner: Corner) -> dict[str, object]:
    """Everything the tools tell about how a corner is made, always the same fields."""
    shape = corner.shape
    return {
        "corner": corner.label,
        "name": shape.name if shape else None,
        "direction": shape.direction if shape else None,
        "gear_at_apex": shape.gear if shape else None,
        "kind": shape.kind if shape else None,
        "min_speed_kph": round(corner.min_speed_kph),
        "turns_degrees": shape.heading_change_deg if shape else None,
        "before": _neighbour_fields(shape.before) if shape else None,
        "after": _neighbour_fields(shape.after) if shape else None,
        "short": short_form(corner),
        "long": long_form(corner),
    }


def _neighbour_fields(neighbour: Neighbour | None) -> dict[str, object] | None:
    if neighbour is None:
        return None
    found: dict[str, object] = {"what": neighbour.what, "metres": neighbour.distance_m}
    if neighbour.corner is not None:
        found["corner"] = neighbour.corner
        found["corner_kind"] = neighbour.corner_kind
    return found


def _next_to(neighbour: Neighbour | None, side: str) -> str | None:
    if neighbour is None:
        return None
    if neighbour.what == "corner":
        kind = KIND_TEXT.get(neighbour.corner_kind or "", "")
        return f"{kind} corner {neighbour.corner}, {neighbour.distance_m} m {side}".strip()
    kind = "long straight" if neighbour.what == "long_straight" else "straight"
    return f"a {kind} of {neighbour.distance_m} m"


def long_form(corner: Corner) -> str:
    """A sentence in English for the model to put in its own words."""
    shape = corner.shape
    head = f"Turn {corner.label}"
    if shape is None:
        return f"{head}: {corner.min_speed_kph:.0f} km/h at the slowest point; no more is known."
    if shape.name:
        head += f" ({shape.name})"
    word = KIND_TEXT.get(shape.kind or "")
    if shape.kind == "chicane":
        side = f"a {shape.direction}-hander" if shape.direction else "a corner"
        what = f"{side}, one half of a chicane"
    else:
        noun = f"{shape.direction}-hander" if shape.direction else "corner"
        text_kind = f"{word} " if word else ""
        article = "an" if (text_kind or noun)[0] in "aeiou" else "a"
        what = f"{article} {text_kind}{noun}"
    text = f"{head}: {what}, {corner.min_speed_kph:.0f} km/h at the slowest point"
    if shape.gear is not None:
        text += f", in {ordinal_gear(shape.gear)} gear"
    parts = [text]
    before, after = _next_to(shape.before, "before"), _next_to(shape.after, "after")
    if before:
        parts.append(f"Before it: {before}")
    if after:
        parts.append(f"After it: {after}")
    return ". ".join(parts) + "."
