"""Lookups in the race state: laps, sectors, fastest lap, other drivers, damage, tyre life,
and the stop question under a safety car. All answered without a model.

Each function takes the normalized question and the state and returns a ``LocalAnswer``,
or ``None`` when the question is not about that. A value the state does not have is
said to be missing, never guessed. ``extra_lines`` gives the model the same facts as
text, only for what the question asks about, so a brief stays short.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from muretto.core.types import CarState, RaceState, SafetyCarStatus

from .textnorm import normalize

SECTOR_WORDS = {
    1: ("primo", "1", "uno", "one", "first"),
    2: ("secondo", "2", "due", "two", "second"),
    3: ("terzo", "3", "tre", "three", "third"),
}
PIT_PACE_PCT = 75.0  # the wear the strategy model treats as the limit


@dataclass(frozen=True, slots=True)
class LocalAnswer:
    """A catalog phrase type and its data; ``then`` are phrases said right after, as one."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)
    then: tuple[LocalAnswer, ...] = ()


def has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{w}", text) for w in words)


def has_word(text: str, words: tuple[str, ...]) -> bool:
    """Whole words only: "ala" must not match "alla"."""
    return any(re.search(rf"\b{w}\b", text) for w in words)


def no_data(what: str) -> LocalAnswer:
    return LocalAnswer("conversation.no_data", {"what": what})


def _lap_time(ms: int | None) -> str | None:
    if ms is None:
        return None
    minutes, rest = divmod(ms / 1000, 60)
    return f"{int(minutes)}:{rest:06.3f}" if minutes else f"{rest:.3f}"


def _sector_time(ms: int | None) -> str | None:
    return None if ms is None else f"{ms / 1000:.3f}"


def _name(state: RaceState, car: CarState) -> str:
    try:
        from muretto.strategy.rules.common import display_name

        name = display_name(state, car)
    except ImportError:
        name = car.driver_name
    return name or f"P{car.position}"


# --- laps and lap times ----------------------------------------------------------

LAPS = ("quanti giri", "giri fatt", "giri manc", "giri rest", "giri complet", "giri ancora",
        "a che giro", "che giro", "giro siamo", "quanto manca alla fine", "how many laps",
        "laps left", "laps to go", "what lap")  # fmt: skip
LAP_TIMES = (
    "ultimo giro", "ultimo tempo", "tempo sul giro", "mio giro", "miglior giro",
    "mio miglior", "mio tempo", "best lap", "last lap", "lap time",
)  # fmt: skip
FASTEST = (
    "giro piu veloce",
    "giro piu rapido",
    "fastest lap",
    "giro veloce",
    "miglior giro di tutti",
)


def laps(text: str, state: RaceState) -> LocalAnswer | None:
    if not has(text, LAPS):
        return None
    lap, total = state.player.current_lap, state.session.total_laps
    if lap is None:
        return no_data("laps")
    if total is None:
        return LocalAnswer("conversation.laps_open", {"lap": lap, "done": lap - 1})
    done = lap - 1
    return LocalAnswer(
        "conversation.laps", {"lap": lap, "total": total, "done": done, "left": total - done}
    )


def fastest_lap(text: str, state: RaceState) -> LocalAnswer | None:
    if not has(text, FASTEST):
        return None
    timed = [c for c in state.cars if c.best_lap_ms]
    if not timed:
        return no_data("fastest_lap")
    best = min(timed, key=lambda c: c.best_lap_ms or 0)
    time = _lap_time(best.best_lap_ms)
    if best.is_player:
        return LocalAnswer("conversation.fastest_lap_you", {"time": time})
    return LocalAnswer("conversation.fastest_lap", {"driver": _name(state, best), "time": time})


def lap_times(text: str, state: RaceState) -> LocalAnswer | None:
    if not has(text, LAP_TIMES):
        return None
    last, best = _lap_time(state.player.last_lap_ms), _lap_time(state.player.best_lap_ms)
    if last and best:
        return LocalAnswer("conversation.lap_times", {"last": last, "best": best})
    if last:
        return LocalAnswer("conversation.lap_last", {"last": last})
    if best:
        return LocalAnswer("conversation.lap_best", {"best": best})
    return no_data("lap_times")


# --- sectors -----------------------------------------------------------------------


def _wanted_sector(text: str) -> int | None:
    for n, words in SECTOR_WORDS.items():
        if re.search(
            rf"\b(?:{'|'.join(words)})\b\s+(?:settore|sector)|(?:settore|sector)\s+(?:{'|'.join(words)})\b",
            text,
        ):
            return n
    return None


def _player_sectors(state: RaceState) -> tuple[tuple[int, ...], dict[int, int]]:
    """The sectors of the last full lap, and the best time of each sector in the history."""
    history = [r for r in state.lap_history if len(r.sector_times_ms) == 3]
    last = history[-1].sector_times_ms if history else ()
    best = {n: min(r.sector_times_ms[n - 1] for r in history) for n in (1, 2, 3)} if history else {}
    return last, best


def sectors(text: str, state: RaceState, other: CarState | None) -> LocalAnswer | None:
    if not has(text, ("settor", "sector")):
        return None
    if other is not None:
        return _rival_sector(text, state, other)
    last, best = _player_sectors(state)
    if not last:
        return no_data("sectors")
    wanted = _wanted_sector(text)
    if wanted is not None:
        data = {"n": wanted, "last": _sector_time(last[wanted - 1])}
        if best:
            return LocalAnswer(
                "conversation.sector_one", {**data, "best": _sector_time(best[wanted])}
            )
        return LocalAnswer("conversation.sector_one_last", data)
    if has(text, ("veloce", "miglior", "best", "fastest", "forte")) and best:
        return LocalAnswer(
            "conversation.sector_best", {f"s{n}": _sector_time(best[n]) for n in (1, 2, 3)}
        )
    return LocalAnswer(
        "conversation.sector_all", {f"s{n}": _sector_time(last[n - 1]) for n in (1, 2, 3)}
    )


def _rival_sector(text: str, state: RaceState, other: CarState) -> LocalAnswer:
    """Other cars only have the sectors of the lap in progress: the last one both finished."""
    mine, theirs = state.player.sector_times_ms, other.sector_times_ms
    common = min(len(mine), len(theirs))
    wanted = _wanted_sector(text)
    n = wanted if wanted is not None and wanted <= common else common
    if n < 1:
        return no_data("driver_sectors")
    return LocalAnswer(
        "conversation.sector_rival",
        {
            "driver": _name(state, other),
            "n": n,
            "theirs": _sector_time(theirs[n - 1]),
            "mine": _sector_time(mine[n - 1]),
        },
    )


# --- other drivers -------------------------------------------------------------------


def driver_info(text: str, state: RaceState, car: CarState) -> LocalAnswer | None:
    """Position, gap or tyres of a driver named in the question."""
    name = _name(state, car)
    if has(text, ("gomm", "mescol", "monta", "usura", "pneumatic", "tyre", "tire", "wear")):
        if car.compound_visual is None:
            return no_data("driver")
        data: dict[str, Any] = {"driver": name, "compound": car.compound_visual}
        if car.tyre_age_laps is not None and car.wear_pct is not None:
            return LocalAnswer(
                "conversation.driver_tyres_wear",
                {**data, "age_laps": car.tyre_age_laps, "wear_pct": car.wear_pct.max},
            )
        if car.tyre_age_laps is not None:
            return LocalAnswer(
                "conversation.driver_tyres_age", {**data, "age_laps": car.tyre_age_laps}
            )
        return LocalAnswer("conversation.driver_tyres", data)
    if has(text, ("posizion", "posto", "dov e", "dove", "position", "where", "in che")):
        if car.position is None:
            return no_data("driver")
        return LocalAnswer(
            "conversation.driver_position", {"driver": name, "position": car.position}
        )
    return None


# --- a team ----------------------------------------------------------------------------

# What the driver may say for a team, besides its name in the game: the normalized name
# is always taken too.
TEAM_ALIASES = {
    "red bull racing": ("red bull", "redbull"),
    "racing bulls": ("racing bulls", "racing bull", "rb", "vcarb"),
    "aston martin": ("aston martin", "aston"),
    "sauber": ("sauber", "kick sauber", "audi"),
    "kick sauber": ("sauber", "kick sauber", "audi"),
}


def team_cars(text: str, state: RaceState) -> list[CarState]:
    """The other cars of the team named in the question ("i piloti della Haas"), by position."""
    found: set[str] = set()
    for car in state.cars:
        team = car.team
        if not team:
            continue
        plain = normalize(team)
        names = (plain, *TEAM_ALIASES.get(plain, ()))
        if any(re.search(rf"\b{re.escape(n)}\b", text) for n in names):
            found.add(team)
    if len(found) != 1:
        return []
    (team,) = found
    cars = [c for c in state.cars if c.team == team and not c.is_player]
    return sorted(cars, key=lambda c: c.position or 99)


# --- damage ---------------------------------------------------------------------------

DAMAGE = ("dann", "rott", "stato dell auto", "stato della macchina", "condizioni dell auto",
          "condizioni della macchina", "come sta l auto", "come sta la macchina", "damage",
          "intatt", "danneggiat")  # fmt: skip


def damage(text: str, state: RaceState) -> LocalAnswer | None:
    wing = has_word(text, ("ala", "ali", "wing", "wings"))
    if not (has(text, DAMAGE) or wing):
        return None
    p = state.player
    wings = (p.front_left_wing_damage_pct, p.front_right_wing_damage_pct, p.rear_wing_damage_pct)
    if wing and not has(text, ("motore", "fondo", "cambio", "engine", "floor", "gearbox")):
        if None in wings:
            return no_data("damage")
        if max(w or 0 for w in wings) < 0.5:
            return LocalAnswer("conversation.damage_wings_ok")
        return LocalAnswer(
            "conversation.damage_wings", {"fl": wings[0], "fr": wings[1], "rear": wings[2]}
        )
    others = (p.floor_damage_pct, p.engine_damage_pct, p.gearbox_damage_pct)
    if None in wings or None in others:
        return no_data("damage")
    if max(*(v or 0 for v in wings), *(v or 0 for v in others)) < 0.5:
        return LocalAnswer("conversation.damage_none")
    return LocalAnswer(
        "conversation.damage_report",
        {
            "fl": wings[0],
            "fr": wings[1],
            "rear": wings[2],
            "floor": others[0],
            "engine": others[1],
            "gearbox": others[2],
        },
    )


# --- tyre life -------------------------------------------------------------------------

TYRE_LIFE = ("durare", "durata", "durano", "dura ", "vita delle", "quanto reggono", "reggere",
             "last", "how long")  # fmt: skip
TYRE_WORDS = (
    "gomm",
    "mescol",
    "morbid",
    "medie",
    "medio",
    "dure",
    "hard",
    "soft",
    "medium",
    "tyre",
    "tire",
)


def tyre_life(text: str, state: RaceState) -> LocalAnswer | None:
    if not (has(text, TYRE_LIFE) and has(text, TYRE_WORDS)):
        return None
    p = state.player
    if p.compound_visual is None:
        return no_data("tyre_life")
    data = {"compound": p.compound_visual}
    fitted = next(
        (s for s in (p.tyre_sets or ()) if s.fitted and s.life_left_laps is not None), None
    )
    if fitted is not None and fitted.life_left_laps is not None:
        return LocalAnswer("conversation.tyre_life_game", {**data, "laps": fitted.life_left_laps})
    if p.wear_pct is None:
        return no_data("tyre_life")
    now = p.wear_pct.max
    if now >= PIT_PACE_PCT:
        return LocalAnswer("conversation.tyre_life_over", data)
    rate = _wear_per_lap(state)
    if rate is None or rate <= 0:
        return no_data("tyre_life")
    return LocalAnswer(
        "conversation.tyre_life_est", {**data, "laps": max(1, round((PIT_PACE_PCT - now) / rate))}
    )


def _wear_per_lap(state: RaceState) -> float | None:
    try:
        from muretto.strategy.rules.tyres import stint_laps, wear_rate

        return wear_rate(stint_laps(state))
    except ImportError:
        return None


# --- the stop question under a safety car ---------------------------------------------

STOP_WORDS = ("ferm", "box", "pit", "sosta", "soste", "rientr", "stop")


def stop_under_safety_car(text: str, state: RaceState) -> LocalAnswer | None:
    """ "Do we stop now?" while a safety car or virtual safety car is out."""
    if state.session.safety_car in (None, SafetyCarStatus.NONE) or not has(text, STOP_WORDS):
        return None
    try:
        from muretto.strategy.scadvice import neutralised_stop_advice

        advice = neutralised_stop_advice(state)
    except ImportError:
        return None
    if advice is None:
        return None
    kind = "virtual safety car" if advice.status is SafetyCarStatus.VIRTUAL else "safety car"
    verdict = LocalAnswer(f"conversation.sc_stop_{advice.verdict}", {"kind": kind})
    if advice.rejoin_position is None:
        where = LocalAnswer("conversation.sc_rejoin_unknown")
    else:
        where = LocalAnswer("conversation.sc_rejoin", {"position": advice.rejoin_position})
    return LocalAnswer(verdict.type, verdict.data, (where,))


# --- the plan, when there is none -----------------------------------------------------

PLAN_WORDS = ("strategia", "piano", "strategy", "plan")
HYPOTHETICAL = ("se ", "invece", "hard", "medie", "morbide", "dure", "intermedie", "soft", "medium")


def no_plan(text: str, state: RaceState) -> LocalAnswer | None:
    """A short "what's the plan?" when the rules have none: say so and why, no model."""
    if not has(text, PLAN_WORDS) or len(text.split()) > 6 or has(text, HYPOTHETICAL):
        return None
    try:
        from muretto.strategy.options import missing_reason

        reason = missing_reason(state)
    except ImportError:
        return None
    return None if reason is None else LocalAnswer("conversation.no_plan", {"reason": reason})


# --- the model's extra lines --------------------------------------------------------------


def _car_line(state: RaceState, car: CarState) -> str:
    parts = [f"{_name(state, car)}: P{car.position}"]
    if car.gap_to_leader_ms is not None:
        parts.append(f"gap to leader {car.gap_to_leader_ms / 1000:.1f}s")
    if car.last_lap_ms:
        parts.append(f"last lap {_lap_time(car.last_lap_ms)}")
    if car.best_lap_ms:
        parts.append(f"best {_lap_time(car.best_lap_ms)}")
    if car.compound_visual is not None:
        age = f", {car.tyre_age_laps} laps old" if car.tyre_age_laps is not None else ""
        parts.append(f"tyres {car.compound_visual.value}{age}")
    if car.pit_stops is not None:
        parts.append(f"stops {car.pit_stops}")
    if car.sector_times_ms:
        parts.append(
            "sectors this lap " + "/".join(_sector_time(s) or "?" for s in car.sector_times_ms)
        )
    return ", ".join(parts)


def extra_lines(
    text: str, state: RaceState, named: Callable[[str, RaceState], CarState | None]
) -> list[str]:
    """Facts a question needs that the brief does not carry: only what it asks about."""
    lines: list[str] = []
    car = named(text, state)
    if car is not None:
        lines.append("Driver asked about: " + _car_line(state, car))
    if has(text, FASTEST):
        timed = [c for c in state.cars if c.best_lap_ms]
        if timed:
            best = min(timed, key=lambda c: c.best_lap_ms or 0)
            lines.append(
                f"Fastest lap of the race: {_name(state, best)} {_lap_time(best.best_lap_ms)}"
            )
    if has(text, LAPS):
        lap, total = state.player.current_lap, state.session.total_laps
        if lap is not None:
            lines.append(
                f"Laps: on lap {lap}, {lap - 1} completed"
                + (f", {total} in the race" if total else "")
            )
    return lines
