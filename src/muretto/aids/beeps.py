"""The braking beeps: when each of the three beeps must start.

Pure logic, no audio and no asyncio. From the last position of the car and its speed it works
out when the car reaches each braking point (constant speed from the last sample: on the
recordings of 2 December the error of that guess is under 2.5 m 9 times in 10 at the point
itself, and the same at 5 Hz as at 20 Hz, so the 5 Hz of ``state.updated`` is enough) and
puts the beeps before it in *time*: ``interval_s`` apart, the last one at the point, all of
them ``delay_s`` earlier because the sound needs that long to reach the driver's ears.
"""

from __future__ import annotations

from dataclasses import dataclass

from muretto.aids.brakepoints import BrakeMap, BrakePoint
from muretto.core.interfaces import AudioClip

BEEPS = 3
MIN_SPEED_KPH = 40.0  # slower than this (pit lane, a spin, a restart) nothing is predicted
LATE_S = 0.08  # a beep later than this after its time is dropped: a late beep lies
# Beep tones: two short ones and a longer, higher one that starts exactly at the point.
COUNT_HZ = 880.0
POINT_HZ = 1320.0


@dataclass(frozen=True, slots=True)
class Sample:
    """Where the player was, and how fast, at ``timestamp`` (Unix seconds)."""

    timestamp: float
    distance_m: float
    speed_kph: float


@dataclass(frozen=True, slots=True)
class Beep:
    at: float  # Unix seconds: when the sound must start
    index: int  # 0 for the first, ``BEEPS - 1`` for the one at the point
    label: str  # the corner
    cross_at: float  # when the car reaches the braking point

    @property
    def key(self) -> tuple[str, int]:
        return (self.label, self.index)


def crossings(
    points: tuple[BrakePoint, ...],
    length_m: float,
    sample: Sample,
    horizon_s: float,
) -> list[tuple[BrakePoint, float]]:
    """The braking points the car reaches within ``horizon_s`` of the sample, with the time it
    gets there, soonest first. Empty if the car is too slow to say."""
    if sample.speed_kph < MIN_SPEED_KPH or length_m <= 0:
        return []
    speed = sample.speed_kph / 3.6
    found = []
    for point in points:
        ahead = (point.distance_m - sample.distance_m) % length_m
        seconds = ahead / speed
        if seconds <= horizon_s:
            found.append((point, sample.timestamp + seconds))
    found.sort(key=lambda item: item[1])
    return found


class BeepPlanner:
    def __init__(self, interval_s: float = 0.5, count: int = BEEPS) -> None:
        self.interval_s = interval_s
        self.count = count

    @property
    def countdown_s(self) -> float:
        """From the first beep to the point."""
        return (self.count - 1) * self.interval_s

    def plan(
        self, brake_map: BrakeMap, sample: Sample, *, delay_s: float, horizon_s: float = 4.0
    ) -> list[Beep]:
        """The beeps to come for the braking points ahead, soonest first.

        A corner whose countdown would start before the car has reached the braking point of
        the corner before it has no countdown: two overlapping counts say nothing.
        """
        beeps: list[Beep] = []
        previous = float("-inf")
        for point, cross in crossings(
            brake_map.points, brake_map.length_m, sample, horizon_s + self.countdown_s + delay_s
        ):
            if cross - self.countdown_s < previous + 0.2:
                continue
            previous = cross
            for index in range(self.count):
                offset = (self.count - 1 - index) * self.interval_s
                beeps.append(Beep(cross - offset - delay_s, index, point.label, cross))
        return beeps

    def zone_within(
        self,
        brake_map: BrakeMap,
        sample: Sample,
        *,
        now: float,
        seconds: float,
        delay_s: float,
    ) -> bool:
        """True if a countdown starts within ``seconds`` from ``now``, or is going on: a phrase
        that would be spoken over it must wait."""
        for _, cross in crossings(
            brake_map.points, brake_map.length_m, sample, now - sample.timestamp + seconds + 8.0
        ):
            first = cross - self.countdown_s - delay_s
            if first <= now + seconds and cross - delay_s + 0.3 >= now:
                return True
        return False


def count_beep() -> AudioClip:
    from muretto.conversation.beeps import tone

    return tone([COUNT_HZ], each_s=0.06)


def point_beep() -> AudioClip:
    from muretto.conversation.beeps import tone

    return tone([POINT_HZ], each_s=0.11)
