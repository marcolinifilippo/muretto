"""The words before and after a session: the briefing and the debrief.

Everything said here is worked out by the rules from the race state and the laps; the
phrases are the catalog's (``catalog/<lang>/engineer.toml``, a table per piece of the
talk). A talk is a list of pieces in order of importance for the ear; if it would run
longer than the time we allow, the last ones are dropped. The same pieces, as figures,
are returned for the model to answer a question from.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from muretto.core.catalog import Catalog, CatalogError
from muretto.core.types import CarState, RaceState, SessionType, Stint, Weather
from muretto.engineer.losses import CornerLoss
from muretto.strategy.rules.common import rain_after_the_end
from muretto.strategy.rules.pace import lap_time_text

# The radio speaks at about two and a half words a second: 20 s and 30 s.
BRIEFING_MAX_WORDS = 50
DEBRIEF_MAX_WORDS = 75

WET = (Weather.LIGHT_RAIN, Weather.HEAVY_RAIN, Weather.STORM)
ORDINALS = ("first", "second", "third")


@dataclass(frozen=True, slots=True)
class Piece:
    key: str  # the catalog table: "briefing.grid"
    data: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Talk:
    text: str
    pieces: tuple[Piece, ...] = ()
    dropped: tuple[str, ...] = ()  # pieces left out to stay within the time
    facts: Mapping[str, Any] = field(default_factory=dict)


def compose(
    pieces: list[Piece], catalog: Catalog, lang: str, max_words: int
) -> tuple[str, list[Piece], list[str]]:
    """Render the pieces in order, leaving out from the last one until the text fits."""
    sentences: list[tuple[Piece, str]] = []
    for piece in pieces:
        try:
            sentences.append((piece, catalog.render(piece.key, piece.data, lang)))
        except CatalogError:
            continue  # a piece the catalog cannot say is left out, the rest is still true
    dropped: list[str] = []
    while len(sentences) > 1 and _words(sentences) > max_words:
        dropped.append(sentences.pop()[0].key)
    return " ".join(s for _, s in sentences), [p for p, _ in sentences], dropped


def _words(sentences: list[tuple[Piece, str]]) -> int:
    return sum(len(s.split()) for _, s in sentences)


def _corners(prefix: str, worst: tuple[CornerLoss, ...]) -> list[Piece]:
    shown = worst[:3]
    if not shown:
        return []
    data = {f"corner_{n}": item.label for n, item in enumerate(shown, 1)}
    return [Piece(f"{prefix}.corners_{len(shown)}", data)]


def _corner_facts(worst: tuple[CornerLoss, ...]) -> list[dict[str, Any]]:
    return [
        {
            "corner": c.label,
            "average_loss_s": c.loss_s,
            "laps_measured": c.laps,
            **({"shape": c.shape} if c.shape else {}),
        }
        for c in worst
    ]


def first_rain_minutes(state: RaceState) -> int | None:
    """Minutes to the first forecast that is wet or very likely wet, None if there is none."""
    for sample in sorted(state.session.forecast, key=lambda f: f.minutes_ahead):
        wet = sample.weather in WET
        if sample.minutes_ahead > 0 and (wet or (sample.rain_probability_pct or 0) >= 50):
            return int(sample.minutes_ahead)
    return None


def _plan_pieces(plan: Any) -> list[Piece]:
    """The pit plan the rules hold (``strategy.options.PlanOption``) as a piece, if any."""
    if plan is None:
        return []
    stops = min(plan.stops, 2)
    data: dict[str, Any] = {}
    for n in range(stops):
        data[f"{ORDINALS[n]}_lap"] = plan.stop_laps[n]
        data[f"{ORDINALS[n]}_compound"] = plan.compounds[n]
    return [Piece(f"briefing.plan_{stops}", data)]


def briefing(
    state: RaceState,
    worst: tuple[CornerLoss, ...],
    catalog: Catalog,
    lang: str,
    *,
    plan: Any = None,
    recurring: Mapping[str, Any] | None = None,
    start_said: bool = False,
    max_words: int = BRIEFING_MAX_WORDS,
) -> Talk:
    """What to know before the session: where time is lost here, the start, tyres, weather."""
    session = state.session
    player = state.player
    racing = session.session_type in (SessionType.RACE, SessionType.SPRINT)
    pieces: list[Piece] = _corners("briefing", worst)
    facts: dict[str, Any] = {"worst_corners": _corner_facts(worst)}
    # The one error that comes back says more than a list of corners: it takes its place.
    if recurring is not None:
        when = "last" if recurring["last_time"] else "usual"
        data = {"corner": recurring["corner"], "fix": recurring["cause"]}
        pieces = [Piece(f"briefing.recurring_{when}", data)]
        facts["recurring_error"] = dict(recurring)
    # ``start_said``: the start call of the race has just told the grid and the tyres.
    if racing and player.grid_position:
        if not start_said:
            pieces.append(Piece("briefing.grid", {"grid": player.grid_position}))
        facts["grid_position"] = player.grid_position
    elif not racing and session.time_left_s:
        minutes = max(1, round(session.time_left_s / 60))
        pieces.append(Piece("briefing.time_left", {"minutes": minutes}))
        facts["minutes_left"] = minutes
    if racing:
        if player.compound_visual is not None:
            if not start_said:
                pieces.append(Piece("briefing.tyres", {"compound": player.compound_visual}))
            facts["start_compound"] = player.compound_visual.value
        pieces += _plan_pieces(plan)
        ideal, latest = session.pit_window_ideal_lap, session.pit_window_latest_lap
        if ideal and latest and latest > ideal:
            pieces.append(Piece("briefing.window", {"ideal_lap": ideal, "latest_lap": latest}))
        elif ideal:
            pieces.append(Piece("briefing.window_one", {"ideal_lap": ideal}))
        if ideal:
            facts["game_pit_window"] = {"ideal_lap": ideal, "latest_lap": latest}
        if plan is not None:
            facts["plan"] = {
                "stop_laps": list(plan.stop_laps),
                "compounds": [c.value for c in plan.compounds],
            }
    if session.weather_now is not None and session.track_temp_c is not None:
        pieces.append(
            Piece(
                "briefing.weather",
                {"weather": session.weather_now, "track_temp": round(session.track_temp_c)},
            )
        )
        facts["weather"] = {
            "now": session.weather_now.value,
            "track_temp_c": round(session.track_temp_c),
        }
    rain = first_rain_minutes(state)
    if rain is not None:
        after = rain_after_the_end(session, player, rain)
        kind = "briefing.rain_after" if after else "briefing.rain"
        pieces.append(Piece(kind, {"minutes": rain}))
        facts["first_rain_in_minutes"] = rain
        if after:
            facts["rain_arrives_after_the_finish"] = True
    text, kept, dropped = compose(pieces, catalog, lang, max_words)
    return Talk(text, tuple(kept), tuple(dropped), facts)


def _gap_to_best_ms(state: RaceState) -> int | None:
    """How far the player's best lap is from the best of the session, None if unknown."""
    mine = state.player.best_lap_ms
    others = [c.best_lap_ms for c in state.cars if c.best_lap_ms]
    if not mine or not others:
        return None
    return mine - min(others)


def _stint_laps(stint: Stint, last_lap: int | None) -> int | None:
    """Laps of a stint; the one still running when the session ends counts to the last lap."""
    end = stint.end_lap if stint.end_lap is not None else last_lap
    if stint.start_lap is None or end is None or end < stint.start_lap:
        return None
    return end - stint.start_lap + 1


def _stint_pieces(player: CarState) -> tuple[list[Piece], list[dict[str, Any]]]:
    found = [(s, _stint_laps(s, player.current_lap)) for s in player.stints]
    stints = [(s, laps) for s, laps in found if s.compound_visual is not None and laps]
    facts = [{"compound": s.compound_visual.value, "laps": laps} for s, laps in stints]
    shown = stints[-3:]
    if not shown:
        return [], facts
    data: dict[str, Any] = {}
    for n, (stint, laps) in enumerate(shown):
        data[f"{ORDINALS[n]}_laps"] = laps
        data[f"{ORDINALS[n]}_compound"] = stint.compound_visual
    return [Piece(f"debrief.tyres_{len(shown)}", data)], facts


def debrief(
    state: RaceState,
    worst: tuple[CornerLoss, ...],
    catalog: Catalog,
    lang: str,
    *,
    since: tuple[str, str] | None = None,
    max_words: int = DEBRIEF_MAX_WORDS,
) -> Talk:
    """The session in a few sentences: result, best lap, where time went, tyres, stops."""
    session = state.session
    player = state.player
    racing = session.session_type in (SessionType.RACE, SessionType.SPRINT)
    pieces: list[Piece] = []
    facts: dict[str, Any] = {"worst_corners": _corner_facts(worst)}
    if player.position:
        facts["position"] = player.position
        if racing and player.grid_position:
            pieces.append(
                Piece(
                    "debrief.race_from_grid",
                    {"position": player.position, "grid": player.grid_position},
                )
            )
            facts["grid_position"] = player.grid_position
        else:
            key = "debrief.race" if racing else "debrief.qualifying"
            pieces.append(Piece(key, {"position": player.position}))
    if player.best_lap_ms:
        lap_time = lap_time_text(player.best_lap_ms, digits=3)
        facts["best_lap"] = lap_time
        gap = _gap_to_best_ms(state)
        if gap is None:
            pieces.append(Piece("debrief.best_lap_only", {"lap_time": lap_time}))
        elif gap <= 0:
            pieces.append(Piece("debrief.best_lap_fastest", {"lap_time": lap_time}))
            facts["gap_to_fastest_s"] = 0.0
        else:
            seconds = round(gap / 1000, 3)
            pieces.append(
                Piece("debrief.best_lap", {"lap_time": lap_time, "gap": _spoken_gap(seconds)})
            )
            facts["gap_to_fastest_s"] = seconds
    if since is None:
        pieces += _corners("debrief", worst)
    else:  # the corner of the recurring error: better or not than before
        corner, verdict = since
        pieces.append(Piece(f"debrief.recurring_{verdict}", {"corner": corner}))
        facts["recurring_error"] = {"corner": corner, "today": verdict}
    if racing:
        stint_pieces, stint_facts = _stint_pieces(player)
        pieces += stint_pieces
        if stint_facts:
            facts["stints"] = stint_facts
        if player.pit_stops is not None:
            stops = player.pit_stops
            key = {0: "debrief.stops_0", 1: "debrief.stops_1"}.get(stops, "debrief.stops_n")
            pieces.append(Piece(key, {"count": stops}))
            facts["pit_stops"] = stops
    text, kept, dropped = compose(pieces, catalog, lang, max_words)
    return Talk(text, tuple(kept), tuple(dropped), facts)


def _spoken_gap(seconds: float) -> str:
    """One decimal, like the gaps of the other calls."""
    return f"{seconds:.1f}"
