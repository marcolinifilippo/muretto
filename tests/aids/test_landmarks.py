"""Braking boards: marking them corner by corner, the file, and the advice told with them."""

from __future__ import annotations

import json

import pytest

from muretto.aids.config import AidsConfig
from muretto.aids.landmarks import (
    Calibrator,
    LandmarkError,
    LandmarkStore,
    TrackLandmarks,
    parse,
    spoken_sign,
)
from muretto.coach.corners import Corner, CornerMap

TERMS = {
    "after": "{m} metres after the {board}",
    "before": "{m} metres before the {board}",
    "at": "at the {board}",
}


def corner_map() -> CornerMap:
    corners = (
        Corner(index=1, apex_m=500.0, entry_m=400.0, min_speed_kph=80.0),
        Corner(index=2, apex_m=1500.0, entry_m=1400.0, min_speed_kph=120.0, number="7"),
    )
    return CornerMap(track_length_m=3000.0, corners=corners)


def test_three_presses_toward_a_corner_are_the_150_100_and_50():
    marking = Calibrator(corner_map())
    first = marking.press(350.0)
    second = marking.press(400.0)
    third = marking.press(450.0)
    assert [(p.board, p.corner) for p in (first, second, third)] == [
        (150, "1"),
        (100, "1"),
        (50, "1"),
    ]
    assert marking.complete() == ["1"]
    assert marking.missing() == ["7"]


def test_a_press_far_from_every_corner_is_not_marked():
    marking = Calibrator(corner_map())
    assert marking.press(900.0).status == "far"  # 600 m before corner 7
    assert marking.marked == {}


def test_the_line_is_crossed_when_a_corner_is_just_after_it():
    corners = (Corner(index=1, apex_m=80.0, entry_m=10.0, min_speed_kph=70.0),)
    marking = Calibrator(CornerMap(track_length_m=3000.0, corners=corners))
    assert marking.press(2950.0).corner == "1"  # 130 m to the apex, across the line


def test_a_second_pass_starts_the_corner_again():
    marking = Calibrator(corner_map())
    for d in (350.0, 400.0, 450.0):
        marking.press(d)
    again = marking.press(340.0)  # next lap: the first board again
    assert (again.status, again.board) == ("ok", 150)
    assert marking.marked["1"] == {150: 340.0}


def test_the_advice_is_told_against_the_nearest_board():
    track = TrackLandmarks(3000.0, {"1": {150: 350.0, 100: 400.0, 50: 450.0}})
    assert spoken_sign(TERMS, track, "1", 410.0) == "10 metres after the 100"
    assert spoken_sign(TERMS, track, "1", 392.0) == "10 metres before the 100"
    assert spoken_sign(TERMS, track, "1", 401.0) == "at the 100"
    assert spoken_sign(TERMS, track, "1", 700.0) is None  # no board within 60 m
    assert spoken_sign(TERMS, track, "9", 410.0) is None  # no boards for that corner
    assert spoken_sign(TERMS, None, "1", 410.0) is None


def test_boards_are_found_across_the_line():
    track = TrackLandmarks(3000.0, {"1": {100: 2990.0}})
    assert spoken_sign(TERMS, track, "1", 10.0) == "20 metres after the 100"


def test_the_store_keeps_corners_and_a_new_layout_starts_again(tmp_path):
    store = LandmarkStore(tmp_path / "laps" / "landmarks.json")
    assert store.read() == {}
    store.set_corner("monza", 5793.0, "1", {150: 10.0, 100: 60.0, 50: 110.0})
    store.set_corner("monza", 5793.0, "2", {150: 210.0})
    assert sorted(store.track("monza").corners) == ["1", "2"]
    store.set_corner("monza", 4000.0, "1", {150: 10.0})  # another layout
    assert list(store.track("monza").corners) == ["1"]
    assert store.overview() == [{"track": "monza", "corners": 1, "complete": 0}]


def test_an_exported_file_fills_only_what_is_missing(tmp_path):
    mine = LandmarkStore(tmp_path / "mine.json")
    mine.set_corner("monza", 5793.0, "1", {150: 1.0, 100: 2.0, 50: 3.0})
    theirs = LandmarkStore(tmp_path / "theirs.json")
    theirs.set_corner("monza", 5793.0, "1", {150: 9.0})
    theirs.set_corner("monza", 5793.0, "2", {150: 8.0})
    theirs.set_corner("spa", 7004.0, "1", {100: 7.0})
    result = mine.merge(theirs.export_text())
    assert result == {"added": 2, "kept": 1}
    assert mine.track("monza").corners["1"] == {150: 1.0, 100: 2.0, 50: 3.0}
    assert mine.track("spa").corners["1"] == {100: 7.0}


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        json.dumps({"version": 2, "tracks": {}}),
        json.dumps({"version": 1, "tracks": {"../x": {"length_m": 3000, "corners": {}}}}),
        json.dumps({"version": 1, "tracks": {"a": {"length_m": 3000, "corners": {"1": {"7": 1}}}}}),
        json.dumps(
            {"version": 1, "tracks": {"a": {"length_m": 3000, "corners": {"1": {"50": 4000}}}}}
        ),
        json.dumps(
            {"version": 1, "tracks": {"a": {"length_m": 3000, "corners": {"1": {"50": True}}}}}
        ),
    ],
)
def test_a_file_that_is_not_ours_is_refused(text):
    with pytest.raises(LandmarkError):
        parse(text)


def test_a_damaged_file_reads_as_empty(tmp_path):
    path = tmp_path / "landmarks.json"
    path.write_text("{", encoding="utf-8")
    assert LandmarkStore(path).read() == {}


def test_landmarks_are_an_aid_with_three_columns():
    config = AidsConfig(landmarks={"race": "off"})
    assert config.level("landmarks", "race") == "off"
    assert config.level("landmarks", "time_trial") == "auto"
    with pytest.raises(ValueError):
        AidsConfig(landmarks={"race": "full"})  # a switch: no levels
    with pytest.raises(ValueError):
        AidsConfig(landmark_action=0)


# --- the module: marking while driving, and the advice with the boards --------------------

import asyncio  # noqa: E402
import dataclasses  # noqa: E402
import time  # noqa: E402

from muretto.aids.module import AidsModule, request_landmarks, sign_for  # noqa: E402
from muretto.app import AppContext  # noqa: E402
from muretto.core.bus import ENGINEER_EVENT, GAME_EVENT, STATE_UPDATED, EventBus  # noqa: E402
from muretto.core.catalog import Catalog  # noqa: E402
from muretto.core.config import Config  # noqa: E402
from muretto.core.testing import sample_race_state  # noqa: E402
from muretto.core.types import (  # noqa: E402
    EngineerEvent,
    GameEvent,
    GameEventType,
    Priority,
    SessionType,
)


def module_in(tmp_path, **aids) -> tuple[AidsModule, EventBus, list[EngineerEvent]]:
    bus = EventBus()
    raw = {"aids": aids, "coach": {"library_directory": str(tmp_path)}}
    ctx = AppContext(config=Config(path=None, raw=raw), bus=bus, catalog=Catalog({}))
    module = AidsModule(ctx)
    module._read_corner_map = lambda track: corner_map()  # type: ignore[method-assign]
    spoken: list[EngineerEvent] = []
    bus.subscribe(ENGINEER_EVENT, spoken.append)
    return module, bus, spoken


def state_at(distance_m: float, lap: int = 1):
    base = sample_race_state()
    player = dataclasses.replace(
        base.player, lap_distance_m=distance_m, speed_kph=90.0, current_lap=lap, pit_status=None
    )
    session = dataclasses.replace(
        base.session,
        session_uid=7,
        session_type=SessionType.TIME_TRIAL,
        track_name="Monza",
        track_length_m=3000.0,
    )
    return dataclasses.replace(base, timestamp=time.time(), player=player, session=session)


def press(action: int = 5):
    return GameEvent(
        type=GameEventType.UDP_ACTION,
        timestamp=time.time(),
        data={"action": action, "pressed": True},
    )


async def test_marking_the_boards_while_driving_says_each_one_and_saves_the_corner(tmp_path):
    module, bus, spoken = module_in(tmp_path)
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state_at(100.0))  # the module learns the track
        assert request_landmarks(True)
        await asyncio.sleep(0.1)
        for distance in (350.0, 400.0, 450.0):
            await bus.publish(STATE_UPDATED, state_at(distance))
            await bus.publish(GAME_EVENT, press())
        await bus.publish(GAME_EVENT, press(action=2))  # "repeat" is not ours
        await asyncio.sleep(0.1)
    finally:
        await module.stop()
    kinds = [e.type for e in spoken]
    assert kinds == ["landmarks.start", "landmarks.marked", "landmarks.marked", "landmarks.marked"]
    assert [e.data["board"] for e in spoken[1:]] == [150, 100, 50]
    assert spoken[1].data["corner"] == "1"
    assert all(e.priority is Priority.HIGH for e in spoken)
    saved = LandmarkStore(tmp_path / "landmarks.json").track("monza")
    assert saved is not None and saved.corners == {"1": {150: 350.0, 100: 400.0, 50: 450.0}}


async def test_a_press_with_no_marking_on_does_nothing(tmp_path):
    module, bus, spoken = module_in(tmp_path)
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state_at(350.0))
        await bus.publish(GAME_EVENT, press())
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    assert spoken == []


async def test_the_lap_ends_with_a_summary_of_the_corners_left(tmp_path):
    module, bus, spoken = module_in(tmp_path)
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state_at(100.0, lap=1))
        request_landmarks(True)
        await asyncio.sleep(0.1)
        for distance in (350.0, 400.0, 450.0):
            await bus.publish(STATE_UPDATED, state_at(distance, lap=1))
            await bus.publish(GAME_EVENT, press())
        await bus.publish(STATE_UPDATED, state_at(50.0, lap=2))
        await asyncio.sleep(0.1)
    finally:
        await module.stop()
    last = spoken[-1]
    assert last.type == "landmarks.summary"
    assert last.data == {"done": 1, "total": 2, "left": "7"}


async def test_without_a_corner_map_it_says_so_and_does_not_start(tmp_path):
    module, bus, spoken = module_in(tmp_path)
    module._read_corner_map = lambda track: None  # type: ignore[method-assign]
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, state_at(100.0))
        request_landmarks(True)
        await asyncio.sleep(0.1)
        await bus.publish(GAME_EVENT, press())
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    assert [e.type for e in spoken] == ["landmarks.no_map"]


def test_the_advice_event_gets_the_board_the_reference_brakes_at(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from muretto.coach.tools import latest

    module, _bus, _ = module_in(tmp_path)
    module._track = "monza"
    LandmarkStore(tmp_path / "landmarks.json").set_corner(
        "monza", 3000.0, "7", {150: 1250.0, 100: 1300.0, 50: 1350.0}
    )
    result = SimpleNamespace(
        corner=SimpleNamespace(label="7"), reference=SimpleNamespace(brake_point_m=1310.0)
    )
    monkeypatch.setattr(latest, "comparison", SimpleNamespace(corners=[result]))
    event = EngineerEvent(
        type="coach.mistake.brakes_early",
        priority=Priority.NORMAL,
        timestamp=0.0,
        valid_for_s=30.0,
        dedupe_key="k",
        data={"corner": "7"},
    )
    assert module.sign_for(event, TERMS) == "10 metres after the 100"
    other = dataclasses.replace(event, type="coach.mistake.lockup")
    assert module.sign_for(other, TERMS) is None  # not about the braking point
    module.policy.config.landmarks["time_trial"] = "off"
    module._column = "time_trial"
    assert module.sign_for(event, TERMS) is None  # the aid is off here


def test_without_the_module_there_is_no_sign():
    event = EngineerEvent(
        type="coach.mistake.brakes_early",
        priority=Priority.NORMAL,
        timestamp=0.0,
        valid_for_s=30.0,
        dedupe_key="k",
        data={"corner": "7"},
    )
    assert sign_for(event, TERMS) is None
