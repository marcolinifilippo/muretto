"""Tools of the engineer area for the language model: the briefing and the debrief.

The talk comes whole from the rules and goes out on the radio by itself, so it is never
cut to the two sentences of a model answer; the model only says a few words and has the
figures for a follow-up question ("which corners?").
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from muretto.conversation.tools import Tool, register
from muretto.core.types import RaceState
from muretto.engineer import module as engineer_module
from muretto.engineer.losses import CornerLoss
from muretto.engineer.talk import Talk

_NOTE = (
    "The radio is reading the whole talk to the driver by itself: say at most four words, "
    "such as 'Ecco il briefing.' Answer a follow-up only from 'figures'."
)


@dataclass(slots=True)
class _Sample:
    """For the evals and the tests: answer without a running module, nothing is sent."""

    on: bool = False


_sample = _Sample()


def use_sample() -> None:
    """Answer from the state alone, with two made-up corners, and send nothing."""
    _sample.on = True


def _talk(kind: str, state: RaceState) -> tuple[Talk, str | None]:
    """The talk and, if it can go on the radio, nothing else: the note why it cannot."""
    active = engineer_module.active_module()
    if active is not None:
        said = active.briefing_talk(state) if kind == "briefing" else active.debrief_talk(state)
        active.send(said.text)
        return said, None
    if _sample.on:
        from muretto.core.catalog import Catalog
        from muretto.engineer import talk

        catalog = Catalog.load()
        worst = (CornerLoss("5", 0.31, 4), CornerLoss("11", 0.2, 4))
        if kind == "briefing":
            return talk.briefing(state, worst, catalog, "it"), None
        return talk.debrief(state, worst, catalog, "it"), None
    return Talk(""), "the race engineer is not running"


def _answer(kind: str, state: RaceState) -> dict[str, Any]:
    said, why = _talk(kind, state)
    if why:
        return {"note": why}
    if not said.text:
        return {"note": "nothing to tell yet: no data for this session"}
    out = {"on_the_radio": kind, "figures": dict(said.facts), "note": _NOTE}
    if kind == "briefing":
        from muretto.conversation.decisions import stop_now_under_neutralisation

        neutral = stop_now_under_neutralisation(state)
        if neutral is not None:
            out["neutralisation_now"] = neutral
    return out


def _rejoin(state: RaceState, who: Any) -> dict[str, Any]:
    from muretto.conversation.decisions import stop_now_under_neutralisation
    from muretto.conversation.tools import resolve
    from muretto.engineer.undercut import rejoin
    from muretto.strategy.pitloss import pit_loss_s

    neutral = stop_now_under_neutralisation(state)
    extra = {} if neutral is None else {"neutralisation_now": neutral}
    cars, _ = resolve(state, who)
    if not cars or cars[0].is_player:
        return {"note": f"nobody called {who!r} to compare with", **extra}
    loss = pit_loss_s(state.session.track_id, state.session.safety_car)
    return {**rejoin(state, cars[0], loss), **extra}


def talk_tool(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    kind = args.get("which")
    if kind == "quali":
        from muretto.engineer.quali import status

        return status(state)  # figures to answer from, in the model's own words
    if kind == "pit_rejoin":
        return _rejoin(state, args.get("who"))
    if kind not in ("briefing", "debrief"):
        return {"error": "which must be 'briefing', 'debrief', 'quali' or 'pit_rejoin'"}
    return _answer(kind, state)


TOOL = Tool(
    name="engineer_talk",
    description=(
        "Radio reads the briefing or debrief. quali: through the cut? another lap? "
        "pit_rejoin: if I stop now, who is ahead?"
    ),
    parameters={
        "type": "object",
        "properties": {
            "which": {"type": "string", "enum": ["briefing", "debrief", "quali", "pit_rejoin"]},
            "who": {"type": "string"},
        },
        "required": ["which"],
    },
    run=talk_tool,
)

register(TOOL)
