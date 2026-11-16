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
    [finding] = summary.findings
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


def test_advice_in_a_race_is_low_and_can_be_turned_off():
    summary = sample_coach_summary()
    race = advice(summary, SessionType.RACE, speak_in_race=True, min_loss_s=0.15)
    assert race.priority is Priority.LOW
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
    [finding] = summary.findings
    assert (finding.corner, finding.cause) == ("1b", "lift")
    assert dict(finding.data) == {"lift_at_m": 700.0, "lift_length_m": 50.0}
    assert "50 m off full throttle from 700 m" in summary.text
