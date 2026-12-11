import dataclasses
import datetime
import io
import json
import zipfile

import pytest
from aiohttp.test_utils import TestClient, TestServer

from muretto.coach.library import LapLibrary
from muretto.core.config import load_config
from muretto.core.testing import sample_lap_trace
from muretto.panel import data
from muretto.panel.config import PanelConfig
from muretto.panel.runner import RunManager
from muretto.panel.server import Panel, create_app

H = {"X-Muretto": "1"}


def trace(lap=3, time_ms=90_000, **context):
    base = sample_lap_trace(lap=lap)
    ctx = dataclasses.replace(
        base.context,
        lap_time_ms=time_ms,
        track_name="Silverstone",
        session_uid=7,
        driver_name="FIL",
        **context,
    )
    return dataclasses.replace(base, context=ctx)


@pytest.fixture
def library(tmp_path):
    return LapLibrary(tmp_path / "laps")


def test_overview_groups_laps_by_track_with_reference_and_proposal(library):
    first = library.save(trace(lap=1, time_ms=91_000))
    second = library.save(trace(lap=2, time_ms=90_000))
    library.set_reference(first)
    library.propose(second)
    overview = data.laps_overview(library)
    (track,) = overview["tracks"]
    assert track["name"] == "Silverstone" and len(track["laps"]) == 2
    assert track["reference"]["time_ms"] == 91_000 and track["reference"]["source"] == "own"
    assert track["proposal"]["time_ms"] == 90_000
    assert [lap["is_reference"] for lap in track["laps"]].count(True) == 1


def test_source_tells_ghost_from_own_and_imported(library, tmp_path):
    from muretto.core.types import SessionType, TimeTrialLap

    ghost = trace(
        is_player=False,
        session_type=SessionType.TIME_TRIAL,
        time_trial_rival=TimeTrialLap(lap_time_ms=80_000, sector_times_ms=(1, 2, 3)),
    )
    library.save(ghost)
    other = LapLibrary(tmp_path / "other")
    other.save(trace(lap=5))
    library.import_lap(next((tmp_path / "other").rglob("*.mulap")))
    sources = sorted(
        lap["source"] for t in data.laps_overview(library)["tracks"] for lap in t["laps"]
    )
    assert sources == ["ghost", "imported"]


def test_lap_ids_cannot_leave_the_library(library):
    library.save(trace())
    for bad in ("../x/y.mulap", "silverstone/../../etc.mulap", "a", "silverstone/x.txt", ""):
        with pytest.raises(data.DataError):
            data.resolve_lap(library, bad)


def test_zip_export_and_import_round_trip(library, tmp_path):
    library.save(trace(lap=1))
    library.save(trace(lap=2))
    archive = data.export_zip(library)
    friend = LapLibrary(tmp_path / "friend")
    result = data.import_laps(friend, archive)
    assert len(result["imported"]) == 2 and result["failed"] == []
    assert len(friend.entries()) == 2
    assert all(e.origin == "imported" for e in friend.entries())


def test_import_takes_a_single_lap_and_refuses_junk(library, tmp_path):
    path = library.save(trace())
    friend = LapLibrary(tmp_path / "friend")
    assert len(data.import_laps(friend, path.read_bytes())["imported"]) == 1
    assert data.import_laps(friend, b"not a lap")["failed"] == ["giro"]
    junk = io.BytesIO()
    with zipfile.ZipFile(junk, "w") as z:
        z.writestr("../../evil.mulap", b"garbage")
        z.writestr("notes.txt", b"hello")
    result = data.import_laps(friend, junk.getvalue())
    assert result == {"imported": [], "failed": ["evil.mulap"]}
    assert not (tmp_path / "evil.mulap").exists()
    empty = io.BytesIO()
    with zipfile.ZipFile(empty, "w") as z:
        z.writestr("notes.txt", b"hello")
    with pytest.raises(data.DataError):
        data.import_laps(friend, empty.getvalue())


# --------------------------------------------------------------------- sessions


def make_session(root, name="20261202-100000-monza-race", started=1_000_000.0):
    folder = root / name
    folder.mkdir(parents=True)
    meta = {"started_at": started, "ended_at": started + 600, "status": "complete"}
    meta["session"] = {"track_name": "Monza", "session_type": "race"}
    (folder / "meta.json").write_text(json.dumps(meta))
    radio = [
        {"timestamp": started + 100, "source": "llm", "text": "Sei P3."},
        {"timestamp": started + 200, "source": "rule", "text": "Box box."},
        {"timestamp": started + 300, "source": "llm", "text": "Gomme ok."},
    ]
    (folder / "radio.jsonl").write_text("\n".join(json.dumps(r) for r in radio) + "\n")
    return folder


def write_log(directory, lines):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "muretto.log").write_text("\n".join(lines) + "\n", encoding="utf-8")


def stamp(seconds):
    moment = datetime.datetime.fromtimestamp(seconds)
    return moment.strftime("%Y-%m-%d %H:%M:%S") + ",123"


def test_questions_are_matched_with_their_answers(tmp_path):
    make_session(tmp_path / "sessions")
    log = tmp_path / "logs"
    write_log(
        log,
        [
            f"{stamp(1_000_098)} INFO muretto.conversation: Driver asked: in che posizione sono",
            f"{stamp(1_000_250)} INFO muretto.conversation: Driver asked: come vanno le gomme",
            f"{stamp(1_000_299)} INFO muretto.conversation: Driver asked: e il carburante",
            f"{stamp(1_900_000)} INFO muretto.conversation: Driver asked: another day",
            "garbage line",
        ],
    )
    rows = data.conversation(
        tmp_path / "sessions", "20261202-100000-monza-race", data.asked_questions(log)
    )
    assert [(r["question"], r["answer"]) for r in rows] == [
        ("in che posizione sono", "Sei P3."),
        ("come vanno le gomme", None),
        ("e il carburante", "Gomme ok."),
    ]


def test_session_names_are_checked(tmp_path):
    make_session(tmp_path)
    for bad in ("../x", "nope", ""):
        with pytest.raises(data.DataError):
            data.session_folder(tmp_path, bad)


def test_usage_against_limits(tmp_path):
    today = datetime.date(2026, 12, 2)
    path = tmp_path / "usage.json"
    payload = {
        "date": "2026-12-02",
        "providers": {"groq": {"requests": 40, "tokens": 9000, "reported_limit": 1000}},
    }
    path.write_text(json.dumps(payload))
    out = data.usage_overview(path, {"groq": {}, "gemini": {"daily_requests": 50}}, today)
    by = {row["provider"]: row for row in out["providers"]}
    assert by["groq"]["requests"] == 40 and by["groq"]["limit"] == 1000 and by["groq"]["pct"] == 4.0
    assert by["gemini"]["requests"] == 0 and by["gemini"]["limit"] == 50
    yesterday = data.usage_overview(path, {}, datetime.date(2026, 12, 3))
    assert yesterday["providers"] == []
    assert (
        data.usage_overview(tmp_path / "none.json", {"groq": {}}, today)["providers"][0]["limit"]
        is None
    )


# ----------------------------------------------------------------------- routes


@pytest.fixture
async def client(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.toml"
    config.write_text(
        '[coach]\nlibrary_directory = "laps"\n[report]\ndirectory = "sessions"\n'
        '[logging]\ndirectory = "logs"\n',
        encoding="utf-8",
    )
    cfg = load_config(config).section("panel", PanelConfig)
    panel = Panel(config, RunManager(["true"]), tmp_path / "s.json", cfg)
    async with TestClient(TestServer(create_app(panel))) as client:
        client.tmp = tmp_path
        yield client


async def test_laps_routes(client):
    library = LapLibrary(client.tmp / "laps")
    one = library.save(trace(lap=1, time_ms=91_000))
    two = library.save(trace(lap=2, time_ms=90_000))
    ids = {p: f"{p.parent.name}/{p.name}" for p in (one, two)}

    resp = await client.post("/api/laps/reference", json={"lap": ids[one]}, headers=H)
    assert resp.status == 200
    refused = await client.post("/api/laps/delete", json={"lap": ids[one]}, headers=H)
    assert refused.status == 400 and "riferimento" in (await refused.json())["error"]
    assert (await client.post("/api/laps/delete", json={"lap": ids[two]}, headers=H)).status == 200
    assert (
        await client.post("/api/laps/reference/clear", json={"track": "silverstone"}, headers=H)
    ).status == 200
    assert (
        await client.post("/api/laps/reference/clear", json={"track": "silverstone"}, headers=H)
    ).status == 400
    bad = await client.post("/api/laps/reference", json={"lap": "../../x.mulap"}, headers=H)
    assert bad.status == 400


async def test_proposal_routes(client):
    library = LapLibrary(client.tmp / "laps")
    path = library.save(trace())
    library.propose(path)
    overview = await (await client.get("/api/laps")).json()
    assert overview["tracks"][0]["proposal"] is not None
    ok = await client.post(
        "/api/laps/proposal", json={"track": "silverstone", "action": "accept"}, headers=H
    )
    assert ok.status == 200
    again = await client.post(
        "/api/laps/proposal", json={"track": "silverstone", "action": "accept"}, headers=H
    )
    assert again.status == 400
    overview = await (await client.get("/api/laps")).json()
    assert overview["tracks"][0]["reference"]["id"].endswith(path.name)


async def test_export_and_import_routes(client):
    library = LapLibrary(client.tmp / "laps")
    library.save(trace(lap=1))
    exported = await client.get("/api/laps/export")
    assert exported.status == 200 and exported.content_type == "application/zip"
    body = await exported.read()
    assert zipfile.is_zipfile(io.BytesIO(body))
    library.delete(next((client.tmp / "laps").rglob("*.mulap")))
    imported = await client.post("/api/laps/import", data=body, headers=H)
    assert (await imported.json())["imported"]
    assert (await client.post("/api/laps/import", data=b"", headers=H)).status == 400
    single = await client.get("/api/laps/export?lap=silverstone/nothing.mulap")
    assert single.status == 400


async def test_sessions_report_and_usage_routes(client):
    make_session(client.tmp / "sessions")
    listing = await (await client.get("/api/sessions")).json()
    (session,) = listing["sessions"]
    assert session["track"] == "Monza" and not session["has_report"]
    assert listing["usage"]["providers"] == []
    missing = await client.get("/report/20261202-100000-monza-race")
    assert missing.status == 400
    (client.tmp / "sessions" / session["name"] / "report.html").write_text("<p>ciao</p>")
    page = await client.get("/report/20261202-100000-monza-race")
    assert page.status == 200
    assert "sandbox" in page.headers["Content-Security-Policy"]
    assert (await client.get("/report/..%2Fx")).status in (400, 404)
    convo = await (await client.get(f"/api/sessions/{session['name']}/conversation")).json()
    assert [row["answer"] for row in convo["rows"]] == ["Sei P3.", "Gomme ok."]


async def test_live_page_needs_the_dashboard_on(client):
    assert (await client.get("/live")).status == 200
    assert (await client.get("/api/state")).status == 503


def test_boards_travel_with_the_laps_and_never_replace_yours(library, tmp_path):
    import io
    import zipfile

    from muretto.aids.landmarks import LandmarkStore

    library.save(trace(lap=1, time_ms=91_000))
    mine = LandmarkStore(library.root / "landmarks.json")
    mine.set_corner("silverstone", 5891.0, "1", {150: 1.0, 100: 2.0, 50: 3.0})
    assert data.laps_overview(library)["landmarks"] == [
        {"track": "silverstone", "corners": 1, "complete": 1}
    ]
    archive = data.export_zip(library)
    assert "landmarks.json" in zipfile.ZipFile(io.BytesIO(archive)).namelist()

    friend = LapLibrary(tmp_path / "friend")
    first = data.import_laps(friend, archive)
    assert first["landmarks"] == {"added": 1, "kept": 0}
    friend_store = LandmarkStore(friend.root / "landmarks.json")
    friend_store.set_corner("silverstone", 5891.0, "2", {150: 9.0})
    again = data.import_laps(friend, mine.export_text().encode())  # the file alone
    assert again["landmarks"] == {"added": 0, "kept": 1}
    assert sorted(friend_store.track("silverstone").corners) == ["1", "2"]
    with pytest.raises(data.DataError):
        data.import_laps(friend, b'{"version": 9}')


def test_boards_alone_can_be_exported(library):
    from muretto.aids.landmarks import LandmarkStore

    LandmarkStore(library.root / "landmarks.json").set_corner("spa", 7004.0, "1", {100: 5.0})
    assert data.export_zip(library, "spa")  # no laps, but boards: a zip all the same
    with pytest.raises(data.DataError):
        data.export_zip(library, "monza")
