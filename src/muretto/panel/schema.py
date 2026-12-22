"""The settings forms, built from ``config.example.toml``.

One source: the example file. A field's type comes from its default value, its
explanation from the comment lines right above it, a section's explanation from the
comment block right under its header when a blank line follows it. The small tables
below only add what the file cannot say: titles in Italian, closed choices, devices.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from muretto.core.config import SECRET_MARKERS

_HEADER = re.compile(r"^\[([^\[\]]+)\]\s*$")
_KEY = re.compile(r"^([A-Za-z_][\w-]*)\s*=")

# Sections in the order of the page, with their Italian title.
SECTION_TITLES = {
    "driver": "Pilota",
    "telemetry": "Telemetria",
    "radio": "Radio",
    "audio": "Uscita audio",
    "discord": "Bot Discord",
    "conversation": "Domande a voce",
    "llm": "Modello linguistico",
    "llm.groq": "Groq",
    "llm.gemini": "Gemini",
    "strategy": "Strategia",
    "coach": "Coach di guida",
    "aids": "Aiuto: bip di frenata, impostazioni",
    "aids.coach": "Aiuto: consigli del coach",
    "aids.strategy": "Aiuto: avvisi di strategia",
    "aids.gaps": "Aiuto: distacchi e traffico",
    "aids.briefing": "Aiuto: briefing a inizio sessione",
    "aids.debrief": "Aiuto: resoconto a fine sessione",
    "aids.quali": "Aiuto: ingegnere di qualifica",
    "aids.undercut": "Aiuto: radar undercut",
    "aids.braking_beeps": "Aiuto: bip di frenata",
    "aids.landmarks": "Aiuto: cartelli di frenata",
    "aids.ers": "Aiuto: batteria (ERS)",
    "report": "Report",
    "dashboard": "Dashboard",
    "logging": "Log",
    "system": "Sistema",
    "panel": "Pannello",
}

AID_LEVELS = ["auto", "off", "essential", "normal", "full"]
AID_SWITCH = ["auto", "off"]  # a sound has no levels: on or off
CHOICES: dict[tuple[str, str], list[str]] = {
    **{
        (f"aids.{kind}", column): AID_LEVELS
        for kind in ("coach", "strategy", "gaps", "briefing", "debrief", "quali", "undercut", "ers")
        for column in ("time_trial", "qualifying", "race")
    },
    **{
        (f"aids.{kind}", column): AID_SWITCH
        for kind in ("braking_beeps", "landmarks")
        for column in ("time_trial", "qualifying", "race")
    },
    ("aids", "beep_corners"): ["all", "worst"],
    ("aids", "reference_for_beeps"): ["session", "best"],
    ("driver", "language"): ["it", "en"],
    ("logging", "level"): ["DEBUG", "INFO", "WARNING", "ERROR"],
    ("radio", "verbosity"): ["essential", "normal", "full"],
    ("audio", "output"): ["local", "discord"],
    ("conversation", "ptt_mode"): ["hold", "toggle"],
    ("coach", "save_other_cars"): ["best", "all", "none"],
    ("llm.groq", "reasoning_effort"): ["", "low", "medium", "high"],
    ("llm.groq", "fallback_reasoning_effort"): ["", "low", "medium", "high"],
}
# Fields filled from the list of devices of this computer.
DEVICES = {("audio", "output_device"): "outputs", ("conversation", "input_device"): "inputs"}
# Fields filled from the voices of this computer, one language each.
VOICE_FIELDS = {("radio", "voice_it"): "it", ("radio", "voice_en"): "en"}
# Items a list field may hold.
LIST_CHOICES = {("llm", "chain"): ["groq", "gemini", "ollama"]}


@dataclass(slots=True)
class Field:
    key: str
    kind: str  # bool, int, float, str, choice, list, secret, device, voice
    default: Any
    help: str = ""
    choices: list[str] = field(default_factory=list)
    devices: str = ""  # "outputs" or "inputs"
    lang: str = ""  # of a voice field


@dataclass(slots=True)
class Section:
    name: str
    title: str
    help: str = ""
    fields: list[Field] = field(default_factory=list)


def example_path() -> Path:
    return Path(__file__).resolve().parents[3] / "config.example.toml"


def is_secret(key: str) -> bool:
    return any(marker in key.lower() for marker in SECRET_MARKERS)


def _kind(section: str, key: str, value: Any) -> str:
    if is_secret(key):
        return "secret"
    if (section, key) in DEVICES:
        return "device"
    if (section, key) in VOICE_FIELDS:
        return "voice"
    if (section, key) in LIST_CHOICES:
        return "list"
    if (section, key) in CHOICES:
        return "choice"
    if isinstance(value, bool):
        return "bool"
    if key.endswith("_id") and isinstance(value, int):
        return "id"  # Discord ids are bigger than a browser can hold as a number
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, list):
        return "list"
    return "str"


def build_schema(text: str | None = None) -> list[Section]:
    if text is None:
        text = example_path().read_text(encoding="utf-8")
    defaults = tomllib.loads(text)
    sections: dict[str, Section] = {}
    current: Section | None = None
    block: list[str] = []  # comment lines waiting for what they describe
    last_help = ""  # keys written one under the other share their comment
    after_header = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            if not block:
                last_help = ""
            block.append(line.lstrip("#").strip())
            continue
        if not line:
            if after_header and current is not None and block:
                current.help = " ".join(part for part in block if part)
            block = []
            last_help = ""
            after_header = False
            continue
        header = _HEADER.match(line)
        if header:
            name = header.group(1).strip()
            current = Section(name, SECTION_TITLES.get(name, name))
            sections[name] = current
            block, last_help, after_header = [], "", True
            continue
        key = _KEY.match(line)
        if key and current is not None:
            after_header = False
            name = key.group(1)
            if block:
                last_help = " ".join(part for part in block if part)
                block = []
            node: Any = defaults
            for part in current.name.split("."):
                node = node.get(part, {})
            value = node.get(name)
            kind = _kind(current.name, name, value)
            current.fields.append(
                Field(
                    key=name,
                    kind=kind,
                    default="" if kind == "secret" else (str(value) if kind == "id" else value),
                    help=last_help,
                    choices=list(
                        CHOICES.get(
                            (current.name, name), LIST_CHOICES.get((current.name, name), [])
                        )
                    ),
                    devices=DEVICES.get((current.name, name), ""),
                    lang=VOICE_FIELDS.get((current.name, name), ""),
                )
            )
    order = {name: index for index, name in enumerate(SECTION_TITLES)}
    return sorted(
        (s for s in sections.values() if s.fields), key=lambda s: order.get(s.name, len(order))
    )


def schema_json(sections: list[Section]) -> list[dict[str, Any]]:
    return [
        {
            "name": s.name,
            "title": s.title,
            "help": s.help,
            "fields": [
                {
                    "key": f.key,
                    "kind": f.kind,
                    "default": f.default,
                    "help": f.help,
                    "choices": f.choices,
                    "devices": f.devices,
                    "lang": f.lang,
                }
                for f in s.fields
            ],
        }
        for s in sections
    ]
