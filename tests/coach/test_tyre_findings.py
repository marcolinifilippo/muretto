"""Phase C in the coach's summary: tyre findings, and a lockup as the cause of lost time."""

from dataclasses import replace

import pytest

from muretto.coach.analysis import review, track_map
from muretto.coach.compare import LOCKUP, Reference
from muretto.coach.corners import corner_map
from muretto.coach.summary import LOSS_TYPE, TYRES, advice, summarize
from muretto.core.catalog import Catalog
from muretto.core.testing import sample_lap_trace
from muretto.core.types import SessionType, Wheels
from muretto.telemetry.laps import traces_from_recording

from .conftest import SAMPLE

REFERENCE = sample_lap_trace()
MAP = corner_map([REFERENCE])


def locked(trace, name="front_right", start_m=420.0, end_m=450.0):
    values = []
    for d, wheels in zip(trace.distance_m, trace.wheel_slip_ratio, strict=True):
        values.append(replace(wheels, **{name: -0.7}) if start_m <= d < end_m else wheels)
    return replace(trace, wheel_slip_ratio=tuple(values))


def summary_of(lap, reference=REFERENCE):
    result = review(lap, [], reference=Reference.of(reference, MAP), corners=MAP)
    return result, summarize(result, now=0.0)


def test_a_lockup_while_braking_early_is_a_cause():
    lap = locked(sample_lap_trace(brake_at_m=380.0, lap=4))
    result, summary = summary_of(lap)
    [corner] = result.corners
    assert corner.causes[:2] == (LOCKUP, "brakes_early")
    mistake, timed = summary.findings[:2]
    assert mistake.cause == LOCKUP and mistake.data["wheel"] == "front_right"
    assert timed.cause == LOCKUP
    assert (timed.data["lock_wheel"], timed.data["lock_m"]) == ("front_right", 30.0)
    assert "front right locked 30 m" in summary.text
    event = advice(summary, SessionType.PRACTICE, speak_in_race=True, min_loss_s=0.1)
    assert event.type == "coach.mistake.lockup" and event.data["wheel"] == "front_right"
    text = Catalog.load().render(event.type, dict(event.data), "it")
    assert "blocchi la gomma anteriore destra in frenata" in text


def test_a_lockup_the_reference_has_too_is_no_cause():
    lap = locked(sample_lap_trace(brake_at_m=380.0, lap=4))
    result, _ = summary_of(lap, reference=locked(REFERENCE))
    assert LOCKUP not in result.corners[0].causes


def test_a_lockup_that_costs_nothing_is_no_cause_but_a_tyre_finding():
    lap = locked(sample_lap_trace(lap=4))
    result, summary = summary_of(lap)
    assert result.corners[0].causes == ()
    lockups = [f for f in summary.findings if f.kind == TYRES and f.cause == LOCKUP]
    assert [(f.corner, f.data["wheel"], f.data["lock_m"]) for f in lockups] == [
        ("1", "front_right", 30.0)
    ]


def test_the_lap_finding_has_the_work_of_every_tyre():
    _, summary = summary_of(sample_lap_trace(lap=4))
    lap, corner = (f for f in summary.findings if f.kind == TYRES)
    assert lap.corner is None
    assert lap.data["work_kj_front_left"] == 21  # 4000 N at 3 degrees for 100 m
    assert lap.data["reference_work_kj_front_left"] == 21
    assert "wear_pct_front_left" not in lap.data  # the sample has no wear
    # The hardest-worked tyre, and where.
    assert (corner.corner, corner.data["wheel"], corner.data["share_pct"]) == (
        "1",
        "front_left",
        100.0,
    )
    assert "Tyres, sideways sliding work over the lap in kJ" in summary.text


def test_the_measured_wear_is_told_and_a_time_trial_has_none():
    worn = sample_lap_trace(lap=4)
    worn = replace(
        worn,
        context=replace(
            worn.context,
            tyre_wear_start_pct=Wheels(3.0, 2.0, 2.0, 2.0),
            tyre_wear_end_pct=Wheels(9.0, 5.0, 5.0, 4.0),
        ),
    )
    _, summary = summary_of(worn)
    assert summary.findings[0].data["wear_pct_front_left"] == 6.0
    assert "wear measured this lap, points: +6, +3, +3, +2" in summary.text
    trial = replace(
        worn,
        context=replace(
            worn.context,
            tyre_wear_start_pct=Wheels(0.0, 0.0, 0.0, 0.0),
            tyre_wear_end_pct=Wheels(0.0, 0.0, 0.0, 0.0),
        ),
    )
    _, summary = summary_of(trial)
    assert "wear_pct_front_left" not in summary.findings[0].data


def test_the_reference_is_not_compared_with_itself():
    lap = sample_lap_trace(lap=4)
    result, summary = summary_of(lap, reference=lap)
    assert result.reference_tyres == (None,)
    assert "reference_work_kj_front_left" not in summary.findings[0].data


def test_a_lap_of_another_car_has_no_tyre_findings():
    other = replace(sample_lap_trace(lap=4), wheel_slip_ratio=None, wheel_slip_angle_deg=None)
    result, summary = summary_of(other)
    assert result.tyres is None
    assert all(f.kind != TYRES for f in summary.findings)


def test_silverstone_flying_lap_against_another_car():
    traces = list(traces_from_recording(SAMPLE))
    lap = next(t for t in traces if t.context.is_player)
    other = next(t for t in traces if t.complete and not t.context.is_player)
    corners = track_map(lap, traces)
    result = review(lap, [], reference=Reference.of(other, corners), corners=corners)
    summary = summarize(result, now=0.0)
    tyres = [f for f in summary.findings if f.kind == TYRES]
    lap_finding = tyres[0]
    assert lap_finding.data["wear_pct_front_left"] == 6.0
    assert "reference_work_kj_front_left" not in lap_finding.data  # no wheel data for AI
    assert {f.data["wheel"] for f in tyres[1:4]} == {"front_left"}
    assert len(summary.text) <= 1600


@pytest.mark.parametrize("lang", ["it", "en"])
def test_the_lockup_phrase_exists(lang):
    data = {"corner": "3", "loss_s": 0.3, "cause": LOCKUP}
    assert Catalog.load().render(LOSS_TYPE, data, lang)
