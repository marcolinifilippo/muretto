from pathlib import Path

from muretto.core.testing import fake_engineer_events
from muretto.report import pitcompare
from muretto.report.session import SessionData
from muretto.report.store import to_jsonable


def lap(n, compound="medium", age=None, sc="none"):
    return {
        "car": 5,
        "lap": n,
        "lap_time_ms": 82_000,
        "compound_visual": compound,
        "tyre_age_laps": age,
        "safety_car": sc,
        "pit": False,
    }


def session(laps, engineer_events=()):
    return SessionData(
        path=Path("x"),
        meta={"player": {"index": 5}},
        laps=tuple(laps),
        engineer_events=tuple(engineer_events),
    )


def recorded(events):
    """Events as the recorder writes them to disk."""
    return [to_jsonable(event) for event in events]


def two_stop_race():
    return [
        *(lap(n, "medium") for n in range(1, 14)),
        *(lap(n, "hard") for n in range(14, 25)),
        *(lap(n, "soft", sc="full" if n == 26 else "none") for n in range(25, 31)),
    ]


def test_stops_come_from_the_tyre_changes():
    comparison = pitcompare.compare_pits(session(two_stop_race()))
    assert [(s.lap, s.from_compound, s.to_compound) for s in comparison.stops] == [
        (13, "medium", "hard"),
        (24, "hard", "soft"),
    ]
    assert not comparison.has_suggestions


def test_without_suggestions_the_stops_are_not_judged():
    comparison = pitcompare.compare_pits(session(two_stop_race()))
    assert {s.window for s in comparison.stops} == {pitcompare.WINDOW_UNKNOWN}


def test_a_stop_inside_the_announced_window_is_marked_inside():
    events = recorded(fake_engineer_events())  # one pit.window_open: laps 12 to 15, hard
    comparison = pitcompare.compare_pits(session(two_stop_race(), events))
    assert comparison.has_suggestions
    (suggestion,) = comparison.suggestions
    assert (suggestion.type, suggestion.from_lap, suggestion.to_lap, suggestion.compound) == (
        "pit.window_open",
        12,
        15,
        "hard",
    )
    assert suggestion.priority == "HIGH"
    first, second = comparison.stops
    assert first.window == pitcompare.WINDOW_INSIDE
    assert second.window == pitcompare.WINDOW_OUTSIDE


def test_only_pit_events_count_and_odd_data_does_not_break_it():
    events = [
        {"type": "tyre.wear_high", "timestamp": 1.0, "data": {}},
        {"type": "pit.undercut_risk", "timestamp": 3.0, "lap": 9, "data": {"driver": "Russell"}},
        {"type": "pit.window_open", "timestamp": 2.0, "data": {"from_lap": "x", "to_lap": None}},
        {"type": "pit.box_now", "timestamp": 4.0, "data": None},
    ]
    suggestions = pitcompare.suggested_stops(session([], events))
    assert [s.type for s in suggestions] == ["pit.window_open", "pit.undercut_risk", "pit.box_now"]
    assert suggestions[0].from_lap is None
    assert suggestions[1].lap == 9
    assert suggestions[1].data == {"driver": "Russell"}
    # None of them is a usable window, so the stops are still not judged.
    comparison = pitcompare.compare_pits(session(two_stop_race(), events))
    assert {s.window for s in comparison.stops} == {pitcompare.WINDOW_UNKNOWN}


def test_a_stop_under_the_safety_car_is_flagged():
    laps = [
        *(lap(n) for n in range(1, 6)),
        lap(6, sc="full"),
        *(lap(n, "hard") for n in range(7, 10)),
    ]
    (stop,) = pitcompare.compare_pits(session(laps)).stops
    assert stop.lap == 6
    assert stop.under_safety_car


def test_a_nonstop_race_has_no_stops():
    comparison = pitcompare.compare_pits(session([lap(n) for n in range(1, 8)]))
    assert comparison.stops == ()
