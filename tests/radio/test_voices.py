"""Choosing the voice: the two kinds of Windows voices, the speed, a change while running."""

from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path

import pytest

from muretto.core.interfaces import AudioClip
from muretto.radio.config import RadioConfig
from muretto.radio.speech import CachedSpeech, MacSay, SpeechError, WindowsSapi
from tests.radio.test_speech import FakeRunner, write_wav

SAPI = "it-IT\tMicrosoft Elsa Desktop\nen-US\tMicrosoft David Desktop\n"
ONECORE = "it-IT\tMicrosoft Elsa\nit-IT\tMicrosoft Cosimo\nen-US\tMicrosoft Mark\n"


class WindowsRunner:
    """Answers both voice lists and both kinds of synthesis."""

    def __init__(self, sapi: str | None = SAPI, onecore: str | None = ONECORE, broken=()) -> None:
        self.listings = {"sapi": sapi, "onecore": onecore}
        self.broken = broken  # engines whose synthesis fails
        self.spoken: list[tuple[str, str, str]] = []  # engine, voice, rate

    def __call__(self, args, **kwargs):
        script = base64.b64decode(args[4]).decode("utf-16-le")
        engine = "onecore" if "Windows.Media" in script else "sapi"
        env = kwargs.get("env") or {}
        if "MURETTO_WAV" not in env:
            listing = self.listings[engine]
            return subprocess.CompletedProcess(args, 1 if listing is None else 0, listing, "no")
        if engine in self.broken:
            return subprocess.CompletedProcess(args, 1, "", "broken")
        self.spoken.append((engine, env["MURETTO_VOICE"], env["MURETTO_RATE"]))
        write_wav(Path(env["MURETTO_WAV"]))
        return subprocess.CompletedProcess(args, 0, "", "")


def test_windows_merges_the_two_lists_without_doubles() -> None:
    voices = WindowsSapi({}, runner=WindowsRunner()).list_voices()
    assert [(v.name, v.engine) for v in voices] == [
        ("Microsoft Elsa Desktop", "sapi"),
        ("Microsoft David Desktop", "sapi"),
        ("Microsoft Cosimo", "onecore"),
        ("Microsoft Mark", "onecore"),
    ]


def test_each_voice_is_spoken_by_its_own_side_at_the_chosen_speed() -> None:
    runner = WindowsRunner()
    WindowsSapi({}, runner=runner, rate=1.5).synthesize("Box.", "it")  # Cosimo, the default
    WindowsSapi({"it": "Microsoft Elsa"}, runner=runner, rate=1.5).synthesize("Box.", "it")
    WindowsSapi({"it": "Microsoft Elsa"}, runner=runner).synthesize("Box.", "it")
    assert runner.spoken == [
        ("onecore", "Microsoft Cosimo", "1.50"),
        ("sapi", "Microsoft Elsa Desktop", "4"),
        ("sapi", "Microsoft Elsa Desktop", "0"),
    ]


def test_one_side_missing_leaves_the_other() -> None:
    old = WindowsSapi({}, runner=WindowsRunner(onecore=None)).list_voices()
    assert [v.engine for v in old] == ["sapi", "sapi"]
    with pytest.raises(SpeechError):
        WindowsSapi({}, runner=WindowsRunner(sapi=None, onecore=None)).list_voices()


def test_a_broken_onecore_voice_gives_way_to_a_sapi_one(caplog) -> None:
    runner = WindowsRunner(broken=("onecore",))
    WindowsSapi({}, runner=runner).synthesize("Box.", "it")
    assert runner.spoken == [("sapi", "Microsoft Elsa Desktop", "0")]
    assert "broken" in caplog.text


def test_mac_speed_is_words_per_minute_and_untouched_by_default() -> None:
    runner = FakeRunner()
    MacSay({}, runner=runner).synthesize("Box.", "it")
    assert "-r" not in runner.calls[-1]["args"]
    MacSay({}, runner=runner, rate=1.2).synthesize("Box.", "it")
    args = runner.calls[-1]["args"]
    assert args[args.index("-r") + 1] == "210"


def test_speed_has_limits() -> None:
    assert RadioConfig().voice_rate == 1.0
    with pytest.raises(ValueError, match="voice_rate"):
        RadioConfig(voice_rate=3.0)


class Closable:
    def __init__(self) -> None:
        self.closed = False

    def synthesize(self, text: str, lang: str) -> AudioClip:
        return AudioClip(pcm=b"", sample_rate_hz=8000)

    def close(self) -> None:
        self.closed = True


async def test_a_new_voice_is_taken_without_a_restart(tmp_path) -> None:
    from muretto.core.bus import EventBus
    from muretto.core.catalog import Catalog
    from muretto.core.config import load_config
    from muretto.radio.module import RadioModule

    path = tmp_path / "config.toml"
    path.write_text("[radio]\n", encoding="utf-8")

    class Context:
        config = load_config(path)
        bus = EventBus()
        catalog = Catalog.load()

    old = Closable()
    module = RadioModule(Context(), tts=CachedSpeech(old), output=None)
    path.write_text('[radio]\nvoice_it = "Reed"\nvoice_rate = 1.3\n', encoding="utf-8")
    built: list[RadioConfig] = []
    new = CachedSpeech(Closable())

    def build(radio, lang):
        built.append(radio)
        return None, new

    await module.reload_voice(build)
    assert (built[0].voice_it, built[0].voice_rate) == ("Reed", 1.3)
    assert module._tts is new and old.closed  # a new, empty cache; the old voice is stopped

    def fail(radio, lang):
        raise SpeechError("no voices")

    await module.reload_voice(fail)
    assert module._tts is new  # a voice that cannot be built changes nothing


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows voices")


@windows_only
@pytest.mark.parametrize("engine", ["sapi", "onecore"])
def test_real_windows_voice(engine) -> None:
    voices = [v for v in WindowsSapi({}).list_voices()]
    assert voices, "a Windows machine has at least one voice"
    # The CI machine has no Italian voice: take the Italian one if there is, else any.
    mine = [v for v in voices if v.engine == engine]
    if not mine:
        pytest.skip(f"no {engine} voice of its own on this machine")
    voice = sorted(mine, key=lambda v: (v.lang != "it", v.lang != "en"))[0]
    tts = WindowsSapi({voice.lang: voice.name}, rate=1.2)
    clip = tts.synthesize("Box, box.", voice.lang)
    assert tts.voice_for(voice.lang) == voice.name
    assert 0.2 < clip.duration_s < 10 and any(clip.pcm)
