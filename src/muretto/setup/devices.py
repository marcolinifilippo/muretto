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
