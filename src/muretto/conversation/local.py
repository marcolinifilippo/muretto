"""Answers to the most common questions straight from the race state, without a model.

A question is matched by keywords. Anything that sounds like a request for advice
("should I", "when", "better") is left to the language model, even if it mentions
tyres or rain: a local answer would state a fact instead of answering it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from muretto.core.types import RaceState


@dataclass(frozen=True, slots=True)
class LocalAnswer:
    """A catalog phrase type and its data. ``repeat`` asks for the last radio message."""

    type: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RadioCommand:
    """A request for the radio itself, published on ``radio.control``."""

    name: str  # repeat, mute, unmute, less, more


def normalize(text: str) -> str:
    """Lower case, no accents, no punctuation, single spaces."""
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return " ".join(text.split())


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(re.search(rf"\b{w}", text) for w in words)


# Advice and reasoning: always for the model.
ADVICE = (
    "conviene", "convien", "devo", "dovrei", "meglio", "quando", "perche", "cosa faccio",
    "strategia", "should", "when", "why", "better", "strategy",
)  # fmt: skip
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
    return LocalAnswer("conversation.gap_ahead", {"driver": _name(ahead), "gap_s": gap})


def _gap_behind(state: RaceState) -> LocalAnswer:
    behind = state.car_behind
    if behind is None and state.player.position is not None:
        return LocalAnswer("conversation.last")
    gap = _seconds(behind.gap_to_ahead_ms) if behind else None
    if behind is None or gap is None:
        return LocalAnswer("conversation.no_data", {"what": "gap_behind"})
    return LocalAnswer("conversation.gap_behind", {"driver": _name(behind), "gap_s": gap})


def _name(car: Any) -> str:
    return car.driver_name or f"P{car.position}"


def _gap_leader(state: RaceState) -> LocalAnswer:
    if state.player.position == 1:
        return LocalAnswer("conversation.leading")
    leader = state.car_at(1)
    gap = _seconds(state.player.gap_to_leader_ms)
    if leader is None or gap is None:
        return LocalAnswer("conversation.no_data", {"what": "gap_leader"})
    return LocalAnswer("conversation.gap_leader", {"driver": _name(leader), "gap_s": gap})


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


def _weather(state: RaceState) -> LocalAnswer:
    session = state.session
    if session.weather_now is None:
        return LocalAnswer("conversation.no_data", {"what": "weather"})
    rain = [s for s in session.forecast if s.rain_probability_pct is not None]
    if not rain:
        return LocalAnswer("conversation.weather_now", {"weather": session.weather_now})
    peak = max(rain, key=lambda s: s.rain_probability_pct or 0)
    return LocalAnswer(
        "conversation.weather_forecast",
        {
            "weather": session.weather_now,
            "rain_pct": peak.rain_probability_pct,
            "minutes": peak.minutes_ahead,
        },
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


def answer(question: str, state: RaceState | None) -> LocalAnswer | RadioCommand | None:
    """The local answer or radio command, or ``None`` when the question needs the model."""
    found = match(question)
    if found is None or isinstance(found, RadioCommand):
        return found
    if state is None:
        return LocalAnswer("conversation.no_data", {"what": "state"})
    return found(state)
