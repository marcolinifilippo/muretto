from dataclasses import replace
from types import MappingProxyType

from muretto.core.testing import sample_race_state
from muretto.core.types import (
    ForecastSample,
    GameEventType,
    RaceState,
    ResultStatus,
    Weather,
)
from muretto.strategy.engine import RuleContext, StrategyEngine
from muretto.strategy.rules import race
from muretto.strategy.rules.common import laps_to_go, race_minutes_left, rain_expected_in
from tests.strategy.helpers import race_state


def ctx(
    state: RaceState,
    previous: RaceState | None = None,
    *,
    new_lap: bool = False,
    seen: tuple[GameEventType, ...] = (),
) -> RuleContext:
    return RuleContext(
        state=state,
        previous=previous,
        new_lap=new_lap,
        lap_starts=MappingProxyType({}),
        seen=MappingProxyType({kind: 0.0 for kind in seen}),
        player_laps=MappingProxyType({}),
    )


def with_player(state: RaceState, **fields) -> RaceState:
    player = replace(state.player, **fields)
    return replace(
        state, player=player, cars=tuple(player if c.is_player else c for c in state.cars)
    )


def with_session(state: RaceState, **fields) -> RaceState:
    return replace(state, session=replace(state.session, **fields))


def on_grid(total_laps: int = 27) -> RaceState:
    """Lap 1 before the start: the player sixth on the grid of the sample race."""
    return sample_race_state(current_lap=1, total_laps=total_laps)


def kinds(events) -> list[str]:
    return [event.type for event in events]


# ------------------------------------------------------------------ start briefing


def test_briefing_with_rain_forecast_during_the_race():
    (event,) = race.start_briefing(ctx(on_grid()))  # rain at 30 minutes, race ~40
    assert event.type == "race.start_rain"
    assert dict(event.data) == {
        "position": 6,
        "total_laps": 27,
        "compound": "medium",
        "minutes": 30,
    }


def test_briefing_dry_when_the_rain_comes_after_the_finish():
    (event,) = race.start_briefing(ctx(on_grid(total_laps=10)))  # ~15 minutes of race
    assert event.type == "race.start_dry"
    assert dict(event.data) == {"position": 6, "total_laps": 10, "compound": "medium"}


def test_briefing_wet_when_it_already_rains():
    state = with_session(on_grid(), weather_now=Weather.HEAVY_RAIN)
    assert kinds(race.start_briefing(ctx(state))) == ["race.start_wet"]


def test_briefing_without_forecast():
    state = with_session(on_grid(), forecast=())
    assert kinds(race.start_briefing(ctx(state))) == ["race.start"]


def test_briefing_with_an_incomplete_forecast_counts_it_as_dry():
    sample = ForecastSample(minutes_ahead=10)  # weather unknown
    state = with_session(on_grid(), forecast=(sample,))
    assert kinds(race.start_briefing(ctx(state))) == ["race.start_dry"]


def test_briefing_uses_the_grid_slot_or_the_position():
    state = with_player(on_grid(), grid_position=None, position=4)
    (event,) = race.start_briefing(ctx(state))
    assert event.data["position"] == 4


def test_no_briefing_after_the_start_or_when_joining_late():
    assert list(race.start_briefing(ctx(on_grid(), seen=(GameEventType.LIGHTS_OUT,)))) == []
    assert list(race.start_briefing(ctx(race_state(lap=2)))) == []
    assert list(race.start_briefing(ctx(race_state(lap=None)))) == []


def test_no_briefing_without_position_race_length_or_compound():
    assert list(race.start_briefing(ctx(with_player(on_grid(), compound_visual=None)))) == []
    assert list(race.start_briefing(ctx(with_player(on_grid(), grid_position=None,
                                                    position=None)))) == []  # fmt: skip
    assert list(race.start_briefing(ctx(with_session(on_grid(), total_laps=None)))) == []


def test_the_briefing_is_said_once():
    engine = StrategyEngine(race.RULES, race.SPECS)
    said = [kinds(engine.on_state(replace(on_grid(), timestamp=t))) for t in (0, 1, 2)]
    assert said == [["race.start_rain"], [], []]


# ----------------------------------------------------------------------- countdown


def lap_start(lap: int, total: int = 12) -> RaceState:
    return race_state(lap=lap, base=sample_race_state(total_laps=total))


def test_countdown_of_a_long_race():
    said = {lap: kinds(race.countdown(ctx(lap_start(lap), new_lap=True))) for lap in range(2, 13)}
    assert said == {
        2: [], 3: [], 4: [], 5: [], 6: [], 7: [],
        8: ["race.laps_to_go"], 9: [], 10: ["race.laps_to_go"], 11: [],
        12: ["race.last_lap"],
    }  # fmt: skip
    (event,) = race.countdown(ctx(lap_start(8), new_lap=True))
    assert dict(event.data) == {"laps": 5}
    assert event.dedupe_key == "race.laps_to_go:5"


def test_countdown_of_a_short_race_skips_what_comes_too_early():
    said = [kinds(race.countdown(ctx(lap_start(lap, total=5), new_lap=True))) for lap in (2, 3, 5)]
    assert said == [[], [], ["race.last_lap"]]
    assert kinds(race.countdown(ctx(lap_start(4, total=6), new_lap=True))) == ["race.laps_to_go"]


def test_countdown_only_when_a_lap_starts():
    assert list(race.countdown(ctx(lap_start(12), new_lap=False))) == []


def test_no_countdown_after_retiring_or_without_race_length():
    retired = with_player(lap_start(12), result_status=ResultStatus.RETIRED)
    assert list(race.countdown(ctx(retired, new_lap=True))) == []
    unknown = with_session(lap_start(12), total_laps=None)
    assert list(race.countdown(ctx(unknown, new_lap=True))) == []


def test_a_one_lap_race_has_no_last_lap_call():
    assert list(race.countdown(ctx(lap_start(1, total=1), new_lap=True))) == []


# -------------------------------------------------------------------------- result


def finish(position: int | None, before=ResultStatus.ACTIVE) -> RuleContext:
    previous = with_player(race_state(t=0), result_status=before)
    state = with_player(race_state(t=1), result_status=ResultStatus.FINISHED, position=position)
    return ctx(state, previous)


def test_result_by_position():
    assert kinds(race.result(finish(1))) == ["race.won"]
    (podium,) = race.result(finish(3))
    assert (podium.type, dict(podium.data)) == ("race.finished_podium", {"position": 3})
    assert kinds(race.result(finish(10))) == ["race.finished_points"]
    assert kinds(race.result(finish(11))) == ["race.finished"]


def test_result_only_when_crossing_the_line():
    assert list(race.result(finish(5, before=ResultStatus.FINISHED))) == []
    still_racing = ctx(race_state(t=1), race_state(t=0))
    assert list(race.result(still_racing)) == []
    joined_after = ctx(with_player(race_state(), result_status=ResultStatus.FINISHED))
    assert list(race.result(joined_after)) == []


def test_result_without_position_says_nothing():
    assert list(race.result(finish(None))) == []


# -------------------------------------------------------------------------- common


def test_laps_to_go_and_minutes_left():
    state = race_state(lap=25, base=sample_race_state(total_laps=27))
    assert laps_to_go(state.session, state.player) == 3
    minutes = race_minutes_left(state.session, state.player)
    assert minutes is not None and 3.5 < minutes < 5
    assert race_minutes_left(state.session, replace(state.player, current_lap=None)) is None


def test_minutes_left_guesses_from_the_track_before_any_lap():
    state = on_grid(total_laps=10)
    player = replace(state.player, best_lap_ms=None, last_lap_ms=None)
    assert race_minutes_left(state.session, player) == 10 * 5793.0 / 60 / 60
    no_track = replace(state.session, track_length_m=None)
    assert race_minutes_left(no_track, player) is None


def test_rain_expected_in_skips_now_and_the_samples_too_far():
    session = sample_race_state().session  # light rain at 30 minutes
    assert rain_expected_in(session) == 30
    assert rain_expected_in(session, within_min=29) is None
    raining_now = replace(
        session, forecast=(ForecastSample(minutes_ahead=0, weather=Weather.LIGHT_RAIN),)
    )
    assert rain_expected_in(raining_now) is None
