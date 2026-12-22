"""Test questions with expected answers, to check the model and the tools and compare models.

Every question goes to the model, with the tools, as in a race. With no provider
configured the cases are reported as skipped, not failed.
"""

from __future__ import annotations

import dataclasses
import re
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from muretto.core.testing import sample_race_state
from muretto.core.types import (
    ForecastSample,
    GameEvent,
    GameEventType,
    PitStatus,
    RaceState,
    SafetyCarStatus,
    SessionType,
    Stint,
    TyreSet,
    VisualCompound,
    Weather,
    Wheels,
)

from .events import recent as recent_events
from .llm import ChainClient, LLMError
from .module import build_messages, clean_answer
from .timing import with_best_lap_gaps
from .tools import default_registry

EVALS_DIR = Path(__file__).parent
MAX_SENTENCES = 2
RADIO_MAX_WORDS = 4


@dataclass(frozen=True, slots=True)
class Case:
    question: str
    scenario: str = "sample"
    tools: list[str] = field(default_factory=list)  # tools the model must have called
    radio: str | None = None  # the radio command the model must send (and then say nothing)
    contains: list[list[str]] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    smoke: bool = False  # in the short run


@dataclass(frozen=True, slots=True)
class Result:
    case: Case
    ok: bool | None  # None: skipped
    answer: str
    detail: str = ""
    provider: str | None = None
    seconds: float | None = None
    tools: tuple[str, ...] = ()
    tokens: int = 0
    cached_tokens: int = 0
    prompt_tokens: int = 0


def load_cases(lang: str = "it", path: Path | None = None) -> list[Case]:
    path = path or EVALS_DIR / f"evals_{lang}.toml"
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    return [Case(**item) for item in raw.get("case", [])]


SPECIAL = (
    "damaged",
    "intact",
    "safety_car",
    "no_plan",
    "qualifying",
    "haas",
    "rain_forecast",
    "after_stop",
    "game_window",
    "events",
    "rival_damage",
)


def scenario(name: str) -> RaceState | None:
    recent_events.clear()  # the events of a case are not those of the next
    if name == "no_state":
        return None
    if name in SPECIAL:
        return _special_scenario(name)
    if name == "progress":
        from muretto.progress.tools import use_sample

        use_sample()
        return sample_race_state()
    if name == "coach":
        _coach_sample()
        return sample_race_state()
    if name == "shanghai":
        from muretto.coach.tools import use_shanghai

        use_shanghai()
        state = sample_race_state()
        session = dataclasses.replace(state.session, track_id=2, track_name="Shanghai")
        return dataclasses.replace(state, session=session)
    if name == "quali":
        _engineer_sample()
        return _quali_state()
    if name == "ers":
        return _ers_state()
    if name == "engineer":
        _engineer_sample()
        return sample_race_state()
    if name == "leader":
        return sample_race_state(player_position=1)
    if name == "last":
        return sample_race_state(player_position=20)
    state = sample_race_state()
    # The sample fills fuel_remaining_laps as fuel on board; the game sends the
    # margin over the race distance. Use a realistic margin.
    margin = -0.8 if name == "fuel_short" else 1.2
    player = dataclasses.replace(state.player, fuel_remaining_laps=margin)
    if name == "no_tyre_data":
        player = dataclasses.replace(player, wear_pct=None, compound_visual=None)
    elif name not in ("sample", "fuel_short"):
        raise ValueError(f"unknown scenario {name!r}")
    return dataclasses.replace(state, player=player)


def _coach_sample() -> None:
    """The coach's tools answer from a made-up lap: turn 1 braked 20 m early, with
    the front right locked (see ``muretto.coach.tools.use_sample``)."""
    try:
        from muretto.coach.tools import use_sample
    except ImportError:
        return
    use_sample()


def _ers_state() -> RaceState:
    """The sample race with different batteries: Verstappen 40%, the car behind 85%, me 62%;
    the battery plan answers from made-up laps (``aids.tools.use_sample``)."""
    from muretto.aids.tools import use_sample

    use_sample()
    state = sample_race_state()
    charge = {"Verstappen": 40.0, "Antonelli": 85.0}
    cars = tuple(
        dataclasses.replace(
            c, ers_store_pct=charge.get((c.driver_name or "").split()[-1], c.ers_store_pct)
        )
        for c in state.cars
    )
    player = next(c for c in cars if c.is_player)
    return dataclasses.replace(state, cars=cars, player=player)


def _quali_state() -> RaceState:
    """Q1 with 20 cars, 4 minutes left, the player in the pits and out of the cut by 2 tenths."""
    state = sample_race_state(player_position=17)
    cars = tuple(
        dataclasses.replace(
            c,
            best_lap_ms=83_000 + 100 * (c.position or 0) + (100 if c.is_player else 0),
            pit_status=None,
        )
        for c in state.cars
    )
    player = next(c for c in cars if c.is_player)
    player = dataclasses.replace(player, pit_status=PitStatus.IN_PIT_AREA, lap_distance_m=None)
    cars = tuple(player if c.is_player else c for c in cars)
    session = dataclasses.replace(
        state.session,
        session_type=SessionType.QUALIFYING,
        qualifying_part=1,
        one_shot_qualifying=False,
        time_left_s=240.0,
        track_length_m=5793.0,
    )
    return dataclasses.replace(state, session=session, player=player, cars=cars)


def _engineer_sample() -> None:
    """The race engineer's tools answer from the state alone (``engineer.tools.use_sample``)."""
    try:
        from muretto.engineer.tools import use_sample
    except ImportError:
        return
    use_sample()


def _after_stop() -> RaceState:
    """Lap 16 of 27: the player stopped at the end of lap 11 and now runs new mediums."""
    state = sample_race_state(current_lap=16)
    stints = (
        Stint(compound_visual=VisualCompound.SOFT, start_lap=1, end_lap=11),
        Stint(compound_visual=VisualCompound.MEDIUM, start_lap=12),
    )
    wear = Wheels(13.0, 12.0, 11.0, 12.0)
    player = dataclasses.replace(
        state.player, stints=stints, pit_stops=1, tyre_age_laps=4, wear_pct=wear
    )
    history = tuple(
        dataclasses.replace(r, wear_pct=Wheels(*(2.9 * (r.lap - 11) + k for k in (1.5, 0.5, 0, 1))))
        if r.lap >= 12
        else r
        for r in state.lap_history
    )
    cars = tuple(player if c.is_player else c for c in state.cars)
    return dataclasses.replace(state, player=player, cars=cars, lap_history=history)


def _game_window() -> RaceState:
    """The sample race with the game's own strategy: pit window laps 10 to 14, rejoin P10,
    and two sets of hards and one of mediums recommended for the race."""
    state = sample_race_state()

    def tyre_set(
        compound: VisualCompound, usable: int, delta_ms: int, recommended: bool
    ) -> TyreSet:
        return TyreSet(
            compound_visual=compound,
            available=True,
            fitted=False,
            usable_laps=usable,
            life_left_laps=usable,
            lap_delta_ms=delta_ms,
            recommended=recommended,
        )

    sets = (
        tyre_set(VisualCompound.HARD, 27, 400, True),
        tyre_set(VisualCompound.HARD, 27, 400, True),
        tyre_set(VisualCompound.MEDIUM, 18, 0, True),
        tyre_set(VisualCompound.SOFT, 12, -450, False),
    )
    player = dataclasses.replace(state.player, tyre_sets=sets)
    cars = tuple(player if c.is_player else c for c in state.cars)
    session = dataclasses.replace(
        state.session, pit_window_ideal_lap=10, pit_window_latest_lap=14, pit_rejoin_position=10
    )
    return dataclasses.replace(state, session=session, player=player, cars=cars)


def _events() -> RaceState:
    """The sample race with a few events: a contact Verstappen-Norris on lap 3, a five second
    penalty for Verstappen on lap 4, Ocon out on lap 6."""
    state = sample_race_state()
    index = {c.driver_name: c.index for c in state.cars}

    def add(kind: GameEventType, lap: int, car: str, **data: object) -> None:
        recent_events.add(
            GameEvent(type=kind, timestamp=float(lap), car_index=index[car], data=data), lap
        )

    add(GameEventType.COLLISION, 3, "Verstappen", other_car_index=index["Norris"])
    add(GameEventType.PENALTY_ISSUED, 4, "Verstappen", penalty="time_penalty", time_s=5)
    add(GameEventType.RETIREMENT, 6, "Ocon", reason_code=1)
    return state


def _rival_damage() -> RaceState:
    """The sample race where the car ahead (Russell) has the front left wing at 35% and the
    floor at 8%."""
    state = sample_race_state()
    ahead = state.car_ahead
    hurt = dataclasses.replace(ahead, front_left_wing_damage_pct=35.0, floor_damage_pct=8.0)
    cars = tuple(hurt if c.index == ahead.index else c for c in state.cars)
    return dataclasses.replace(state, cars=cars)


def _special_scenario(name: str) -> RaceState:
    if name == "after_stop":
        return _after_stop()
    if name == "events":
        return _events()
    if name == "rival_damage":
        return _rival_damage()
    if name == "game_window":
        return _game_window()
    state = sample_race_state()
    player = state.player
    if name == "damaged":
        player = dataclasses.replace(
            player,
            front_left_wing_damage_pct=57.0,
            front_right_wing_damage_pct=48.0,
            rear_wing_damage_pct=0.0,
            floor_damage_pct=0.0,
            engine_damage_pct=2.0,
            gearbox_damage_pct=0.0,
        )
    elif name == "intact":
        player = dataclasses.replace(
            player,
            front_left_wing_damage_pct=0.0,
            front_right_wing_damage_pct=0.0,
            rear_wing_damage_pct=0.0,
            floor_damage_pct=0.0,
            engine_damage_pct=0.0,
            gearbox_damage_pct=0.0,
        )
    session = state.session
    cars = state.cars
    if name == "qualifying":
        # Qualifying: the game sends no gaps, the order is the order of the best laps.
        cars = tuple(
            dataclasses.replace(c, best_lap_ms=90_000 + (c.position or 0) * 100) for c in cars
        )
        player = next(c for c in cars if c.is_player)
        session = dataclasses.replace(session, session_type=SessionType.QUALIFYING)
        return with_best_lap_gaps(
            dataclasses.replace(state, session=session, cars=cars, player=player)
        )
    if name == "haas":
        cars = [dataclasses.replace(c, team="Ferrari") for c in cars]
        picked = [i for i, c in enumerate(cars) if not c.is_player][:2]
        for n, i in enumerate(picked):
            cars[i] = dataclasses.replace(
                cars[i], team="Haas", driver_name=("Hulkenberg", "Bearman")[n]
            )
        return dataclasses.replace(state, cars=tuple(cars))
    if name == "rain_forecast":
        samples = (
            ForecastSample(minutes_ahead=0, weather=Weather.LIGHT_CLOUD, rain_probability_pct=10),
            ForecastSample(minutes_ahead=10, weather=Weather.LIGHT_RAIN, rain_probability_pct=70),
            ForecastSample(minutes_ahead=30, weather=Weather.STORM, rain_probability_pct=95),
        )
        session = dataclasses.replace(session, weather_now=Weather.LIGHT_CLOUD, forecast=samples)
        return dataclasses.replace(state, session=session)
    if name == "safety_car":
        session = dataclasses.replace(session, safety_car=SafetyCarStatus.FULL)
    elif name == "no_plan":
        session = dataclasses.replace(session, weather_now=Weather.LIGHT_RAIN)
    return dataclasses.replace(state, session=session, player=player)


def count_sentences(text: str) -> int:
    # A decimal point ("1.8") does not end a sentence.
    return len([p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p])


def check_model_answer(case: Case, text: str) -> str:
    """Empty string if the answer is right, else why it is not."""
    lowered = text.casefold()
    problems = []
    if not text.strip():
        problems.append("empty answer")
    for group in case.contains:
        if not any(word.casefold() in lowered for word in group):
            problems.append(f"missing one of {group}")
    for word in case.absent:
        if word.casefold() in lowered:
            problems.append(f"contains {word!r}")
    if count_sentences(text) > MAX_SENTENCES:
        problems.append(f"more than {MAX_SENTENCES} sentences")
    return "; ".join(problems)


def run_case(case: Case, client: ChainClient | None, lang: str, tools: bool = True) -> Result:
    """Ask the model like the module does: every question goes to it, with the tools."""
    state = scenario(case.scenario)
    from muretto.strategy.planning import keeper

    keeper.reset()  # the plan the rules committed to in the previous case is not this one
    if client is None or not client.providers:
        return Result(case, None, "", "no language model configured")
    messages = build_messages(lang, state, [], [], case.question)
    started = time.perf_counter()
    first: float | None = None
    pieces: list[str] = []
    radio: list[str] = []
    try:
        registry = default_registry(radio.append) if tools else None
        for chunk in client.stream(
            messages,
            120,
            registry.specs() if registry else None,
            (lambda name, args: registry.call(name, args, state)) if registry else None,
            require_tool=True,
        ):
            if first is None:
                first = time.perf_counter() - started
            pieces.append(chunk.text)
    except LLMError as exc:
        return Result(case, False, "", f"no answer: {exc}")
    text = clean_answer("".join(pieces).strip())
    problems = [check_model_answer(case, text)] if text or not case.radio else []
    called = tuple(client.last_tools)
    if tools and not called:
        problems.append("answered without calling any tool")
    for name in case.tools:  # "a|b": either one
        if not any(option in called for option in name.split("|")):
            problems.append(f"did not call the tool {name}")
    if case.radio is not None:
        if radio != [case.radio]:
            problems.append(f"radio commands {radio}, expected [{case.radio!r}]")
        if len(text.split()) > RADIO_MAX_WORDS:
            problems.append("said more than a few words after a radio command")
    elif radio:
        problems.append(f"sent the radio command {radio}")
    detail = "; ".join(p for p in problems if p)
    return Result(
        case,
        not detail,
        text,
        detail,
        client.last_provider,
        first,
        called,
        client.last_tokens,
        client.last_cached_tokens,
        client.last_prompt_tokens,
    )
