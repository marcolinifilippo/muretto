"""What a race lets through: levels, order, and the counts in the log."""

from __future__ import annotations

import dataclasses
import logging

import pytest

from muretto.aids import module as aids_module
from muretto.aids.policy import AidsPolicy
from muretto.app import AppContext
from muretto.coach.summary import advice
from muretto.core.bus import EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.testing import sample_coach_summary
from muretto.core.types import (
    EngineerEvent,
    MessageSource,
    Priority,
    RadioMessage,
    SessionType,
)
from muretto.radio import module as radio_module
from muretto.radio.module import RadioModule

PHRASES = {
    "it": {
        "coach.mistake": ("Frena dopo.",),
        "gap.ahead_closing": ("Ti avvicini.",),
        "strategy.box": ("Ai box.",),
        "system.radio_muted": ("Silenzio radio.",),
        "system.verbosity_essential": ("Essenziale.",),
    }
}


@pytest.fixture(autouse=True)
def policy(monkeypatch):
    def use(**aids):
        monkeypatch.setattr(aids_module, "_active", None)
        found = AidsPolicy(Config(path=None, raw={"aids": aids}).section("aids", _aids_config()))
        found.session_type = SessionType.RACE
        monkeypatch.setattr(aids_module, "_active", found)

    use()
    return use


def _aids_config():
    from muretto.aids.config import AidsConfig

    return AidsConfig


def radio(verbosity="normal", now=(1000.0,)):
    ctx = AppContext(
        config=Config(path=None, raw={"radio": {"verbosity": verbosity}}),
        bus=EventBus(),
        catalog=Catalog(PHRASES),
    )
    return RadioModule(ctx, tts=None, output=None, clock=lambda: now[0])


def event(kind, priority=Priority.NORMAL):
    return EngineerEvent(
        type=kind, priority=priority, data={}, dedupe_key=kind, valid_for_s=30, timestamp=1000.0
    )


def waiting(module):
    said = []
    while (item := module.queue.pop()) is not None:
        said.append(item.kind)
    return said


def test_the_coach_comes_after_strategy_and_gaps_of_the_same_priority():
    module = radio()
    for kind in ("coach.mistake", "gap.ahead_closing", "strategy.box"):
        module.on_engineer_event(event(kind))
    assert waiting(module) == ["gap.ahead_closing", "strategy.box", "coach.mistake"]


def test_a_level_chosen_for_an_aid_counts_over_the_verbosity(policy):
    module = radio("normal")
    module.on_engineer_event(event("coach.mistake", Priority.LOW))
    assert waiting(module) == []
    policy(coach={"race": "full"})
    module.on_engineer_event(event("coach.mistake", Priority.LOW))
    assert waiting(module) == ["coach.mistake"]


def test_asking_for_less_by_voice_wins_and_a_new_session_goes_back_to_the_config(policy):
    policy(coach={"race": "full"})
    module = radio("normal")
    module.on_radio_control("less")
    waiting(module)  # the confirmation
    module.on_engineer_event(event("coach.mistake", Priority.LOW))
    assert waiting(module) == []
    module.on_radio_control("mute")
    assert module.muted
    module.on_session_started()
    assert (module.verbosity, module.muted) == ("normal", False)


async def test_the_panel_can_read_how_much_the_radio_says():
    assert radio_module.status() is None
    ctx = AppContext(config=Config(path=None), bus=EventBus(), catalog=Catalog(PHRASES))

    class Silent:
        def play(self, audio):
            pass

        def stop(self):
            pass

    module = RadioModule(ctx, tts=None, output=Silent())
    await module.start()
    try:
        assert radio_module.status() == {"verbosity": "normal", "muted": False}
    finally:
        await module.stop()
    assert radio_module.status() is None


def test_the_log_counts_what_was_said_and_dropped_by_type(caplog):
    module = radio()
    module.on_engineer_event(event("coach.mistake", Priority.LOW))
    module.on_engineer_event(event("strategy.box"))
    module.on_session_ended()
    with caplog.at_level(logging.INFO, logger="muretto.radio.module"):
        module.on_session_started()
    line = next(m for m in caplog.messages if m.startswith("Radio this session:"))
    assert "filtered 1 (coach.mistake 1)" in line
    assert "cleared 1 (strategy.box 1)" in line


def test_the_same_sentence_is_not_said_twice_within_the_window():
    now = [1000.0]
    module = radio(now=now)
    message = RadioMessage(
        text="Hanno più batteria.",
        lang="it",
        priority=Priority.NORMAL,
        valid_for_s=30,
        source=MessageSource.RULE,
    )
    assert module.queue.push(message, dedupe_key="a") == "queued"
    module.queue.start(module.queue.pop())
    module.queue.finish()
    now[0] += 30
    assert module.queue.push(message, dedupe_key="b") == "duplicate"
    now[0] += 40
    again = dataclasses.replace(message, valid_for_s=90)
    assert module.queue.push(again, dedupe_key="c") == "queued"


def test_a_coach_mistake_in_a_race_is_loud_enough_to_be_heard():
    found = advice(sample_coach_summary(), SessionType.RACE, speak_in_race=True, min_loss_s=0.15)
    module = radio("normal")
    assert module.queue.push(
        RadioMessage(
            text="x", lang="it", priority=found.priority, valid_for_s=30, source=MessageSource.RULE
        )
    ) == ("queued")
