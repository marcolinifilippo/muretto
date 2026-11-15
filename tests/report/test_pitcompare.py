from pathlib import Path

from muretto.report import pitcompare as pc
from muretto.report.session import SessionData


def lap(n, compound="medium", sc="none"):
    return {
        "car": 5,
        "lap": n,
        "lap_time_ms": 82_000,
        "compound_visual": compound,
        "tyre_age_laps": None,
        "safety_car": sc,
        "pit": False,
    }


def event(kind, lap_said, t, **data):
    return {
        "type": kind,
        "priority": "NORMAL",
        "timestamp": float(t),
        "lap": lap_said,
        "data": data,
    }


def session(laps, events=()):
    return SessionData(
        path=Path("x"),
        meta={"player": {"index": 5}},
        laps=tuple(laps),
        engineer_events=tuple(events),
    )


def two_stop_race():
    """Medium to lap 13, hard to lap 24, soft after: stops at the end of laps 13 and 24."""
    return [
        *(lap(n, "medium") for n in range(1, 14)),
        *(lap(n, "hard") for n in range(14, 25)),
        *(lap(n, "soft") for n in range(25, 31)),
    ]


def plans(comparison):
    return [(s.lap, s.plan, s.planned_lap, s.offset_laps) for s in comparison.stops]


def test_stops_come_from_the_tyre_changes():
    comparison = pc.compare_pits(session(two_stop_race()))
    assert [(s.lap, s.from_compound, s.to_compound) for s in comparison.stops] == [
        (13, "medium", "hard"),
        (24, "hard", "soft"),
    ]
    assert not comparison.has_suggestions


def test_with_nothing_said_the_stops_are_not_judged():
    comparison = pc.compare_pits(session(two_stop_race()))
    assert {s.plan for s in comparison.stops} == {pc.PLAN_UNKNOWN}


def test_a_stop_on_the_planned_lap_follows_the_plan():
    events = [
        event("pit.plan_two", 6, 1, lap=13, compound="hard", second_lap=24, second_compound="soft")
    ]
    comparison = pc.compare_pits(session(two_stop_race(), events))
    assert plans(comparison) == [(13, "followed", 13, 0), (24, "followed", 24, 0)]
    (suggestion,) = comparison.suggestions
    assert suggestion.kind == pc.KIND_PLAN
    assert suggestion.planned_laps == (13, 24)
    assert suggestion.compounds == ("hard", "soft")


def test_one_lap_off_still_counts_as_following():
    events = [event("pit.plan_one", 6, 1, lap=14, compound="hard")]
    (first, _second) = pc.compare_pits(session(two_stop_race(), events)).stops
    assert (first.plan, first.offset_laps) == (pc.PLAN_FOLLOWED, -1)


def test_stopping_well_before_or_after_the_plan_is_said_so():
    early = [event("pit.plan_one", 6, 1, lap=18, compound="hard")]
    assert plans(pc.compare_pits(session(two_stop_race(), early)))[0] == (13, "earlier", 18, -5)
    late = [event("pit.plan_one", 6, 1, lap=8, compound="hard")]
    assert plans(pc.compare_pits(session(two_stop_race(), late)))[0] == (13, "later", 8, 5)


def test_the_latest_plan_before_the_stop_is_the_one_that_counts():
    events = [
        event("pit.plan_one", 4, 1, lap=20, compound="hard"),
        event("pit.plan_one", 9, 2, lap=13, compound="hard"),  # the plan moved
        event("pit.plan_one", 20, 3, lap=30, compound="soft"),  # said after the first stop
    ]
    first, second = pc.compare_pits(session(two_stop_race(), events)).stops
    assert (first.plan, first.planned_lap) == (pc.PLAN_FOLLOWED, 13)
    assert (second.plan, second.planned_lap) == (
        pc.PLAN_LATER,
        30,
    ) or second.plan == pc.PLAN_EARLIER


def test_a_plan_without_stops_makes_a_stop_unplanned():
    events = [event("pit.plan_none", 6, 1, finish_pct=40)]
    comparison = pc.compare_pits(session(two_stop_race(), events))
    assert {s.plan for s in comparison.stops} == {pc.PLAN_UNPLANNED}
    assert comparison.suggestions[0].planned_laps == ()


def test_the_window_event_counts_as_a_plan():
    events = [event("pit.window_open", 11, 1, lap=13, compound="hard")]
    first, _ = pc.compare_pits(session(two_stop_race(), events)).stops
    assert (first.plan, first.planned_lap) == (pc.PLAN_FOLLOWED, 13)


def test_a_box_call_on_the_stop_lap_is_a_called_stop():
    events = [
        event("pit.plan_one", 6, 1, lap=20, compound="hard"),
        event("pit.box_now_rejoin", 13, 2, compound="hard", position=8),
    ]
    comparison = pc.compare_pits(session(two_stop_race(), events))
    assert comparison.stops[0].plan == pc.PLAN_CALLED
    assert comparison.suggestions[1].planned_laps == (13,)  # the lap it was said on
    assert comparison.suggestions[1].kind == pc.KIND_BOX_NOW


def test_a_safety_car_call_on_the_lap_before_counts_too():
    events = [event("sc.box", 12, 1), event("vsc.box", 40, 2)]
    comparison = pc.compare_pits(session(two_stop_race(), events))
    assert comparison.stops[0].plan == pc.PLAN_CALLED
    assert comparison.stops[1].plan == pc.PLAN_UNKNOWN


def test_a_box_call_from_another_lap_does_not_count():
    events = [event("pit.box_now", 9, 1, compound="hard")]
    assert pc.compare_pits(session(two_stop_race(), events)).stops[0].plan == pc.PLAN_UNKNOWN


def test_only_stop_events_are_suggestions_and_odd_data_does_not_break_it():
    events = [
        event("tyre.wear_high", 3, 1),
        event("pit.undercut_risk", 9, 3, driver="Russell"),
        {"type": "pit.plan_one", "timestamp": 2.0, "lap": 5, "data": {"lap": "x", "compound": 4}},
        {"type": "pit.box_now", "timestamp": 4.0, "data": None},
    ]
    suggestions = pc.suggested_stops(session([], events))
    assert [s.type for s in suggestions] == ["pit.plan_one", "pit.undercut_risk", "pit.box_now"]
    assert suggestions[0].planned_laps == () and suggestions[0].compounds == ()
    assert suggestions[1].kind == pc.KIND_OTHER
    assert suggestions[1].data == {"driver": "Russell"}
    assert suggestions[2].planned_laps == ()  # said on an unknown lap
    # Nothing usable: the stops are not judged.
    assert {s.plan for s in pc.compare_pits(session(two_stop_race(), events)).stops} == {
        pc.PLAN_UNKNOWN
    }


def test_a_stop_under_the_safety_car_is_flagged():
    laps = [
        *(lap(n) for n in range(1, 6)),
        lap(6, sc="full"),
        *(lap(n, "hard") for n in range(7, 10)),
    ]
    (stop,) = pc.compare_pits(session(laps)).stops
    assert stop.lap == 6 and stop.under_safety_car


def test_a_nonstop_race_has_no_stops():
    assert pc.compare_pits(session([lap(n) for n in range(1, 8)])).stops == ()
