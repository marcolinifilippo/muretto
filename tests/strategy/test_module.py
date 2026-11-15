from types import SimpleNamespace

import pytest

from muretto.app import AppContext
from muretto.core.bus import ENGINEER_EVENT, GAME_EVENT, SESSION_STARTED, STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.types import EngineerEvent, GameEvent, GameEventType, Priority
from muretto.strategy import create_module, rules
from muretto.strategy.engine import Rule
from muretto.strategy.events import EventSpec
from tests.strategy.helpers import race_state

LAP = EventSpec(type="test.lap", priority=Priority.NORMAL, valid_for_s=10, cooldown_s=1000)
FLAG = EventSpec(type="test.flag", priority=Priority.CRITICAL, valid_for_s=10, cooldown_s=0)


@pytest.fixture
def fake_rules(monkeypatch):
    family = SimpleNamespace(
        SPECS=(LAP, FLAG),
        RULES=(
            Rule(name="lap", on_state=lambda ctx: [LAP.make(ctx.state)]),
            Rule(
                name="flag",
                on_event=lambda event, ctx: [FLAG.make(ctx.state, timestamp=event.timestamp)],
            ),
        ),
    )
    monkeypatch.setattr(rules, "FAMILIES", (family,))


def make_module(raw=None):
    ctx = AppContext(
        config=Config(path=None, raw=raw or {}), bus=EventBus(), catalog=Catalog.load()
    )
    published: list[EngineerEvent] = []
    ctx.bus.subscribe(ENGINEER_EVENT, published.append)
    return create_module(ctx), ctx.bus, published


async def test_states_and_game_events_become_engineer_events(fake_rules):
    module, bus, published = make_module()
    await module.start()
    await bus.publish(STATE_UPDATED, race_state(t=0))
    await bus.publish(STATE_UPDATED, race_state(t=1))  # same lap event: in cooldown
    await bus.publish(GAME_EVENT, GameEvent(type=GameEventType.RED_FLAG, timestamp=2.0))
    assert [e.type for e in published] == ["test.lap", "test.flag"]

    await bus.publish(SESSION_STARTED, race_state().session)  # forgets the cooldowns
    await bus.publish(STATE_UPDATED, race_state(t=3))
    assert [e.type for e in published] == ["test.lap", "test.flag", "test.lap"]

    await module.stop()
    await bus.publish(STATE_UPDATED, race_state(t=5000))
    assert len(published) == 3  # unsubscribed


async def test_the_strategy_section_is_read(fake_rules):
    module, _, _ = make_module({"strategy": {"max_events_per_lap": 7}})
    assert module.engine.config.max_events_per_lap == 7
