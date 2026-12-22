"""Audio devices for the wizard: lists them and plays or records a test."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Device:
    name: str
    is_default: bool = False


class AudioTools(Protocol):
    def outputs(self) -> list[Device]: ...
    def inputs(self) -> list[Device]: ...
    def speak(self, device: str, text: str, lang: str) -> None:
        """Say ``text`` with the engineer's voice on the output called ``device``."""
        ...

    def echo(self, input_device: str, output_device: str, seconds: float) -> float | None:
        """Record from the microphone, play it back. Returns the peak in dBFS (None: silence)."""
        ...


class RealAudio:
    def outputs(self) -> list[Device]:
        from muretto.radio.output import list_output_devices

        return [Device(d.name, d.is_default) for d in list_output_devices()]

    def inputs(self) -> list[Device]:
        from muretto.conversation.mic import list_input_devices

        return [Device(d.name, d.is_default) for d in list_input_devices()]

    def speak(self, device: str, text: str, lang: str) -> None:
        from muretto.radio.config import RadioConfig, build_speech
        from muretto.radio.output import LocalOutput

        _, tts = build_speech(RadioConfig(), lang)
        LocalOutput(device).play(tts.synthesize(text, lang))

    def preview(self, device: str, text: str, lang: str, radio) -> None:
        """Like ``speak``, with the voice and speed of ``radio`` (a RadioConfig)."""
        from muretto.radio.config import build_speech
        from muretto.radio.output import LocalOutput
        from muretto.radio.speech import close_speech

        _, tts = build_speech(radio, lang)
        try:
            LocalOutput(device).play(tts.synthesize(text, lang))
        finally:
            close_speech(tts)

    def voices(self, lang: str, wanted: str) -> dict:
        """The voices installed for ``lang``, the one used when none is chosen, and
        ``wanted`` if it is not installed."""
        from muretto.radio.piper import installed_voices
        from muretto.radio.speech import same_voice, system_voice

        system = system_voice({lang: ""})
        own = [v for v in system.list_voices() if v.lang == lang]
        names = [v.name for v in own] + [v.name for v in installed_voices() if v.lang == lang]
        default = system.default_voice(lang, own) if own else None
        missing = wanted if wanted and not any(same_voice(n, wanted) for n in names) else None
        return {"voices": list(dict.fromkeys(names)), "default": default, "missing": missing}

    def echo(self, input_device: str, output_device: str, seconds: float) -> float | None:
        from muretto.conversation.command import level_dbfs
        from muretto.conversation.mic import LocalMic
        from muretto.radio.output import LocalOutput

        mic = LocalMic(input_device)
        mic.start()
        time.sleep(seconds)
        clip = mic.stop()
        mic.close()
        LocalOutput(output_device).play(clip)
        return level_dbfs(clip.pcm)
