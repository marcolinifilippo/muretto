"""The ``[radio]`` section of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass

from muretto.core.types import Priority

# Verbosity level -> least urgent priority that is still spoken.
VERBOSITY_LEVELS: dict[str, Priority] = {
    "essential": Priority.HIGH,
    "normal": Priority.NORMAL,
    "full": Priority.LOW,
}


RATE_MIN, RATE_MAX = 0.5, 2.0


@dataclass(frozen=True, slots=True)
class RadioConfig:
    # "essential" (critical and high only), "normal" (adds normal) or "full" (everything).
    verbosity: str = "normal"
    # Seconds during which a message with the same dedupe key is not repeated.
    repeat_window_s: float = 60.0
    # Most messages waiting at once; beyond this the least urgent, oldest one is dropped.
    max_queued: int = 20
    # A quiet stretch, when non-critical messages may be spoken: throttle at least
    # this open (0-1), steering within this much of straight (0-1), brake at most
    # this much (0-1), all held for quiet_hold_s seconds.
    quiet_throttle_min: float = 0.9
    quiet_steer_max: float = 0.15
    quiet_brake_max: float = 0.05
    quiet_hold_s: float = 0.5
    # Without a race state for this long (game paused, menus) any moment is quiet.
    state_stale_s: float = 2.0
    # A talk button held longer than this counts as released (the release may be lost).
    ptt_max_s: float = 30.0
    # System voice per language, by name ("Alice" on macOS, "Microsoft Cosimo" on
    # Windows). Empty: Alice or Microsoft Cosimo, else the first one for the language.
    voice_it: str = ""
    voice_en: str = ""
    # How fast the voice talks: 1.0 is its own speed.
    voice_rate: float = 1.0
    # How many synthesized phrases are kept in memory to be replayed instantly.
    cached_phrases: int = 64
    # UDP Actions (1-12) for the radio controls, 0 to turn one off. Repeat says the
    # last message again; mute silences everything except critical calls.
    repeat_action: int = 2
    mute_action: int = 4
    # Team-radio sound: narrow band and a little grit. Beeps before and after each call.
    radio_effect: bool = True
    radio_beeps: bool = True

    def __post_init__(self) -> None:
        if self.verbosity not in VERBOSITY_LEVELS:
            choices = ", ".join(VERBOSITY_LEVELS)
            raise ValueError(f"verbosity must be one of {choices}, not {self.verbosity!r}")
        if self.repeat_window_s < 0:
            raise ValueError("repeat_window_s must not be negative")
        if self.max_queued < 1:
            raise ValueError("max_queued must be at least 1")
        for name in ("quiet_throttle_min", "quiet_steer_max", "quiet_brake_max"):
            if not 0.0 <= getattr(self, name) <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
        if not RATE_MIN <= self.voice_rate <= RATE_MAX:
            raise ValueError(f"voice_rate must be between {RATE_MIN} and {RATE_MAX}")
        if self.cached_phrases < 0:
            raise ValueError("cached_phrases must not be negative")
        for name in ("repeat_action", "mute_action"):
            if not 0 <= getattr(self, name) <= 12:
                raise ValueError(f"{name} must be a UDP Action from 1 to 12, or 0 for none")
        if self.repeat_action and self.repeat_action == self.mute_action:
            raise ValueError("repeat_action and mute_action must be different buttons")
        for name in ("quiet_hold_s", "state_stale_s", "ptt_max_s"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")

    @property
    def least_urgent_spoken(self) -> Priority:
        return VERBOSITY_LEVELS[self.verbosity]

    @property
    def voices(self) -> dict[str, str]:
        return {"it": self.voice_it, "en": self.voice_en}


@dataclass(frozen=True, slots=True)
class AudioConfig:
    """The ``[audio]`` section: where the engineer's voice comes out."""

    # "local" (a device of this computer) or "discord" (a bot speaks in your voice channel, see
    # docs/guida-discord.md; the local output is the fallback).
    output: str = "local"
    # Output device by name, or a unique part of it ("AirPods"). Empty: system default.
    # "muretto audio devices" lists them.
    output_device: str = ""

    def __post_init__(self) -> None:
        if self.output not in ("local", "discord"):
            raise ValueError(f"output must be 'local' or 'discord', not {self.output!r}")


def build_speech(radio: RadioConfig, lang: str):
    """What the radio speaks with: voice (system or Piper), effect, cache, numbers in words.

    Returns the system voices too. Close the speech when done: a Piper voice is a
    running program.
    """
    from .effect import RadioEffectSpeech
    from .piper import PiperProcess, PiperSpeech, installed, voice_named
    from .speech import CachedSpeech, system_voice
    from .spoken import SpokenSpeech

    voice = system_voice(radio.voices)
    voice.rate = radio.voice_rate
    wanted = voice_named(radio.voices.get(lang, ""))
    spoken = voice
    if wanted is not None and wanted.lang == lang and installed(wanted):
        spoken = PiperSpeech(PiperProcess(wanted, radio.voice_rate), voice)
    else:
        voice.voice_for(lang)  # fail now, not at the first call
    tts = RadioEffectSpeech(spoken, radio.radio_beeps) if radio.radio_effect else spoken
    # Outermost, so the cache is keyed by the text as spoken.
    return voice, SpokenSpeech(CachedSpeech(tts, radio.cached_phrases))
