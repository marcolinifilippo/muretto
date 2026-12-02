from dataclasses import replace

from muretto.coach.library import LapLibrary
from muretto.coach.session import SessionCoach
from muretto.core.testing import sample_lap_trace


def lap(number, *, session=1, player=True, car=2, **options):
    trace = sample_lap_trace(lap=number, **options)
    context = replace(trace.context, session_uid=session, is_player=player, car_index=car)
    return replace(trace, context=context)


def test_the_first_lap_has_nothing_to_compare_with_the_second_has():
    coach = SessionCoach()
    assert coach.add(lap(1)) is None
    summary = coach.add(lap(2, brake_at_m=380.0))
    assert summary.reference == "ideal" and summary.lap == 2  # lap 1 braked later
    assert summary.findings[0].cause == "brakes_early"
    assert coach.last is summary


def test_other_cars_help_with_the_corners_but_get_no_summary():
    coach = SessionCoach()
    assert coach.add(lap(1, player=False, car=7)) is None
    assert len(coach.others) == 1
    coach.add(lap(1))
    assert coach.add(lap(2, brake_at_m=380.0)) is not None


def test_a_lap_driven_again_after_a_flashback_replaces_the_first():
    coach = SessionCoach()
    coach.add(lap(1))
    coach.add(lap(2, brake_at_m=380.0))
    coach.add(lap(2))
    assert [t.context.lap for t in coach.own] == [1, 2]
    assert coach.own[1].distance_m
    assert [f for f in coach.last.findings if f.kind == "time"] == []


def test_a_new_session_starts_from_nothing():
    coach = SessionCoach()
    coach.add(lap(1, session=1))
    coach.add(lap(2, session=1))
    assert coach.add(lap(1, session=2)) is None
    assert len(coach.own) == 1 and coach.last is None


def test_the_reference_chosen_for_the_track_is_used(tmp_path):
    library = LapLibrary(tmp_path)
    faster = lap(9, session=99, player=False, car=4, brake_at_m=420.0)
    library.set_reference(library.save(faster))
    coach = SessionCoach(library)
    summary = coach.add(lap(1))
    assert summary is not None and summary.reference == "chosen"
    assert summary.lap_delta_s > 0


def test_the_battery_trend_counts_clean_laps_in_a_row():
    from dataclasses import replace

    coach = SessionCoach()
    for number in (1, 2, 3):
        coach.add(lap(number))
    assert coach.balances == [-20.0, -20.0, -20.0]  # the sample loses 20 points a lap
    pitted = lap(4)
    coach.add(replace(pitted, context=replace(pitted.context, pit_lane=True)))
    assert coach.balances == []
