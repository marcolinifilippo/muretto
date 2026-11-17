from dataclasses import replace

from muretto.core.testing import sample_race_state
from muretto.core.types import SafetyCarStatus, Stint, VisualCompound, Weather
from muretto.strategy.options import missing_reason
from muretto.strategy.scadvice import neutralised_stop_advice


def under(status, **player):
    state = sample_race_state()
    session = replace(state.session, safety_car=status)
    return replace(state, session=session, player=replace(state.player, **player))


def test_no_advice_on_green():
    assert neutralised_stop_advice(under(SafetyCarStatus.NONE)) is None


def test_stop_due_is_worth_it_and_gives_a_position():
    stint = Stint(compound_visual=VisualCompound.SOFT, start_lap=1)
    advice = neutralised_stop_advice(under(SafetyCarStatus.FULL, stints=(stint,)))
    assert advice is not None
    assert (advice.verdict, advice.worth) == ("due", True)
    assert advice.rejoin_position is not None


def test_second_compound_already_used_and_tyres_fine_is_not_needed():
    stints = (
        Stint(compound_visual=VisualCompound.SOFT, start_lap=1, end_lap=4),
        Stint(compound_visual=VisualCompound.HARD, start_lap=5),
    )
    advice = neutralised_stop_advice(under(SafetyCarStatus.VIRTUAL, stints=stints, current_lap=8))
    assert advice is not None and advice.verdict in ("not_needed", "just_stopped", "worn")
    assert advice.worth == (advice.verdict == "worn")


def test_missing_gaps_leave_the_position_unknown():
    state = under(SafetyCarStatus.FULL, gap_to_leader_ms=None)
    advice = neutralised_stop_advice(state)
    assert advice is not None and advice.rejoin_position is None


def test_missing_reason_rain_and_none():
    state = sample_race_state()
    wet = replace(state, session=replace(state.session, weather_now=Weather.HEAVY_RAIN))
    assert missing_reason(wet) == "rain"
    assert missing_reason(replace(state, player=replace(state.player, wear_pct=None))) in (
        "wear",
        "tyres",
    )
