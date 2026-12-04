import re
from dataclasses import replace
from html import escape
from pathlib import Path

from muretto.report import charts, render
from muretto.report.analysis import lap_at, lap_points, neutralised_laps
from muretto.report.session import SessionData, load_session
from muretto.report.texts import TEXTS, format_delta, format_sector, format_time, text
from tests.report.sample import SC_LAPS, STOP_LAP, sample_session

SECTIONS_IT = (
    "Risultato",
    "Tempi sul giro",
    "Posizione giro per giro",
    "Tratti e degrado",
    "Settori: dove si perde tempo",
    "Strategia: fatta e suggerita",
    "Messaggi dell'ingegnere",
)


def test_the_report_has_every_section():
    page = render.render_report(sample_session())
    for heading in SECTIONS_IT:
        assert f"<h2>{escape(heading)}</h2>" in page
    assert page.count("<svg") == 4  # laps, positions, stints, sectors


def test_the_report_is_self_contained():
    page = render.render_report(sample_session())
    assert "<script" not in page
    assert not re.search(r"(?:src|href)\s*=\s*[\"']?(?:https?:)?//", page)
    assert "url(" not in page and "@import" not in page
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page


def test_the_report_shows_the_result():
    page = render.render_report(sample_session())
    assert "Monza · Gara" in page
    assert "P6" in page
    assert "partito 7º" in page
    assert "+1 posizioni" in page
    assert "Driver 1" in page  # fastest lap holder and classification
    assert "1:21.800" in page


def test_a_complete_session_has_no_partial_banner():
    assert "Report parziale" not in render.render_report(sample_session())


def test_a_partial_session_says_so():
    page = render.render_report(sample_session(partial=True))
    assert "Report parziale" in page
    assert '<div class="banner">' in page


def test_text_from_the_recording_is_escaped():
    page = render.render_report(sample_session())
    assert "Box this lap <b>now</b>." not in page
    assert "Box this lap &lt;b&gt;now&lt;/b&gt;." in page


def test_driver_names_are_escaped():
    data = sample_session()
    laps = tuple({**row, "driver": "<img src=x>"} if row["car"] == 0 else row for row in data.laps)
    meta = {
        **data.meta,
        "standings": [{**s, "driver_name": "<i>X</i>"} for s in data.meta["standings"]],
    }
    page = render.render_report(replace(data, laps=laps, meta=meta))
    assert "<i>X</i>" not in page
    assert "&lt;i&gt;X&lt;/i&gt;" in page


def test_stops_and_suggestions_are_compared():
    page = render.render_report(sample_session())
    strategy = page.split("<h2>Strategia")[1].split("<h2>")[0]
    assert f"<td>{STOP_LAP}</td>" in strategy
    assert "come da piano" in strategy
    assert "pit.window_open" in strategy
    assert "<td>14</td>" in strategy  # the planned lap


def test_without_suggestions_the_report_says_so():
    page = render.render_report(sample_session(suggestions=False))
    assert "non è disponibile" in page
    assert "nessun piano registrato" in page


def test_without_radio_the_report_says_so():
    page = render.render_report(sample_session(radio=False))
    assert "Nessun messaggio registrato" in page


def test_the_radio_history_has_time_and_lap():
    radio = render.render_report(sample_session()).split("<h2>Messaggi dell")[1]
    assert "15:00" in radio  # 900 s after the start
    assert "2 messaggi pronunciati su 2 eventi generati" in radio
    assert "alta" in radio


def test_safety_car_laps_are_shaded():
    data = sample_session()
    assert neutralised_laps(data) == SC_LAPS
    assert 'class="sc-band"' in render.render_report(data)


def test_english_is_available():
    page = render.render_report(sample_session(), lang="en")
    assert '<html lang="en">' in page
    assert "<h2>Lap times</h2>" in page
    assert "Risultato" not in page


def test_an_unknown_language_falls_back_to_italian():
    assert "<h2>Risultato</h2>" in render.render_report(sample_session(), lang="xx")


def test_an_empty_session_still_renders():
    data = SessionData(path=Path("x"), meta={"status": "partial", "format_version": 1})
    page = render.render_report(data)
    assert "Report parziale" in page
    assert page.count("Dati insufficienti") >= 4
    assert "<svg" not in page


def test_charts_with_too_little_data_are_empty():
    assert charts.lap_time_chart([], [], "x") == ""
    assert charts.position_chart({}, None, "x") == ""
    assert charts.position_chart({1: [(1, 1)]}, 1, "x") == ""
    assert charts.stint_chart([], lambda c: c or "", "x") == ""
    assert charts.sector_loss_chart([(1, (0, 0, 0))], "x") == ""


def test_lap_chart_survives_a_slow_lap_off_the_scale():
    points = lap_points(sample_session())
    assert 'class="off pit"' in charts.lap_time_chart(points, SC_LAPS, "x")


def test_every_english_text_exists_in_italian():
    assert set(TEXTS["en"]) <= set(TEXTS["it"])
    assert set(TEXTS["it"]) <= set(TEXTS["en"])


def test_text_formatting_helpers():
    assert text("it", "unknown") == "n.d."
    assert text("xx", "unknown") == "n.d."
    assert format_time(82_345) == "1:22.345"
    assert format_time(None) is None
    assert format_delta(345) == "+0.345 s"
    assert format_sector(27_009) == "27.009"
    assert format_sector(None) is None


def test_lap_at_follows_the_laps_clock():
    data = sample_session()
    assert lap_at(data, None) is None
    assert lap_at(data, 0) == 1
    assert lap_at(data, data.laps[0]["timestamp"] + 1) == 2
    assert lap_at(data, 10**12) == 31
    assert lap_at(SessionData(path=Path("x"), meta={}), 5.0) is None


def test_write_report_saves_a_file_that_opens_alone(tmp_path):
    folder = tmp_path / "s"
    folder.mkdir()
    data = replace(sample_session(), path=folder)
    path = render.write_report(data)
    assert path == folder / "report.html"
    assert path.read_text(encoding="utf-8").startswith("<!doctype html>")


def test_the_report_of_a_real_recorded_folder(tmp_path):
    (tmp_path / "meta.json").write_text('{"format_version": 1, "status": "partial"}')
    page = render.render_report(load_session(tmp_path))
    assert "Report parziale" in page


def test_a_sector_comparison_on_few_laps_carries_a_warning():
    data = sample_session()
    few = replace(data, laps=tuple(r for r in data.laps if r["lap"] in (2, 3, 4)))
    assert "poco affidabile" in render.render_report(few)
    assert "poco affidabile" not in render.render_report(data)


def test_the_report_shows_the_debrief_said_on_the_radio():
    data = sample_session()
    said = {
        "type": "debrief.session",
        "priority": "LOW",
        "timestamp": 1.0,
        "lap": 27,
        "data": {"text": "Hai chiuso in posizione 6. <b>Una sosta.</b>"},
    }
    page = render.render_report(replace(data, engineer_events=(*data.engineer_events, said)))
    assert "Il resoconto dell&#x27;ingegnere" in page
    assert "Hai chiuso in posizione 6. &lt;b&gt;Una sosta.&lt;/b&gt;" in page
    assert "Il resoconto" not in render.render_report(data)  # no debrief, no heading
