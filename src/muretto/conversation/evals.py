"""Test questions with expected answers, to check routing and compare models.

Local cases run offline in a blink. Model cases call the configured providers:
with no provider configured they are reported as skipped, not failed.
"""

from __future__ import annotations

import dataclasses
import re
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from muretto.core.testing import sample_race_state
from muretto.core.types import RaceState

from .llm import ChainClient, LLMError
from .local import RadioCommand, answer
from .module import build_messages

EVALS_DIR = Path(__file__).parent
MAX_SENTENCES = 2


@dataclass(frozen=True, slots=True)
class Case:
    question: str
    scenario: str = "sample"
    local: str | None = None
    contains: list[list[str]] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Result:
    case: Case
    ok: bool | None  # None: skipped
    answer: str
    detail: str = ""
    provider: str | None = None
    seconds: float | None = None


def load_cases(lang: str = "it", path: Path | None = None) -> list[Case]:
    path = path or EVALS_DIR / f"evals_{lang}.toml"
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    return [Case(**item) for item in raw.get("case", [])]


def scenario(name: str) -> RaceState | None:
    if name == "no_state":
        return None
    if name == "leader":
        return sample_race_state(player_position=1)
    if name == "last":
        return sample_race_state(player_position=20)
    state = sample_race_state()
    # The sample fills fuel_remaining_laps as fuel on board; the game sends the
    # margin over the race distance. Use a realistic margin.
    margin = -0.8 if name == "fuel_short" else 1.2
    player = dataclasses.replace(state.player, fuel_remaining_laps=margin)
    if name == "no_tyre_data":
        player = dataclasses.replace(player, wear_pct=None, compound_visual=None)
    elif name not in ("sample", "fuel_short"):
        raise ValueError(f"unknown scenario {name!r}")
    return dataclasses.replace(state, player=player)


def count_sentences(text: str) -> int:
    # A decimal point ("1.8") does not end a sentence.
    return len([p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p])


def check_model_answer(case: Case, text: str) -> str:
    """Empty string if the answer is right, else why it is not."""
    lowered = text.casefold()
    problems = []
    for group in case.contains:
        if not any(word.casefold() in lowered for word in group):
            problems.append(f"missing one of {group}")
    for word in case.absent:
        if word.casefold() in lowered:
            problems.append(f"contains {word!r}")
    if count_sentences(text) > MAX_SENTENCES:
        problems.append(f"more than {MAX_SENTENCES} sentences")
    return "; ".join(problems)


def run_case(case: Case, catalog: Any, client: ChainClient | None, lang: str) -> Result:
    state = scenario(case.scenario)
    local = answer(case.question, state)
    if isinstance(local, RadioCommand):
        text = f"radio.{local.name}"
        ok = case.local == text
        detail = "" if ok else f"radio command {text}, expected {case.local or 'the model'}"
        return Result(case, ok, text, detail, provider="local", seconds=0.0)
    if case.local is not None:
        if local is None:
            return Result(case, False, "", "went to the model, expected a local answer")
        text = catalog.render(local.type, local.data, lang)
        if local.type != case.local:
            return Result(case, False, text, f"local {local.type}, expected {case.local}")
        return Result(case, True, text, provider="local", seconds=0.0)
    if local is not None:
        text = catalog.render(local.type, local.data, lang)
        return Result(case, False, text, f"answered locally ({local.type}), expected the model")
    if client is None or not client.providers:
        return Result(case, None, "", "no language model configured")
    messages = build_messages(lang, state, [], [], case.question)
    started = time.perf_counter()
    first: float | None = None
    pieces: list[str] = []
    try:
        for chunk in client.stream(messages, 120):
            if first is None:
                first = time.perf_counter() - started
            pieces.append(chunk.text)
    except LLMError as exc:
        return Result(case, False, "", f"no answer: {exc}")
    text = "".join(pieces).strip()
    problem = check_model_answer(case, text)
    return Result(case, not problem, text, problem, client.last_provider, first)
