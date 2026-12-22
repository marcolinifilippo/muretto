import asyncio
import json
import sys

import pytest
from aiohttp.test_utils import TestClient, TestServer

from muretto.core.config import load_config
from muretto.panel.config import PanelConfig
from muretto.panel.runner import RunManager
from muretto.panel.server import Panel, create_app, host_allowed
from muretto.setup.devices import Device

SECRET = "gsk_VERY_SECRET_VALUE_123"
PIN = "7340918265"  # long, so it cannot show up by chance in a timestamp
H = {"X-Muretto": "1"}


class FakeAudio:
    def __init__(self):
        self.spoken = []
        self.previewed = []

    def preview(self, device, text, lang, radio):
        self.previewed.append((device, text, lang, radio))

    def voices(self, lang, wanted):
        names = ["Alice", "Reed"]
        missing = wanted if wanted and wanted not in names else None
        return {"voices": names, "default": "Alice", "missing": missing}

    def outputs(self):
        return [Device("Speakers", True), Device("AirPods")]

    def inputs(self):
        return [Device("Mic", True)]

    def speak(self, device, text, lang):
        self.spoken.append((device, text, lang))


@pytest.fixture
def config_path(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        f'[llm.groq]\nmodel = "m"\napi_key = "{SECRET}"\n'
        f'[panel]\nlan_access = true\npin_secret = "{PIN}"\n',
        encoding="utf-8",
    )
    return path


def make_panel(config_path, tmp_path, command=None, **kwargs):
    runner = RunManager(command or [sys.executable, "-c", "print('hi')"], stop_timeout_s=2)
    cfg = load_config(config_path).section("panel", PanelConfig)
    return Panel(config_path, runner, tmp_path / "status.json", cfg, audio=FakeAudio(), **kwargs)


@pytest.fixture
async def client(config_path, tmp_path):
    panel = make_panel(config_path, tmp_path)
    async with TestClient(TestServer(create_app(panel))) as client:
        client.panel = panel
        yield client
    await panel.runner.shutdown()


def test_host_header_must_be_localhost_or_an_ip():
    assert host_allowed("localhost:8780") and host_allowed("192.168.1.20:8780")
    assert host_allowed("[::1]:8780")
    assert not host_allowed("evil.example.com") and not host_allowed("evil.example.com:80")


async def test_page_and_status(client):
    page = await client.get("/")
    assert page.status == 200 and "Muretto" in await page.text()
    body = await (await client.get("/api/status")).json()
    assert body["run"]["state"] == "stopped"
    assert body["telemetry"]["port"] == 20777


async def test_a_foreign_host_is_refused(client):
    resp = await client.get("/api/status", headers={"Host": "evil.example.com"})
    assert resp.status == 403


async def test_changes_need_the_header_and_the_right_origin(client):
    assert (await client.post("/api/run/stop")).status == 403
    bad = await client.post("/api/run/stop", headers={**H, "Origin": "http://evil.example.com"})
    assert bad.status == 403
    ok = await client.post("/api/run/stop", headers=H)
    assert ok.status == 200


async def test_no_answer_carries_a_secret(client):
    for path in ("/api/settings", "/api/status", "/api/lan", "/api/audio/devices"):
        text = await (await client.get(path)).text()
        assert SECRET not in text and PIN not in text, path
    settings = await (await client.get("/api/settings")).json()
    assert settings["values"]["llm.groq"]["api_key"] == {"set": True}
    assert settings["values"]["panel"]["pin_secret"] == {"set": True}


async def test_saving_a_bad_value_answers_400_without_the_secret(client):
    resp = await client.put("/api/settings", json={"telemetry": {"publish_hz": 999}}, headers=H)
    assert resp.status == 400
    assert SECRET not in await resp.text()


async def test_saving_works_and_says_what_to_restart(client, config_path):
    resp = await client.put("/api/settings", json={"radio": {"verbosity": "full"}}, headers=H)
    data = await resp.json()
    assert resp.status == 200 and data["changed"] == ["radio.verbosity"]
    assert 'verbosity = "full"' in config_path.read_text(encoding="utf-8")


async def test_the_network_cannot_be_opened_without_a_pin(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("", encoding="utf-8")
    panel = make_panel(path, tmp_path)
    async with TestClient(TestServer(create_app(panel))) as client:
        resp = await client.put("/api/settings", json={"panel": {"lan_access": True}}, headers=H)
        assert resp.status == 400 and "PIN" in (await resp.json())["error"]
        ok = await client.put(
            "/api/settings", json={"panel": {"lan_access": True, "pin_secret": "9876"}}, headers=H
        )
        assert ok.status == 200


async def test_audio_devices_and_voice_test(client):
    devices = await (await client.get("/api/audio/devices")).json()
    assert [d["name"] for d in devices["outputs"]] == ["Speakers", "AirPods"]
    resp = await client.post("/api/audio/test", json={"device": "AirPods"}, headers=H)
    assert resp.status == 200
    device, _, lang = client.panel.audio.spoken[0]
    assert (device, lang) == ("AirPods", "it")


async def test_run_start_and_stop(client):
    panel = client.panel
    panel.runner = RunManager(
        [sys.executable, "-c", "import sys; print('up', flush=True); sys.stdin.read()"],
        stop_timeout_s=3,
    )
    assert (await client.post("/api/run/start", headers=H)).status == 200
    assert (await (await client.get("/api/status")).json())["run"]["state"] == "running"
    await client.post("/api/run/stop", headers=H)
    assert (await (await client.get("/api/status")).json())["run"]["state"] == "stopped"


async def test_calibration_is_sent_to_the_run(client):
    panel = client.panel
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    panel.runner = RunManager([sys.executable, "-c", echo], stop_timeout_s=3)
    nothing = await client.post("/api/aids/calibrate", json={"on": True}, headers=H)
    assert (await nothing.json())["done"] is False  # not running: nothing to tell
    assert (await client.post("/api/aids/calibrate", json={"on": "yes"}, headers=H)).status == 400
    assert (await client.post("/api/aids/calibrate", json={"on": True})).status == 403
    await client.post("/api/run/start", headers=H)
    sent = await client.post("/api/aids/calibrate", json={"on": True}, headers=H)
    assert (await sent.json())["done"] is True
    for _ in range(50):
        if "got calibrate on" in panel.runner.tail():
            break
        await asyncio.sleep(0.1)
    assert "got calibrate on" in panel.runner.tail()
    await client.post("/api/run/stop", headers=H)


async def test_doctor_output_is_scrubbed(config_path, tmp_path):
    command = [sys.executable, "-c", f"print('[ OK ] key {SECRET} and pin {PIN}')"]
    panel = make_panel(config_path, tmp_path, doctor_command=command)
    async with TestClient(TestServer(create_app(panel))) as client:
        data = await (await client.post("/api/doctor", headers=H)).json()
    text = "\n".join(data["lines"])
    assert SECRET not in text and PIN not in text and "[REDACTED]" in text


async def test_telemetry_status_follows_the_status_file(client):
    panel = client.panel
    panel.runner = RunManager(
        [sys.executable, "-c", "import sys; sys.stdin.read()"], stop_timeout_s=3
    )
    await panel.runner.start()
    pid = panel.runner.snapshot()["pid"]
    now = panel.clock()
    panel.status_path.write_text(
        json.dumps({"pid": pid, "last_state_at": now - 1, "session_type": "race", "track": "Monza"})
    )
    t = (await (await client.get("/api/status")).json())["telemetry"]
    assert t["receiving"] is True and t["track"] == "Monza"
    panel.status_path.write_text(json.dumps({"pid": pid, "last_state_at": now - 60}))
    t = (await (await client.get("/api/status")).json())["telemetry"]
    assert t["receiving"] is False and t["last_packet_age_s"] >= 59
    panel.status_path.write_text(json.dumps({"pid": pid + 1, "last_state_at": now}))
    assert (await (await client.get("/api/status")).json())["telemetry"]["receiving"] is False
    await panel.runner.stop()


async def test_voice_status_buttons_and_stdin_commands(client):
    panel = client.panel
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    panel.runner = RunManager([sys.executable, "-c", echo], stop_timeout_s=3)
    idle = await (await client.get("/api/status")).json()
    assert idle["voice"] == {"discord": None, "beeps": None, "radio": None}
    for path in ("/api/aids/test", "/api/discord/retry"):
        assert (await (await client.post(path, headers=H)).json())["done"] is False
        assert (await client.post(path)).status == 403
    await client.post("/api/run/start", headers=H)
    pid = panel.runner.snapshot()["pid"]
    for path in ("/api/aids/test", "/api/discord/retry"):
        assert (await (await client.post(path, headers=H)).json())["done"] is True
    for _ in range(50):
        if "got beep test" in panel.runner.tail() and "got discord retry" in panel.runner.tail():
            break
        await asyncio.sleep(0.1)
    assert "got beep test" in panel.runner.tail() and "got discord retry" in panel.runner.tail()
    discord = {"mode": "local", "state": "gave_up", "rejoins": 2}
    beeps = {"on": {"race": False}, "column": "race", "calibrating": False, "has_output": True}
    radio = {"verbosity": "essential", "muted": False}
    sent = {"pid": pid, "discord": discord, "beeps": beeps, "radio": radio}
    panel.status_path.write_text(json.dumps(sent))
    voice = (await (await client.get("/api/status")).json())["voice"]
    assert voice == {"discord": discord, "beeps": beeps, "radio": radio}
    await panel.runner.stop()


# ----------------------------------------------------- from another device: the PIN


class Remote:
    """The test server sees 127.0.0.1; this makes the guard see another device."""

    def __init__(self, monkeypatch):
        import muretto.panel.server as server

        monkeypatch.setattr(server, "LOOPBACK_ADDRESSES", ("10.255.255.255",))


async def test_other_devices_need_the_pin(client, monkeypatch):
    Remote(monkeypatch)
    assert (await client.get("/")).status == 200  # the login page itself
    assert (await client.get("/api/settings")).status == 401
    wrong = await client.post("/api/login", json={"pin": "0000"}, headers=H)
    assert wrong.status == 401
    ok = await client.post("/api/login", json={"pin": PIN}, headers=H)
    assert ok.status == 200
    assert (await client.get("/api/settings")).status == 200  # the cookie now carries it


async def test_too_many_wrong_pins_lock_for_a_while(client, monkeypatch):
    Remote(monkeypatch)
    for _ in range(5):
        await client.post("/api/login", json={"pin": "0000"}, headers=H)
    locked = await client.post("/api/login", json={"pin": PIN}, headers=H)
    assert locked.status == 429
    client.panel.clock = lambda: 10**10  # a long time later
    assert (await client.post("/api/login", json={"pin": PIN}, headers=H)).status == 200


async def test_login_without_a_pin_set_never_succeeds(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text("", encoding="utf-8")
    panel = make_panel(path, tmp_path)
    Remote(monkeypatch)
    async with TestClient(TestServer(create_app(panel))) as client:
        assert (await client.post("/api/login", json={"pin": ""}, headers=H)).status == 401


async def test_landmarks_marking_is_sent_to_the_run(client):
    panel = client.panel
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    panel.runner = RunManager([sys.executable, "-c", echo], stop_timeout_s=3)
    nothing = await client.post("/api/aids/landmarks", json={"on": True}, headers=H)
    assert (await nothing.json())["done"] is False
    assert (await client.post("/api/aids/landmarks", json={"on": 1}, headers=H)).status == 400
    assert (await client.post("/api/aids/landmarks", json={"on": True})).status == 403
    await client.post("/api/run/start", headers=H)
    sent = await client.post("/api/aids/landmarks", json={"on": True}, headers=H)
    assert (await sent.json())["done"] is True
    for _ in range(50):
        if "got landmarks on" in panel.runner.tail():
            break
        await asyncio.sleep(0.1)
    assert "got landmarks on" in panel.runner.tail()
    await client.post("/api/run/stop", headers=H)


async def test_voices_are_listed_with_the_missing_one_and_the_ones_to_download(
    client, config_path, tmp_path, monkeypatch
):
    monkeypatch.setenv("MURETTO_PIPER_DIR", str(tmp_path / "piper"))
    with config_path.open("a", encoding="utf-8") as handle:
        handle.write('[radio]\nvoice_it = "Federica"\n')
    body = await (await client.get("/api/voices?lang=it")).json()
    assert body["voices"] == ["Alice", "Reed"]
    assert body["default"] == "Alice" and body["missing"] == "Federica"
    [paola] = body["neural"]
    assert paola["name"] == "Piper Paola" and not paola["installed"] and paola["size_mb"] > 60
    assert (await client.get("/api/voices?lang=fr")).status == 400


async def test_a_voice_is_downloaded_only_when_asked(client, tmp_path, monkeypatch):
    monkeypatch.setenv("MURETTO_PIPER_DIR", str(tmp_path / "piper"))
    asked = []

    def install(voice):
        asked.append(voice.name)
        raise RuntimeError(f"no network, key {SECRET}")

    monkeypatch.setattr("muretto.radio.piper.install", install)
    await client.get("/api/voices?lang=it")
    assert asked == []
    bad = await client.post("/api/voices/download", json={"voice": "other"}, headers=H)
    assert bad.status == 400
    ok = await client.post("/api/voices/download", json={"voice": "Piper Paola"}, headers=H)
    assert ok.status == 200
    await asyncio.gather(*client.panel.downloads.values())
    [paola] = (await (await client.get("/api/voices?lang=it")).json())["neural"]
    assert asked == ["Piper Paola"] and "no network" in paola["error"]
    assert SECRET not in paola["error"]


async def test_listen_tries_the_voice_and_speed_shown(client):
    body = {"voice": "Reed", "rate": 1.25, "lang": "it", "device": "AirPods"}
    resp = await client.post("/api/audio/test", json=body, headers=H)
    assert resp.status == 200
    [(device, text, lang, radio)] = client.panel.audio.previewed
    assert (device, lang, radio.voice_it, radio.voice_rate) == ("AirPods", "it", "Reed", 1.25)
    assert "Box" in text
    bad = await client.post("/api/audio/test", json={"rate": 9}, headers=H)
    assert bad.status == 500


async def test_a_change_of_voice_reaches_the_running_engineer(client, monkeypatch):
    told = []

    async def reload_voice():
        told.append("voice")
        return True

    monkeypatch.setattr(client.panel.runner, "reload_voice", reload_voice)
    monkeypatch.setattr(client.panel.runner, "state", "running")
    resp = await client.put("/api/settings", json={"radio": {"voice_rate": 1.2}}, headers=H)
    body = await resp.json()
    assert told == ["voice"] and body["reloaded"] and not body["restart_run"]


async def test_the_voice_fields_say_their_language(client):
    body = await (await client.get("/api/settings")).json()
    [radio] = [s for s in body["schema"] if s["name"] == "radio"]
    fields = {f["key"]: f for f in radio["fields"]}
    assert (fields["voice_it"]["kind"], fields["voice_it"]["lang"]) == ("voice", "it")
    assert fields["voice_en"]["lang"] == "en"


async def test_progress_page_with_no_laps(client, config_path, tmp_path):
    folder = tmp_path.as_posix()
    with config_path.open("a", encoding="utf-8") as config:
        config.write(f'[coach]\nlibrary_directory = "{folder}/laps"\n')
        config.write(f'[report]\ndirectory = "{folder}/sessions"\n')
    body = await (await client.get("/api/progress?track=monza")).json()
    assert body["tracks"] == [] and body["track"] is None and body["habits"] == []
    assert body["fix"]["late_throttle"] == "gas prima"
