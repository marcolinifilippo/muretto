from dataclasses import replace

import pytest

from muretto.coach.compare import CAUSES, compare
from muretto.coach.corners import corner_map
from muretto.coach.summary import LOSS_TIME_TYPE, LOSS_TYPE, advice, summarize
from muretto.core.catalog import Catalog
from muretto.core.testing import sample_coach_summary, sample_lap_trace
from muretto.core.types import Priority, SessionType

REFERENCE = sample_lap_trace()
MAP = corner_map([REFERENCE])


def summary_of(lap):
    return summarize(compare(lap, REFERENCE, MAP), now=0.0)


def test_a_lap_braking_early_becomes_a_finding_and_a_text():
    summary = summary_of(sample_lap_trace(brake_at_m=380.0))
    mistake, finding = summary.findings
    assert (mistake.kind, mistake.corner, mistake.cause) == ("mistake", "1", "brakes_early")
    assert mistake.data["brake_m"] == 20.0 and mistake.data["impact_at"] == "braking"
    assert mistake.data["through"] == []
    assert "The mistake of the lap: turn 1, brakes early;" in summary.text
    assert (finding.kind, finding.corner, finding.cause) == ("time", "1", "brakes_early")
    assert finding.loss_s == pytest.approx(0.127, abs=0.001)
    assert finding.data["brake_point_m"] == -20.0
    assert summary.reference == "lap"
    assert summary.lap_delta_s == pytest.approx(finding.loss_s, abs=0.001)
    assert "Turn 1: loses 0.13 s, brakes early (braking point -20 m" in summary.text
    assert len(summary.text) <= 1600


def test_a_lap_as_good_as_the_reference_has_no_finding():
    summary = summary_of(sample_lap_trace())
    assert summary.findings == ()
    assert "No corner loses more than 0.05 s." in summary.text


def test_advice_names_the_costliest_corner():
    event = advice(sample_coach_summary(), SessionType.TIME_TRIAL, speak_in_race=True,
                   min_loss_s=0.15, now=1.0)  # fmt: skip
    assert event.type == LOSS_TYPE and event.priority is Priority.NORMAL
    assert dict(event.data) == {"corner": "15", "loss_s": 0.34, "cause": "brakes_early"}
    assert event.lap == 5 and event.dedupe_key == "coach.lap.1234.5"


def test_advice_in_a_race_is_heard_at_normal_and_can_be_turned_off():
    summary = sample_coach_summary()
    race = advice(summary, SessionType.RACE, speak_in_race=True, min_loss_s=0.15)
    assert race.priority is Priority.NORMAL
    assert advice(summary, SessionType.RACE, speak_in_race=False, min_loss_s=0.15) is None


def test_no_advice_below_the_threshold():
    assert advice(sample_coach_summary(), SessionType.PRACTICE, speak_in_race=True,
                  min_loss_s=0.5) is None  # fmt: skip


def test_advice_without_a_cause_only_tells_the_time():
    summary = sample_coach_summary()
    only_unknown = replace(summary, findings=(summary.findings[1],))
    event = advice(only_unknown, SessionType.PRACTICE, speak_in_race=True, min_loss_s=0.15)
    assert event.type == LOSS_TIME_TYPE and "cause" not in event.data


@pytest.mark.parametrize("lang", ["it", "en"])
@pytest.mark.parametrize("cause", CAUSES)
def test_every_advice_can_be_said(lang, cause):
    catalog = Catalog.load()
    text = catalog.render(LOSS_TYPE, {"corner": "16-17", "loss_s": 0.24, "cause": cause}, lang)
    assert "16-17" in text and "0.2" in text
    assert catalog.render(LOSS_TIME_TYPE, {"corner": "3", "loss_s": 0.3}, lang)


def test_a_lift_becomes_its_own_finding_with_where_it_happens():
    from .test_compare import lift_between, with_speed

    reference = with_speed(REFERENCE, lambda d, v: v)
    lap = lift_between(reference, 700.0, 750.0)
    summary = summarize(compare(lap, reference, corner_map([reference])), now=0.0)
    mistake, finding = summary.findings
    assert (mistake.kind, mistake.corner, mistake.cause) == ("mistake", "1b", "lift")
    assert mistake.data["lift_m"] == 50.0 and mistake.data["impact_at"] == "straight"
    assert (finding.corner, finding.cause) == ("1b", "lift")
    assert dict(finding.data) == {"lift_at_m": 700.0, "lift_length_m": 50.0}
    assert "50 m off full throttle from 700 m" in summary.text


def test_the_advice_is_the_mistake_in_three_steps():
    summary = summary_of(sample_lap_trace(brake_at_m=380.0))
    event = advice(summary, SessionType.TIME_TRIAL, speak_in_race=True, min_loss_s=0.15)
    assert event.type == "coach.mistake.brakes_early"
    assert event.data["brake_m"] == 20.0 and event.data["through"] == "0"
    assert event.data["impact_at"] == "braking" and event.data["cost_s"] > 0.3
    text = Catalog.load().render(event.type, dict(event.data), "it")
    assert "20 metri" in text and "in frenata" in text and "in quella curva" in text
    assert advice(summary, SessionType.TIME_TRIAL, speak_in_race=True, min_loss_s=1.0) is None


@pytest.mark.parametrize("cause", [*CAUSES, "unknown"])
@pytest.mark.parametrize("lang", ["it", "en"])
def test_every_mistake_has_a_phrase(cause, lang):
    data = {"corner": "3", "impact_kph": 12, "impact_at": "apex", "cost_s": 0.4, "through": "4"}
    data.update(brake_m=15.0, pressure_pct=30, wheel="front_left", throttle_m=40.0, line_m=5,
                lift_m=80.0, energy_mj=0.3)  # fmt: skip
    assert Catalog.load().render(f"coach.mistake.{cause}", data, lang)


def test_a_mistake_without_its_figure_is_told_without_it():
    from muretto.coach.summary import mistake_type
    from muretto.core.types import CoachFinding

    finding = CoachFinding(kind="mistake", corner="3", loss_s=0.3, cause="brakes_early", data={})
    assert mistake_type(finding) == "coach.mistake.unknown"


def test_the_summary_says_whose_lap_the_reference_is():
    from muretto.coach.analysis import review
    from muretto.coach.summary import reference_event, reference_key

    mine = sample_lap_trace(brake_at_m=380.0, lap=4)
    fast = sample_lap_trace(brake_at_m=420.0)
    ai = replace(
        fast,
        context=replace(
            fast.context,
            car_index=7,
            is_player=False,
            driver_name="Norris",
            session_type=SessionType.PRACTICE,
        ),
    )
    mine = replace(mine, context=replace(mine.context, session_type=SessionType.PRACTICE))
    mine, ai = (
        replace(mine, drs_open=None),
        replace(ai, drs_open=None),
    )  # alike, see test_session_reference
    summary = summarize(review(mine, [mine], [ai], corners=MAP), now=0.0)
    assert (summary.reference, summary.reference_driver) == ("session", "Norris")
    assert summary.reference_is_player is False and summary.reference_lap == 3
    mistake = next(f for f in summary.findings if f.kind == "mistake")
    assert mistake.data["reference_driver"] == "Norris" and mistake.data["reference_lap"] == 3
    assert "(Norris lap 3, " in summary.text
    event = reference_event(summary, SessionType.RACE, speak_in_race=True)
    assert event.type == "coach.reference_driver" and event.priority is Priority.LOW
    text = Catalog.load().render(event.type, dict(event.data), "it")
    assert "Norris" in text and "0:" not in text
    assert reference_key(summary) != reference_key(replace(summary, reference_driver="Piastri"))


def test_the_time_trial_ghost_is_a_reference_of_times_only():
    from muretto.core.types import TimeTrialLap

    mine = sample_lap_trace(brake_at_m=380.0)
    rival = TimeTrialLap(15_000, (5_000, 6_000, 4_000), team="Williams", traction_control=True)
    context = replace(
        mine.context,
        lap_time_ms=16_500,
        sector_times_ms=(5_200, 6_500, 4_800),
        time_trial_rival=rival,
    )
    summary = summary_of(replace(mine, context=context))
    [ghost] = [f for f in summary.findings if f.kind == "rival"]
    assert ghost.loss_s == 1.5 and ghost.data["sector_delta_s"] == [0.2, 0.5, 0.8]
    assert ghost.data["traction_control"] is True
    assert (
        "Time trial ghost (times only, Williams, 0:15.000, with traction control)" in summary.text
    )
