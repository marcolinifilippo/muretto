"""From a comparison to what the coach says: findings, the end-of-lap advice, and a
few lines for the language model. Numbers are computed here; words come from the
phrase catalog, or are written by the model from ``CoachSummary.text``."""

from __future__ import annotations

import time

from muretto.coach.compare import (
    BRAKES_EARLY,
    BRAKES_SOFT,
    CAUSES,
    LATE_THROTTLE,
    LESS_ENERGY,
    LIFT,
    LINE,
    LOCKUP,
    OVERSHOOTS,
    SLOW_APEX,
    SLOW_EXIT,
    LapComparison,
    Loss,
)
from muretto.coach.energy import ENERGY_ISSUES, issues
from muretto.coach.reference import SESSION, same_lap
from muretto.coach.rootcause import Mistake, mistakes
from muretto.coach.setup import SetupAdvice, SetupEffect, SetupReport
from muretto.coach.shape import shape_key
from muretto.coach.stint import STINT
from muretto.coach.tyres import WHEELS, CornerTyres, lap_work
from muretto.core.types import (
    CoachFinding,
    CoachSummary,
    EngineerEvent,
    LapContext,
    Priority,
    SessionType,
    Wheels,
)

TIME = "time"
TYRES = "tyres"
ENERGY = "energy"
MISTAKE = "mistake"
RIVAL = "rival"
MISTAKE_TYPE = "coach.mistake"  # the event is coach.mistake.<cause>, or .unknown
MAX_THROUGH = 4  # "four corners or more"
# What the end-of-lap phrase of each cause needs besides the impact and the cost.
PROBLEM_KEYS: dict[str, tuple[str, ...]] = {
    BRAKES_EARLY: ("brake_m",),
    OVERSHOOTS: ("brake_m",),
    BRAKES_SOFT: ("pressure_pct",),
    LOCKUP: ("wheel",),
    SLOW_APEX: (),
    LATE_THROTTLE: ("throttle_m",),
    SLOW_EXIT: (),
    LINE: ("line_m",),
    LIFT: ("lift_m",),
    LESS_ENERGY: ("energy_mj",),
}
LOSS_TYPE = "coach.lap_loss"
LOSS_TIME_TYPE = "coach.lap_loss_time"
ADVICE_VALID_S = 30.0
MIN_FINDING_S = 0.05  # smaller losses are noise, not findings
MAX_FINDINGS = 8
MAX_TEXT_CHARS = 1600  # about 400 tokens
MAX_TYRE_CORNERS = 3  # the corners that cost the hardest-worked tyre most
MAX_TYRE_EVENTS = 3  # lockups and wheelspin, longest first
MIN_EVENT_M = 10.0  # two grid points
# Tyre events: their keys are the causes of ``tyres`` findings.
WHEELSPIN, SLIDE = "wheelspin", "slide"
WHEEL_TEXT = {
    "front_left": "front left",
    "front_right": "front right",
    "rear_left": "rear left",
    "rear_right": "rear right",
}

CAUSE_TEXT = {
    "brakes_early": "brakes early",
    "overshoots": "brakes late and arrives too fast",
    "slow_apex": "slow at the apex",
    "late_throttle": "late back on full throttle",
    "slow_exit": "slow exit",
    "line": "different line",
    "brakes_soft": "brakes with much less pressure",
    "lift": "lifts or brakes where the reference stays flat out",
    "lockup": "locks a wheel under braking",
    "less_energy": "deploys less electric energy than the reference out of the corner",
}
REFERENCE_TEXT = {
    "chosen": "the reference lap chosen for this track",
    "fastest": "the fastest lap of the session with full data",
    "session": "the fastest pass of the other cars through each corner (teammate first)",
    "progressive": "a lap halfway between the driver's best and a faster lap",
    "ideal": "the driver's ideal lap of the session (best pass through each corner)",
    "best": "the driver's best lap of the session",
}
assert set(CAUSE_TEXT) == set(CAUSES)


def lap_mistake(comparison: LapComparison) -> CoachFinding | None:
    """The one mistake of the lap: the costliest, followed until the lap was back on
    pace (see ``rootcause.py``). Its data has the problem, the impact and the cost."""
    found = mistakes(comparison)
    if not found:
        return None
    mistake = found[0]
    data: dict[str, object] = {
        "cost_s": round(mistake.cost_s, 2),
        "from_m": mistake.start_m,
        "back_on_pace_m": mistake.end_m,
        "through": list(mistake.corners[1:]),
    }
    if mistake.impact_kph is not None:
        data["impact_kph"] = round(mistake.impact_kph)
        data["impact_at"] = mistake.impact_at
    data.update(_problem(comparison, mistake))
    data.update(corner_reference(comparison, comparison.corners.index(mistake.result)))
    data.update(_shape_of(mistake.result.corner))
    return CoachFinding(
        kind=MISTAKE,
        corner=mistake.corner,
        loss_s=round(mistake.cost_s, 2),
        cause=mistake.cause,
        data=data,
    )


def _problem(comparison: LapComparison, mistake: Mistake) -> dict[str, object]:
    """The figure that says what went wrong, for the mistake's cause."""
    result = mistake.result
    lap, ref = result.lap, result.reference
    cause = mistake.cause
    if cause == LIFT and result.lift is not None:
        return {"lift_m": result.lift.length_m}
    braking = _minus(lap.brake_point_m, ref.brake_point_m)
    if cause in (BRAKES_EARLY, OVERSHOOTS) and braking is not None:
        return {"brake_m": abs(braking)}
    if cause == BRAKES_SOFT and lap.brake_peak is not None and ref.brake_peak is not None:
        return {"pressure_pct": round((ref.brake_peak - lap.brake_peak) * 100)}
    if cause == LOCKUP and comparison.tyres is not None:
        tyres = comparison.tyres[comparison.corners.index(result)]
        wheel = max(WHEELS, key=lambda name: tyres.wheel(name).lock_m or 0.0)
        return {"wheel": wheel, "lock_m": tyres.wheel(wheel).lock_m}
    late = _minus(lap.throttle_on_m, ref.throttle_on_m)
    if cause == LATE_THROTTLE and late is not None:
        return {"throttle_m": late}
    if cause == SLOW_APEX and lap.min_speed_kph is not None and ref.min_speed_kph is not None:
        return {"min_speed_kph": round(ref.min_speed_kph - lap.min_speed_kph)}
    if cause == SLOW_EXIT and lap.exit_speed_kph is not None and ref.exit_speed_kph is not None:
        return {"exit_speed_kph": round(ref.exit_speed_kph - lap.exit_speed_kph)}
    if cause == LINE and result.line_offset_m is not None:
        return {"line_m": round(result.line_offset_m)}
    if cause == LESS_ENERGY and comparison.energy and comparison.reference_energy:
        position = comparison.corners.index(result)
        mine, theirs = comparison.energy.corners[position], comparison.reference_energy[position]
        if theirs and theirs.deployed_mj is not None and mine.deployed_mj is not None:
            return {"energy_mj": round(theirs.deployed_mj - mine.deployed_mj, 2)}
    return {}


def _minus(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b


def energy_findings(
    comparison: LapComparison, balances: tuple[float, ...] = ()
) -> tuple[CoachFinding, ...]:
    """Where the battery went: the lap as a whole, then what the declared rules found
    (``energy.issues``). Nothing where the game does not simulate the energy."""
    energy = comparison.energy
    if energy is None or not energy.simulated:
        return ()
    lap: dict[str, object] = {
        "deployed_mj": _rounded(energy.deployed_mj, 2),
        "harvested_mj": _rounded(energy.harvested_mj, 2),
        "battery_start_pct": _rounded(energy.battery_start_pct, 0),
        "battery_end_pct": _rounded(energy.battery_end_pct, 0),
        "balance_pct": _rounded(energy.balance_pct, 0),
        "limit_reached_at_m": energy.limit_reached_at_m,
    }
    session = comparison.lap.context.session_type
    flying = session in (SessionType.QUALIFYING, SessionType.TIME_TRIAL)
    found = [CoachFinding(kind=ENERGY, data=lap)]
    for issue in issues(energy, flying=flying, balances=balances):
        found.append(
            CoachFinding(kind=ENERGY, corner=issue.corner, cause=issue.kind, data=issue.data)
        )
    return tuple(found)


def _rounded(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def findings(
    comparison: LapComparison, balances: tuple[float, ...] = ()
) -> tuple[CoachFinding, ...]:
    """The lap's mistake, then the time findings, worst first, then the tyre findings."""
    timed = tuple(
        CoachFinding(
            kind=TIME,
            corner=item.label,
            loss_s=round(item.loss_s, 3),
            cause=item.cause,
            data=_measures(comparison, item),
        )
        for item in comparison.items(MIN_FINDING_S)[:MAX_FINDINGS]
    )
    mistake = lap_mistake(comparison)
    rival = rival_finding(comparison.lap.context)
    stint = stint_finding(comparison)
    return (
        ((mistake,) if mistake else ())
        + timed
        + ((rival,) if rival else ())
        + ((stint,) if stint else ())
        + setup_findings(comparison.setup)
        + tyre_findings(comparison)
        + energy_findings(comparison, balances)
    )


SETUP, SETUP_EFFECT = "setup", "setup_effect"
SETUP_TYPE = "coach.setup"  # the event is coach.setup.<rule>
SETUP_EFFECT_TYPE = "coach.setup_effect"  # .better, .worse, .unclear or .mixed

SETUP_TEXT = {
    "front_lockups": "the front wheels lock under braking",
    "rear_lockups": "the rear wheels lock under braking",
    "exit_wheelspin": "the rear wheels spin out of the corners",
}
SETTING_TEXT = {
    "brake_bias": "the brake bias",
    "diff_on_throttle": "the on-throttle differential",
    "both": "brake bias and differential",
}
FIGURE_TEXT = {
    "front_lock_m": "front lockups",
    "rear_lock_m": "rear lockups",
    "rear_spin_m": "rear wheelspin",
}


def setup_findings(report: SetupReport | None) -> tuple[CoachFinding, ...]:
    """The setting advice and the effect of the last change, from ``setup.report``."""
    if report is None:
        return ()
    found = []
    if report.advice is not None:
        found.append(_advice_finding(report.advice))
    if report.effect is not None:
        found.append(_effect_finding(report.effect))
    return tuple(found)


def _advice_finding(advice: SetupAdvice) -> CoachFinding:
    data: dict[str, object] = {
        "laps": advice.laps,
        "of": advice.of,
        "metres_per_lap": round(advice.metres),
        "brake_bias_pct": advice.brake_bias_pct,
        "diff_on_throttle_pct": advice.diff_on_throttle_pct,
    }
    if advice.suggested is not None:
        key = "suggested_diff_pct" if advice.rule == "exit_wheelspin" else "suggested_bias_pct"
        data[key] = advice.suggested
    return CoachFinding(kind=SETUP, cause=advice.rule, data=data)


def _effect_finding(effect: SetupEffect) -> CoachFinding:
    data: dict[str, object] = {
        "changed": effect.changed,
        "bias_before_pct": effect.before[0],
        "bias_after_pct": effect.after[0],
        "diff_before_pct": effect.before[1],
        "diff_after_pct": effect.after[1],
        "laps_before": effect.laps_before,
        "laps_after": effect.laps_after,
        "time_delta_s": _rounded(effect.time_delta_s, 3),
        "target": effect.target,
        "verdict": effect.verdict,
    }
    for name in ("front_lock_m", "rear_lock_m", "rear_spin_m"):
        data[f"{name}_before"] = round(getattr(effect.figures_before, name))
        data[f"{name}_after"] = round(getattr(effect.figures_after, name))
    return CoachFinding(kind=SETUP_EFFECT, cause=effect.changed, data=data)


def setup_lines(found: tuple[CoachFinding, ...]) -> list[str]:
    lines = []
    for finding in found:
        data = finding.data
        if finding.kind == SETUP:
            line = (
                f"Setting (an indication, not a certainty): {SETUP_TEXT[finding.cause or '']} "
                f"in {data['laps']} of the last {data['of']} laps (about "
                f"{data['metres_per_lap']} m a lap)"
            )
            if "suggested_bias_pct" in data:
                line += (
                    f"; try the brake bias at {data['suggested_bias_pct']:.0f} "
                    f"(now {data['brake_bias_pct']:.0f})"
                )
            elif "suggested_diff_pct" in data:
                line += (
                    f"; try the on-throttle differential at {data['suggested_diff_pct']:.0f} "
                    f"(now {data['diff_on_throttle_pct']:.0f})"
                )
            lines.append(line + ".")
        elif finding.kind == SETUP_EFFECT:
            lines.append(_effect_line(data))
    return lines


def _effect_line(data: dict[str, object]) -> str:
    setting = SETTING_TEXT[str(data["changed"])]
    now = []
    if data["bias_before_pct"] != data["bias_after_pct"]:
        now.append(f"bias {data['bias_before_pct']:.0f} -> {data['bias_after_pct']:.0f}")
    if data["diff_before_pct"] != data["diff_after_pct"]:
        now.append(f"differential {data['diff_before_pct']:.0f} -> {data['diff_after_pct']:.0f}")
    line = (
        f"Effect of changing {setting} ({', '.join(now)}; {data['laps_before']} laps before, "
        f"{data['laps_after']} after): "
    )
    if data["target"] is not None:
        figure = str(data["target"])
        line += (
            f"{FIGURE_TEXT[figure]} {data[f'{figure}_before']} m -> {data[f'{figure}_after']} m "
            f"a lap, {data['verdict']}"
        )
    else:
        line += "two things changed at once, no single figure to judge"
    if data["time_delta_s"] is not None:
        line += f"; lap time {data['time_delta_s']:+.2f} s"
    return line + "."


def stint_finding(comparison: LapComparison) -> CoachFinding | None:
    """The lap against the driver's best earlier lap on the same set of tyres (race)."""
    stint = comparison.stint
    if stint is None or stint.lap_delta_s is None:
        return None
    context = stint.reference.laps[0].context
    data: dict[str, object] = {
        "reference_lap": context.lap,
        "reference_lap_time_s": stint.reference.lap_time_s,
        "delta_s": round(stint.lap_delta_s, 3),
        "tyre_age_laps": stint.lap.context.tyre_age_laps,
    }
    worst = next(iter(stint.items(MIN_FINDING_S)), None)
    if worst is not None:
        data["worst_corner"] = worst.label
        data["worst_loss_s"] = round(worst.loss_s, 3)
        if worst.cause:
            data["worst_cause"] = worst.cause
    return CoachFinding(kind=STINT, loss_s=round(stint.lap_delta_s, 3), data=data)


def rival_finding(context: LapContext) -> CoachFinding | None:
    """The time trial ghost, a reference of times only: the lap and its sectors
    against the rival's. How the rival drove (aids, equal cars, custom setup) is in
    the data: a ghost with traction control is not a fair target for a lap without."""
    rival, sectors = context.time_trial_rival, context.sector_times_ms
    if rival is None or context.lap_time_ms is None:
        return None
    data: dict[str, object] = {
        "rival_lap_s": rival.lap_time_ms / 1000,
        "delta_s": round((context.lap_time_ms - rival.lap_time_ms) / 1000, 3),
        "team": rival.team,
        "traction_control": rival.traction_control,
        "anti_lock_brakes": rival.anti_lock_brakes,
        "gearbox_assist": rival.gearbox_assist,
        "equal_car_performance": rival.equal_car_performance,
        "custom_setup": rival.custom_setup,
    }
    if sectors is not None:
        data["sector_delta_s"] = [
            round((mine - theirs) / 1000, 3)
            for mine, theirs in zip(sectors, rival.sector_times_ms, strict=True)
        ]
    return CoachFinding(kind=RIVAL, loss_s=data["delta_s"], data=data)  # type: ignore[arg-type]


def _shape_of(corner: object) -> dict[str, object]:
    """``corner_shape`` ("left_2"), which the radio turns into "the left in second gear"
    next to the corner's number; nothing when the map does not say how the corner is made."""
    key = shape_key(corner)  # type: ignore[arg-type]
    return {"corner_shape": key} if key else {}


def _measures(comparison: LapComparison, item: Loss) -> dict[str, object]:
    """Lap minus reference, for each measure both laps have; for a lift, where it is."""
    result = item.result
    whose = corner_reference(comparison, comparison.corners.index(result))
    if item.is_lift and result.lift is not None:
        return {"lift_at_m": result.lift.start_m, "lift_length_m": result.lift.length_m, **whose}
    found: dict[str, object] = {**_differences(item), **whose, **_shape_of(result.corner)}
    if LOCKUP in item.causes and comparison.tyres is not None:
        tyres = comparison.tyres[comparison.corners.index(result)]
        wheel = max(WHEELS, key=lambda name: tyres.wheel(name).lock_m or 0.0)
        found["lock_wheel"] = wheel
        found["lock_m"] = tyres.wheel(wheel).lock_m
    return found


def _differences(item: Loss) -> dict[str, float]:
    result = item.result
    lap, ref = result.lap, result.reference
    pairs = {
        "brake_point_m": (lap.brake_point_m, ref.brake_point_m),
        "min_speed_kph": (lap.min_speed_kph, ref.min_speed_kph),
        "throttle_on_m": (lap.throttle_on_m, ref.throttle_on_m),
        "exit_speed_kph": (lap.exit_speed_kph, ref.exit_speed_kph),
        "brake_peak": (lap.brake_peak, ref.brake_peak),
    }
    found = {
        key: round(a - b, 2) for key, (a, b) in pairs.items() if a is not None and b is not None
    }
    if result.line_offset_m is not None:
        found["line_offset_m"] = round(result.line_offset_m, 1)
    return found


def tyre_findings(comparison: LapComparison) -> tuple[CoachFinding, ...]:
    """What the lap did to the tyres: the work of the lap wheel by wheel, the corners
    that cost the hardest-worked tyre most, then lockups and wheelspin."""
    tyres = comparison.tyres
    if tyres is None:
        return ()
    found: list[CoachFinding] = []
    total = lap_work(tyres)
    told: set[tuple[str, str]] = set()
    if total is not None:
        found.append(CoachFinding(kind=TYRES, data=_lap_tyres(comparison, total)))
        wheel = max(WHEELS, key=lambda name: getattr(total, name))
        ranked = sorted(
            range(len(tyres)), key=lambda k: tyres[k].wheel(wheel).work_kj or 0.0, reverse=True
        )
        for k in ranked[:MAX_TYRE_CORNERS]:
            found.append(_corner_tyres(comparison, k, wheel, getattr(total, wheel)))
            told.add((tyres[k].corner.label, wheel))
    events = []
    for k, corner in enumerate(tyres):
        for name in WHEELS:
            measures = corner.wheel(name)
            for cause, metres in ((LOCKUP, measures.lock_m), (WHEELSPIN, measures.spin_m)):
                if metres is not None and metres >= MIN_EVENT_M:
                    events.append((metres, k, name, cause))
    events.sort(key=lambda e: e[0], reverse=True)
    for _, k, name, cause in events[:MAX_TYRE_EVENTS]:
        if (tyres[k].corner.label, name) not in told:
            found.append(_corner_tyres(comparison, k, name, None, cause=cause))
    return tuple(found)


def _lap_tyres(comparison: LapComparison, total: Wheels) -> dict[str, float]:
    """Work of the lap per wheel; the wear the game measured, and the reference's work."""
    context = comparison.lap.context
    data = {f"work_kj_{name}": round(getattr(total, name)) for name in WHEELS}
    start, end = context.tyre_wear_start_pct, context.tyre_wear_end_pct
    # No wear at all (a time trial): the game does not wear the tyres, nothing to say.
    worn = end is not None and end.max > 0
    if start is not None and end is not None and worn and not context.pit_lane:
        for name in WHEELS:
            data[f"wear_pct_{name}"] = round(getattr(end, name) - getattr(start, name), 1)
    ref = comparison.reference_tyres
    if ref is not None and all(corner is not None for corner in ref):
        for name in WHEELS:
            works = [corner.wheel(name).work_kj for corner in ref]  # type: ignore[union-attr]
            if all(w is not None for w in works):
                data[f"reference_work_kj_{name}"] = round(sum(works))  # type: ignore[arg-type]
    return data


def _corner_tyres(
    comparison: LapComparison,
    k: int,
    wheel: str,
    lap_work_kj: float | None,
    *,
    cause: str | None = None,
) -> CoachFinding:
    tyres: CornerTyres = comparison.tyres[k]  # type: ignore[index]
    measures = tyres.wheel(wheel)
    data: dict[str, object] = {"wheel": wheel}
    if measures.work_kj is not None:
        data["work_kj"] = round(measures.work_kj, 1)
        if lap_work_kj:
            data["share_pct"] = round(measures.work_kj / lap_work_kj * 100, 1)
    ref = comparison.reference_tyres[k] if comparison.reference_tyres else None
    if ref is not None and ref.wheel(wheel).work_kj is not None:
        data["reference_work_kj"] = round(ref.wheel(wheel).work_kj or 0.0, 1)
    for key in ("lock_m", "spin_m", "slide_m", "temp_peak_c"):
        value = getattr(measures, key)
        if value:
            data[key] = round(value, 1)
    if cause is None:
        if (measures.lock_m or 0.0) >= MIN_EVENT_M:
            cause = LOCKUP
        elif (measures.spin_m or 0.0) >= MIN_EVENT_M:
            cause = WHEELSPIN
        elif (measures.slide_m or 0.0) >= MIN_EVENT_M:
            cause = SLIDE
    return CoachFinding(kind=TYRES, corner=tyres.corner.label, cause=cause, data=data)


def summarize(
    comparison: LapComparison,
    *,
    now: float | None = None,
    balances: tuple[float, ...] = (),
) -> CoachSummary:
    """``balances``: the battery balance of the session's previous clean laps, for the
    energy trend in a race."""
    context = comparison.lap.context
    found = findings(comparison, balances)
    whose = whose_lap(comparison)
    return CoachSummary(
        timestamp=time.time() if now is None else now,
        session_uid=context.session_uid,
        lap=context.lap,
        track_name=context.track_name,
        reference=comparison.reference.kind,
        reference_driver=whose.driver_name if whose else None,
        reference_is_player=whose.is_player if whose else None,
        reference_lap=whose.lap if whose else None,
        reference_lap_time_s=_reference_time(comparison, whose),
        lap_delta_s=comparison.lap_delta_s,
        differences=comparison.differences,
        findings=found,
        text=_text(comparison, found),
    )


def _reference_time(comparison: LapComparison, whose) -> float | None:
    if whose is None:
        return None
    if comparison.reference.kind == SESSION:  # the lap's own time, not the sum of the picks
        return whose.lap_time_ms / 1000 if whose.lap_time_ms else None
    return comparison.reference.lap_time_s


def whose_lap(comparison: LapComparison):
    """The context of the reference lap, when the reference is one lap: for a reference
    made corner by corner of other cars, when it is one car's lap all through."""
    laps = comparison.reference.laps
    if comparison.reference.kind == "ideal" or not laps:
        return None
    if comparison.reference.kind == SESSION:
        cars = {
            (ref.context.car_index, ref.context.lap)
            for ref in laps
            if not same_lap(ref.context, comparison.lap.context)
        }
        if len(cars) != 1:
            return None
        return next(
            ref.context for ref in laps if not same_lap(ref.context, comparison.lap.context)
        )
    return laps[0].context


def corner_reference(comparison: LapComparison, position: int) -> dict[str, object]:
    """With whom the lap is compared in the corner at ``position``: the driver and the
    lap. Nothing where the reference there is the lap itself (nobody did better)."""
    context = comparison.reference.laps[position].context
    if same_lap(context, comparison.lap.context):
        return {}
    return {
        "reference_driver": context.driver_name,
        "reference_lap": context.lap,
        "reference_is_player": context.is_player,
    }


def _against(data: dict[str, object]) -> str:
    """ ", against NORRIS lap 3" for a finding that says whose lap it is measured against."""
    if "reference_lap" not in data:
        return ""
    who = (
        "your own"
        if data.get("reference_is_player")
        else (data.get("reference_driver") or "another car")
    )
    return f", against {who} lap {data['reference_lap']}"


def _text(comparison: LapComparison, found: tuple[CoachFinding, ...]) -> str:
    context = comparison.lap.context
    head = f"Lap {context.lap}"
    if context.track_name:
        head += f" at {context.track_name}"
    if context.lap_time_ms:
        head += f", {context.lap_time_ms / 1000:.3f} s"
    if context.valid is False:
        head += " (cancelled by the game)"
    head += f". Compared with {REFERENCE_TEXT.get(comparison.reference.kind, 'another lap')}"
    whose = whose_lap(comparison)
    if whose is not None:
        who = "the driver's own" if whose.is_player else (whose.driver_name or "another car")
        head += f" ({who} lap {whose.lap}"
        if comparison.reference.lap_time_s:
            head += f", {comparison.reference.lap_time_s:.3f} s"
        head += ")"
    if comparison.lap_delta_s is not None:
        head += f": {comparison.lap_delta_s:+.2f} s over the lap."
    else:
        head += " (lap seen only in part, so no lap time difference)."
    top = [head]
    if comparison.differences:
        top.append("Not alike in: " + ", ".join(comparison.differences) + ".")
    if comparison.reference.left_out:
        top.append(
            "Left out (the lap was not driven alone there): "
            + ", ".join(
                f"turn {label} ({'/'.join(reasons)})"
                for label, reasons in comparison.reference.left_out
            )
            + "."
        )
    mistake = next((f for f in found if f.kind == MISTAKE), None)
    if mistake is not None:
        top.append(_mistake_line(mistake))
    timed = [f for f in found if f.kind == TIME]
    losses = [_finding_line(finding) for finding in timed]
    if timed:
        top.append("Time lost by corner, worst first (measures: this lap minus reference):")
    else:
        top.append("No corner loses more than 0.05 s.")
    tail = []
    gains = [
        r
        for r in comparison.corners
        if r.time_delta_s is not None and r.time_delta_s < -MIN_FINDING_S
    ]
    if gains:
        best = min(gains, key=lambda r: r.time_delta_s or 0.0)
        tail.append(f"Biggest gain: turn {best.corner.label}, {-(best.time_delta_s or 0.0):.2f} s.")
    tail += setup_lines(tuple(f for f in found if f.kind in (SETUP, SETUP_EFFECT)))
    stint = next((f for f in found if f.kind == STINT), None)
    if stint is not None:
        top.append(_stint_line(stint))
    rival = next((f for f in found if f.kind == RIVAL), None)
    if rival is not None:
        tail.append(_rival_line(rival))
    tail += _tyre_lines([f for f in found if f.kind == TYRES])
    tail += _energy_lines([f for f in found if f.kind == ENERGY])

    def joined() -> str:
        return "\n".join(top + losses + tail)

    # Too long: the smallest time losses go first, then the tyre lines from the end.
    while len(joined()) > MAX_TEXT_CHARS and len(losses) > 1:
        losses.pop()
    while len(joined()) > MAX_TEXT_CHARS and tail:
        tail.pop()
    return joined()


IMPACT_TEXT = {
    "braking": "under braking",
    "apex": "at the apex",
    "exit": "on the exit",
    "straight": "on the straight",
}


def _mistake_line(finding: CoachFinding) -> str:
    """The lap's one mistake: problem, impact, what it cost."""
    data = finding.data
    cause = CAUSE_TEXT.get(finding.cause, "cause unknown") if finding.cause else "cause unknown"
    line = f"The mistake of the lap: turn {finding.corner}, {cause}"
    if "impact_kph" in data:
        line += f"; {data['impact_kph']:.0f} km/h slower {IMPACT_TEXT[str(data['impact_at'])]}"
    line += f"; costs {finding.loss_s:.2f} s{_against(data)}"
    through = data.get("through") or []
    if through:
        line += f", carried on through turns {', '.join(through)}"  # type: ignore[arg-type]
    return line + "."


def _stint_line(finding: CoachFinding) -> str:
    data = finding.data
    line = (
        f"Against your own best lap on these tyres (lap {data['reference_lap']}, "
        f"{data['tyre_age_laps']} laps old now): {float(data['delta_s']):+.2f} s"  # type: ignore[arg-type]
    )
    if "worst_corner" in data:
        cause = CAUSE_TEXT.get(str(data.get("worst_cause")), "cause unknown")
        line += (
            f"; the corner that costs most is turn {data['worst_corner']} "
            f"({cause}, {data['worst_loss_s']:.2f} s)"
        )
    return line + "."


def _rival_line(finding: CoachFinding) -> str:
    data = finding.data
    minutes, seconds = divmod(float(data["rival_lap_s"]), 60)  # type: ignore[arg-type]
    names = {
        "traction_control": "traction control",
        "anti_lock_brakes": "ABS",
        "gearbox_assist": "automatic gears",
    }
    aids = [name for key, name in names.items() if data.get(key)]
    line = f"Time trial ghost (times only, {data.get('team') or 'another car'}"
    line += f", {int(minutes)}:{seconds:06.3f}"
    if aids:
        line += ", with " + ", ".join(aids)
    if data.get("equal_car_performance"):
        line += ", equal cars"
    line += f"): {float(data['delta_s']):+.2f} s"  # type: ignore[arg-type]
    if "sector_delta_s" in data:
        line += "; sectors " + ", ".join(f"{d:+.2f}" for d in data["sector_delta_s"])  # type: ignore[attr-defined]
    return line + "."


ISSUE_TEXT = {
    "empty_battery": "flat out with the battery empty for {metres:.0f} m",
    "overtake_off_throttle": "overtake mode on while not flat out for {metres:.0f} m",
    "unspent": "{unspent_mj:.1f} MJ left unspent at the line ({battery_pct:.0f}% in the battery)",
    "draining": "the battery goes down {loss_pct_per_lap:.0f}% a lap: empty in about "
    "{laps_to_empty:.0f} laps",
}
assert set(ISSUE_TEXT) == set(ENERGY_ISSUES)


def _energy_lines(found: list[CoachFinding]) -> list[str]:
    lines = []
    for finding in found:
        data = finding.data
        if finding.cause is None:
            line = "Energy over the lap"
            if data.get("deployed_mj") is not None:
                line += f": {data['deployed_mj']:.2f} MJ deployed"
            if data.get("harvested_mj") is not None:
                line += f", {data['harvested_mj']:.2f} MJ recovered"
            if data.get("balance_pct") is not None:
                line += f", battery {data['balance_pct']:+.0f}%"
            if data.get("limit_reached_at_m") is not None:
                line += f"; the 4 MJ allowance ran out at {data['limit_reached_at_m']:.0f} m"
            lines.append(line + ".")
            continue
        where = f"Turn {finding.corner}: " if finding.corner else "Energy: "
        lines.append(where + ISSUE_TEXT[finding.cause].format(**data) + ".")
    return lines


def _tyre_lines(found: list[CoachFinding]) -> list[str]:
    if not found:
        return []
    lines = []
    lap = next((f for f in found if f.corner is None), None)
    if lap is not None:
        data = lap.data
        parts = [f"{WHEEL_TEXT[name]} {data[f'work_kj_{name}']:.0f}" for name in WHEELS]
        line = "Tyres, sideways sliding work over the lap in kJ (what wears them): "
        line += ", ".join(parts)
        if f"reference_work_kj_{WHEELS[0]}" in data:
            ref = [f"{data[f'reference_work_kj_{name}']:.0f}" for name in WHEELS]
            line += f"; reference {', '.join(ref)}"
        if f"wear_pct_{WHEELS[0]}" in data:
            wear = [f"{data[f'wear_pct_{name}']:+.0f}" for name in WHEELS]
            line += f"; wear measured this lap, points: {', '.join(wear)}"
        lines.append(line + ".")
    for finding in found:
        if finding.corner is None:
            continue
        data = finding.data
        parts = []
        if "work_kj" in data:
            work = f"{data['work_kj']:.0f} kJ"
            if "share_pct" in data:
                work += f" ({data['share_pct']:.0f}% of the lap)"
            if "reference_work_kj" in data:
                work += f", reference {data['reference_work_kj']:.0f} kJ"
            parts.append(work)
        for key, label in (("lock_m", "locked"), ("spin_m", "spinning"), ("slide_m", "sliding")):
            if key in data:
                parts.append(f"{label} {data[key]:.0f} m")
        if "temp_peak_c" in data:
            parts.append(f"surface up to {data['temp_peak_c']:.0f} °C")
        lines.append(
            f"Turn {finding.corner}, {WHEEL_TEXT[finding.data['wheel']]}: {', '.join(parts)}."
        )
    return lines


def _finding_line(finding: CoachFinding) -> str:
    cause = CAUSE_TEXT.get(finding.cause, "cause unknown") if finding.cause else "cause unknown"
    data = finding.data
    parts = []
    if "lift_at_m" in data:
        parts.append(
            f"{data['lift_length_m']:.0f} m off full throttle from {data['lift_at_m']:.0f} m"
        )
    if "brake_point_m" in data:
        parts.append(f"braking point {data['brake_point_m']:+.0f} m")
    if "min_speed_kph" in data:
        parts.append(f"slowest speed {data['min_speed_kph']:+.0f} km/h")
    if "throttle_on_m" in data:
        parts.append(f"full throttle {data['throttle_on_m']:+.0f} m")
    if "exit_speed_kph" in data:
        parts.append(f"exit speed {data['exit_speed_kph']:+.0f} km/h")
    if "brake_peak" in data:
        parts.append(f"brake pressure {data['brake_peak'] * 100:+.0f}%")
    if "lock_wheel" in data:
        parts.append(f"{WHEEL_TEXT[data['lock_wheel']]} locked {data['lock_m']:.0f} m")
    measures = f" ({', '.join(parts)})" if parts else ""
    return (
        f"Turn {finding.corner}: loses {finding.loss_s:.2f} s, {cause}{measures}{_against(data)}."
    )


def advice(
    summary: CoachSummary,
    session_type: SessionType,
    *,
    speak_in_race: bool,
    min_loss_s: float,
    now: float | None = None,
) -> EngineerEvent | None:
    """The one thing to say at the end of the lap, or None: the lap's mistake in three
    steps (problem, impact, what it cost), else the costliest corner."""
    racing = session_type is SessionType.RACE
    if racing and not speak_in_race:
        return None
    mistake = next((f for f in summary.findings if f.kind == MISTAKE), None)
    if mistake is not None and "impact_kph" in mistake.data:
        if mistake.loss_s is None or mistake.loss_s < min_loss_s:
            return None
        return EngineerEvent(
            type=mistake_type(mistake),
            priority=Priority.NORMAL,
            timestamp=time.time() if now is None else now,
            valid_for_s=ADVICE_VALID_S,
            dedupe_key=f"coach.lap.{summary.session_uid}.{summary.lap}",
            data=mistake_data(mistake),
            lap=summary.lap,
        )
    worst = next((f for f in summary.findings if f.kind == TIME), None)
    if worst is None or worst.loss_s is None or worst.loss_s < min_loss_s:
        return None
    data: dict[str, object] = {"corner": worst.corner, "loss_s": worst.loss_s}
    if "corner_shape" in worst.data:
        data["corner_shape"] = worst.data["corner_shape"]
    if worst.cause:
        data["cause"] = worst.cause
    return EngineerEvent(
        type=LOSS_TYPE if worst.cause else LOSS_TIME_TYPE,
        priority=Priority.NORMAL,
        timestamp=time.time() if now is None else now,
        valid_for_s=ADVICE_VALID_S,
        dedupe_key=f"coach.lap.{summary.session_uid}.{summary.lap}",
        data=data,
        lap=summary.lap,
    )


def mistake_type(finding: CoachFinding) -> str:
    """coach.mistake.<cause> when the finding has the cause's figure, else .unknown."""
    keys = PROBLEM_KEYS.get(finding.cause or "")
    if keys is None or any(key not in finding.data for key in keys):
        return f"{MISTAKE_TYPE}.unknown"
    return f"{MISTAKE_TYPE}.{finding.cause}"


def mistake_data(finding: CoachFinding) -> dict[str, object]:
    """The data of the end-of-lap event: corner, the cause's figure, impact, cost, and
    how many later corners the mistake ran through ("0" to "4", 4 meaning 4 or more)."""
    data = finding.data
    event: dict[str, object] = {
        "corner": finding.corner,
        "impact_kph": data["impact_kph"],
        "impact_at": data["impact_at"],
        "cost_s": finding.loss_s,
        "through": str(min(len(data.get("through", ())), MAX_THROUGH)),  # type: ignore[arg-type]
    }
    if "corner_shape" in data:
        event["corner_shape"] = data["corner_shape"]
    for key in PROBLEM_KEYS.get(finding.cause or "", ()):
        if key in data:
            event[key] = data[key]
    return event


REFERENCE_DRIVER_TYPE = "coach.reference_driver"
REFERENCE_OWN_TYPE = "coach.reference_own"
REFERENCE_PROGRESSIVE_TYPE = "coach.reference_progressive"


def reference_key(summary: CoachSummary) -> tuple:
    """What identifies the reference: when it changes, the driver is told. The
    driver's own laps (best, fastest, ideal) count as one: they take turns lap after
    lap, and saying so every time would only be noise."""
    if summary.reference == "progressive":
        return (summary.session_uid, "progressive", summary.reference_driver)
    if summary.reference_is_player is not False or not summary.reference_driver:
        return (summary.session_uid, "own")
    return (summary.session_uid, summary.reference_driver, summary.reference_lap)


def reference_event(
    summary: CoachSummary,
    session_type: SessionType,
    *,
    speak_in_race: bool,
    now: float | None = None,
) -> EngineerEvent | None:
    """Who the driver is compared with, said when the reference changes."""
    racing = session_type is SessionType.RACE
    if summary.reference is None or (racing and not speak_in_race):
        return None
    if summary.reference == "progressive":
        event_type = REFERENCE_PROGRESSIVE_TYPE
        data: dict[str, object] = {
            "driver": summary.reference_driver or "?",
            "lap_time": _lap_time(summary.reference_lap_time_s),
        }
    elif summary.reference_driver and summary.reference_is_player is False:
        event_type = REFERENCE_DRIVER_TYPE
        data = {
            "driver": summary.reference_driver,
            "lap_time": _lap_time(summary.reference_lap_time_s),
        }
    else:
        event_type, data = REFERENCE_OWN_TYPE, {"reference": summary.reference}
    return EngineerEvent(
        type=event_type,
        priority=Priority.LOW if racing else Priority.NORMAL,
        timestamp=time.time() if now is None else now,
        valid_for_s=ADVICE_VALID_S,
        dedupe_key=f"coach.reference.{summary.session_uid}.{summary.lap}",
        data=data,
        lap=summary.lap,
    )


CORNER_REFERENCE_TYPE = "coach.reference_corner"


# Names the game gives a car whose driver it does not know: saying them means nothing.
NO_NAMES = frozenset({"utente", "player"})


def corner_reference_event(
    summary: CoachSummary,
    advice_event: EngineerEvent,
    *,
    racing: bool = False,
    now: float | None = None,
) -> EngineerEvent | None:
    """Whom the corner of the advice is measured against, said just before it, when it
    is another car (a reference made corner by corner changes car from one to the next).
    None for the driver's own lap, and when the advice is not about a corner."""
    if advice_event.type.startswith(f"{MISTAKE_TYPE}."):
        about = next((f for f in summary.findings if f.kind == MISTAKE), None)
    elif advice_event.type in (LOSS_TYPE, LOSS_TIME_TYPE):
        about = next((f for f in summary.findings if f.kind == TIME), None)
    else:
        return None
    if about is None or about.data.get("reference_is_player") is not False:
        return None
    driver = about.data.get("reference_driver")
    if not driver or str(driver).casefold() in NO_NAMES:
        return None
    return EngineerEvent(
        type=CORNER_REFERENCE_TYPE,
        # In a race the advice is enough: who it is measured against is extra talk.
        priority=Priority.LOW if racing else advice_event.priority,
        timestamp=time.time() if now is None else now,
        valid_for_s=ADVICE_VALID_S,
        dedupe_key=f"coach.with.{summary.session_uid}.{summary.lap}",
        data={
            "corner": about.corner,
            "driver": driver,
            "reference_lap": about.data["reference_lap"],
        },
        lap=summary.lap,
    )


def setup_event(
    summary: CoachSummary,
    told: set[tuple],
    session_type: SessionType,
    *,
    speak_in_race: bool,
    now: float | None = None,
) -> tuple[EngineerEvent, tuple] | None:
    """What to say about the settings, when the lap has no other advice: the effect of
    a change first, then the advice. Each is said once (``told`` has what was said:
    the caller adds the returned key to it). The key says what it was about, so a new
    change or new settings can be told again."""
    racing = session_type is SessionType.RACE
    if racing and not speak_in_race:
        return None
    effect = next((f for f in summary.findings if f.kind == SETUP_EFFECT), None)
    advice = next((f for f in summary.findings if f.kind == SETUP), None)
    priority = Priority.LOW if racing else Priority.NORMAL
    when = time.time() if now is None else now
    if effect is not None:
        key = (
            summary.session_uid,
            SETUP_EFFECT,
            effect.data["bias_before_pct"],
            effect.data["bias_after_pct"],
            effect.data["diff_before_pct"],
            effect.data["diff_after_pct"],
        )
        if key not in told:
            data = effect.data
            target = data["target"]
            event_data: dict[str, object] = {
                "setting": data["changed"],
                "laps_after": data["laps_after"],
            }
            verdict = str(data["verdict"]) if target is not None else "mixed"
            if target is not None:
                event_data.update(
                    figure=target,
                    before_m=data[f"{target}_before"],
                    after_m=data[f"{target}_after"],
                )
            return (
                EngineerEvent(
                    type=f"{SETUP_EFFECT_TYPE}.{verdict}",
                    priority=priority,
                    timestamp=when,
                    valid_for_s=ADVICE_VALID_S,
                    dedupe_key=f"coach.setup.{summary.session_uid}.{summary.lap}",
                    data=event_data,
                    lap=summary.lap,
                ),
                key,
            )
    if advice is not None and advice.cause is not None:
        key = (
            summary.session_uid,
            SETUP,
            advice.cause,
            advice.data["brake_bias_pct"],
            advice.data["diff_on_throttle_pct"],
        )
        suggested = advice.data.get("suggested_bias_pct", advice.data.get("suggested_diff_pct"))
        if key not in told and suggested is not None:
            return (
                EngineerEvent(
                    type=f"{SETUP_TYPE}.{advice.cause}",
                    priority=priority,
                    timestamp=when,
                    valid_for_s=ADVICE_VALID_S,
                    dedupe_key=f"coach.setup.{summary.session_uid}.{summary.lap}",
                    data={
                        "laps": advice.data["laps"],
                        "of": advice.data["of"],
                        "suggested": suggested,
                        "bias": advice.data["brake_bias_pct"],
                        "diff": advice.data["diff_on_throttle_pct"],
                    },
                    lap=summary.lap,
                ),
                key,
            )
    return None


def _lap_time(seconds: float | None) -> str:
    if not seconds:
        return "?"
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:04.1f}" if minutes else f"{rest:.1f}"
