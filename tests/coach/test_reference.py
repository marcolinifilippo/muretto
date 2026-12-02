from dataclasses import replace

import pytest

from muretto.coach import reference as r
from muretto.coach.analysis import review
from muretto.coach.corners import corner_map
from muretto.core.testing import sample_lap_trace
from muretto.core.types import Assists, SessionType, TractionControl, VisualCompound, Weather


def lap(number, *, session=1, **trace_options):
    trace = sample_lap_trace(lap=number, **trace_options)
    return replace(trace, context=replace(trace.context, session_uid=session))


MAP = corner_map([sample_lap_trace()])
# The order before the corner-by-corner reference: the fastest lap of any car, own laps too.
LEGACY = (r.CHOSEN, r.FASTEST, r.IDEAL, r.BEST)


def test_differences_are_what_is_known_on_both_sides():
    a = sample_lap_trace().context
    assert r.differences(a, a) == ()
    b = replace(
        a,
        weather=Weather.LIGHT_RAIN,
        compound_visual=VisualCompound.MEDIUM,
        assists=Assists(traction_control=TractionControl.FULL),
        team="McLaren",
        fuel_kg=30.0,
    )
    assert r.differences(a, b) == (r.WEATHER, r.COMPOUND, r.ASSISTS, r.CAR, r.FUEL)
    assert r.differences(a, replace(a, weather=Weather.OVERCAST)) == ()  # both dry
    assert r.differences(a, replace(a, team=None, compound_visual=None)) == ()


def test_ideal_takes_the_best_of_each_corner():
    slow_in, slow_out = lap(1, brake_at_m=380.0), lap(2, min_speed_kph=110.0)
    ideal = r.ideal([slow_in, slow_out], MAP)
    assert ideal is not None and ideal.kind == r.IDEAL
    assert ideal.lap_time_s <= min(slow_in.time_s[-1], slow_out.time_s[-1])
    assert r.ideal([slow_in], MAP) is None  # one lap is not an ideal


def test_the_chosen_reference_comes_first():
    mine, other = lap(1), lap(2, brake_at_m=420.0)
    friend = lap(1, session=99, brake_at_m=430.0)
    found = r.choose(mine, [mine, other], MAP, chosen=friend)
    assert found.kind == r.CHOSEN and found.laps[0] is friend
    # Then the fastest lap with full data (braking later, the other is faster); when
    # it is the lap itself, the ideal.
    assert r.choose(mine, [mine, other], MAP, order=LEGACY).kind == r.FASTEST
    assert r.choose(other, [mine, other], MAP, order=LEGACY).kind == r.IDEAL
    assert r.choose(mine, [mine, other], MAP, order=(r.BEST,)).laps[0] is other


def test_own_laps_of_another_session_are_not_used_except_in_time_trials():
    mine, elsewhere = lap(1, session=1), lap(2, session=2, brake_at_m=430.0)
    race = replace(mine, context=replace(mine.context, session_type=SessionType.RACE))
    race_elsewhere = replace(
        elsewhere, context=replace(elsewhere.context, session_type=SessionType.RACE)
    )
    assert r.choose(race, [race, race_elsewhere], MAP) is None


def test_time_trials_of_different_sessions_compare():
    mine, earlier = lap(1, session=1), lap(2, session=2, brake_at_m=420.0)
    assert r.choose(mine, [mine, earlier], MAP, order=(r.BEST,)).laps[0] is earlier


def test_review_skips_laps_through_the_pits_but_not_cancelled_ones():
    mine, other = lap(1), lap(2, brake_at_m=380.0)
    pitted = replace(mine, context=replace(mine.context, pit_lane=True))
    assert review(pitted, [pitted, other]) is None
    cancelled = replace(mine, context=replace(mine.context, valid=False))
    result = review(cancelled, [cancelled, other], order=LEGACY)
    # A cancelled lap is no reference itself: the fastest clean lap is the other one.
    assert result is not None and result.reference.kind == r.FASTEST
    assert result.reference.laps[0] is other


def test_the_fastest_lap_of_any_car_with_full_data():
    mine = lap(2, brake_at_m=380.0)
    fast = lap(1, brake_at_m=420.0)
    ai = replace(
        fast, context=replace(fast.context, car_index=7, is_player=False, driver_name="Norris")
    )
    found = r.choose(mine, [mine], MAP, others=[ai], order=LEGACY)
    assert found.kind == r.FASTEST and found.laps[0] is ai
    # An online car with its telemetry kept private has no throttle or brake.
    hidden = replace(ai, throttle=tuple(None for _ in ai.throttle))
    assert r.choose(mine, [mine], MAP, others=[hidden], order=LEGACY) is None
    # A lap of another session (not a time trial) is not the session's fastest.
    race = replace(mine, context=replace(mine.context, session_type=SessionType.RACE))
    elsewhere = replace(
        ai, context=replace(ai.context, session_uid=99, session_type=SessionType.RACE)
    )
    assert r.choose(race, [race], MAP, others=[elsewhere], order=LEGACY) is None


def test_the_progressive_reference_is_halfway():
    mine = lap(2, brake_at_m=380.0)  # slower: brakes 20 m early
    fast = lap(1, brake_at_m=420.0)
    ai = replace(fast, context=replace(fast.context, car_index=7, is_player=False,
                                       driver_name="Norris"))  # fmt: skip
    found = r.choose(mine, [mine], MAP, others=[ai], order=(r.PROGRESSIVE, *LEGACY))
    assert found.kind == r.PROGRESSIVE
    halfway = found.laps[0]
    assert halfway.time_s[-1] == pytest.approx((mine.time_s[-1] + ai.time_s[-1]) / 2)
    for k in (100, 150):
        assert halfway.time_s[k] == pytest.approx((mine.time_s[k] + ai.time_s[k]) / 2)
    # Braking and line are the faster lap's; the speed follows from the halfway time.
    assert halfway.brake == ai.brake and halfway.x_m == ai.x_m
    assert halfway.context.driver_name == "Norris"
    assert min(ai.speed_kph[60:80]) <= halfway.speed_kph[70] <= 300.01
    # The driver's best already as fast as the target: the target itself.
    quick = lap(3, brake_at_m=430.0)  # brakes later than Norris: faster
    found = r.choose(quick, [quick], MAP, chosen=ai, progressive=True)
    assert found.kind == r.CHOSEN and found.laps[0] is ai
