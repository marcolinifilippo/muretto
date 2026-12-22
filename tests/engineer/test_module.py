import asyncio
from dataclasses import replace
from pathlib import Path

from muretto.app import AppContext
from muretto.coach.library import LapLibrary
from muretto.core.bus import (
    ENGINEER_EVENT,
    LAP_COMPLETED,
    RADIO_MESSAGE,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
    EventBus,
)
from muretto.core.catalog import Catalog
from muretto.core.config import load_config
from muretto.core.types import MessageSource, Priority, SessionType
from muretto.engineer import create_module, tools
from muretto.engineer.module import active_module

from .test_losses import lap
from .test_talk import finished_race, race_start, with_player


def make(tmp_path: Path):
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        f'[coach]\nlibrary_directory = "{(tmp_path / "laps").as_posix()}"\n', encoding="utf-8"
    )
    config = load_config(config_file)
    ctx = AppContext(config=config, bus=EventBus(), catalog=Catalog.load())
    events = []
    ctx.bus.subscribe(ENGINEER_EVENT, events.append)
    return create_module(ctx), ctx.bus, events


def saved_laps(tmp_path: Path, state) -> None:
    """Three laps of the driver on this track, in the library, one of them slow in a corner."""
    library = LapLibrary(tmp_path / "laps")
    for number, brake in ((1, 400.0), (2, 330.0), (3, 330.0)):
        trace = lap(number, brake_at_m=brake)
        context = replace(
            trace.context,
            session_uid=11,
            track_id=state.session.track_id,
            track_name=state.session.track_name,
        )
        library.save(replace(trace, context=context))


async def test_the_briefing_is_said_once_when_the_session_starts(tmp_path):
    module, bus, events = make(tmp_path)
    state = replace(race_start(), session=replace(race_start().session, session_uid=7))
    saved_laps(tmp_path, state)
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state)
        await bus.publish(SESSION_STARTED, state.session)
        await bus.publish(SESSION_STARTED, state.session)  # the same session again
        async with asyncio.timeout(3):
            while not events:
                await asyncio.sleep(0.01)
        await asyncio.sleep(0.1)
    finally:
        await module.stop()
    assert len(events) == 1
    event = events[0]
    assert event.type == "briefing.session" and event.priority is Priority.NORMAL
    assert "curva" in event.data["text"] or "alla" in event.data["text"]  # the corner it loses at
    # Grid and tyres are not said again: the start call of the race has just said them.
    assert "Parti" not in event.data["text"]
    assert set(event.data) == {"text"}
    assert event.valid_for_s <= 60


async def test_a_briefing_asked_for_has_the_grid_and_the_tyres(tmp_path):
    module, _, _ = make(tmp_path)
    state = race_start()
    text = module.briefing_talk(state).text
    assert "Parti dalla posizione 6" in text and "medie" in text


async def test_a_one_shot_qualifying_has_its_debrief(tmp_path):
    module, bus, events = make(tmp_path)
    session = replace(race_start().session, session_uid=5, session_type=SessionType.QUALIFYING)
    state = with_player(
        replace(race_start(), session=session),
        best_lap_ms=None,  # the game has not sent it yet
        last_lap_ms=91_118,
        current_lap=2,
    )
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state)
        await bus.publish(SESSION_ENDED, state.session)
    finally:
        await module.stop()
    assert [e.type for e in events] == ["debrief.session"]


async def test_without_a_state_for_the_session_nothing_is_said(tmp_path, monkeypatch):
    monkeypatch.setattr("muretto.engineer.module.WAIT_FOR_DATA_S", 0.0)
    module, bus, events = make(tmp_path)
    await module.start()
    try:
        await bus.publish(SESSION_STARTED, replace(race_start().session, session_uid=9))
        await asyncio.sleep(0.2)
    finally:
        await module.stop()
    assert events == []


async def test_the_debrief_is_said_when_the_session_ends_with_the_laps_of_this_session(tmp_path):
    module, bus, events = make(tmp_path)
    state = replace(finished_race(), session=replace(finished_race().session, session_uid=5))
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state)
        for number, brake in ((1, 400.0), (2, 330.0), (3, 330.0)):
            trace = lap(number, brake_at_m=brake)
            context = replace(trace.context, session_uid=5)
            await bus.publish(LAP_COMPLETED, replace(trace, context=context))
        await bus.publish(SESSION_ENDED, state.session)
    finally:
        await module.stop()
    assert [e.type for e in events] == ["debrief.session"]
    text = events[0].data["text"]
    assert "posizione 4" in text and "Hai perso di più" in text and "Una sosta" in text
    assert events[0].dedupe_key == "debrief.5"


async def test_a_session_left_at_once_has_no_debrief(tmp_path):
    module, bus, events = make(tmp_path)
    state = with_player(
        replace(race_start(), session=replace(race_start().session, session_uid=5)),
        best_lap_ms=None,
        current_lap=1,
        stints=(),
    )
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state)
        await bus.publish(SESSION_ENDED, state.session)
    finally:
        await module.stop()
    assert events == []


async def test_the_tools_put_the_whole_talk_on_the_radio_and_give_the_model_the_figures(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(tools._sample, "on", False)  # an eval case may have turned it on
    module, bus, _ = make(tmp_path)
    spoken = []
    bus.subscribe(RADIO_MESSAGE, spoken.append)
    await module.start()
    try:
        assert active_module() is module
        out = await asyncio.to_thread(tools.talk_tool, finished_race(), {"which": "debrief"})
        assert out["on_the_radio"] == "debrief" and out["figures"]["position"] == 4
        assert "four words" in out["note"] and "say" not in out
        brief = await asyncio.to_thread(tools.talk_tool, race_start(), {"which": "briefing"})
        assert brief["figures"]["grid_position"] == 6
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    assert active_module() is None
    assert len(spoken) == 2
    assert "posizione 4" in spoken[0].text and "Parti dalla posizione 6" in spoken[1].text
    assert all(m.source is MessageSource.RULE and m.priority is Priority.NORMAL for m in spoken)
    assert tools.talk_tool(finished_race(), {"which": "briefing"}) == {
        "note": "the race engineer is not running"
    }


def test_the_tools_are_offered_to_the_model(tmp_path):
    from muretto.conversation.tools import default_registry

    make(tmp_path)  # creating the module registers the tools
    assert "engineer_talk" in set(default_registry().names())


async def test_the_qualifying_engineer_speaks_through_the_module(tmp_path):
    from .test_quali import state_with_my_best

    module, bus, events = make(tmp_path)
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state_with_my_best(None))
        await bus.publish(STATE_UPDATED, state_with_my_best(90_000))
    finally:
        await module.stop()
    assert [e.type for e in events] == ["quali.cut_info", "quali.cut_out_seconds"]
