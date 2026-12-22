"""Tools the language model can call to read the race state.

The model picks a tool, the code reads the figure from the state, the model words the
answer. Each tool is a name, a short description, a JSON schema of its arguments and a
function ``run(state, args) -> dict``. The result is plain data for the model: a value
the state does not have is ``None``, never a made-up number, and a tool that was asked
for something it cannot give says so in ``note`` instead of answering something else.

Hook for other areas (the coach, area 9): build a ``Tool`` and call ``register(tool)``
before the conversation module starts, or ``registry.register(tool)`` on the module's
own registry. ``run`` may be a closure over the area's own data.

The schemas are kept short on purpose: they are sent with every question and the free
Groq plan allows 8000 tokens a minute.
"""

from __future__ import annotations

import difflib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from muretto.core.types import CarState, RaceState, SafetyCarStatus

from .decisions import compare, game_strategy
from .events import KINDS, recent
from .textnorm import normalize

log = logging.getLogger(__name__)

Run = Callable[[RaceState, dict[str, Any]], dict[str, Any]]

NAME_CUTOFF = 0.75
RECENT_LAPS = 5
MAX_LAPS = 10
MIN_WEAR_LAPS = 2
DEFAULT_EVENTS = 6
MAX_EVENTS_SHOWN = 15


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    run: Run
    needs_state: bool = True  # False: works before the first state arrives

    def spec(self) -> dict[str, Any]:
        """The tool as the OpenAI-compatible API wants it."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """The tools of one conversation, in the order they are offered to the model."""

    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name!r} is already registered")
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return list(self._tools)

    def specs(self) -> list[dict[str, Any]]:
        return [tool.spec() for tool in self._tools.values()]

    def call(self, name: str, args: dict[str, Any], state: RaceState | None) -> dict[str, Any]:
        """Run a tool. Never raises: a failure is a result the model can explain."""
        tool = self._tools.get(name)
        if tool is None:
            return {"error": f"unknown tool {name!r}", "tools": self.names()}
        if state is None and tool.needs_state:
            return {"note": "no race data yet"}
        try:
            return tool.run(state, args if isinstance(args, dict) else {})
        except Exception:
            log.exception("Tool %s failed", name)
            return {"error": f"the tool {name} failed, say the data is not available"}


# Tools added by other areas before a module starts; every new registry starts with them.
_EXTRA: list[Tool] = []


def register(tool: Tool) -> None:
    """Offer ``tool`` to the model in every conversation started from now on."""
    _EXTRA.append(tool)


RADIO_COMMANDS = ("repeat", "mute", "unmute", "less", "more")


def radio_tool(send: Callable[[str], None] | None) -> Tool:
    """Repeat, silence or talk less: the radio does it, ``send`` hands it the command."""

    def run(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
        command = args.get("command")
        if command not in RADIO_COMMANDS:
            return {"error": f"command must be one of {list(RADIO_COMMANDS)}"}
        if send is not None:
            send(command)
        return {"done": command, "say": "nothing: the radio confirms by itself"}

    return Tool(
        "radio_control",
        "Repeat, mute, unmute, talk less or more.",
        {
            "type": "object",
            "properties": {"command": {"type": "string", "enum": list(RADIO_COMMANDS)}},
            "required": ["command"],
        },
        run,
        needs_state=False,
    )


def default_registry(radio: Callable[[str], None] | None = None) -> ToolRegistry:
    """The tools of a conversation. ``radio`` receives the commands of ``radio_control``."""
    registry = ToolRegistry(list(DEFAULT_TOOLS))
    registry.register(radio_tool(radio))
    for tool in _EXTRA:
        registry.register(tool)
    return registry


# --- helpers -------------------------------------------------------------------------


def lap_str(ms: int | None) -> str | None:
    if not ms:
        return None
    minutes, rest = divmod(ms / 1000, 60)
    return f"{int(minutes)}:{rest:06.3f}" if minutes else f"{rest:.3f}"


def _sec(ms: int | None) -> float | None:
    return None if ms is None else round(ms / 1000, 3)


def _name(state: RaceState, car: CarState) -> str:
    try:
        from muretto.strategy.rules.common import display_name

        name = display_name(state, car)
    except ImportError:
        name = car.driver_name
    return name or f"P{car.position}"


TEAM_ALIASES = {
    "red bull racing": ("red bull", "redbull"),
    "racing bulls": ("racing bulls", "rb", "vcarb"),
    "aston martin": ("aston martin", "aston"),
    "sauber": ("sauber", "kick sauber", "audi"),
    "kick sauber": ("sauber", "kick sauber", "audi"),
}
ME = {"", "me", "io", "mio", "mia", "my", "myself", "player", "pilota"}


def resolve(state: RaceState, who: Any) -> tuple[list[CarState], str]:
    """The cars a name stands for: ``me``, a driver's surname or a team. And what it matched.

    A name that is close to one driver (a misheard surname) is taken for that driver. An
    empty list means nobody here has that name: the tool says so instead of guessing."""
    text = normalize(str(who or ""))
    if text in ME:
        return [state.player], "me"
    others = [c for c in state.cars if not c.is_player]
    surnames = {normalize(c.driver_name).split()[-1]: c for c in others if c.driver_name}
    for key, car in surnames.items():
        if text == key or text == normalize(car.driver_name or ""):
            return [car], "driver"
    teams: dict[str, str] = {}
    for car in state.cars:
        if car.team:
            plain = normalize(car.team)
            for alias in (plain, *TEAM_ALIASES.get(plain, ())):
                teams[alias] = car.team
    if text in teams:
        team = teams[text]
        cars = [c for c in state.cars if c.team == team and not c.is_player]
        cars.sort(key=lambda c: c.position or 99)
        return cars, "team"
    close = difflib.get_close_matches(
        text.split()[-1] if text else "", list(surnames), 1, NAME_CUTOFF
    )
    if close:
        return [surnames[close[0]]], "driver"
    return [], "unknown"


def _unknown(who: Any, state: RaceState) -> dict[str, Any]:
    names = sorted(_name(state, c) for c in state.cars if not c.is_player)
    return {"note": f"nobody called {who!r} in this session", "drivers": names}


def _wheels(wheels: Any) -> dict[str, float] | None:
    if wheels is None:
        return None
    return {
        "front_left": wheels.front_left,
        "front_right": wheels.front_right,
        "rear_left": wheels.rear_left,
        "rear_right": wheels.rear_right,
    }


def _tyres(car: CarState) -> dict[str, Any]:
    return {
        "compound": getattr(car.compound_visual, "value", None),
        "age_laps": car.tyre_age_laps,
        "wear_pct": _wheels(car.wear_pct),
    }


def _gap_between(state: RaceState, car: CarState) -> float | None:
    """Seconds from the player to ``car`` (positive: the car is ahead), from the gaps to the
    leader."""
    mine, theirs = state.player.gap_to_leader_ms, car.gap_to_leader_ms
    if state.player.position == 1:
        mine = 0
    if car.position == 1:
        theirs = 0
    if mine is None or theirs is None:
        return None
    return round((mine - theirs) / 1000, 3)


# --- the tools -------------------------------------------------------------------------


def _driver(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    cars, kind = resolve(state, args.get("who"))
    if not cars:
        return _unknown(args.get("who"), state)
    out = []
    for car in cars:
        item: dict[str, Any] = {
            "driver": _name(state, car),
            "team": car.team,
            "position": car.position,
            "tyres": _tyres(car),
            "last_lap": lap_str(car.last_lap_ms),
            "best_lap": lap_str(car.best_lap_ms),
            "pit_stops": car.pit_stops,
            "pit_status": getattr(car.pit_status, "value", None),
        }
        # Mine too: asked about "me", the model once said "no damage" without looking.
        item["damage_pct"] = _car_damage(car)
        if car.is_player:
            item["tyres"]["at_flag_without_a_stop"] = wear_estimate(state)
            item["car_ahead"] = _around(state, state.car_ahead)
            item["car_behind"] = _around(state, state.car_behind)
            item["gap_to_leader_s"] = _sec(0 if car.position == 1 else car.gap_to_leader_ms)
        else:
            item["seconds_ahead_of_me"] = _gap_between(state, car)  # negative: behind me
            item["gap_to_leader_s"] = _sec(0 if car.position == 1 else car.gap_to_leader_ms)
        out.append(item)
    return {"match": kind, "cars": out}


def _around(state: RaceState, car: CarState | None) -> dict[str, Any] | None:
    if car is None:
        return None
    return {
        "driver": _name(state, car),
        "position": car.position,
        "gap_s": _gap_between(state, car),
        "damage": _car_damage(car),
    }


def _car_damage(car: CarState) -> dict[str, Any] | str:
    """The damage of a car from CarDamage: wings and floor are crash damage, engine and
    gearbox wear. A driver who restricts their telemetry has none of it: private."""
    values = {
        "front_left_wing": car.front_left_wing_damage_pct,
        "front_right_wing": car.front_right_wing_damage_pct,
        "rear_wing": car.rear_wing_damage_pct,
        "floor": car.floor_damage_pct,
        "engine_wear": car.engine_damage_pct,
        "gearbox_wear": car.gearbox_damage_pct,
    }
    if all(v is None for v in values.values()):
        return "private data: this driver's telemetry is restricted, say it is private"
    return {key: value for key, value in values.items() if value is not None}


def _sector_block(car: CarState, mine: CarState, wanted: list[int]) -> dict[str, Any]:
    last = car.laps[-1] if car.laps else None
    my_last = mine.laps[-1] if mine.laps else None
    rows = []
    for n in wanted:
        i = n - 1
        last_ms = last.sector_times_ms[i] if last else None
        best_ms = car.best_sectors_ms[i]
        row: dict[str, Any] = {
            "sector": n,
            "last_closed_lap": last.lap if last else None,
            "last": _sec(last_ms),
            "best": _sec(best_ms),
        }
        if car is not mine:
            my_last_ms = my_last.sector_times_ms[i] if my_last else None
            my_best = mine.best_sectors_ms[i]
            row["my_last"] = _sec(my_last_ms)
            row["my_best"] = _sec(my_best)
            row["last_minus_mine_s"] = (
                None
                if last_ms is None or my_last_ms is None
                else round((last_ms - my_last_ms) / 1000, 3)
            )
            row["best_minus_mine_s"] = (
                None if best_ms is None or my_best is None else round((best_ms - my_best) / 1000, 3)
            )
        rows.append(row)
    return {"driver": car.driver_name, "sectors": rows}


def _sectors(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    cars, _ = resolve(state, args.get("who"))
    if not cars:
        return _unknown(args.get("who"), state)
    sector = args.get("sector")
    if sector is not None and sector not in (1, 2, 3):
        return {"note": "sector must be 1, 2 or 3", "requested_sector": sector}
    wanted = [sector] if sector else [1, 2, 3]
    blocks = [
        {**_sector_block(car, state.player, wanted), "driver": _name(state, car)} for car in cars
    ]
    result: dict[str, Any] = {"requested_sector": sector, "shown_sectors": wanted, "cars": blocks}
    if all(row["last"] is None and row["best"] is None for b in blocks for row in b["sectors"]):
        result["note"] = (
            "no sector times for this car: the game gives no history for it. "
            "Do not answer with another sector or another driver"
        )
    return result


def _fastest(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    what = str(args.get("what") or "lap")
    if what not in ("lap", "1", "2", "3"):
        return {"note": "what must be lap, 1, 2 or 3", "requested": what}
    rows = []
    for car in state.cars:
        if what == "lap":
            value = min((lap.lap_time_ms for lap in car.laps if lap.lap_time_ms), default=None)
            value = value or car.best_lap_ms
        else:
            value = car.best_sectors_ms[int(what) - 1]
        if value:
            rows.append((value, car))
    rows.sort(key=lambda r: r[0])
    fmt = lap_str if what == "lap" else _sec
    top = [
        {"driver": _name(state, c), "position": c.position, "time": fmt(v), "is_me": c.is_player}
        for v, c in rows[:3]
    ]
    mine = next((i + 1 for i, (_, c) in enumerate(rows) if c.is_player), None)
    result: dict[str, Any] = {
        "requested": what,
        "top": top,
        "my_rank": mine,
        "timed_cars": len(rows),
    }
    if not rows:
        result["note"] = "no times yet"
    return result


def _pace(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    cars, _ = resolve(state, args.get("who"))
    if not cars:
        return _unknown(args.get("who"), state)
    count = min(max(int(args.get("laps") or RECENT_LAPS), 1), MAX_LAPS)
    out = []
    for car in cars:
        laps = car.laps[-count:]
        valid = [lap.lap_time_ms for lap in laps if lap.valid and lap.lap_time_ms]
        out.append(
            {
                "driver": _name(state, car),
                "laps": [
                    {"lap": lap.lap, "time": lap_str(lap.lap_time_ms), "valid": lap.valid}
                    for lap in laps
                ],
                "average_valid": lap_str(round(sum(valid) / len(valid))) if valid else None,
                # Without the lap history of the car these two are all there is.
                "last_lap": lap_str(car.last_lap_ms),
                "best_lap": lap_str(car.best_lap_ms),
            }
        )
    return {"requested_laps": count, "cars": out}


def _race(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    p, s = state.player, state.session
    left = None
    if s.total_laps is not None and p.current_lap is not None:
        left = s.total_laps - (p.current_lap - 1)
    return {
        "session": getattr(s.session_type, "value", None),
        "track": s.track_name,
        "lap": p.current_lap,
        "total_laps": s.total_laps,
        "laps_left_including_current": left,
        "time_left_s": s.time_left_s,
        "safety_car": getattr(s.safety_car, "value", None),
        "flag": getattr(s.flag, "value", None),
        "position": p.position,
        "cars": len([c for c in state.cars if c.position is not None]),
    }


def _damage(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    p = state.player
    return {
        "bodywork_damage_pct": {
            "front_left_wing": p.front_left_wing_damage_pct,
            "front_right_wing": p.front_right_wing_damage_pct,
            "rear_wing": p.rear_wing_damage_pct,
            "floor": p.floor_damage_pct,
        },
        # These two grow with use and carry over between races: wear, not crash damage.
        "component_wear_pct": {"engine": p.engine_damage_pct, "gearbox": p.gearbox_damage_pct},
        "tyre_wear_pct": _wheels(p.wear_pct),
        "tyres_at_flag_without_a_stop": wear_estimate(state),
        "tyre_damage_pct": _wheels(p.tyre_damage_pct),
        "compound": getattr(p.compound_visual, "value", None),
        "tyre_age_laps": p.tyre_age_laps,
        "penalty_s": p.penalties_s,
    }


def wear_estimate(state: RaceState) -> dict[str, Any]:
    """The tyres at the flag, from the wear lap by lap of the current set: no plan needed.

    A straight line through the laps of this set so far, with no stop: an estimate, said as
    one together with the laps it rests on."""
    total = state.session.total_laps
    run = []
    for record in state.lap_history:
        if record.wear_pct is None:
            continue
        if run and record.wear_pct.max < run[-1].wear_pct.max:  # a stop: a new set
            run = []
        run.append(record)
    if total is None:
        return {"note": "no estimate: the race is not measured in laps"}
    if len(run) < MIN_WEAR_LAPS:
        return {"note": "no estimate yet: fewer than 2 laps measured on this set"}
    first, last = run[0], run[-1]
    span = last.lap - first.lap
    if span <= 0:
        return {"note": "no estimate yet: fewer than 2 laps measured on this set"}
    to_go = max(0, total - last.lap)
    per_lap = {}
    at_flag = {}
    for name in ("front_left", "front_right", "rear_left", "rear_right"):
        rate = (getattr(last.wear_pct, name) - getattr(first.wear_pct, name)) / span
        per_lap[name] = round(rate, 1)
        at_flag[name] = round(min(100.0, getattr(last.wear_pct, name) + rate * to_go), 0)
    return {
        "is_an_estimate": True,
        "based_on_laps": [first.lap, last.lap],
        "wear_per_lap_pct": per_lap,
        "laps_to_go": to_go,
        "wear_pct_at_flag": at_flag,
        "assumes": "no pit stop and the same wear per lap as so far; say it is an estimate",
    }


def _events(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    who = args.get("who")
    indexes: set[int] | None = None
    if who and normalize(str(who)) not in ME:
        cars, _ = resolve(state, who)
        if not cars:
            return _unknown(who, state)
        indexes = {c.index for c in cars}
    elif who:
        indexes = {state.player.index}
    kind = args.get("kind") if args.get("kind") in KINDS else None
    try:
        limit = min(max(int(args.get("limit") or DEFAULT_EVENTS), 1), MAX_EVENTS_SHOWN)
    except (TypeError, ValueError):
        limit = DEFAULT_EVENTS
    names = {c.index: _name(state, c) for c in state.cars}
    found = []
    for record in recent.find(indexes, kind, limit):
        first, second = record.car_index, record.other_index
        if record.kind == "contact" and indexes and first not in indexes:
            first, second = second, first  # the driver asked about comes first
        item: dict[str, Any] = {"kind": record.kind, "lap": record.lap}
        if first is not None:
            item["driver"] = names.get(first, f"car {first}")
        if second is not None:
            key = "overtook" if record.kind == "overtake" else "with"
            item[key] = names.get(second, f"car {second}")
        detail = dict(record.detail)
        also = detail.pop("also_involved", None)
        if also is not None:
            detail["also_involved"] = names.get(also, f"car {also}")
        item.update({k: v for k, v in detail.items() if v is not None})
        found.append(item)
    result: dict[str, Any] = {"events": found, "newest_first": True}
    if not found:
        result["note"] = (
            "nothing of that kind recorded: muretto only knows the events since it started "
            "listening, and a contact is only logged when the game reports it"
        )
    return result


def _pit_plan(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    from .strategy_view import plan_change, strategy_lines

    out: dict[str, Any] = {"plan_lines": strategy_lines(state)}
    out["tyres_at_flag_without_a_stop"] = wear_estimate(state)
    changed = plan_change(state)
    if changed:
        out["plan_changed"] = changed
    if state.session.safety_car not in (None, SafetyCarStatus.NONE):
        try:
            from muretto.strategy.scadvice import neutralised_stop_advice

            advice = neutralised_stop_advice(state)
        except ImportError:
            advice = None
        if advice is not None:
            out["under_safety_car"] = {
                "kind": advice.status.value,
                "verdict": advice.verdict,
                "would_rejoin_in_position": advice.rejoin_position,
            }
    return out


def _weather(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    s = state.session
    first = None
    for sample in sorted(s.forecast, key=lambda f: f.minutes_ahead):
        wet = getattr(sample.weather, "value", "") in ("light_rain", "heavy_rain", "storm")
        if sample.minutes_ahead > 0 and (wet or (sample.rain_probability_pct or 0) >= 50):
            first = sample.minutes_ahead
            break
    from muretto.strategy.rules.common import minutes_left, rain_after_the_end

    left = minutes_left(s, state.player)
    after = first is not None and rain_after_the_end(s, state.player, first)
    return {
        "minutes_left_estimate": None if left is None else round(left),
        "rain_arrives_after_the_finish": after,
        **({"say": "the rain comes after the end: say it changes nothing"} if after else {}),
        "now": getattr(s.weather_now, "value", None),
        "track_temp_c": s.track_temp_c,
        "air_temp_c": s.air_temp_c,
        "forecast": [
            {
                "in_minutes": f.minutes_ahead,
                "weather": getattr(f.weather, "value", None),
                "rain_pct": f.rain_probability_pct,
            }
            for f in s.forecast
        ],
        "first_rain_in_minutes": first,
        "tyres_now": getattr(state.player.compound_visual, "value", None),
    }


def _energy(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    p = state.player
    return {
        "fuel_kg": p.fuel_kg,
        "fuel_margin_laps": p.fuel_remaining_laps,  # + spare laps over the race distance
        "ers_store_pct": p.ers_store_pct,
        "ers_mode": getattr(p.ers_mode, "value", None),
        "drs_available": p.drs_allowed,
    }


WHO = {"type": "string", "description": "surname, team, me"}
# Told once, on ``driver``: every schema is sent with every question.
NAME = {"type": "string"}

DEFAULT_TOOLS: tuple[Tool, ...] = (
    Tool(
        "driver",
        "Position, gap, tyres, laps, stops of a driver, team or me.",
        {"type": "object", "properties": {"who": WHO}, "required": ["who"]},
        _driver,
    ),
    Tool(
        "events",
        "Latest events (contact, penalty, retirement, overtake, safety car).",
        {
            "type": "object",
            "properties": {
                "who": {"type": "string"},
                "kind": {"type": "string", "enum": list(KINDS)},
            },
        },
        _events,
    ),
    Tool(
        "sectors",
        "Sector times of a driver or team against mine.",
        {
            "type": "object",
            "properties": {"who": NAME, "sector": {"type": "integer", "enum": [1, 2, 3]}},
            "required": ["who"],
        },
        _sectors,
    ),
    Tool(
        "fastest",
        "Fastest lap or sector of the session.",
        {
            "type": "object",
            "properties": {"what": {"type": "string", "enum": ["lap", "1", "2", "3"]}},
            "required": ["what"],
        },
        _fastest,
    ),
    Tool(
        "pace",
        "Recent lap times of a driver, team or me.",
        {
            "type": "object",
            "properties": {"who": NAME, "laps": {"type": "integer"}},
            "required": ["who"],
        },
        _pace,
    ),
    Tool(
        "race",
        "Lap, laps left, flags, safety car.",
        {"type": "object", "properties": {}},
        _race,
    ),
    Tool(
        "damage",
        "My damage, engine and gearbox wear, tyre wear, penalties.",
        {"type": "object", "properties": {}},
        _damage,
    ),
    Tool(
        "pit_plan",
        "Pit plan of the rules, or why none.",
        {"type": "object", "properties": {}},
        _pit_plan,
    ),
    Tool(
        "compare_options",
        "Pit and tyre decisions only: seconds lost, wear, rejoin position. Never ERS or driving.",
        {
            "type": "object",
            "properties": {
                "compound": {"type": "string", "enum": ["soft", "medium", "hard"]},
                "stop_end_of_lap": {"type": "integer"},
                "stops": {"type": "integer"},
            },
        },
        compare,
    ),
    Tool(
        "game_strategy",
        "The game's strategy: pit window, rejoin, tyre sets.",
        {"type": "object", "properties": {}},
        game_strategy,
    ),
    Tool(
        "weather",
        "Weather now, forecast, first rain.",
        {"type": "object", "properties": {}},
        _weather,
    ),
    Tool(
        "energy",
        "Fuel margin, ERS charge and mode, DRS now.",
        {"type": "object", "properties": {}},
        _energy,
    ),
)
