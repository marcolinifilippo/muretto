"""``muretto replay --check``: a whole recording through every module, as fast as it goes.

The packets are handed to the telemetry module directly and the program runs on a
simulated clock: waiting costs nothing, but every time-based rule (how long a message is
worth saying, the quiet stretch, cooldowns, the time a sentence takes to say) sees the
times of the recording. Nothing leaves the computer: no socket, no Discord, no
microphone, no speaker (the radio speaks into a fake that only takes its time), no
model. The configuration is the default one; laps and reports go to a temporary folder.

The result, for every session of the recording: what the engineer wanted to say, what
was said (with lap and time), what was dropped and why, and the errors.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import random
import selectors
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from muretto.core.interfaces import AudioClip

SYNTH_S = 0.5  # what synthesizing a sentence takes, about
WORDS_PER_S = 2.5
BEEPS_S = 0.6  # the radio beeps around a call
SAMPLE_RATE_HZ = 100  # the fake audio only has to be the right length
REPEAT_WINDOW_S = 60.0
TAIL_S = 130.0  # after the last packet, for what is still waiting to be said
BOUNDARY_TYPES = ("briefing.session", "debrief.session")


class SimClock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class _SimSelector(selectors.DefaultSelector):
    """Never sleeps: the time the loop would wait is added to the clock."""

    def __init__(self, clock: SimClock) -> None:
        super().__init__()
        self._clock = clock

    def select(self, timeout: float | None = None):  # type: ignore[no-untyped-def]
        events = super().select(0)
        if not events and timeout:
            self._clock.now += timeout
        return events


class _SimLoop(asyncio.SelectorEventLoop):
    def __init__(self, clock: SimClock) -> None:
        super().__init__(_SimSelector(clock))
        self._sim_clock = clock
        # Times are Unix seconds, where a float cannot tell nanoseconds apart.
        self._clock_resolution = 1e-5

    def time(self) -> float:
        return self._sim_clock.now


class FakeSpeech:
    def synthesize(self, text: str, lang: str) -> AudioClip:
        seconds = len(text.split()) / WORDS_PER_S + BEEPS_S
        return AudioClip(b"\x00\x00" * int(seconds * SAMPLE_RATE_HZ), SAMPLE_RATE_HZ)


class FakeOutput:
    """A speaker that only takes the time the sentence would."""

    def __init__(self) -> None:
        self._stop: asyncio.Event | None = None

    def play(self, audio: AudioClip) -> None:  # the simulation awaits play_async instead
        raise RuntimeError("the fake output plays only inside the simulation")

    async def play_async(self, audio: AudioClip) -> None:
        self._stop = asyncio.Event()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop.wait(), audio.duration_s)
        self._stop = None

    def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()


class FakeMic:
    device_name = "none"

    def start(self) -> None:
        pass

    def stop(self) -> AudioClip:
        return AudioClip(b"", 16000)


class FakeSpeechToText:
    def transcribe(self, audio: AudioClip, lang: str) -> str:
        return ""


async def _inline_to_thread(func, /, *args, **kwargs):  # type: ignore[no-untyped-def]
    """``asyncio.to_thread`` without the thread: the simulated time must not run while a
    thread works. Playing and synthesizing take simulated time instead."""
    owner = getattr(func, "__self__", None)
    if isinstance(owner, FakeOutput) and func.__name__ == "play":
        return await owner.play_async(*args)
    if isinstance(owner, FakeSpeech):
        await asyncio.sleep(SYNTH_S)
    return func(*args, **kwargs)


class _Errors(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.found: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        text = f"{record.name}: {record.getMessage()}"
        if record.exc_info and record.exc_info[1] is not None:
            text += f" [{type(record.exc_info[1]).__name__}: {record.exc_info[1]}]"
        self.found.append(text)


class Session:
    """What one session of the recording produced."""

    def __init__(self, info: Any, started_s: float) -> None:
        self.track = getattr(info, "track_name", None)
        self.kind = info.session_type.value if info is not None else "unknown"
        self.total_laps = getattr(info, "total_laps", None)
        self.started_s = started_s
        self.ended = False
        self.laps = 0
        self.events: Counter[str] = Counter()
        self.outcomes: Counter[tuple[str, str]] = Counter()
        self.texts: list[dict[str, Any]] = []
        self.lost: list[dict[str, Any]] = []
        self.errors: list[str] = []

    def as_dict(self) -> dict[str, Any]:
        by_outcome: dict[str, dict[str, int]] = {}
        for (outcome, kind), count in sorted(self.outcomes.items()):
            by_outcome.setdefault(outcome, {})[kind] = count
        return {
            "track": self.track,
            "type": self.kind,
            "total_laps": self.total_laps,
            "laps_seen": self.laps,
            "started_s": round(self.started_s),
            "ended": self.ended,
            "events_created": dict(sorted(self.events.items())),
            "outcomes": by_outcome,
            "messages_per_lap": self.messages_per_lap(),
            "critical_lost": self.lost,
            "repeated": self.repeated(),
            "coach_per_lap": self.coach_per_lap(),
            "errors": self.errors,
            "texts": self.texts,
        }

    def messages_per_lap(self) -> float | None:
        """Sentences said for every lap of the player (the talks before and after aside)."""
        said = [t for t in self.texts if t["type"] not in BOUNDARY_TYPES]
        return round(len(said) / self.laps, 2) if self.laps else None

    def coach_per_lap(self) -> int:
        """The most pieces of driving advice said in one lap."""
        per_lap = Counter(
            t["lap"]
            for t in self.texts
            if t["type"].startswith(("coach.mistake", "coach.lap_loss"))
        )
        return max(per_lap.values(), default=0)

    def repeated(self) -> list[dict[str, Any]]:
        """Sentences said again within a minute (answers and confirmations aside)."""
        last: dict[str, float] = {}
        found = []
        for item in self.texts:
            if item["type"] in ("control", "answer"):
                continue
            before = last.get(item["text"])
            if before is not None and item["t_s"] - before < REPEAT_WINDOW_S:
                found.append(item)
            last[item["text"]] = item["t_s"]
        return found


class Recorder:
    """Listens to the bus and to the radio and sorts everything by session."""

    def __init__(self, clock: SimClock) -> None:
        self.clock = clock
        self.sessions: list[Session] = []
        self.first: float | None = None
        self.lap: int | None = None
        self.errors: list[str] = []  # outside any session

    @property
    def now_s(self) -> float:
        return self.clock.now - (self.first or self.clock.now)

    @property
    def current(self) -> Session | None:
        return self.sessions[-1] if self.sessions else None

    def on_session_started(self, info: Any) -> None:
        self.sessions.append(Session(info, self.now_s))
        self.lap = None

    def on_session_ended(self, _: Any) -> None:
        if self.current is not None:
            self.current.ended = True

    def on_state(self, state: Any) -> None:
        self.lap = state.player.current_lap
        session = self.current
        if session is not None:
            session.laps = max(session.laps, self.lap or 0)
            session.total_laps = state.session.total_laps or session.total_laps

    def on_event(self, event: Any) -> None:
        if self.current is not None:
            self.current.events[event.type] += 1

    def outcome(self, kind: str, outcome: str, message: Any) -> None:
        session = self.current
        if session is None:
            return
        session.outcomes[outcome, kind] += 1
        if message is None:
            return
        item = {
            "t_s": round(self.now_s, 1),
            "lap": self.lap,
            "type": kind,
            "priority": message.priority.name,
            "text": message.text,
        }
        if outcome == "spoken":
            session.texts.append(item)
        elif message.priority.name == "CRITICAL" and outcome != "duplicate":
            session.lost.append({**item, "why": outcome})


async def _run(
    packets: Iterable[tuple[float, bytes]], clock: SimClock, folder: Path, recorder: Recorder
) -> None:
    from muretto.aids.module import AidsModule
    from muretto.app import AppContext
    from muretto.coach.module import CoachModule
    from muretto.conversation.config import ConversationConfig
    from muretto.conversation.llm import ChainClient
    from muretto.conversation.module import ConversationModule
    from muretto.core import bus as topics
    from muretto.core.bus import EventBus
    from muretto.core.catalog import Catalog
    from muretto.core.config import load_config
    from muretto.engineer.module import EngineerModule
    from muretto.progress.module import ProgressModule
    from muretto.radio.module import RadioModule
    from muretto.report.module import ReportModule
    from muretto.strategy.module import StrategyModule
    from muretto.telemetry.module import TelemetryModule

    path = folder / "config.toml"
    path.write_text(
        f"[coach]\nlibrary_directory = {json.dumps(str(folder / 'laps'))}\n"
        f"[report]\ndirectory = {json.dumps(str(folder / 'sessions'))}\nopen_report = false\n",
        encoding="utf-8",
    )
    # Seeded: two runs of the same code say the same words, so results can be compared.
    ctx = AppContext(load_config(path), EventBus(), Catalog.load(rng=random.Random(0)))
    bus = ctx.bus

    telemetry = TelemetryModule(ctx)
    radio = RadioModule(ctx, FakeSpeech(), FakeOutput(), clock)
    note = radio._note

    def noted(kind: str, outcome: str, message: Any) -> None:
        recorder.outcome(kind, outcome, message)
        note(kind, outcome, message)

    radio._note = noted  # type: ignore[method-assign]
    conversation = ConversationModule(
        ctx,
        ConversationConfig(beeps=False),
        FakeMic(),
        FakeSpeechToText(),
        ChainClient([]),
        clock=clock,
    )
    # Before the modules: at a session's edges the counts must change before they talk.
    bus.subscribe(topics.SESSION_STARTED, recorder.on_session_started)
    bus.subscribe(topics.STATE_UPDATED, recorder.on_state)
    modules = [
        StrategyModule(ctx),
        AidsModule(ctx, clock),
        radio,
        CoachModule(ctx),
        EngineerModule(ctx, clock),
        ProgressModule(ctx),
        conversation,
        ReportModule(ctx, clock),
    ]
    for module in modules:
        await module.start()
    bus.subscribe(topics.SESSION_ENDED, recorder.on_session_ended)
    bus.subscribe(topics.ENGINEER_EVENT, recorder.on_event)
    tasks = [
        asyncio.create_task(telemetry._publish_loop()),
        asyncio.create_task(telemetry._event_loop()),
    ]
    try:
        for timestamp, data in packets:
            if recorder.first is None:
                recorder.first = clock.now = timestamp
            if timestamp - clock.now > 0.02:
                await asyncio.sleep(timestamp - clock.now)
            else:
                await asyncio.sleep(0)
            telemetry._on_packet(data, timestamp)
        await asyncio.sleep(TAIL_S)
    finally:
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for module in reversed(modules):
            await module.stop()


def check(packets: Iterable[tuple[float, bytes]], *, laps: Path | None = None) -> dict[str, Any]:
    """Run ``(timestamp, packet)`` pairs through the modules. ``laps``: a lap library to
    start from (copied: the original is not touched)."""
    clock = SimClock()
    recorder = Recorder(clock)
    errors = _Errors()
    root = logging.getLogger()
    saved = (time.time, time.monotonic, asyncio.to_thread, root.level)
    loop = _SimLoop(clock)
    with tempfile.TemporaryDirectory(prefix="muretto-check-") as temporary:
        folder = Path(temporary)
        if laps is not None and laps.is_dir():
            shutil.copytree(laps, folder / "laps")
        root.addHandler(errors)
        time.time = time.monotonic = clock  # type: ignore[assignment]
        asyncio.to_thread = _inline_to_thread  # type: ignore[assignment]
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(_run(packets, clock, folder, recorder))
        finally:
            time.time, time.monotonic, asyncio.to_thread = saved[:3]
            asyncio.set_event_loop(None)
            loop.close()
            root.removeHandler(errors)
    # An error is filed under the last session: enough to know where to look.
    if recorder.current is not None:
        recorder.current.errors = errors.found
    return {
        "errors": errors.found,
        "duration_s": math.floor(recorder.now_s),
        "sessions": [session.as_dict() for session in recorder.sessions],
    }


def summary(result: dict[str, Any]) -> str:
    """The result in a few lines for every session."""
    lines = [f"{result['duration_s'] / 60:.0f} minutes, errors: {len(result['errors'])}"]
    for session in result["sessions"]:
        outcomes = session["outcomes"]
        totals = ", ".join(f"{name} {sum(kinds.values())}" for name, kinds in outcomes.items())
        lines.append(
            f"- {session['type']} at {session['track']}: {session['laps_seen']} laps"
            f"{'' if session['ended'] else ' (no end)'}; {totals or 'nothing'}; "
            f"per lap {session['messages_per_lap']}; critical lost "
            f"{len(session['critical_lost'])}; repeated {len(session['repeated'])}; "
            f"coach per lap max {session['coach_per_lap']}"
        )
        for name in ("spoken", "filtered", "expired"):
            kinds = outcomes.get(name)
            if kinds:
                lines.append(f"    {name}: " + ", ".join(f"{k} {n}" for k, n in kinds.items()))
    return "\n".join(lines)


def texts(result: dict[str, Any]) -> str:
    """Everything said, session by session, with lap and time."""
    lines = []
    for session in result["sessions"]:
        lines.append(f"\n== {session['type']} at {session['track']}")
        for item in session["texts"]:
            minutes, seconds = divmod(int(item["t_s"]), 60)
            lines.append(
                f"[{minutes:3d}:{seconds:02d} lap {item['lap']}] {item['type']} "
                f"({item['priority']}): {item['text']}"
            )
    return "\n".join(lines) + "\n"
