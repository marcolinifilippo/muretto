"""What each corner does to the tyres, wheel by wheel (phase C).

Measured on the player's laps only: the game sends wheel slip just for the player's
car. For every corner of the map and every wheel:
- locking: metres braking with the wheel turning much slower than the car;
- wheelspin: metres on the throttle with the wheel turning much faster;
- sliding: metres with a slip angle past what the tyre takes when gripping;
- temperature: the hottest surface temperature, and how much it rose in the tract;
- work: the energy the tyre spends sliding sideways against the road, the sideways
  force times the tangent of the slip angle along the distance. It is the index of
  how much a corner costs the tyre.

Why that work: on the five clean laps at Silverstone (qualifying and race, soft and
medium) it puts the four tyres in the order of their measured wear on every lap
(front left far first: most fast corners turn right), and wear = k x work fits the
twenty wheel-laps to about one point, the resolution the game gives. Adding the
work along the tyre (braking and traction slip) does not fit better.

Limits come from a race and a qualifying lap at Silverstone (controller, no ABS,
no traction control): under braking the fronts sit around -0.15 to -0.25 of slip
ratio at the limit, while real lockups go to -0.6 and beyond for 35 to 50 m; the
rears spin to 0.10-0.15 out of slow corners on every lap, past 0.25 when the car
steps out. In a time trial the game keeps every tyre at 93 °C: a temperature that
never moves is treated as unknown.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from muretto.coach.corners import BRAKE_ON, Corner, CornerMap
from muretto.core.types import LapTrace, Wheels

WHEELS = ("front_left", "front_right", "rear_left", "rear_right")
MIN_SPEED_KPH = 50.0  # below this the slip ratio says little (pit exit, a spin)


@dataclass(frozen=True, slots=True)
class TyreLimits:
    lock_ratio: float = 0.3  # slip ratio below minus this, braking, is a lockup
    spin_ratio: float = 0.2  # slip ratio above this, on the throttle, is wheelspin
    slide_front_deg: float = 11.0  # the fronts reach about 10 degrees in fast corners
    slide_rear_deg: float = 6.0  # the rears about 4 to 5


@dataclass(frozen=True, slots=True)
class WheelMeasures:
    """One wheel through one corner. None where the lap has no data for it."""

    lock_m: float | None
    lock_peak: float | None  # the most negative slip ratio while braking
    spin_m: float | None
    spin_peak: float | None  # the highest slip ratio on the throttle
    slide_m: float | None
    slide_peak_deg: float | None  # the largest slip angle, either side
    temp_peak_c: float | None
    temp_rise_c: float | None  # hottest in the tract minus the temperature at its start
    work_kj: float | None = None  # sideways sliding work, kilojoules


@dataclass(frozen=True, slots=True)
class CornerTyres:
    corner: Corner
    wheels: tuple[WheelMeasures, ...]  # in the order of ``WHEELS``

    def wheel(self, name: str) -> WheelMeasures:
        return self.wheels[WHEELS.index(name)]


def tyre_measures(
    lap: LapTrace, corner_map: CornerMap, limits: TyreLimits | None = None
) -> tuple[CornerTyres, ...] | None:
    """The tyre measures of every corner, or None for a lap without wheel slip
    (any car but the player's)."""
    if lap.wheel_slip_ratio is None and lap.wheel_slip_angle_deg is None:
        return None
    limits = limits or TyreLimits()
    temps = lap.tyre_surface_temp_c if _temperature_moves(lap) else None
    return tuple(
        CornerTyres(
            corner=corner,
            wheels=tuple(
                _wheel(lap, list(_points(lap, corner_map, position)), name, temps, limits)
                for name in WHEELS
            ),
        )
        for position, corner in enumerate(corner_map.corners)
    )


def lap_work(corners: tuple[CornerTyres, ...]) -> Wheels | None:
    """The sideways work of the whole lap, wheel by wheel, kilojoules: the corners'
    tracts cover the lap. None when a wheel has no work in some corner."""
    totals = []
    for name in WHEELS:
        works = [corner.wheel(name).work_kj for corner in corners]
        if not works or any(w is None for w in works):
            return None
        totals.append(sum(works))  # type: ignore[arg-type]
    return Wheels(*totals)


def _points(lap: LapTrace, corner_map: CornerMap, position: int) -> Iterator[int]:
    """The grid indexes of a corner's tract, in driving order."""
    size, step = len(lap), lap.step_m
    for start_m, end_m in corner_map.tract_parts(position):
        yield from range(min(round(start_m / step), size), min(round(end_m / step), size))


def _wheel(
    lap: LapTrace,
    points: list[int],
    name: str,
    temps: tuple[Wheels | None, ...] | None,
    limits: TyreLimits,
) -> WheelMeasures:
    step = lap.step_m
    front = name.startswith("front")

    def value(channel: tuple[Wheels | None, ...] | None, k: int) -> float | None:
        if channel is None or channel[k] is None:
            return None
        speed = lap.speed_kph[k]
        if speed is None or speed < MIN_SPEED_KPH:
            return None
        return getattr(channel[k], name)

    def pedal(channel: tuple[float | None, ...], k: int) -> bool:
        return (channel[k] or 0.0) > BRAKE_ON

    ratios = [(k, r) for k in points if (r := value(lap.wheel_slip_ratio, k)) is not None]
    braking = [r for k, r in ratios if pedal(lap.brake, k)]
    driving = [r for k, r in ratios if pedal(lap.throttle, k)]
    angles = [abs(a) for k in points if (a := value(lap.wheel_slip_angle_deg, k)) is not None]
    slide_limit = limits.slide_front_deg if front else limits.slide_rear_deg

    work = None
    if lap.wheel_lat_force_n is not None and lap.wheel_slip_angle_deg is not None:
        forces = [
            (f, a)
            for k in points
            if (f := value(lap.wheel_lat_force_n, k)) is not None
            and (a := value(lap.wheel_slip_angle_deg, k)) is not None
        ]
        if forces:
            work = sum(abs(f * math.tan(math.radians(a))) for f, a in forces) * step / 1000

    temp_peak = temp_rise = None
    if temps is not None:
        known = [getattr(temps[k], name) for k in points if temps[k] is not None]
        if known:
            temp_peak, temp_rise = max(known), max(known) - known[0]

    return WheelMeasures(
        lock_m=_metres(braking, lambda r: r < -limits.lock_ratio, step, ratios),
        lock_peak=min(braking) if braking else None,
        spin_m=_metres(driving, lambda r: r > limits.spin_ratio, step, ratios),
        spin_peak=max(driving) if driving else None,
        slide_m=_metres(angles, lambda a: a > slide_limit, step, angles),
        slide_peak_deg=max(angles) if angles else None,
        temp_peak_c=temp_peak,
        temp_rise_c=temp_rise,
        work_kj=work,
    )


def _metres(
    values: list[float], over: Callable[[float], bool], step: float, known: list
) -> float | None:
    """Metres where ``over`` holds; None when the wheel has no data in the tract."""
    if not known:
        return None
    return sum(step for v in values if over(v))


def _temperature_moves(lap: LapTrace) -> bool:
    """False when the game holds the tyres at one temperature (time trial)."""
    if lap.tyre_surface_temp_c is None:
        return False
    seen = {w for w in lap.tyre_surface_temp_c if w is not None}
    return len(seen) > 1
