"""The driver's history (area 14), on made-up laps of the sample circuit."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from muretto.coach.analysis import track_map
from muretto.coach.library import LapLibrary
from muretto.core.catalog import Catalog
from muretto.core.testing import sample_lap_trace, sample_race_state
from muretto.engineer import talk
from muretto.engineer.losses import CornerLoss
from muretto.progress import analyse, extract, index, tools, view

TRACK = "sample-circuit"


def lap(number: int, uid: int, *, slow: bool = False):
    trace = sample_lap_trace(lap=number, min_speed_kph=110.0 if slow else 120.0)
    return replace(trace, context=replace(trace.context, session_uid=uid))


def write(tmp_path: Path, sessions: dict[int, list[bool]]) -> index.Sources:
    """A library with one session per uid; True marks a lap that is slow in the corner."""
    sources = index.Sources(tmp_path / "laps", tmp_path / "sessions")
    library = LapLibrary(sources.laps)
    for uid, laps in sessions.items():
        for number, slow in enumerate(laps, 1):
            library.save(lap(number, uid, slow=slow))
    return sources


def files(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_no_data(tmp_path):
    sources = index.Sources(tmp_path / "laps", tmp_path / "sessions")
    found = view.Progress(index.refresh(sources))
    assert found.tracks() == [] and found.habits() == []
    assert found.recurring("monza") is None
    assert found.track("monza")["errors"] == []
    assert not sources.sessions.exists()  # nothing to tell: nothing is created
    assert "no saved laps" in tools.answer(found, None, {})["note"]


def test_one_session_says_no_trend(tmp_path):
    sources = write(tmp_path, {1: [False, True, True, True, True, True]})
    before = files(sources.laps)
    found = view.Progress(index.refresh(sources))
    (row,) = found.track(TRACK)["conditions"]
    assert row["trend"] == analyse.UNKNOWN and len(row["sessions"]) == 1
    (error,) = found.track(TRACK)["errors"]  # 5 of 6 laps: recurrent by share
    assert error["trend"] == analyse.UNKNOWN and error["sessions"] == 1
    assert error["cause"] is not None and error["share"] >= analyse.RECURRENT_SHARE
    assert files(sources.laps) == before  # the laps are only read


def test_three_sessions_get_a_trend_and_an_error_that_fades(tmp_path):
    sources = write(
        tmp_path,
        {1: [False, True, True], 2: [False, True, True], 3: [False, False, False]},
    )
    found = view.Progress(index.refresh(sources))
    (error,) = found.track(TRACK)["errors"]
    assert error["trend"] == analyse.BETTER
    assert found.recurring(TRACK)["corner"] == error["corner"]
    assert found.recurring(TRACK)["last_time"] is False  # the last session did not have it


def test_a_rare_error_is_not_recurrent(tmp_path):
    sources = write(tmp_path, {1: [False] * 8 + [True]})
    assert view.Progress(index.refresh(sources)).track(TRACK)["errors"] == []


def test_damaged_files_are_left_out(tmp_path):
    sources = write(tmp_path, {1: [False, True, True]})
    (sources.laps / TRACK / "0000000000000009-car02-lap01.mulap").write_bytes(b"not a lap")
    broken = sources.sessions / "broken"
    broken.mkdir(parents=True)
    (broken / "meta.json").write_text("{", encoding="utf-8")
    sources.index.write_text("not json", encoding="utf-8")
    data = index.refresh(sources)
    assert sum(1 for entry in data["laps"].values() if entry.get("bad")) == 1
    assert data["sessions"]["broken"]["bad"]
    assert len(view.Progress(data).sessions) == 1
    assert json.loads(sources.index.read_text(encoding="utf-8")) == data


def test_the_index_follows_the_files(tmp_path):
    sources = write(tmp_path, {1: [False, True, True]})
    first = index.refresh(sources)
    stamp = sources.index.stat().st_mtime_ns
    assert index.refresh(sources) == first and sources.index.stat().st_mtime_ns == stamp
    next((sources.laps / TRACK).glob("*lap03.mulap")).unlink()
    assert len(index.refresh(sources)["laps"]) == 2
    assert (
        index.refresh(sources, rebuild=True)["laps"].keys()
        == index.load(sources.index)["laps"].keys()
    )


def test_laps_known_only_from_the_session_record():
    record = {"uid": 5, "kind": "race", "track_name": "Monza", "started_at": 10.0}
    row = {"valid": True, "pit": False, "safety_car": False, "compound": "soft", "wet": False}
    record["laps"] = [
        {**row, "lap": n, "time_ms": t} for n, t in ((1, 95000), (2, 90000), (3, 91000))
    ]
    record["fastest_ms"] = {"soft": 89500}
    data = {**index.empty(), "sessions": {"a": {"session": record}}}
    (track,) = view.Progress(data).tracks()
    (condition,) = view.Progress(data).track(track["track"])["conditions"]
    (point,) = condition["sessions"]
    assert point["laps"] == 2 and point["best_ms"] == 90000  # not the first lap of a race
    assert point["gap_s"] == 0.5 and condition["fuel_and_tyres_matter"]


def test_since_compares_today_with_the_sessions_before(tmp_path):
    sources = write(tmp_path, {1: [False, True, True], 2: [False, True, True]})
    found = view.Progress(index.refresh(sources))
    error = found.recurring(TRACK)
    today = [lap(n, 3) for n in (1, 2)]
    corners = track_map(today[0], today)
    assert found.since(TRACK, error, today, corners) == analyse.BETTER
    one = view.Progress(index.refresh(write(tmp_path / "one", {1: [False, True, True]})))
    assert one.since(TRACK, error, today, corners) is None  # two sessions are not enough


@pytest.mark.parametrize("last", [True, False])
def test_the_briefing_names_one_error_in_place_of_the_corners(last):
    worst = (CornerLoss("5", 0.3, 4), CornerLoss("11", 0.2, 4), CornerLoss("2", 0.1, 4))
    catalog = Catalog.load()
    error = {"corner": "6", "cause": "late_throttle", "last_time": last}
    plain = talk.briefing(sample_race_state(), worst, catalog, "it")
    said = talk.briefing(sample_race_state(), worst, catalog, "it", recurring=error)
    assert "6: gas prima." in said.text and "alla 11" not in said.text
    assert ("L'ultima volta" in said.text) is last
    assert len(said.text.split()) <= len(plain.text.split())


@pytest.mark.parametrize("lang", ["it", "en"])
@pytest.mark.parametrize("verdict", ["better", "stable", "worse"])
def test_the_debrief_says_how_it_went(lang, verdict):
    worst = (CornerLoss("5", 0.3, 4), CornerLoss("11", 0.2, 4), CornerLoss("2", 0.1, 4))
    catalog = Catalog.load()
    plain = talk.debrief(sample_race_state(), worst, catalog, lang)
    said = talk.debrief(sample_race_state(), worst, catalog, lang, since=("6", verdict))
    assert [p.key for p in said.pieces].count(f"debrief.recurring_{verdict}") == 1
    assert len(said.text.split()) <= len(plain.text.split())


def test_the_passes_leave_out_a_car_in_traffic():
    alone = lap(1, 1)
    close = replace(alone, gap_ahead_s=(0.4,) * len(alone))
    corners = track_map(alone, [alone])
    assert extract.passes(alone, corners)[0] is not None
    assert extract.passes(close, corners) == [None]
