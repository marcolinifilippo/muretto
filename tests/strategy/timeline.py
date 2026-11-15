"""A whole simulated race seen by the strategy engine, offline and in one go.

The simulator's packets go through the real parser, state builder and event
translator, exactly as in ``muretto run`` but without sockets or waiting. Time is
the simulator's clock, so the same seed always gives the same engineer events.

The reference timeline in ``data/sim_timeline.json`` is checked by
``test_timeline.py``. After a deliberate change to the rules, write it again with::

    uv run python -m tests.strategy.timeline

and look at the diff before committing it.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path
from typing import Any

from muretto.core.types import EngineerEvent, GameEvent, GameEventType, RaceState, SessionType
from muretto.sim.command import frames
from muretto.sim.race import SimRace
from muretto.strategy import rules
from muretto.strategy.config import StrategyConfig
from muretto.strategy.engine import StrategyEngine
from muretto.telemetry.events import EventTranslator
from muretto.telemetry.packets import PacketEvent, Parser
from muretto.telemetry.recording import read_recording
from muretto.telemetry.state import StateBuilder

REFERENCE = Path(__file__).parent / "data" / "sim_timeline.json"
LAPS = 12
SEED = 1
# One simulator step of 0.5 s per send instant, so a state every 0.5 s of race
# time. Live it is 5 a second (``publish_hz``): the rules must not depend on it,
# and encoding the packets is what makes the simulated race slow to build.
SPEED = 10.0

Input = RaceState | GameEvent


@functools.cache
def sim_inputs(laps: int = LAPS, seed: int = SEED) -> tuple[Input, ...]:
    """What the engine receives during the simulated race, in order. Built once."""
    race = SimRace(laps, seed)
    parser, builder, translator = Parser(), StateBuilder(), EventTranslator()
    found: list[Input] = []
    for datagrams, _ in frames(race, speed=SPEED):
        now = race.time_s
        for data in datagrams:
            packet = parser.parse(data)
            if isinstance(packet, PacketEvent):
                for game_event in translator.translate(packet, now):
                    if game_event.type is GameEventType.OVERTAKE and not racing(builder):
                        continue  # as the telemetry module does
                    found.append(game_event)
            elif packet is not None:
                builder.feed(packet, now)
        state = builder.snapshot()
        if state is not None:
            found.append(state)
    return tuple(found)


RECORDING = Path(__file__).parent.parent / "telemetry" / "data" / "silverstone_quali_race.murec.gz"


@functools.cache
def recording_inputs(path: Path = RECORDING) -> tuple[Input, ...]:
    """What the engine receives while a recorded session is played back, in order.

    A state after every packet that changes it: denser than live, never sparser.
    """
    parser, builder, translator = Parser(), StateBuilder(), EventTranslator()
    found: list[Input] = []
    for timestamp, data in read_recording(path):
        packet = parser.parse(data)
        if isinstance(packet, PacketEvent):
            for game_event in translator.translate(packet, timestamp):
                if game_event.type is GameEventType.OVERTAKE and not racing(builder):
                    continue
                found.append(game_event)
        elif packet is not None and builder.feed(packet, timestamp):
            state = builder.snapshot()
            if state is not None:
                found.append(state)
    return tuple(found)


def feed(engine: StrategyEngine, inputs: tuple[Input, ...]) -> list[EngineerEvent]:
    found: list[EngineerEvent] = []
    for item in inputs:
        if isinstance(item, GameEvent):
            found.extend(engine.on_game_event(item))
        else:
            found.extend(engine.on_state(item))
    return found


class SimRun:
    """The simulated race fed to an engine (by default the shipped rules)."""

    def __init__(
        self, engine: StrategyEngine | None = None, laps: int = LAPS, seed: int = SEED
    ) -> None:
        self.engine = engine or StrategyEngine(
            rules.all_rules(), rules.all_specs(), StrategyConfig()
        )
        self.events: list[EngineerEvent] = []
        self.states = 0
        for item in sim_inputs(laps, seed):
            if isinstance(item, GameEvent):
                self.events.extend(self.engine.on_game_event(item))
            else:
                self.states += 1
                self.events.extend(self.engine.on_state(item))

    def timeline(self) -> list[dict[str, Any]]:
        return [entry(event) for event in self.events]


def racing(builder: StateBuilder) -> bool:
    info = builder.session_info()
    return info is not None and info.session_type is SessionType.RACE


def entry(event: EngineerEvent) -> dict[str, Any]:
    return {
        "t": round(event.timestamp, 1),
        "lap": event.lap,
        "type": event.type,
        "priority": event.priority.name,
        "key": event.dedupe_key,
        "data": dict(event.data),
    }


def load_reference() -> list[dict[str, Any]]:
    return json.loads(REFERENCE.read_text(encoding="utf-8"))


def write_reference(timeline: list[dict[str, Any]]) -> None:
    text = json.dumps(timeline, indent=1, ensure_ascii=False)
    REFERENCE.write_text(text + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    run = SimRun()
    write_reference(run.timeline())
    print(f"{REFERENCE}: {len(run.events)} events from {run.states} states")
