"""The corners where the driver loses most, from their own laps.

For every corner, the time the lap takes through its tract is compared with the best the
driver did there on any of the laps: the average gap is what the corner costs them. It
needs nothing but the driver's own clean laps of one track, so it says the same thing
before a session (laps saved in earlier ones) and after it (laps of this one).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from muretto.coach.analysis import track_map
from muretto.coach.compare import tract_time
from muretto.coach.corners import Corner
from muretto.coach.library import LapLibrary
from muretto.coach.reference import clean
from muretto.coach.shape import fields
from muretto.coach.trackmap import stable_map
from muretto.core.types import LapTrace

MIN_LAPS = 2  # one lap has nothing to be compared with
MIN_LOSS_S = 0.05  # a corner that costs less than this is not a loss worth saying


@dataclass(frozen=True, slots=True)
class CornerLoss:
    label: str  # the official number of the corner, or its order after the line
    loss_s: float  # average seconds lost per lap against the driver's best there
    laps: int  # laps it was measured on
    shape: dict[str, object] | None = None  # how the corner is made, as every tool tells it


def worst_corners(
    laps: Sequence[LapTrace],
    count: int = 3,
    *,
    min_loss_s: float = MIN_LOSS_S,
    library: LapLibrary | None = None,
) -> tuple[CornerLoss, ...]:
    """The ``count`` corners with the largest average loss, worst first. Empty when there
    are fewer than ``MIN_LAPS`` clean laps of the driver on the same grid, or no corner
    costs anything worth telling."""
    own = [lap for lap in laps if lap.context.is_player and clean(lap)]
    if not own:
        return ()
    grid, _ = Counter((len(lap), lap.step_m) for lap in own).most_common(1)[0]
    own = [lap for lap in own if (len(lap), lap.step_m) == grid]
    if len(own) < MIN_LAPS:
        return ()
    corners = track_map(own[0], own) if library is None else stable_map(library, own[0], own)
    found: list[CornerLoss] = []
    for position, corner in enumerate(corners.corners):
        times = [tract_time(lap, corners, position) for lap in own]
        measured = [t for t in times if t is not None]
        if len(measured) < MIN_LAPS:
            continue
        best = min(measured)
        loss = sum(t - best for t in measured) / len(measured)
        if loss >= min_loss_s:
            found.append(CornerLoss(corner.label, round(loss, 3), len(measured), _shape(corner)))
    found.sort(key=lambda item: item.loss_s, reverse=True)
    return tuple(found[:count])


def _shape(corner: Corner) -> dict[str, object] | None:
    if corner.shape is None:
        return None
    return {key: value for key, value in fields(corner).items() if key != "corner"}
