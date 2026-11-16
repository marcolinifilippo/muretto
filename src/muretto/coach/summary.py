"""From a comparison to what the coach says: findings, the end-of-lap advice, and a
few lines for the language model. Numbers are computed here; words come from the
phrase catalog, or are written by the model from ``CoachSummary.text``."""

from __future__ import annotations

import time

from muretto.coach.compare import CAUSES, LapComparison, Loss
from muretto.core.types import CoachFinding, CoachSummary, EngineerEvent, Priority, SessionType

TIME = "time"
LOSS_TYPE = "coach.lap_loss"
LOSS_TIME_TYPE = "coach.lap_loss_time"
ADVICE_VALID_S = 30.0
MIN_FINDING_S = 0.05  # smaller losses are noise, not findings
MAX_FINDINGS = 8
MAX_TEXT_CHARS = 1600  # about 400 tokens

CAUSE_TEXT = {
    "brakes_early": "brakes early",
    "overshoots": "brakes late and arrives too fast",
    "slow_apex": "slow at the apex",
    "late_throttle": "late back on full throttle",
    "slow_exit": "slow exit",
    "line": "different line",
    "brakes_soft": "brakes with much less pressure",
    "lift": "lifts or brakes where the reference stays flat out",
}
REFERENCE_TEXT = {
    "chosen": "the reference lap chosen for this track",
    "ideal": "the driver's ideal lap of the session (best pass through each corner)",
    "best": "the driver's best lap of the session",
}
assert set(CAUSE_TEXT) == set(CAUSES)


def findings(comparison: LapComparison) -> tuple[CoachFinding, ...]:
    return tuple(
        CoachFinding(
            kind=TIME,
            corner=item.label,
            loss_s=round(item.loss_s, 3),
            cause=item.cause,
            data=_measures(item),
        )
        for item in comparison.items(MIN_FINDING_S)[:MAX_FINDINGS]
    )


def _measures(item: Loss) -> dict[str, float]:
    """Lap minus reference, for each measure both laps have; for a lift, where it is."""
    result = item.result
    if item.is_lift and result.lift is not None:
        return {"lift_at_m": result.lift.start_m, "lift_length_m": result.lift.length_m}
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


def summarize(comparison: LapComparison, *, now: float | None = None) -> CoachSummary:
    context = comparison.lap.context
    found = findings(comparison)
    return CoachSummary(
        timestamp=time.time() if now is None else now,
        session_uid=context.session_uid,
        lap=context.lap,
        track_name=context.track_name,
        reference=comparison.reference.kind,
        lap_delta_s=comparison.lap_delta_s,
        differences=comparison.differences,
        findings=found,
        text=_text(comparison, found),
    )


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
    if comparison.lap_delta_s is not None:
        head += f": {comparison.lap_delta_s:+.2f} s over the lap."
    else:
        head += " (lap seen only in part, so no lap time difference)."
    lines = [head]
    if comparison.differences:
        lines.append("Not alike in: " + ", ".join(comparison.differences) + ".")
    if found:
        lines.append("Time lost by corner, worst first (measures: this lap minus reference):")
        lines += [_finding_line(finding) for finding in found]
    else:
        lines.append("No corner loses more than 0.05 s.")
    gains = [
        r
        for r in comparison.corners
        if r.time_delta_s is not None and r.time_delta_s < -MIN_FINDING_S
    ]
    if gains:
        best = min(gains, key=lambda r: r.time_delta_s or 0.0)
        lines.append(
            f"Biggest gain: turn {best.corner.label}, {-(best.time_delta_s or 0.0):.2f} s."
        )
    text = "\n".join(lines)
    while len(text) > MAX_TEXT_CHARS and len(lines) > 2:
        lines.pop(-2 if gains else -1)
        text = "\n".join(lines)
    return text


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
    measures = f" ({', '.join(parts)})" if parts else ""
    return f"Turn {finding.corner}: loses {finding.loss_s:.2f} s, {cause}{measures}."


def advice(
    summary: CoachSummary,
    session_type: SessionType,
    *,
    speak_in_race: bool,
    min_loss_s: float,
    now: float | None = None,
) -> EngineerEvent | None:
    """The one thing to say at the end of the lap, or None."""
    racing = session_type is SessionType.RACE
    if racing and not speak_in_race:
        return None
    worst = next((f for f in summary.findings if f.kind == TIME), None)
    if worst is None or worst.loss_s is None or worst.loss_s < min_loss_s:
        return None
    data: dict[str, object] = {"corner": worst.corner, "loss_s": worst.loss_s}
    if worst.cause:
        data["cause"] = worst.cause
    return EngineerEvent(
        type=LOSS_TYPE if worst.cause else LOSS_TIME_TYPE,
        priority=Priority.LOW if racing else Priority.NORMAL,
        timestamp=time.time() if now is None else now,
        valid_for_s=ADVICE_VALID_S,
        dedupe_key=f"coach.lap.{summary.session_uid}.{summary.lap}",
        data=data,
        lap=summary.lap,
    )
