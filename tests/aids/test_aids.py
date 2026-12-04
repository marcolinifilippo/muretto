from __future__ import annotations

import asyncio
import dataclasses
import time
from pathlib import Path

import pytest

from muretto.aids.config import AidsConfig
from muretto.aids.module import AidsModule, active_policy, request_reload
from muretto.aids.policy import AidsPolicy, column_of, kind_of
from muretto.app import AppContext
from muretto.core.bus import STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import ConfigError, load_config
from muretto.core.testing import sample_race_state
from muretto.core.types import EngineerEvent, Priority, SessionType


def event(kind: str, priority: Priority = Priority.NORMAL) -> EngineerEvent:
    return EngineerEvent(
        type=kind, priority=priority, data={}, valid_for_s=30.0, dedupe_key=kind, lap=3,
        timestamp=time.time(),
    )  # fmt: skip


def policy(session: SessionType, **tables: dict[str, str]) -> AidsPolicy:
    p = AidsPolicy(AidsConfig(**tables))
    p.session_type = session
    return p


def test_events_belong_to_an_aid_by_their_prefix():
    assert kind_of("coach.mistake.brakes_early") == "coach"
    assert kind_of("gap.ahead_close") == "gaps"
    assert kind_of("overtake.lost") == "gaps"
    assert kind_of("session.traffic") == "gaps"
    for strategy in ("tyre.wear", "fuel.save", "pit.box_now", "sc.deployed", "session.fastest"):
        assert kind_of(strategy) == "strategy"


def test_sessions_map_to_the_three_columns():
    assert column_of(SessionType.TIME_TRIAL) == "time_trial"
    assert column_of(SessionType.QUALIFYING) == "qualifying"
    assert column_of(SessionType.PRACTICE) == "qualifying"
    assert column_of(SessionType.RACE) == "race"
    assert column_of(SessionType.SPRINT) == "race"
    assert column_of(SessionType.UNKNOWN) == "race"
    assert column_of(None) == "race"


def test_default_config_lets_everything_through():
    p = AidsPolicy()
    for session in SessionType:
        p.session_type = session
        for priority in Priority:
            assert p.allows(event("gap.ahead_close", priority))
            assert p.allows(event("coach.lap_loss", priority))


def test_an_aid_can_be_off_in_one_kind_of_session_only():
    p = policy(SessionType.RACE, gaps={"race": "off"})
    assert not p.allows(event("gap.ahead_close"))
    assert p.allows(event("tyre.wear"))  # other aid
    p.session_type = SessionType.QUALIFYING
    assert p.allows(event("gap.ahead_close"))


def test_a_level_caps_by_priority_and_is_never_louder_than_the_event():
    p = policy(SessionType.TIME_TRIAL, coach={"time_trial": "essential"})
    assert p.allows(event("coach.lap_loss", Priority.HIGH))
    assert not p.allows(event("coach.lap_loss", Priority.NORMAL))
    assert not p.allows(event("coach.lap_loss", Priority.LOW))
    p = policy(SessionType.TIME_TRIAL, coach={"time_trial": "full"})
    assert p.allows(event("coach.lap_loss", Priority.LOW))


def test_critical_always_passes_even_with_the_aid_off():
    p = policy(SessionType.RACE, strategy={"race": "off"})
    assert p.allows(event("sc.deployed", Priority.CRITICAL))
    assert not p.allows(event("tyre.wear", Priority.HIGH))


def test_bad_config_is_refused_with_a_clear_message():
    with pytest.raises(ValueError, match="unknown session"):
        AidsConfig(coach={"sprint": "off"})
    with pytest.raises(ValueError, match="must be one of"):
        AidsConfig(gaps={"race": "loud"})


def test_without_the_section_the_behaviour_is_that_of_1_1_0(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text("[driver]\nname = 'Fil'\n", encoding="utf-8")
    cfg = load_config(path).section("aids", AidsConfig)
    assert cfg == AidsConfig()
    assert cfg.level("coach", "race") == "auto"


def test_the_example_file_is_all_auto():
    cfg = load_config(Path(__file__).parents[2] / "config.example.toml").section("aids", AidsConfig)
    for kind in ("coach", "strategy", "gaps"):
        for column in ("time_trial", "qualifying", "race"):
            assert cfg.level(kind, column) == "auto"


def _ctx(path: Path | None, bus: EventBus) -> AppContext:
    config = load_config(path) if path else load_config(Path("/nonexistent/config.toml"))
    return AppContext(config=config, bus=bus, catalog=Catalog.load())


async def test_the_module_follows_the_session_and_reloads_on_request(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text("[aids.gaps]\nrace = 'off'\n", encoding="utf-8")
    bus = EventBus()
    module = AidsModule(_ctx(path, bus))
    await module.start()
    try:
        assert active_policy() is module.policy
        race = sample_race_state()
        await bus.publish(STATE_UPDATED, race)
        assert not module.policy.allows(event("gap.ahead_close"))

        path.write_text("[aids.gaps]\nrace = 'auto'\n", encoding="utf-8")
        assert request_reload()
        await asyncio.sleep(0.05)
        assert module.policy.allows(event("gap.ahead_close"))

        # A file that does not load leaves the settings as they are.
        path.write_text("[aids.gaps]\nrace = 'loud'\n", encoding="utf-8")
        assert request_reload()
        await asyncio.sleep(0.05)
        assert module.policy.allows(event("gap.ahead_close"))

        qual = dataclasses.replace(
            race, session=dataclasses.replace(race.session, session_type=SessionType.QUALIFYING)
        )
        await bus.publish(STATE_UPDATED, qual)
        assert module.policy.session_type is SessionType.QUALIFYING
    finally:
        await module.stop()
    assert not request_reload()  # nothing running any more


def test_a_broken_section_is_a_config_error_at_start(tmp_path: Path):
    path = tmp_path / "config.toml"
    path.write_text("[aids.coach]\nrace = 'loud'\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path).section("aids", AidsConfig)


def test_briefing_and_debrief_belong_to_their_own_aids():
    assert kind_of("briefing.session") == "briefing"
    assert kind_of("debrief.session") == "debrief"


def test_the_race_engineer_aids_are_off_in_a_time_trial_and_follow_the_radio_elsewhere():
    config = AidsConfig()
    for kind in ("briefing", "debrief"):
        assert config.level(kind, "time_trial") == "off"
        assert config.level(kind, "qualifying") == "auto"
        assert config.level(kind, "race") == "auto"
    p = AidsPolicy()
    p.session_type = SessionType.TIME_TRIAL
    assert not p.allows(event("briefing.session", Priority.LOW))
    p.session_type = SessionType.RACE
    assert p.allows(event("briefing.session", Priority.LOW))
    # the driver can turn one on in a time trial, or off in a race
    p = AidsPolicy(AidsConfig(debrief={"time_trial": "auto", "race": "off"}))
    p.session_type = SessionType.TIME_TRIAL
    assert p.allows(event("debrief.session", Priority.LOW))
    p.session_type = SessionType.RACE
    assert not p.allows(event("debrief.session", Priority.LOW))


def test_the_qualifying_engineer_speaks_only_in_qualifying():
    assert kind_of("quali.launch_go") == "quali"
    config = AidsConfig()
    assert [config.level("quali", c) for c in ("time_trial", "qualifying", "race")] == [
        "off", "auto", "off",
    ]  # fmt: skip


def test_the_undercut_radar_is_for_races():
    assert kind_of("undercut.radar") == "undercut"
    config = AidsConfig()
    assert [config.level("undercut", c) for c in ("time_trial", "qualifying", "race")] == [
        "off", "off", "auto",
    ]  # fmt: skip


def test_the_example_file_says_what_the_code_defaults_to():
    cfg = load_config(Path(__file__).parents[2] / "config.example.toml").section("aids", AidsConfig)
    for kind in ("briefing", "debrief", "quali", "undercut"):
        for column in ("time_trial", "qualifying", "race"):
            assert cfg.level(kind, column) == AidsConfig().level(kind, column)
