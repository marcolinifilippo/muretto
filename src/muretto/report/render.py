"""Builds the report: one HTML file with its own CSS and SVG charts, no internet needed.

``render_report`` returns the page as text, ``write_report`` saves it. Every value that
comes from the game or from a recording (names, radio text) is escaped before it goes in.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from html import escape
from pathlib import Path

from muretto.report import analysis, charts, pitcompare
from muretto.report.session import SessionData
from muretto.report.texts import TEXTS, format_delta, format_sector, format_time, text

REPORT_FILE = "report.html"
FEW_CLEAN_LAPS = 5  # below this many clean laps a sector comparison says little

_CSS = """
:root{--bg:#fff;--fg:#1c2128;--muted:#59636e;--grid:#d8dee4;--card:#f6f8fa;--edge:#8c959f;
--accent:#0b6bcb;--sc:#ffe08a;--warn:#fff4ce;--warn-fg:#5c4400;
--soft:#ef5350;--medium:#f6c343;--hard:#e6e8eb;--intermediate:#4caf50;--wet:#5b9cff;--unknown:#b0b5bc;
--s1:#4c9be8;--s2:#f0a030;--s3:#8e6bd9}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0d1117;--fg:#e6edf3;
--muted:#9aa4af;--grid:#30363d;--card:#161b22;--edge:#6e7781;--accent:#58a6ff;--sc:#5c4a00;
--warn:#3d2f00;--warn-fg:#ffd866}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:760px;margin:0 auto;padding:16px}
h1{font-size:1.5rem;margin:.2em 0 0}h2{font-size:1.2rem;margin:2em 0 .4em}
h3{font-size:1rem;margin:1.2em 0 .3em}
.sub{color:var(--muted);margin:0 0 1em}.note{color:var(--muted);font-size:.9rem}
.banner{background:var(--warn);color:var(--warn-fg);padding:.6em .9em;border-radius:8px;
margin:.8em 0}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:1em 0}
.card{background:var(--card);border-radius:10px;padding:.7em .9em}
.card .label{color:var(--muted);font-size:.85rem}.card .value{font-size:1.5rem;font-weight:650}
.card .extra{color:var(--muted);font-size:.85rem}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:.92rem;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:.35em .6em;border-bottom:1px solid var(--grid);white-space:nowrap}
td.wrap{white-space:normal}th{color:var(--muted);font-weight:600}
tr.me td{font-weight:650;background:var(--card)}
.chip{display:inline-block;min-width:1.4em;padding:0 .4em;border-radius:4px;text-align:center;
color:#111;background:var(--c);border:1px solid var(--edge);font-size:.85rem;font-weight:600}
.legend{display:flex;flex-wrap:wrap;gap:.3em 1em;color:var(--muted);font-size:.85rem;margin:.3em 0}
.sw{display:inline-block;width:.9em;height:.9em;border-radius:50%;border:1.5px solid var(--muted);
vertical-align:-.1em;margin-right:.3em}.sw.band{border-radius:2px;border:0;background:var(--sc)}
.sw.pit{border-style:dashed}
.bar{display:inline-block;height:.7em;border-radius:3px;background:var(--accent);vertical-align:middle}
.chart{display:block;width:100%;height:auto}
.grid{stroke:var(--grid)}.axis{stroke:var(--muted)}.tick{fill:var(--muted);font-size:12px}
.line{fill:none;stroke:var(--accent);stroke-width:1.5}
.dot,.stint{fill:var(--c);stroke:var(--edge);stroke-width:1}
.hollow{fill:none;stroke:var(--muted);stroke-width:1.5}.hollow.pit{stroke-dasharray:2 2}
.off{fill:var(--muted)}.sc-band{fill:var(--sc);opacity:.6}
.other{fill:none;stroke:var(--edge);stroke-width:1;opacity:.55}.me{fill:none;stroke:var(--accent);stroke-width:2.5}
.me-dot{fill:var(--accent)}.stint-label{font-size:14px;font-weight:650;fill:#111}
.sec.s1{fill:var(--s1)}.sec.s2{fill:var(--s2)}.sec.s3{fill:var(--s3)}
.c-soft{--c:var(--soft)}.c-medium{--c:var(--medium)}.c-hard{--c:var(--hard)}
.c-intermediate{--c:var(--intermediate)}.c-wet{--c:var(--wet)}.c-unknown{--c:var(--unknown)}
details{margin:.5em 0}summary{cursor:pointer;color:var(--accent)}
footer{color:var(--muted);font-size:.85rem;margin:2.5em 0 1em}
"""


def render_report(data: SessionData, lang: str = "it") -> str:
    def t(key: str, **values: object) -> str:
        return text(lang, key, **values)

    summary = analysis.summarise(data)
    kind = summary.session_type or "unknown"
    kind_label = t(f"session_{kind}") if f"session_{kind}" in _known(lang) else t("session_unknown")
    heading = " · ".join(part for part in (summary.track, kind_label) if part)
    started = data.meta.get("started_at")
    when = _format_date(started, t("date_format"))

    body = [
        f"<h1>{escape(heading)}</h1>",
        f'<p class="sub">{escape(t("title"))}'
        + (f" · {escape(when)}" if when else "")
        + (f" · {escape(summary.player_name)}" if summary.player_name else "")
        + "</p>",
    ]
    if summary.partial:
        body.append(f'<div class="banner">{escape(t("partial_banner"))}</div>')
    if data.skipped_lines:
        body.append(
            f'<div class="banner">{escape(t("skipped_banner", n=data.skipped_lines))}</div>'
        )
    body += [
        _summary_section(data, summary, t),
        _laps_section(data, t),
        _positions_section(data, t),
        _stints_section(data, t),
        _sectors_section(data, t),
        _strategy_section(data, t),
        _radio_section(data, t),
        f"<footer>{escape(t('footer'))}</footer>",
    ]
    title = f"{heading} - {t('title')}" if heading else t("title")
    return (
        "<!doctype html>\n"
        f'<html lang="{escape(lang)}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        f"<title>{escape(title)}</title><style>{_CSS}</style></head>"
        f"<body><main>{''.join(body)}</main></body></html>\n"
    )


def write_report(data: SessionData, target: Path | str | None = None, lang: str = "it") -> Path:
    """Save the report next to the session's files, or at ``target``."""
    path = Path(target) if target is not None else data.path / REPORT_FILE
    path.write_text(render_report(data, lang), encoding="utf-8", newline="\n")
    return path


# ------------------------------------------------------------------ helpers


def _known(lang: str) -> set[str]:
    return set(TEXTS["it"]) | set(TEXTS.get(lang, {}))


def _format_date(timestamp: object, pattern: str) -> str | None:
    if not isinstance(timestamp, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(timestamp).strftime(pattern)
    except (OverflowError, OSError, ValueError):
        return None


def _na(value: object, t, formatted: str | None = None) -> str:
    """Escaped text for a value, or the "not available" text when it is missing."""
    if value is None:
        return escape(t("unknown"))
    return escape(formatted if formatted is not None else str(value))


def _table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    row_classes: Sequence[str] | None = None,
    wrap: Sequence[int] = (),
) -> str:
    """Cells are HTML, already escaped. Columns in ``wrap`` may break over several lines."""
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    lines = []
    for index, row in enumerate(rows):
        css = f' class="{row_classes[index]}"' if row_classes and row_classes[index] else ""
        cells = "".join(
            f'<td class="wrap">{cell}</td>' if column in wrap else f"<td>{cell}</td>"
            for column, cell in enumerate(row)
        )
        lines.append(f"<tr{css}>{cells}</tr>")
    body = "".join(lines)
    return (
        f'<div class="scroll"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def _chip(compound: str | None, t) -> str:
    if not compound:
        return escape(t("unknown"))
    label = t(f"compound_{compound}") if f"compound_{compound}" in _known("it") else compound
    return (
        f'<span class="chip {charts.compound_class(compound)}" title="{escape(label)}">'
        f"{escape(compound[0].upper())}</span> {escape(label)}"
    )


def _compound_name(t):
    def name(compound: str | None) -> str:
        if not compound:
            return t("unknown")
        key = f"compound_{compound}"
        return t(key) if key in _known("it") else compound

    return name


def _section(title: str, *parts: str) -> str:
    return f"<section><h2>{escape(title)}</h2>{''.join(parts)}</section>"


def debrief_text(data: SessionData) -> str | None:
    """The engineer's debrief of the session, as it was said on the radio (the last one)."""
    found = None
    for event in data.engineer_events:
        payload = event.get("data")
        if event.get("type") == "debrief.session" and isinstance(payload, dict):
            text = payload.get("text")
            if isinstance(text, str) and text.strip():
                found = text.strip()
    return found


def _no_data(t) -> str:
    return f'<p class="note">{escape(t("no_data"))}</p>'


# ------------------------------------------------------------------ sections


def _summary_section(data: SessionData, s: analysis.Summary, t) -> str:
    def card(label: str, value: str, extra: str = "") -> str:
        more = f'<div class="extra">{extra}</div>' if extra else ""
        return (
            f'<div class="card"><div class="label">{escape(label)}</div>'
            f'<div class="value">{value}</div>{more}</div>'
        )

    position = f"P{s.final_position}" if s.final_position is not None else escape(t("unknown"))
    extras = []
    if s.grid_position is not None:
        extras.append(escape(t("stat_from_grid", grid=s.grid_position)))
    if s.positions_gained:
        extras.append(escape(t("stat_gained", n=s.positions_gained)))
    laps = f"{s.laps_completed}/{s.total_laps}" if s.total_laps else str(s.laps_completed)
    fastest = format_time(s.fastest_lap_ms)
    penalty_extra = escape(t("stat_penalty_events", n=s.penalty_events)) if s.penalty_events else ""
    cards = [
        card(t("stat_position"), position, " · ".join(extras)),
        card(t("stat_laps"), escape(laps)),
        card(t("stat_best_lap"), _na(s.best_lap_ms, t, format_time(s.best_lap_ms))),
        card(
            t("stat_fastest"),
            _na(fastest, t),
            escape(s.fastest_lap_driver) if s.fastest_lap_driver else "",
        ),
        card(t("stat_stops"), _na(s.pit_stops, t)),
        card(
            t("stat_penalties"),
            _na(s.penalties_s, t, f"{s.penalties_s} s" if s.penalties_s is not None else None),
            penalty_extra,
        ),
        card(t("stat_collisions"), str(s.collisions)),
    ]
    parts = [f'<div class="cards">{"".join(cards)}</div>']
    said = debrief_text(data)
    if said:
        parts.append(f'<h3>{escape(t("debrief"))}</h3><p class="debrief">{escape(said)}</p>')
    standings = analysis.classification(data)
    if standings:
        rows, classes = [], []
        for entry in standings:
            rows.append(
                [
                    _na(entry.position, t),
                    _na(entry.driver, t),
                    _na(entry.team, t),
                    _na(entry.grid_position or None, t),
                    _na(entry.best_lap_ms, t, format_time(entry.best_lap_ms)),
                    _na(entry.pit_stops, t),
                    _na(entry.result_status, t),
                ]
            )
            classes.append("me" if entry.is_player else "")
        parts.append(f"<h3>{escape(t('classification'))}</h3>")
        parts.append(
            _table(
                [
                    t(k)
                    for k in (
                        "col_pos",
                        "col_driver",
                        "col_team",
                        "col_grid",
                        "col_best",
                        "col_stops",
                        "col_status",
                    )
                ],
                rows,
                classes,
            )
        )
        parts.append(f'<p class="note">{escape(t("classification_note"))}</p>')
    return _section(t("h_summary"), *parts)


def _legend(points: Sequence[analysis.LapPoint], neutralised: Sequence[int], t) -> str:
    items = []
    used = sorted({p.compound_visual for p in points if p.compound_visual})
    for compound in used:
        items.append(f"<span>{_chip(compound, t)}</span>")
    items.append(f'<span><span class="sw pit"></span>{escape(t("legend_pit"))}</span>')
    items.append(f'<span><span class="sw"></span>{escape(t("legend_slow"))}</span>')
    if neutralised:
        items.append(f'<span><span class="sw band"></span>{escape(t("legend_sc"))}</span>')
    return f'<div class="legend">{"".join(items)}</div>'


def _laps_section(data: SessionData, t) -> str:
    points = analysis.lap_points(data)
    neutralised = analysis.neutralised_laps(data)
    chart = charts.lap_time_chart(points, neutralised, t("alt_laps"))
    if not chart:
        return _section(t("h_laps"), _no_data(t))
    rows = []
    for p in points:
        notes = []
        if p.pit:
            notes.append(t("note_pit"))
        if p.safety_car == "full":
            notes.append(t("note_sc"))
        elif p.safety_car == "virtual":
            notes.append(t("note_vsc"))
        rows.append(
            [
                str(p.lap),
                _na(p.lap_time_ms, t, format_time(p.lap_time_ms)),
                str(p.position) if p.position is not None else escape(t("unknown")),
                _chip(p.compound_visual, t),
                escape(", ".join(notes)),
            ]
        )
    table = _table(
        [t(k) for k in ("col_lap", "col_time", "col_pos", "col_tyre", "col_notes")], rows
    )
    return _section(
        t("h_laps"),
        f'<p class="note">{escape(t("laps_intro"))}</p>',
        chart,
        _legend(points, neutralised, t),
        f"<details><summary>{escape(t('lap_table'))}</summary>{table}</details>",
    )


def _positions_section(data: SessionData, t) -> str:
    chart = charts.position_chart(
        analysis.position_history(data), data.player_index, t("alt_positions")
    )
    if not chart:
        return _section(t("h_positions"), _no_data(t))
    return _section(t("h_positions"), f'<p class="note">{escape(t("positions_intro"))}</p>', chart)


def _stints_section(data: SessionData, t) -> str:
    stints = analysis.stint_reports(data)
    chart = charts.stint_chart(stints, _compound_name(t), t("alt_stints"))
    if not stints:
        return _section(t("h_stints"), _no_data(t))
    rows = []
    for number, st in enumerate(stints, start=1):
        wear = (
            f"{st.wear_start_pct:.0f} → {st.wear_end_pct:.0f} %"
            if st.wear_start_pct is not None and st.wear_end_pct is not None
            else None
        )
        rows.append(
            [
                str(number),
                _chip(st.compound_visual, t),
                f"{st.laps} ({st.start_lap}-{st.end_lap})",
                _na(st.best_lap_ms, t, format_time(st.best_lap_ms)),
                _na(st.average_lap_ms, t, format_time(st.average_lap_ms)),
                _na(wear, t),
                _na(st.wear_per_lap_pct, t, t("unit_pct_lap", v=st.wear_per_lap_pct or 0)),
                _na(st.pace_trend_ms_per_lap, t, t("unit_ms_lap", v=st.pace_trend_ms_per_lap or 0)),
            ]
        )
    table = _table(
        [
            t(k)
            for k in (
                "col_stint",
                "col_compound",
                "col_laps",
                "col_best",
                "col_avg",
                "col_wear",
                "col_wear_lap",
                "col_trend",
            )
        ],
        rows,
    )
    return _section(t("h_stints"), f'<p class="note">{escape(t("stints_intro"))}</p>', chart, table)


def _sectors_section(data: SessionData, t) -> str:
    reports = analysis.sector_reports(data)
    if not reports:
        return _section(t("h_sectors"), _no_data(t))
    widest = max(r.average_loss_ms for r in reports) or 1.0
    rows = []
    for r in reports:
        width = round(r.average_loss_ms / widest * 100)
        rows.append(
            [
                escape(t("sector_n", n=r.sector)),
                escape(format_sector(r.best_ms) or ""),
                f'<span class="bar" style="width:{max(width, 2)}px"></span> '
                f"{escape(format_delta(r.average_loss_ms) or '')}",
                escape(format_delta(r.total_loss_ms) or ""),
                escape(t("worst_fmt", lap=r.worst_lap, loss=format_delta(r.worst_loss_ms))),
            ]
        )
    table = _table(
        [t(k) for k in ("col_sector", "col_ref", "col_avg_loss", "col_total_loss", "col_worst")],
        rows,
    )
    chart = charts.sector_loss_chart(analysis.sector_loss_by_lap(data), t("alt_sectors"))
    parts = [f'<p class="note">{escape(t("sectors_intro"))}</p>']
    if reports[0].laps < FEW_CLEAN_LAPS:
        parts.append(f'<div class="banner">{escape(t("few_laps_note", n=reports[0].laps))}</div>')
    parts.append(table)
    if chart:
        legend = "".join(
            f'<span><span class="sw" style="background:var(--s{n});border:0"></span>'
            f"{escape(t('sector_n', n=n))}</span>"
            for n in (1, 2, 3)
        )
        parts += [
            f"<h3>{escape(t('sector_by_lap'))}</h3>",
            chart,
            f'<div class="legend">{legend}</div>',
        ]
    return _section(t("h_sectors"), *parts)


def _strategy_section(data: SessionData, t) -> str:
    comparison = pitcompare.compare_pits(data)
    parts = [f"<h3>{escape(t('strategy_done'))}</h3>"]
    if not data.player_laps:
        return _section(t("h_strategy"), _no_data(t))
    if comparison.stops:
        rows = []
        for stop in comparison.stops:
            verdict = t(f"plan_{stop.plan}", n=abs(stop.offset_laps or 0))
            if stop.under_safety_car:
                verdict += f" · {t('under_sc')}"
            rows.append(
                [
                    str(stop.lap),
                    f"{_chip(stop.from_compound, t)} → {_chip(stop.to_compound, t)}",
                    escape(verdict),
                ]
            )
        parts.append(_table([t(k) for k in ("col_stop_lap", "col_change", "col_plan")], rows))
    else:
        parts.append(f'<p class="note">{escape(t("no_stops"))}</p>')
    parts.append(f"<h3>{escape(t('strategy_suggested'))}</h3>")
    if comparison.has_suggestions:
        rows = []
        for s in comparison.suggestions:
            rows.append(
                [
                    _na(s.lap, t),
                    escape(s.type),
                    _na(" / ".join(map(str, s.planned_laps)) or None, t),
                    " ".join(_chip(c, t) for c in s.compounds) or escape(t("unknown")),
                ]
            )
        parts.append(
            _table(
                [t(k) for k in ("col_said_at", "col_event", "col_planned_lap", "col_compound")],
                rows,
            )
        )
    else:
        parts.append(f'<p class="note">{escape(t("no_suggestions"))}</p>')
    return _section(t("h_strategy"), *parts)


def _clock(seconds: float | None) -> str | None:
    if seconds is None or seconds < 0:
        return None
    minutes, rest = divmod(int(seconds), 60)
    return f"{minutes}:{rest:02d}"


def _radio_section(data: SessionData, t) -> str:
    if not data.radio:
        return _section(t("h_radio"), f'<p class="note">{escape(t("no_radio"))}</p>')
    started = data.meta.get("started_at")
    rows = []
    for message in data.radio:
        moment = message.get("timestamp")
        elapsed = (
            moment - started
            if isinstance(moment, (int, float)) and isinstance(started, (int, float))
            else None
        )
        lap = analysis.lap_at(data, moment)
        priority = str(message.get("priority") or "")
        key = f"prio_{priority}"
        rows.append(
            [
                _na(_clock(elapsed), t),
                _na(lap, t),
                escape(message.get("text") or ""),
                escape(t(key) if key in _known("it") else priority),
            ]
        )
    # The message text is the only long cell: let it wrap instead of stretching the table.
    table = _table(
        [t(k) for k in ("col_when", "col_lap", "col_message", "col_priority")], rows, wrap=(2,)
    )
    count = t("radio_count", spoken=len(data.radio), events=len(data.engineer_events))
    return _section(t("h_radio"), f'<p class="note">{escape(count)}</p>', table)
