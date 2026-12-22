"""ERS: the battery of the other cars, and a plan for the battery along a lap.

Rules compute, the model speaks: every figure here comes from laps measured with the coach's
energy map (``coach/energy.py``) and from the cars' battery in the race state. Nothing is made
up: a lap without battery data, or from a game mode that does not simulate the energy, gives
no plan and says why.

``AI_ERS_SIMULATED`` is the result of the check on recordings (docs/areas/11-aiuti.md,
Registro, fase D): the battery of the AI cars falls and rises with speed, brake and mode
like the player's.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field

from muretto.coach.corners import FULL_THROTTLE, Corner, CornerMap
from muretto.coach.energy import DEPLOY_LIMIT_MJ, energy_map
from muretto.core.types import CarState, LapTrace, RaceState

AI_ERS_SIMULATED = True
BATTERY_MJ = 4.0  # a full battery
MIN_LAPS = 3  # clean laps needed for a plan
MIN_STRAIGHT_M = 250.0  # flat out for this long in a tract: a straight worth a plan
MAX_SPENDS = 4
RACE_RESERVE_MJ = 0.4  # what a race plan keeps for defending
ROUND_PCT = 5
RECOVER_FACTOR = 1.3  # a tract recovers "a lot" above this times the median of the lap
LEAD_PCT = 20.0  # a rival has this much more battery than me: worth a word
LEAD_RESET_PCT = 8.0  # and the warning is armed again below this
BATTLE_GAP_S = 1.5  # only cars this close are in a battle
REMIND_BELOW_PCT = 15.0  # a reminder when the battery is this far under the plan
REMIND_RESET_PCT = 5.0
REMIND_AHEAD_M = 150.0  # the reminder comes this far before the straight

QUALIFYING = "qualifying"
RACE = "race"


def pct(mj: float) -> float:
    return mj / BATTERY_MJ * 100.0


def _round_pct(value: float) -> int:
    return max(0, min(100, int(round(value / ROUND_PCT) * ROUND_PCT)))


@dataclass(frozen=True, slots=True)
class Spend:
    """A straight where the overtake mode is used, down to ``until_pct``, then medium."""

    corner: Corner  # the corner the straight follows
    main: bool  # the longest straight of the lap
    start_m: float  # where the tract of the corner starts
    flat_out_m: float
    start_pct: int  # battery at the start of the tract, as the plan walks the lap
    until_pct: int  # battery to go down to in overtake mode
    mj: float  # the energy it takes (measured)


@dataclass(frozen=True, slots=True)
class Recover:
    first: Corner
    last: Corner
    gain_pct: int


@dataclass(frozen=True, slots=True)
class EnergyPlan:
    mode: str  # QUALIFYING or RACE
    laps: int  # clean laps behind it
    start_pct: int
    end_pct: int  # planned battery at the line
    spends: tuple[Spend, ...]
    recovers: tuple[Recover, ...]
    track_length_m: float
    notes: tuple[str, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class NoPlan:
    """Why there is no plan: ``few_laps``, ``not_simulated`` or ``no_data``."""

    reason: str
    laps: int = 0


@dataclass(frozen=True, slots=True)
class _Tract:
    corner: Corner
    position: int
    start_m: float
    flat_m: float
    deployed_mj: float
    deployed_full_mj: float  # the most it took in the laps measured
    harvested_mj: float
    start_pct: float


def _flat_out_m(lap: LapTrace, corner_map: CornerMap, position: int) -> float:
    total = 0.0
    size = len(lap)
    for start_m, end_m in corner_map.tract_parts(position):
        first = min(round(start_m / lap.step_m), size - 1)
        last = min(round(end_m / lap.step_m), size - 1)
        total += sum(
            lap.step_m
            for k in range(first, last)
            if lap.throttle[k] is not None and lap.throttle[k] >= FULL_THROTTLE  # type: ignore[operator]
        )
    return total


def _tracts(laps: Sequence[LapTrace], corner_map: CornerMap) -> tuple[list[_Tract], int, bool]:
    """The tracts of the track with what the laps measured (medians), the number of laps
    used, and whether any lap had battery data at all."""
    energies, used = [], []
    seen_data = False
    for lap in laps:
        found = energy_map(lap, corner_map)
        if found is None:
            continue
        seen_data = True
        if found.simulated and len(found.corners) == len(corner_map.corners):
            energies.append(found)
            used.append(lap)
    tracts: list[_Tract] = []
    for position, corner in enumerate(corner_map.corners):
        rows = [e.corners[position] for e in energies]
        deployed = [r.deployed_mj for r in rows if r.deployed_mj is not None]
        harvested = [r.harvested_mj for r in rows if r.harvested_mj is not None]
        starts = [r.battery_start_pct for r in rows if r.battery_start_pct is not None]
        if not deployed or not harvested or not starts:
            continue
        tracts.append(
            _Tract(
                corner=corner,
                position=position,
                start_m=corner_map.tract(position)[0],
                flat_m=statistics.median(_flat_out_m(lap, corner_map, position) for lap in used),
                deployed_mj=statistics.median(deployed),
                deployed_full_mj=max(deployed),
                harvested_mj=statistics.median(harvested),
                start_pct=statistics.median(starts),
            )
        )
    return tracts, len(energies), seen_data


def make_plan(laps: Sequence[LapTrace], corner_map: CornerMap, mode: str) -> EnergyPlan | NoPlan:
    """The battery plan of the track from clean laps. ``mode``: QUALIFYING (spend it all where
    it pays most) or RACE (a balance over the lap, with a reserve for attack and defence)."""
    tracts, used, seen = _tracts(laps, corner_map)
    if used == 0:
        return NoPlan("not_simulated" if seen else "no_data")
    if used < MIN_LAPS or len(tracts) != len(corner_map.corners):
        return NoPlan("few_laps", used)
    harvested_lap = sum(t.harvested_mj for t in tracts)
    budget = DEPLOY_LIMIT_MJ if mode == QUALIFYING else max(0.0, harvested_lap - RACE_RESERVE_MJ)
    straights = sorted(
        (t for t in tracts if t.flat_m >= MIN_STRAIGHT_M), key=lambda t: t.flat_m, reverse=True
    )
    chosen: list[_Tract] = []
    spent = 0.0
    for tract in straights:
        cost = max(tract.deployed_full_mj, tract.deployed_mj)
        if len(chosen) < MAX_SPENDS and spent + cost <= budget:
            chosen.append(tract)
            spent += cost
    main_position = straights[0].position if straights else None
    level = max(0.0, min(100.0, tracts[0].start_pct))
    start = level
    spends: list[Spend] = []
    for tract in tracts:  # walk the lap and keep the battery level
        before = level
        take = tract.deployed_mj
        if tract in chosen:
            take = max(tract.deployed_full_mj, tract.deployed_mj)
            after_straight = max(0.0, before - pct(take))
            spends.append(
                Spend(
                    corner=tract.corner,
                    main=tract.position == main_position,
                    start_m=tract.start_m,
                    flat_out_m=tract.flat_m,
                    start_pct=_round_pct(before),
                    until_pct=_round_pct(after_straight),
                    mj=round(take, 2),
                )
            )
        level = max(0.0, min(100.0, before - pct(take) + pct(tract.harvested_mj)))
    median_h = statistics.median(t.harvested_mj for t in tracts)
    recovers = _recoveries(tracts, median_h)
    return EnergyPlan(
        mode=mode,
        laps=used,
        start_pct=_round_pct(start),
        end_pct=_round_pct(level),
        spends=tuple(spends),
        recovers=recovers,
        track_length_m=corner_map.track_length_m,
    )


def _recoveries(tracts: list[_Tract], median_h: float) -> tuple[Recover, ...]:
    """Runs of consecutive tracts that harvest a lot: "from the 11 to the 13"."""
    hot = [t.harvested_mj >= median_h * RECOVER_FACTOR and t.harvested_mj > 0 for t in tracts]
    runs: list[list[_Tract]] = []
    for tract, is_hot in zip(tracts, hot, strict=True):
        if not is_hot:
            continue
        if runs and runs[-1][-1].position + 1 == tract.position:
            runs[-1].append(tract)
        else:
            runs.append([tract])
    runs.sort(key=lambda run: sum(t.harvested_mj for t in run), reverse=True)
    return tuple(
        Recover(run[0].corner, run[-1].corner, _round_pct(pct(sum(t.harvested_mj for t in run))))
        for run in runs[:2]
    )


def plan_data(plan: EnergyPlan, shape_of) -> dict[str, object]:  # type: ignore[no-untyped-def]
    """The plan as figures for the model: ``shape_of(corner)`` gives the short form."""
    return {
        "mode": plan.mode,
        "clean_laps": plan.laps,
        "battery_at_start_pct": plan.start_pct,
        "battery_at_line_pct": plan.end_pct,
        "straights": [
            {
                "after_corner": s.corner.label,
                "corner_short": shape_of(s.corner),
                "main_straight": s.main,
                "flat_out_m": round(s.flat_out_m),
                "battery_at_start_pct": s.start_pct,
                "overtake_until_pct": s.until_pct,
                "then": "medium",
            }
            for s in plan.spends
        ],
        "recover": [
            {"from_corner": r.first.label, "to_corner": r.last.label, "gain_pct": r.gain_pct}
            for r in plan.recovers
        ],
    }


# --- the other cars --------------------------------------------------------------------


def car_energy(car: CarState) -> dict[str, object]:
    return {
        "battery_pct": None if car.ers_store_pct is None else round(car.ers_store_pct),
        "mode": getattr(car.ers_mode, "value", None),
        "spent_this_lap_mj": _round(car.ers_deployed_lap_mj),
        "recovered_this_lap_mj": _round(car.ers_harvested_lap_mj),
    }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def battery_lead_pct(mine: CarState, other: CarState) -> float | None:
    """How many points of battery the other car has more than me; None if either is unknown."""
    if mine.ers_store_pct is None or other.ers_store_pct is None:
        return None
    return other.ers_store_pct - mine.ers_store_pct


def rival_with_more_battery(state: RaceState) -> tuple[CarState, str, float] | None:
    """The close car (ahead or behind, in a battle) with clearly more battery than me:
    the car, "ahead" or "behind", and the points. None if there is none."""
    mine = state.player
    for side, car, gap_ms in (
        (
            "behind",
            state.car_behind,
            None if state.car_behind is None else state.car_behind.gap_to_ahead_ms,
        ),
        ("ahead", state.car_ahead, mine.gap_to_ahead_ms),
    ):
        if car is None or gap_ms is None or gap_ms / 1000 > BATTLE_GAP_S:
            continue
        lead = battery_lead_pct(mine, car)
        if lead is not None and lead >= LEAD_PCT:
            return car, side, lead
    return None


# --- from the saved laps ---------------------------------------------------------------

MAX_LAPS = 12


def plan_from_library(library, track: str, mode: str):  # type: ignore[no-untyped-def]
    """The plan of a track from the driver's own clean laps in the library, or ``NoPlan``.
    Reads files: not for the event loop. Returns ``(plan, corner_map)``."""
    from muretto.coach.analysis import track_map
    from muretto.coach.lapfile import LapFileError
    from muretto.coach.reference import clean
    from muretto.coach.trackmap import map_path, read_map

    try:
        laps = [lap for _, lap in library.laps(track)]
    except (OSError, LapFileError):
        return NoPlan("no_data"), None
    own = [
        lap
        for lap in laps
        if lap.context.is_player and clean(lap) and lap.ers_store_pct is not None
    ][-MAX_LAPS:]
    if not own:
        return NoPlan("no_data"), None
    stored = read_map(map_path(library, track))
    corners = stored.corners if stored is not None else track_map(own[-1], own)
    if not corners.corners:
        return NoPlan("no_data"), None
    own = [lap for lap in own if len(lap) == len(own[-1]) and lap.step_m == own[-1].step_m]
    return make_plan(own, corners, mode), corners
