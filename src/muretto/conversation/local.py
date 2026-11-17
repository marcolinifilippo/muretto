"""Answers to the most common questions straight from the race state, without a model.

A question is matched by keywords. Anything that sounds like a request for advice
("should I", "when", "better") is left to the language model, even if it mentions
tyres or rain: a local answer would state a fact instead of answering it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from muretto.core.types import RaceState, VisualCompound, Weather

from . import lookup
from .lookup import LocalAnswer
from .textnorm import normalize


@dataclass(frozen=True, slots=True)
class RadioCommand:
    """A request for the radio itself, published on ``radio.control``."""

    name: str  # repeat, mute, unmute, less, more


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{w}", text) for w in words)


# Advice and reasoning: always for the model.
ADVICE = (
    "conviene", "convien", "devo", "dovrei", "meglio", "quando", "perche", "cosa faccio",
    "strategia", "should", "when", "why", "better", "strategy",
)  # fmt: skip
# Whole words that mark a reasoning or a hypothesis ("if", "so", "why"): never a data lookup.
# Matched as whole words, because "se" must not match "settore" or "secondi".
REASONING = frozenset(
    {"se", "quindi", "allora", "perche", "ipotesi", "supponi", "mettiamo", "qualora", "neanche"}
    | {"if", "so", "then", "because", "suppose", "therefore"}
)
CONSEQUENCE = frozenset({"quindi", "allora", "perche", "neanche", "because", "therefore", "so"})
REASONING_PHRASES = ("nel caso", "e se", "cosa succede", "what if", "in case")


def asks_for_reasoning(text: str) -> bool:
    """True for a question with "if", "so", "why" or a hypothesis: it goes to the model."""
    return bool(REASONING & set(text.split())) or any(
        f" {p} " in f" {text} " for p in REASONING_PHRASES
    )


# Radio commands, checked in this order (unmute before mute: "riattiva la radio").
COMMANDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("repeat", ("ripeti", "ripet", "non ho capito", "come hai detto", "repeat", "say again")),
    ("unmute", ("riattiva", "riaccendi", "togli il silenzio", "unmute", "radio on")),
    ("mute", ("silenzio", "stai zitto", "zitto", "mute", "radio off", "quiet")),
    (
        "less",
        (
            "parla di meno",
            "parla meno",
            "parlare di meno",
            "parlare meno",
            "meno messaggi",
            "talk less",
        ),
    ),
    (
        "more",
        ("parla di piu", "parla piu", "parlare di piu", "parlare piu", "piu messaggi", "talk more"),
    ),
)
LEADER = ("primo", "leader", "in testa", "dalla testa", "capoclassifica")
AHEAD = ("davanti", "ahead", "in front")
BEHIND = ("dietro", "behind")
GAP = ("distacc", "gap", "quanto", "chi c", "who", "secondi", "vantaggio", "margine")
POSITION = ("posizion", "in che posto", "che posto", "position", "where am i")
TYRES = ("gomm", "pneumatic", "mescol", "usura", "tyre", "tire", "wear")
FUEL = ("benzin", "carburant", "fuel")
WEATHER = ("meteo", "pioggia", "piove", "piover", "tempo fa", "weather", "rain")


def _seconds(ms: int | None) -> float | None:
    return None if ms is None else ms / 1000


def _gap_ahead(state: RaceState) -> LocalAnswer:
    if state.player.position == 1:
        return LocalAnswer("conversation.leading")
    ahead = state.car_ahead
    gap = _seconds(state.player.gap_to_ahead_ms)
    if ahead is None or gap is None:
        return LocalAnswer("conversation.no_data", {"what": "gap_ahead"})
    return LocalAnswer("conversation.gap_ahead", {"driver": _name(state, ahead), "gap_s": gap})


def _gap_behind(state: RaceState) -> LocalAnswer:
    behind = state.car_behind
    if behind is None and state.player.position is not None:
        return LocalAnswer("conversation.last")
    gap = _seconds(behind.gap_to_ahead_ms) if behind else None
    if behind is None or gap is None:
        return LocalAnswer("conversation.no_data", {"what": "gap_behind"})
    return LocalAnswer("conversation.gap_behind", {"driver": _name(state, behind), "gap_s": gap})


def _name(state: RaceState, car: Any) -> str:
    """The name the strategy rules use (capitals fixed, hidden names as team)."""
    try:
        from muretto.strategy.rules.common import display_name

        name = display_name(state, car)
    except ImportError:
        name = car.driver_name
    return name or f"P{car.position}"


def _gap_leader(state: RaceState) -> LocalAnswer:
    if state.player.position == 1:
        return LocalAnswer("conversation.leading")
    leader = state.car_at(1)
    gap = _seconds(state.player.gap_to_leader_ms)
    if leader is None or gap is None:
        return LocalAnswer("conversation.no_data", {"what": "gap_leader"})
    return LocalAnswer("conversation.gap_leader", {"driver": _name(state, leader), "gap_s": gap})


def _gap_to(state: RaceState, car: Any) -> LocalAnswer:
    """Gap to a car named in the question, from the gaps to the leader."""
    player = state.player
    name = _name(state, car)
    mine = 0 if player.position == 1 else player.gap_to_leader_ms
    theirs = 0 if car.position == 1 else car.gap_to_leader_ms
    if mine is None or theirs is None or car.position is None or player.position is None:
        return LocalAnswer("conversation.no_data", {"what": "gap_driver"})
    gap_s = abs(theirs - mine) / 1000
    kind = "conversation.gap_ahead" if car.position < player.position else "conversation.gap_behind"
    return LocalAnswer(kind, {"driver": name, "gap_s": gap_s})


def named_car(text: str, state: RaceState) -> Any | None:
    """The one other car whose driver's surname is in the (normalized) question."""
    found = []
    for car in state.cars:
        if car.is_player or not car.driver_name:
            continue
        surname = normalize(car.driver_name).split()[-1:] or [""]
        if surname[0] and len(surname[0]) > 2 and re.search(rf"\b{surname[0]}\b", text):
            found.append(car)
    return found[0] if len(found) == 1 else None


def _position(state: RaceState) -> LocalAnswer:
    position = state.player.position
    if position is None:
        return LocalAnswer("conversation.no_data", {"what": "position"})
    total = len([c for c in state.cars if c.position is not None])
    return LocalAnswer("conversation.position", {"position": position, "cars": total})


def _tyres(state: RaceState) -> LocalAnswer:
    player = state.player
    if player.compound_visual is None or player.wear_pct is None:
        return LocalAnswer("conversation.no_data", {"what": "tyres"})
    wear = player.wear_pct
    worst = max(
        ("front_left", "front_right", "rear_left", "rear_right"), key=lambda w: getattr(wear, w)
    )
    data = {
        "compound": player.compound_visual,
        "wear_pct": wear.max,
        "wheel": worst,
    }
    if player.tyre_age_laps is None:
        return LocalAnswer("conversation.tyres", data)
    return LocalAnswer("conversation.tyres_age", {**data, "age_laps": player.tyre_age_laps})


def _fuel(state: RaceState) -> LocalAnswer:
    laps = state.player.fuel_remaining_laps
    if laps is None:
        return LocalAnswer("conversation.no_data", {"what": "fuel"})
    # The game's figure is the margin over the laps still to run.
    if laps >= 0.2:
        return LocalAnswer("conversation.fuel_plus", {"laps": laps})
    if laps <= -0.2:
        return LocalAnswer("conversation.fuel_minus", {"laps": -laps})
    return LocalAnswer("conversation.fuel_even")


RAIN_PCT = 50.0  # a forecast sample at or above this chance of rain counts as rain
RAINY = frozenset({Weather.LIGHT_RAIN, Weather.HEAVY_RAIN, Weather.STORM})
SLICKS = frozenset({VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD})


def _first_rain(state: RaceState) -> Any | None:
    """The first forecast sample, after now, with rain or a rain chance over the threshold."""
    for sample in sorted(state.session.forecast, key=lambda s: s.minutes_ahead):
        if sample.minutes_ahead <= 0:
            continue
        if sample.weather in RAINY or (sample.rain_probability_pct or 0) >= RAIN_PCT:
            return sample
    return None


def _weather(state: RaceState) -> LocalAnswer:
    """When the rain comes (the first sample over the threshold) and what it means for the tyres."""
    session = state.session
    if session.weather_now is None:
        return LocalAnswer("conversation.no_data", {"what": "weather"})
    on_slicks = state.player.compound_visual in SLICKS
    if session.weather_now in RAINY:
        tyres = (LocalAnswer("conversation.weather_tyres_raining"),) if on_slicks else ()
        return LocalAnswer("conversation.weather_raining", {"weather": session.weather_now}, tyres)
    rain = _first_rain(state)
    if rain is not None:
        tyres = (LocalAnswer("conversation.weather_tyres_coming"),) if on_slicks else ()
        data = {"weather": session.weather_now, "minutes": rain.minutes_ahead}
        if rain.rain_probability_pct is None:
            return LocalAnswer("conversation.weather_rain_soon", data, tyres)
        return LocalAnswer(
            "conversation.weather_forecast", {**data, "rain_pct": rain.rain_probability_pct}, tyres
        )
    known = [s.minutes_ahead for s in session.forecast if s.rain_probability_pct is not None]
    if not known:
        return LocalAnswer("conversation.weather_now", {"weather": session.weather_now})
    return LocalAnswer(
        "conversation.weather_dry_ahead", {"weather": session.weather_now, "minutes": max(known)}
    )


def _gaps(state: RaceState) -> LocalAnswer:
    ahead, behind = _gap_ahead(state), _gap_behind(state)
    if ahead.type == "conversation.gap_ahead" and behind.type == "conversation.gap_behind":
        return LocalAnswer(
            "conversation.gaps",
            {
                "ahead_driver": ahead.data["driver"],
                "ahead_gap_s": ahead.data["gap_s"],
                "behind_driver": behind.data["driver"],
                "behind_gap_s": behind.data["gap_s"],
            },
        )
    return ahead if ahead.type != "conversation.no_data" else behind


def match(question: str) -> Callable[[RaceState], LocalAnswer] | RadioCommand | None:
    """What answers ``question`` locally: a function of the state, a radio command, or None."""
    text = normalize(question)
    if not text:
        return None
    for name, words in COMMANDS:
        if _has(text, words):
            return RadioCommand(name)
    if _has(text, ADVICE):
        return None
    topics = [
        name
        for name, words in (
            ("tyres", TYRES),
            ("fuel", FUEL),
            ("weather", WEATHER),
            ("position", POSITION),
        )
        if _has(text, words)
    ]
    ahead, behind = _has(text, AHEAD), _has(text, BEHIND)
    if _has(text, LEADER) and not (ahead or behind or topics):
        return _gap_leader
    if ahead or behind or (_has(text, GAP) and not topics):
        topics.append("gaps")
    if len(topics) != 1:
        return None  # nothing recognised, or several things at once: the model handles it
    topic = topics[0]
    if topic == "gaps":
        if ahead and not behind:
            return _gap_ahead
        if behind and not ahead:
            return _gap_behind
        return _gaps
    return {"tyres": _tyres, "fuel": _fuel, "weather": _weather, "position": _position}[topic]


def render_answer(catalog: Any, local: LocalAnswer, lang: str) -> str:
    """The text of a local answer and of the phrases that follow it."""
    parts = [catalog.render(local.type, local.data, lang)]
    parts += [render_answer(catalog, more, lang) for more in local.then]
    return " ".join(parts)


def _lookups(text: str, state: RaceState, car: Any) -> LocalAnswer | None:
    """Laps, sectors, fastest lap, damage, tyre life, the stop under a safety car."""
    for early in (lookup.stop_under_safety_car, lookup.tyre_life, lookup.no_plan):
        found = early(text, state)
        if found is not None:
            return found
    if _has(text, ADVICE):
        return None
    if car is None:
        for plain in (lookup.damage, lookup.fastest_lap, lookup.lap_times, lookup.laps):
            found = plain(text, state)
            if found is not None:
                return found
    return lookup.sectors(text, state, car)


def answer(question: str, state: RaceState | None) -> LocalAnswer | RadioCommand | None:
    """The local answer or radio command, or ``None`` when the question needs the model."""
    found = match(question)
    if isinstance(found, RadioCommand):
        return found
    text = normalize(question)
    if asks_for_reasoning(text):
        # The one exception: "what if I stop under the safety car" has a number the rules
        # compute (does it pay, where would I rejoin). A "so" or "why" still goes to the model.
        if state is not None and not CONSEQUENCE & set(text.split()):
            return lookup.stop_under_safety_car(text, state)
        return None
    if state is not None:
        text = normalize(question)
        car = named_car(text, state)
        team = _team_answer(text, state) if car is None else None
        if team is not None:
            return team
        if car is None and re.search(r"\bpiloti\b.*\b(della|dell|del)\b|\bdrivers? of\b", text):
            return None  # drivers of a team that is not here: not about the player's own car
        looked = _lookups(text, state, car)
        if looked is not None:
            return looked
        if car is not None:
            # "distacco da Hamilton": the gap to that car. Position and tyres of that car
            # come from the lookups; anything else about another driver is for the model.
            gap_question = found in (None, _gap_ahead, _gap_behind, _gaps, _gap_leader)
            if gap_question and not _has(text, ADVICE) and _has(text, GAP + AHEAD + BEHIND):
                return _gap_to(state, car)
            if not _has(text, ADVICE):
                info = lookup.driver_info(text, state, car)
                if info is not None:
                    return _with_gap(info, state, car)
            return None
    if found is None:
        return None
    if state is None:
        return LocalAnswer("conversation.no_data", {"what": "state"})
    return found(state)


def _team_answer(text: str, state: RaceState) -> LocalAnswer | None:
    """ "I piloti della Haas": position (or tyres) of each of the team's other cars."""
    mates = lookup.team_cars(text, state)
    if not mates or _has(text, ADVICE):
        return None
    parts = []
    for mate in mates:
        info = lookup.driver_info(text, state, mate) or lookup.driver_info("posizione", state, mate)
        if info is None or info.type == "conversation.no_data":
            return None
        parts.append(_with_gap(info, state, mate) if _has(text, GAP) else info)
    return LocalAnswer(parts[0].type, parts[0].data, tuple(parts[1:]))


def _with_gap(info: LocalAnswer, state: RaceState, car: Any) -> LocalAnswer:
    """A position answer about another driver also says how far they are from the player."""
    if info.type != "conversation.driver_position":
        return info
    gap = _gap_to(state, car)
    if gap.type == "conversation.no_data":
        return info
    side = "ahead" if gap.type == "conversation.gap_ahead" else "behind"
    return LocalAnswer(
        f"conversation.driver_position_{side}", {**info.data, "gap_s": gap.data["gap_s"]}
    )
