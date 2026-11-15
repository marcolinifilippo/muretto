"""Charts as inline SVG strings. No scripts and no libraries: they work in a single HTML file.

Every chart is drawn in a fixed ``viewBox`` and scales to the width of the page, so it
reads on a phone. Colours come from CSS classes defined by the page (``render.py``), which
keeps light and dark themes in one place. A chart with too little data returns ``""``.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Mapping, Sequence
from html import escape

from muretto.report.analysis import LapPoint, StintReport
from muretto.report.texts import format_time

WIDTH = 480
MARGIN_LEFT = 64
MARGIN_RIGHT = 12
MARGIN_TOP = 12
MARGIN_BOTTOM = 28


class _Scale:
    """Maps a value in ``[lo, hi]`` onto the pixels ``[start, end]``."""

    def __init__(self, lo: float, hi: float, start: float, end: float) -> None:
        self.lo, self.hi, self.start, self.end = lo, hi, start, end

    def __call__(self, value: float) -> float:
        if self.hi == self.lo:
            return (self.start + self.end) / 2
        return self.start + (value - self.lo) / (self.hi - self.lo) * (self.end - self.start)


def _svg(height: int, label: str, body: str) -> str:
    return (
        f'<svg viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(label)}" '
        f'class="chart">{body}</svg>'
    )


def _grid_line(y: float) -> str:
    return (
        f'<line class="grid" x1="{MARGIN_LEFT}" x2="{WIDTH - MARGIN_RIGHT}" '
        f'y1="{y:.1f}" y2="{y:.1f}"/>'
    )


def _y_tick(y: float, label: str) -> str:
    return (
        f'<text class="tick" x="{MARGIN_LEFT - 6}" y="{y + 4:.1f}" text-anchor="end">{label}</text>'
    )


def _x_axis(x: _Scale, first: int, last: int, y: float) -> str:
    step = max(1, round((last - first) / 8))
    parts = [
        f'<line class="axis" x1="{MARGIN_LEFT}" x2="{WIDTH - MARGIN_RIGHT}" y1="{y}" y2="{y}"/>'
    ]
    for lap in range(first, last + 1, step):
        parts.append(
            f'<text class="tick" x="{x(lap):.1f}" y="{y + 16}" text-anchor="middle">{lap}</text>'
        )
    return "".join(parts)


def _runs(laps: Sequence[int]) -> list[tuple[int, int]]:
    """Group consecutive lap numbers: [3, 4, 5, 9] gives [(3, 5), (9, 9)]."""
    runs: list[tuple[int, int]] = []
    for lap in sorted(set(laps)):
        if runs and lap == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], lap)
        else:
            runs.append((lap, lap))
    return runs


def _bands(x: _Scale, neutralised: Sequence[int], top: float, bottom: float) -> str:
    return "".join(
        f'<rect class="sc-band" x="{x(a - 0.5):.1f}" y="{top}" '
        f'width="{x(b + 0.5) - x(a - 0.5):.1f}" height="{bottom - top}"/>'
        for a, b in _runs(neutralised)
    )


def compound_class(compound: str | None) -> str:
    return f"c-{compound}" if compound else "c-unknown"


# ------------------------------------------------------------------ lap times


def lap_time_chart(
    points: Sequence[LapPoint], neutralised: Sequence[int], label: str, height: int = 240
) -> str:
    timed = [p for p in points if p.lap_time_ms is not None]
    if len(timed) < 2:
        return ""
    clean = [p.lap_time_ms for p in timed if p.clean]
    basis = clean or [p.lap_time_ms for p in timed]
    lo, hi = min(basis), max(basis)  # type: ignore[type-var]
    pad = max((hi - lo) * 0.08, 150)  # type: ignore[operator]
    y_lo, y_hi = lo - pad, hi + pad  # type: ignore[operator]
    top, bottom = MARGIN_TOP, height - MARGIN_BOTTOM
    first, last = timed[0].lap, timed[-1].lap
    x = _Scale(first - 0.5, last + 0.5, MARGIN_LEFT, WIDTH - MARGIN_RIGHT)
    y = _Scale(y_lo, y_hi, bottom, top)  # faster laps lower on the page

    parts = [_bands(x, neutralised, top, bottom)]
    for index in range(5):
        value = y_lo + (y_hi - y_lo) * index / 4
        parts.append(_grid_line(y(value)) + _y_tick(y(value), format_time(value) or ""))
    parts.append(_x_axis(x, first, last, bottom))
    line = " ".join(f"{x(p.lap):.1f},{y(p.lap_time_ms):.1f}" for p in timed if p.clean)  # type: ignore[arg-type]
    if line:
        parts.append(f'<polyline class="line" points="{line}"/>')
    for p in timed:
        value = p.lap_time_ms  # type: ignore[assignment]
        cx = x(p.lap)
        pit = " pit" if p.pit else ""
        title = f"<title>{escape(f'{p.lap}: {format_time(value)}')}</title>"
        if p.clean:
            parts.append(
                f'<circle class="dot {compound_class(p.compound_visual)}" cx="{cx:.1f}" '
                f'cy="{y(value):.1f}" r="3.5">{title}</circle>'
            )
        elif value > y_hi:  # off the scale: pinned to the top edge
            parts.append(
                f'<path class="off{pit}" d="M{cx - 4:.1f},{top + 7} L{cx + 4:.1f},{top + 7} '
                f'L{cx:.1f},{top}Z">{title}</path>'
            )
        else:
            parts.append(
                f'<circle class="hollow{pit}" cx="{cx:.1f}" cy="{y(max(value, y_lo)):.1f}" '
                f'r="3.5">{title}</circle>'
            )
    return _svg(height, label, "".join(parts))


# ------------------------------------------------------------------ positions


def position_chart(
    history: Mapping[int, Sequence[tuple[int, int]]],
    player_index: int | None,
    label: str,
    height: int = 260,
) -> str:
    if max((len(points) for points in history.values()), default=0) < 2:
        return ""
    laps = [lap for points in history.values() for lap, _ in points]
    cars = max(position for points in history.values() for _, position in points)
    first, last = min(laps), max(laps)
    top, bottom = MARGIN_TOP, height - MARGIN_BOTTOM
    x = _Scale(first, last, MARGIN_LEFT, WIDTH - MARGIN_RIGHT)
    y = _Scale(1, max(cars, 2), top, bottom)  # first place at the top

    parts = []
    for position in sorted({1, *range(5, cars + 1, 5), cars}):
        parts.append(_grid_line(y(position)) + _y_tick(y(position), str(position)))
    parts.append(_x_axis(x, first, last, bottom))

    def polyline(points: Sequence[tuple[int, int]], css: str) -> str:
        coords = " ".join(f"{x(lap):.1f},{y(pos):.1f}" for lap, pos in points)
        return f'<polyline class="{css}" points="{coords}"/>'

    for car, points in history.items():
        if car != player_index and len(points) >= 2:
            parts.append(polyline(points, "other"))
    mine = history.get(player_index) if player_index is not None else None
    if mine:
        if len(mine) >= 2:
            parts.append(polyline(mine, "me"))
        lap, position = mine[-1]
        parts.append(f'<circle class="me-dot" cx="{x(lap):.1f}" cy="{y(position):.1f}" r="4"/>')
    return _svg(height, label, "".join(parts))


# --------------------------------------------------------------------- stints


def stint_chart(
    stints: Sequence[StintReport], names: Callable[[str | None], str], label: str
) -> str:
    if not stints:
        return ""
    first, last = stints[0].start_lap, stints[-1].end_lap
    height, bar_top, bar_height = 76, 10, 34
    x = _Scale(first - 0.5, last + 0.5, MARGIN_LEFT, WIDTH - MARGIN_RIGHT)
    parts = []
    for stint in stints:
        left, right = x(stint.start_lap - 0.5), x(stint.end_lap + 0.5)
        letter = (stint.compound_visual or "?")[0].upper()
        title = f"{names(stint.compound_visual)}: {stint.start_lap}-{stint.end_lap}"
        parts.append(
            f'<rect class="stint {compound_class(stint.compound_visual)}" x="{left + 1:.1f}" '
            f'y="{bar_top}" width="{max(right - left - 2, 1):.1f}" height="{bar_height}" rx="4">'
            f"<title>{escape(title)}</title></rect>"
        )
        if right - left > 38:
            parts.append(
                f'<text class="stint-label" x="{(left + right) / 2:.1f}" y="{bar_top + 22}" '
                f'text-anchor="middle">{escape(letter)} {stint.laps}</text>'
            )
    parts.append(_x_axis(x, first, last, bar_top + bar_height + 10))
    return _svg(height, label, "".join(parts))


# -------------------------------------------------------------------- sectors


def sector_loss_chart(
    losses: Sequence[tuple[int, tuple[int, int, int]]], label: str, height: int = 200
) -> str:
    if len(losses) < 2 or not any(sum(parts) for _, parts in losses):
        return ""
    totals = [sum(parts) for _, parts in losses]
    top, bottom = MARGIN_TOP, height - MARGIN_BOTTOM
    # One bad lap must not flatten the rest: the scale stops at the 90th percentile.
    cap = max(totals) if len(totals) < 5 else max(statistics.quantiles(totals, n=10)[-1], 1)
    first, last = losses[0][0], losses[-1][0]
    x = _Scale(first - 0.5, last + 0.5, MARGIN_LEFT, WIDTH - MARGIN_RIGHT)
    y = _Scale(0, cap, bottom, top)
    bar = max((WIDTH - MARGIN_LEFT - MARGIN_RIGHT) / (last - first + 1) - 2, 2)
    parts = []
    for index in range(3):
        value = cap * index / 2
        parts.append(_grid_line(y(value)) + _y_tick(y(value), f"{value / 1000:.1f} s"))
    for lap, sectors in losses:
        base = 0.0
        for number, loss in enumerate(sectors, start=1):
            if loss <= 0:
                continue
            top_value = min(base + loss, cap)
            if top_value > base:
                parts.append(
                    f'<rect class="sec s{number}" x="{x(lap) - bar / 2:.1f}" '
                    f'y="{y(top_value):.1f}" width="{bar:.1f}" '
                    f'height="{y(base) - y(top_value):.1f}">'
                    f"<title>{lap}: S{number} +{loss / 1000:.3f} s</title></rect>"
                )
            base += loss
    parts.append(_x_axis(x, first, last, bottom))
    return _svg(height, label, "".join(parts))
