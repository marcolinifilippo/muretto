"""Holes in a lap: up to 50 m are filled, more are not, and the coach says why."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from muretto.coach.fit import HOLE, INVALID, PIT_LANE, TIME, mend, unfit
from muretto.coach.reference import clean
from muretto.coach.session import SessionCoach
from muretto.core.testing import sample_lap_trace
from muretto.telemetry.laps import traces_from_recording

MONACO = Path(__file__).parent / "data" / "monaco_time_trial.murec.gz"
CHANNELS = ("time_s", "speed_kph", "throttle", "brake", "steer", "gear", "x_m", "y_m", "z_m")


def with_hole(trace, start, count):
    """The lap with ``count`` grid points missing from ``start`` (every channel)."""
    changes = {}
    for name in CHANNELS:
        column = list(getattr(trace, name))
        column[start : start + count] = [None] * count
        changes[name] = tuple(column)
    return dataclasses.replace(trace, **changes)


def test_a_hole_of_50_m_is_filled_by_interpolation():
    whole = sample_lap_trace()
    holed = with_hole(whole, 20, 9)  # nine points missing: 50 m between the known ones
    assert not holed.complete and not clean(holed)
    mended = mend(holed)
    assert mended.complete and clean(mended) and unfit(mended) is None
    for name in ("time_s", "speed_kph", "throttle"):
        assert getattr(mended, name)[24] == pytest.approx(getattr(whole, name)[24], abs=0.5)
    assert mended.gear[20] == whole.gear[19] or mended.gear[20] == whole.gear[29]


def test_a_longer_hole_is_left_and_reported_in_metres():
    holed = with_hole(sample_lap_trace(), 20, 10)  # 55 m between the known points
    mended = mend(holed)
    assert mended.time_s[25] is None and not clean(mended)
    reason = unfit(mended)
    assert (reason.code, reason.hole_m) == (HOLE, 55.0)
    assert "55 m" in reason.text()


def test_a_whole_lap_is_not_touched():
    whole = sample_lap_trace()
    assert mend(whole) is whole


def test_the_reasons_a_lap_is_not_fit():
    whole = sample_lap_trace()
    context = whole.context
    pit = dataclasses.replace(whole, context=dataclasses.replace(context, pit_lane=True))
    cancelled = dataclasses.replace(whole, context=dataclasses.replace(context, valid=False))
    back = list(whole.time_s)
    back[-5:] = [0.0] * 5  # the run-up of a restarted lap, kept by older versions
    backwards = dataclasses.replace(whole, time_s=tuple(back))
    assert unfit(pit).code == PIT_LANE
    assert unfit(cancelled).code == INVALID
    assert unfit(backwards).code == TIME and not clean(backwards)
    assert unfit(whole) is None


def test_the_coach_says_why_a_lap_was_not_compared():
    coach = SessionCoach()
    whole = sample_lap_trace(lap=1)
    holed = dataclasses.replace(
        with_hole(whole, 20, 12), context=dataclasses.replace(whole.context, lap=2)
    )
    assert coach.add(holed) is None
    assert "lap 2 cannot be used" in coach.why and "65 m" in coach.why
    assert coach.add(sample_lap_trace(lap=3)) is None  # the only clean lap: nothing to compare
    assert "lap 3 is clean" in coach.why and "lap 2 (" in coach.why
    # A second clean lap and the coach compares them.
    assert coach.add(sample_lap_trace(lap=4, min_speed_kph=110.0)) is not None
    assert coach.why is None


def test_a_lap_with_a_small_hole_is_compared_like_a_whole_one():
    coach = SessionCoach()
    coach.add(sample_lap_trace(lap=1))
    small = with_hole(sample_lap_trace(lap=2, min_speed_kph=110.0), 60, 6)
    assert coach.add(small) is not None and coach.why is None


def test_the_restarted_lap_of_monaco_has_no_other_fault():
    (lap,) = [t for t in traces_from_recording(MONACO) if t.context.is_player]
    assert unfit(mend(lap)).code == INVALID  # the game cancelled this lap
    valid = dataclasses.replace(lap, context=dataclasses.replace(lap.context, valid=True))
    assert unfit(mend(valid)) is None and clean(mend(valid))
