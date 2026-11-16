import dataclasses

from muretto.conversation.brief import build_brief, estimate_tokens
from muretto.core.testing import sample_race_state
from muretto.core.types import RaceState, SessionInfo


def test_brief_has_the_essentials_and_fits():
    state = sample_race_state()
    text = build_brief(state, radio=["Box this lap.", "Gap 1.2 to Leclerc."])
    assert estimate_tokens(text) <= 600
    assert f"P{state.player.position} of 20" in text
    assert "Ahead 1:" in text and "Behind 1:" in text
    assert "Tyres:" in text and "Fuel:" in text
    assert "Recent radio: Box this lap. | Gap 1.2 to Leclerc." in text


def test_gap_to_two_cars_ahead_is_summed():
    state = sample_race_state()
    pos = state.player.position
    expected = (state.player.gap_to_ahead_ms + state.car_at(pos - 1).gap_to_ahead_ms) / 1000
    assert f"Ahead 2: P{pos - 2}" in build_brief(state)
    assert f"gap {expected:.1f}s" in build_brief(state)


def test_shrinks_under_a_tight_limit():
    state = sample_race_state()
    radio = ["A long radio call that repeats itself a lot. " * 5] * 10
    full = build_brief(state, radio, max_tokens=10_000)
    tight = build_brief(state, radio, max_tokens=250)
    assert estimate_tokens(tight) <= 250 < estimate_tokens(full)
    assert "You: P" in tight


def test_missing_data_is_unknown_not_zero():
    state = sample_race_state()
    player = dataclasses.replace(
        state.player,
        position=None,
        fuel_remaining_laps=None,
        wear_pct=None,
        compound_visual=None,
        gap_to_leader_ms=None,
    )
    text = build_brief(dataclasses.replace(state, player=player))
    assert "You: Punknown" in text
    assert "Fuel: unknown" in text
    assert "gap to leader unknown" in text
    assert "Ahead" not in text


def test_empty_state():
    state = RaceState(
        timestamp=0.0,
        session=SessionInfo(),
        player=dataclasses.replace(sample_race_state().player, position=None),
        cars=(),
    )
    assert "Session: unknown" in build_brief(state)
