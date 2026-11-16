"""Should the player stop now, with a safety car or a virtual safety car out?

The same criteria as the ``sc.box`` / ``vsc.box`` calls (``rules.safety.stop_verdict``),
plus where the player would come out: the gaps to the leader, a stop costing what it
costs under that flag. The field bunches up behind the safety car, so the position is
an estimate and is told as one. No sentences here.
"""

from __future__ import annotations

from dataclasses import dataclass

from muretto.core.types import RaceState, SafetyCarStatus
from muretto.strategy.pitloss import pit_loss_s
from muretto.strategy.rules.pits import rejoin
from muretto.strategy.rules.safety import stop_verdict

NEUTRALISED = (SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL)


@dataclass(frozen=True, slots=True)
class StopAdvice:
    status: SafetyCarStatus
    verdict: str  # due, worn, not_needed, too_late, just_stopped, in_pits, unknown
    rejoin_position: int | None  # None when the gaps are not known

    @property
    def worth(self) -> bool:
        return self.verdict in ("due", "worn")


def neutralised_stop_advice(state: RaceState) -> StopAdvice | None:
    """None when no safety car or virtual safety car is out."""
    status = state.session.safety_car
    if status not in NEUTRALISED:
        return None
    assert status is not None
    where = rejoin(state, pit_loss_s(state.session.track_id, status))
    return StopAdvice(status, stop_verdict(state, status), None if where is None else where[0])
