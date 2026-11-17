"""Safety car, virtual safety car and red flag.

Deployment is taken from the game event and, in case that packet is lost, from
the change in ``SessionInfo.safety_car``: both give the same event type, so the
cooldown lets only the first through. The event the game sends at the start of
sessions (status ``none``, phase ``resume_race``) is not a safety car and is
ignored, and so is the formation lap.

When a safety car comes out, a stop costs less time than under green flag, a
lot less behind the safety car, about half under the virtual one: the engineer
points it out when the stop is worth it (tyres worn, or the stop every dry race
requires still to be made).
"""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import (
    EngineerEvent,
    GameEvent,
    GameEventType,
    Priority,
    RaceState,
    SafetyCarStatus,
)
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import EventSpec
from muretto.strategy.rules.common import in_pits, is_racing, laps_to_go
from muretto.strategy.rules.tyres import worst_wheel
from muretto.strategy.rules.weather import DRY_TYRES

BOX_MIN_LAPS_TO_GO = 3  # fewer than this and new tyres would not pay back
WORN_FOR_SC_PCT = 25  # behind the safety car a stop is cheap: worth it already
WORN_FOR_VSC_PCT = 40  # under the virtual one it saves less

SC_DEPLOYED = EventSpec(
    type="sc.deployed", priority=Priority.CRITICAL, valid_for_s=20, cooldown_s=60
)
VSC_DEPLOYED = EventSpec(
    type="vsc.deployed", priority=Priority.CRITICAL, valid_for_s=20, cooldown_s=60
)
SC_ENDING = EventSpec(type="sc.ending", priority=Priority.HIGH, valid_for_s=30, cooldown_s=60)
VSC_ENDING = EventSpec(type="vsc.ending", priority=Priority.HIGH, valid_for_s=15, cooldown_s=60)
GREEN = EventSpec(type="sc.green", priority=Priority.HIGH, valid_for_s=15, cooldown_s=60)
SC_BOX = EventSpec(type="sc.box", priority=Priority.HIGH, valid_for_s=30, cooldown_s=300)
VSC_BOX = EventSpec(type="vsc.box", priority=Priority.HIGH, valid_for_s=20, cooldown_s=300)
RED_FLAG = EventSpec(
    type="race.red_flag", priority=Priority.CRITICAL, valid_for_s=30, cooldown_s=60
)

SPECS = (SC_DEPLOYED, VSC_DEPLOYED, SC_ENDING, VSC_ENDING, GREEN, SC_BOX, VSC_BOX, RED_FLAG)

_DEPLOYED = {
    SafetyCarStatus.FULL: (SC_DEPLOYED, SC_BOX),
    SafetyCarStatus.VIRTUAL: (VSC_DEPLOYED, VSC_BOX),
}
_ENDING = {SafetyCarStatus.FULL: SC_ENDING, SafetyCarStatus.VIRTUAL: VSC_ENDING}
_NEUTRALISED = (SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL)


def stop_pending(state: RaceState) -> bool:
    """The player has run a single dry compound so far: the required stop is still due."""
    stints = state.player.stints
    if not stints:
        return False  # unknown
    compounds = {stint.compound_visual for stint in stints}
    return len(compounds) == 1 and next(iter(compounds)) in DRY_TYRES


def stop_verdict(state: RaceState, status: SafetyCarStatus) -> str:
    """Whether a stop now pays under this neutralisation, as a reason code.

    ``due`` (the compulsory stop is still to make) and ``worn`` (tyres worn enough)
    say yes; ``too_late``, ``just_stopped``, ``in_pits`` and ``not_needed`` say no.
    ``unknown`` when the lap or the laps to go are not known.
    """
    player = state.player
    lap = player.current_lap
    left = laps_to_go(state.session, player)
    if lap is None or left is None:
        return "unknown"
    if left < BOX_MIN_LAPS_TO_GO:
        return "too_late"
    if in_pits(player) or not is_racing(player):
        return "in_pits"
    start = player.stints[-1].start_lap if player.stints else None
    if start is not None and start >= lap - 1:
        return "just_stopped"
    if stop_pending(state):
        return "due"
    worn = player.wear_pct is not None and worst_wheel(player.wear_pct)[1] >= (
        WORN_FOR_SC_PCT if status is SafetyCarStatus.FULL else WORN_FOR_VSC_PCT
    )
    return "worn" if worn else "not_needed"


def worth_a_stop(
    state: RaceState, status: SafetyCarStatus, timestamp: float
) -> list[EngineerEvent]:
    """The box call for this neutralisation, or nothing."""
    if stop_verdict(state, status) not in ("due", "worn"):
        return []
    return [_DEPLOYED[status][1].make(state, timestamp=timestamp)]


def _deployed(
    state: RaceState, status: SafetyCarStatus, timestamp: float
) -> Iterator[EngineerEvent]:
    yield _DEPLOYED[status][0].make(state, timestamp=timestamp)
    yield from worth_a_stop(state, status, timestamp)


def from_events(event: GameEvent, ctx: RuleContext) -> Iterator[EngineerEvent]:
    state = ctx.state
    if event.type is GameEventType.RED_FLAG:
        yield RED_FLAG.make(state, timestamp=event.timestamp)
        return
    if event.type is not GameEventType.SAFETY_CAR:
        return
    status, phase = event.data.get("status"), event.data.get("phase")
    if status not in _NEUTRALISED:
        return  # "none" at the start of sessions, the formation lap, or unknown
    if phase == "deployed":
        yield from _deployed(state, status, event.timestamp)
    elif phase == "returning":
        yield _ENDING[status].make(state, timestamp=event.timestamp)


def from_states(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The same from the state, for a lost event packet: deployment and back to green."""
    if ctx.previous is None:
        return
    before = ctx.previous.session.safety_car
    now = ctx.state.session.safety_car
    if now in _NEUTRALISED and before is SafetyCarStatus.NONE:
        yield from _deployed(ctx.state, now, ctx.state.timestamp)
    elif before in _NEUTRALISED and now is SafetyCarStatus.NONE:
        yield GREEN.make(ctx.state)


RULES = (
    Rule(name="safety.events", on_event=from_events),
    Rule(name="safety.states", on_state=from_states),
)
