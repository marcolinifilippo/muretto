"""The reference made corner by corner from the other cars, and who is compared with."""

from __future__ import annotations

from dataclasses import replace

import pytest

from muretto.coach import peers
from muretto.coach import reference as r
from muretto.coach.analysis import review
from muretto.coach.corners import Corner, CornerMap
from muretto.coach.library import LapLibrary
from muretto.coach.session import SessionCoach
from muretto.coach.stint import same_set_of_tyres, stint_reference
from muretto.coach.summary import corner_reference_event, summarize
from muretto.core.testing import sample_lap_trace
from muretto.core.types import SessionType, VisualCompound

# Two corners on the 1 km test lap: the tracts are 0-500 m and 500-1000 m.
CORNERS = CornerMap(
    track_length_m=1000.0,
    corners=(
        Corner(index=1, apex_m=250.0, entry_m=0.0, min_speed_kph=120.0),
        Corner(index=2, apex_m=750.0, entry_m=500.0, min_speed_kph=120.0),
    ),
)


def paced(first, second, *, car=2, team="Ferrari", name="Player", lap=1, player=False, **context):
    """A lap that takes ``first`` s over the first tract and ``second`` over the second
    (every other channel of the 1 km sample), driven by car ``car``."""
    base = sample_lap_trace(lap=lap)
    middle = base.time_s[100]
    times = tuple(
        t * first / middle
        if i <= 100
        else first + (t - middle) * second / (base.time_s[-1] - middle)
        for i, t in enumerate(base.time_s)
    )
    fields = {
        "car_index": car,
        "is_player": player,
        "driver_name": name,
        "team": team,
        "session_uid": 1,
        "session_type": SessionType.PRACTICE,
        "compound_visual": VisualCompound.SOFT,
        "lap_time_ms": round(times[-1] * 1000),
    }
    fields.update(context)
    return replace(base, time_s=times, drs_open=None, context=replace(base.context, **fields))


def me(first=10.0, second=10.0, **options):
    return paced(first, second, player=True, **options)


def other(first, second, car, **options):
    options.setdefault("name", f"Car{car}")
    options.setdefault("team", f"Team{car}")
    return paced(first, second, car=car, **options)


def with_channel(trace, name, start_m, end_m, value, rest):
    column = tuple(value if start_m <= d < end_m else rest for d in trace.distance_m)
    return replace(trace, **{name: column})


# ----------------------------------------------------------------------- peers


def test_the_teammate_comes_before_a_car_of_similar_pace_before_the_rest():
    mine = me(team="Ferrari")
    mate = other(10.0, 10.0, car=3, team="Ferrari")
    alike = other(10.0, 10.0, car=4)
    fast = other(8.0, 8.0, car=5)
    assert peers.tier(mine, mate) == peers.TEAMMATE
    assert peers.tier(mine, alike) == peers.SIMILAR
    assert peers.tier(mine, fast) == peers.OTHER
    # The same team is not a teammate in another session, or for the car itself.
    assert peers.tier(mine, replace(mate, context=replace(mate.context, session_uid=2))) != 0
    assert not peers.is_teammate(mine, replace(mine, context=replace(mine.context)))


def test_top_speed_ignores_the_drs_and_the_slipstream():
    base = other(10.0, 10.0, car=3)
    speeds = list(base.speed_kph)
    speeds[150] = 340.0
    boosted = replace(base, speed_kph=tuple(speeds))
    assert peers.top_speed(boosted) == 340.0
    open_wing = tuple(i == 150 for i in range(len(base)))
    assert peers.top_speed(replace(boosted, drs_open=open_wing)) < 340.0
    close = tuple(0.5 if i == 150 else None for i in range(len(base)))
    assert peers.top_speed(replace(boosted, gap_ahead_s=close)) < 340.0


# ---------------------------------------------------------------- per corner


def test_each_corner_takes_the_fastest_pass_of_the_other_cars():
    mine = me(10.0, 10.0)
    quick_in = other(9.0, 10.5, car=3)  # faster in the first corner only
    quick_out = other(10.5, 9.0, car=4)  # faster in the second only
    found = r.session_reference(mine, [quick_in, quick_out], CORNERS)
    assert found is not None and found.kind == r.SESSION
    assert [lap.context.car_index for lap in found.laps] == [3, 4]
    assert found.lap_time_s == pytest.approx(18.0, abs=0.1)


def test_the_teammate_wins_over_a_faster_car_when_he_is_faster_than_the_driver():
    mine = me(10.0, 10.0, team="Ferrari")
    mate = other(9.8, 10.2, car=3, team="Ferrari")
    ace = other(8.0, 10.2, car=4)
    found = r.session_reference(mine, [ace, mate], CORNERS)
    assert found.laps[0].context.car_index == 3  # the teammate, though slower than the ace
    # A teammate who is not faster in the corner gives way to the next.
    slow_mate = other(10.4, 10.2, car=3, team="Ferrari")
    found = r.session_reference(mine, [ace, slow_mate], CORNERS)
    assert found.laps[0].context.car_index == 4


def test_where_nobody_is_faster_the_reference_is_the_drivers_own_lap():
    mine = me(10.0, 10.0)
    found = r.session_reference(mine, [other(9.0, 11.0, car=3)], CORNERS)
    assert found.laps[0].context.car_index == 3
    assert found.laps[1] is mine
    assert r.session_reference(mine, [other(11.0, 11.0, car=3)], CORNERS) is None
    assert r.session_reference(mine, [], CORNERS) is None


def test_a_pass_in_traffic_or_under_the_safety_car_is_not_used():
    mine = me(10.0, 10.0)
    rival = other(9.0, 9.0, car=3)
    stuck = with_channel(rival, "gap_ahead_s", 100.0, 300.0, 0.4, 5.0)  # behind a car in turn 1
    found = r.session_reference(mine, [stuck, other(9.5, 9.5, car=4)], CORNERS)
    assert [lap.context.car_index for lap in found.laps] == [4, 3]
    slow_down = with_channel(rival, "safety_car", 600.0, 700.0, True, False)
    found = r.session_reference(mine, [slow_down], CORNERS)
    assert [lap.context for lap in found.laps][1] is mine.context  # nothing usable in turn 2


def test_a_corner_where_the_driver_was_in_traffic_is_left_out():
    mine = with_channel(me(10.0, 10.0), "gap_ahead_s", 600.0, 800.0, 0.5, None)
    found = r.session_reference(mine, [other(9.0, 9.0, car=3)], CORNERS)
    assert found.laps[1] is mine
    assert found.left_out == (("2", ("traffic",)),)
    comparison = review(mine, [mine], [other(9.0, 9.0, car=3)], corners=CORNERS)
    assert comparison.corners[1].time_delta_s == pytest.approx(0.0)


def test_the_drs_counts_only_when_the_two_laps_differ():
    mine = me(10.0, 10.0)
    rival = other(9.0, 9.0, car=3)
    both = (
        with_channel(mine, "drs_open", 100.0, 400.0, True, False),
        with_channel(rival, "drs_open", 100.0, 400.0, True, False),
    )
    assert r.session_reference(*both[:1], [both[1]], CORNERS).laps[0] is both[1]
    only_rival = with_channel(rival, "drs_open", 100.0, 400.0, True, False)
    found = r.session_reference(mine, [only_rival], CORNERS)
    assert found.laps[0] is mine and found.laps[1] is only_rival


def test_the_same_compound_and_the_same_session_only():
    mine = me(10.0, 10.0)
    medium = other(9.0, 9.0, car=3, compound_visual=VisualCompound.MEDIUM)
    assert not r.eligible(mine, medium)
    unknown = other(9.0, 9.0, car=3, compound_visual=None)
    assert r.eligible(mine, unknown)  # unknown is not a difference
    elsewhere = other(9.0, 9.0, car=3, session_uid=2)
    assert not r.eligible(mine, elsewhere)
    assert not r.eligible(mine, me(9.0, 9.0, lap=2))  # the driver's own lap


def test_in_a_race_only_the_last_laps_on_tyres_of_a_similar_age():
    race = {"session_type": SessionType.RACE}
    mine = me(10.0, 10.0, lap=8, tyre_age_laps=6, **race)
    recent = other(9.0, 9.0, car=3, lap=5, tyre_age_laps=4, **race)
    old = other(9.0, 9.0, car=3, lap=3, tyre_age_laps=2, **race)  # three laps too far back
    fresh = other(9.0, 9.0, car=4, lap=8, tyre_age_laps=0, **race)  # new tyres
    assert r.eligible(mine, recent)
    assert not r.eligible(mine, old)
    assert not r.eligible(mine, fresh)
    assert r.eligible(mine, replace(old, context=replace(old.context, lap=4, tyre_age_laps=4)))


def test_a_time_trial_has_no_session_reference():
    mine = me(10.0, 10.0, session_type=SessionType.TIME_TRIAL)
    rival = other(9.0, 9.0, car=3, session_type=SessionType.TIME_TRIAL)
    assert r.session_reference(mine, [rival], CORNERS) is None


def test_the_default_order_uses_the_session_then_the_drivers_own_laps():
    mine = me(10.0, 10.0, lap=3)
    earlier = me(9.0, 11.0, lap=2)
    rival = other(9.0, 9.0, car=3)
    assert r.choose(mine, [mine, earlier], CORNERS, others=[rival]).kind == r.SESSION
    assert r.choose(mine, [mine, earlier], CORNERS).kind == r.IDEAL


# -------------------------------------------------------- who, and in which corner


def test_a_finding_says_against_whom_the_corner_is_measured():
    mine = me(10.6, 10.0)
    quick_in = other(9.9, 10.1, car=3, name="NORRIS", lap=4)
    quick_out = other(10.4, 9.7, car=4, name="HAMILTON", lap=6)
    comparison = review(mine, [mine], [quick_in, quick_out], corners=CORNERS)
    summary = summarize(comparison, now=0.0)
    assert summary.reference == "session" and summary.reference_driver is None
    assert "against NORRIS lap 4" in summary.text
    times = [f for f in summary.findings if f.kind == "time"]
    assert {f.corner: f.data["reference_driver"] for f in times} == {
        "1": "NORRIS",
        "2": "HAMILTON",
    }


def test_the_radio_names_the_car_before_the_advice():
    from muretto.coach.summary import advice

    mine = me(10.6, 10.0)
    comparison = review(mine, [mine], [other(9.9, 10.1, car=3, name="NORRIS")], corners=CORNERS)
    summary = summarize(comparison, now=0.0)
    event = advice(summary, SessionType.PRACTICE, speak_in_race=True, min_loss_s=0.1)
    told = corner_reference_event(summary, event)
    assert told is not None and told.type == "coach.reference_corner"
    assert told.data["driver"] == "NORRIS" and told.data["corner"] == summary.findings[0].corner
    from muretto.core.catalog import Catalog

    assert "NORRIS" in Catalog.load().render(told.type, dict(told.data), "it")
    # Against the driver's own lap, nothing to name.
    own = summarize(review(mine, [mine, me(9.0, 9.0, lap=2)], corners=CORNERS), now=0.0)
    assert corner_reference_event(own, event) is None


# ------------------------------------------------------------------------ stint


def test_the_same_set_of_tyres_is_a_matter_of_age_and_laps():
    race = {"session_type": SessionType.RACE}
    now = me(lap=9, tyre_age_laps=5, **race)
    assert same_set_of_tyres(now, me(lap=6, tyre_age_laps=2, **race))
    assert not same_set_of_tyres(now, me(lap=6, tyre_age_laps=8, **race))  # before a stop
    assert not same_set_of_tyres(now, me(lap=6, tyre_age_laps=None, **race))
    medium = me(lap=6, tyre_age_laps=2, compound_visual=VisualCompound.MEDIUM, **race)
    assert not same_set_of_tyres(now, medium)


def test_the_stint_reference_is_the_best_earlier_lap_on_these_tyres_in_a_race():
    race = {"session_type": SessionType.RACE}
    now = me(10.0, 10.0, lap=9, tyre_age_laps=5, **race)
    best = me(9.5, 9.5, lap=6, tyre_age_laps=2, **race)
    slower = me(9.9, 9.9, lap=7, tyre_age_laps=3, **race)
    old_set = me(8.0, 8.0, lap=3, tyre_age_laps=9, **race)
    assert stint_reference(now, [best, slower, old_set, now]) is best
    assert stint_reference(now, [old_set]) is None
    practice = replace(now, context=replace(now.context, session_type=SessionType.PRACTICE))
    assert stint_reference(practice, [best]) is None


def test_the_race_summary_has_the_stint_comparison():
    race = {"session_type": SessionType.RACE}
    coach = SessionCoach()
    for lap, age, pace in ((4, 1, 9.5), (5, 2, 9.7)):
        coach.add(me(pace, pace, lap=lap, tyre_age_laps=age, **race))
    coach.add(other(9.0, 9.0, car=3, lap=6, tyre_age_laps=3, **race))  # the car to compare with
    summary = coach.add(me(10.2, 9.8, lap=6, tyre_age_laps=3, **race))
    stint = next(f for f in summary.findings if f.kind == "stint")
    assert stint.data["reference_lap"] == 4 and stint.data["delta_s"] > 0.8
    assert stint.data["worst_corner"] == "1"
    assert "Against your own best lap on these tyres (lap 4" in summary.text


# ------------------------------------------------------------- one-shot qualifying


def test_in_one_shot_qualifying_the_summary_follows_the_cars_that_finish_later():
    shot = {"session_type": SessionType.QUALIFYING, "one_shot_qualifying": True}
    coach = SessionCoach()
    assert coach.add(me(10.0, 10.0, **shot)) is None  # nobody to compare with yet
    assert coach.one_shot
    summary = coach.add(other(9.0, 9.0, car=3, **shot))
    assert summary is not None and summary.reference == "session"
    assert coach.last_comparison.lap.context.is_player
    assert coach.add(other(9.5, 9.5, car=4, **shot)) is not None  # refreshed again
    # In any other session a lap of another car does not make a summary.
    normal = SessionCoach()
    normal.add(me(10.0, 10.0))
    assert normal.add(other(9.0, 9.0, car=3)) is None


def test_a_recorded_session_says_whether_it_is_one_shot_qualifying():
    from pathlib import Path

    from muretto.telemetry.laps import traces_from_recording

    sample = Path(__file__).parent / "data" / "silverstone_laps.murec.gz"
    flags = {t.context.one_shot_qualifying for t in traces_from_recording(sample)}
    assert flags == {False}  # a qualifying and a race, neither one-shot


def test_in_a_time_trial_the_reference_is_the_chosen_lap_not_the_other_cars():
    trial = {"session_type": SessionType.TIME_TRIAL}
    mine = me(10.0, 10.0, **trial)
    ghost = other(9.0, 9.0, car=3, name="Ghost", **trial)  # on the track, not accepted yet
    assert r.choose(mine, [mine], CORNERS, others=[ghost]) is None
    imported = other(9.2, 9.2, car=9, name="Friend", session_uid=77, **trial)
    found = r.choose(mine, [mine], CORNERS, others=[ghost], chosen=imported)
    assert found.kind == r.CHOSEN and found.laps[0] is imported


# ------------------------------------------- the chosen reference is for time trials only


def test_in_a_race_or_qualifying_only_the_other_cars_are_a_reference():
    imported = other(9.0, 9.0, car=9, name="Friend", session_uid=77)
    for kind in (SessionType.RACE, SessionType.QUALIFYING, SessionType.SPRINT):
        session = {"session_type": kind}
        mine = me(10.0, 10.0, lap=3, **session)
        earlier = me(9.0, 11.0, lap=2, **session)
        slower = other(11.0, 11.0, car=3, lap=3, **session)
        # The chosen lap, the driver's best and the ideal lap do not count here...
        assert r.choose(mine, [mine, earlier], CORNERS, chosen=imported, others=[slower]) is None
        # ...and nobody faster in any corner means no reference at all.
        rival = other(9.0, 9.0, car=4, lap=3, **session)
        found = r.choose(mine, [mine, earlier], CORNERS, chosen=imported, others=[rival])
        assert found.kind == r.SESSION and found.laps[0] is rival


def test_in_practice_the_chosen_lap_is_not_used_but_the_drivers_own_laps_are():
    imported = other(9.0, 9.0, car=9, name="Friend", session_uid=77)
    mine = me(10.0, 10.0, lap=3)
    earlier = me(9.0, 11.0, lap=2)
    found = r.choose(mine, [mine, earlier], CORNERS, chosen=imported)
    assert found.kind == r.IDEAL


def test_a_race_after_a_time_trial_does_not_use_the_ghost_or_the_old_comparison(tmp_path):
    library = LapLibrary(tmp_path)
    ghost = other(9.0, 9.0, car=4, name="Ghost", session_uid=5, session_type=SessionType.TIME_TRIAL)
    library.set_reference(library.save(ghost))
    race = {"session_type": SessionType.RACE, "session_uid": 8}
    coach = SessionCoach(library)
    assert coach.add(me(10.0, 10.0, lap=1, **race)) is None
    assert coach.chosen is not None  # loaded for the track, but not a race reference
    assert coach.add(me(10.0, 10.0, lap=2, **race)) is None
    assert coach.last_comparison is None


def test_in_a_race_the_reference_car_is_extra_talk_and_an_unknown_name_is_not_said():
    from muretto.coach.summary import advice
    from muretto.core.types import Priority

    mine = me(10.6, 10.0)
    for name, expected in (("NORRIS", Priority.LOW), ("Utente", None)):
        comparison = review(mine, [mine], [other(9.9, 10.1, car=3, name=name)], corners=CORNERS)
        summary = summarize(comparison, now=0.0)
        event = advice(summary, SessionType.RACE, speak_in_race=True, min_loss_s=0.1)
        told = corner_reference_event(summary, event, racing=True)
        assert (None if told is None else told.priority) == expected
