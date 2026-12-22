"""The battery: a plan for the straights of a track, and the cars next to me."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from muretto.aids import ers
from muretto.aids.tools import ENERGY_PLAN, ERS_OF
from muretto.coach.corners import Corner, CornerMap
from muretto.core.testing import sample_lap_trace, sample_race_state
from muretto.core.types import ErsMode

LENGTH = 3000.0
# Entry of each corner; each tract = a slow part of 150 m (throttle 0.3) then flat out.
ENTRIES = (100.0, 900.0, 1700.0, 2400.0)
SLOW_M = (400.0, 150.0, 150.0, 150.0)  # the first corner has a long slow part: a short straight
DEPLOY = (1.2, 0.5, 1.5, 0.3)  # MJ per tract
HARVEST = (0.5, 0.6, 1.4, 1.5)


def corner_map() -> CornerMap:
    return CornerMap(
        LENGTH,
        tuple(
            Corner(index=i + 1, apex_m=e + 60.0, entry_m=e, min_speed_kph=90.0)
            for i, e in enumerate(ENTRIES)
        ),
    )


def tract_of(d: float) -> int:
    return max((i for i, e in enumerate(ENTRIES) if d >= e), default=3)


def lap(*, simulated: bool = True, deploy=DEPLOY, harvest=HARVEST, number=1):
    base = sample_lap_trace(length_m=LENGTH, step_m=5.0, lap=number)
    dep, har, store, throttle, level = [], [], [], [], 100.0
    total_d = total_h = 0.0
    for d in base.distance_m:
        i = tract_of(d)
        start = ENTRIES[i]
        width = ENTRIES[i + 1] - start if i < 3 else LENGTH - start + ENTRIES[0]
        into = d - start if d >= start else d + LENGTH - start
        if simulated:
            total_d += deploy[i] / width * 5.0
            total_h += harvest[i] / width * 5.0
            level = max(
                0.0,
                min(
                    100.0,
                    level - deploy[i] / width * 5.0 / 4 * 100 + harvest[i] / width * 5.0 / 4 * 100,
                ),
            )
        dep.append(total_d)
        har.append(total_h)
        store.append(level)
        throttle.append(0.3 if into < SLOW_M[i] else 1.0)
    return dataclasses.replace(
        base,
        throttle=tuple(throttle),
        ers_store_pct=tuple(store),
        ers_deployed_mj=tuple(dep),
        ers_harvested_mj=tuple(har),
        ers_mode=tuple(ErsMode.MEDIUM for _ in dep),
    )


def laps(n: int = 4, **kwargs):
    return [lap(number=k + 1, **kwargs) for k in range(n)]


def test_qualifying_spends_where_the_straights_are_longest_and_stays_in_the_allowance():
    plan = ers.make_plan(laps(), corner_map(), ers.QUALIFYING)
    assert isinstance(plan, ers.EnergyPlan) and plan.laps == 4
    assert sum(s.mj for s in plan.spends) <= ers.DEPLOY_LIMIT_MJ
    main = [s for s in plan.spends if s.main]
    assert len(main) == 1
    assert main[0].flat_out_m == max(s.flat_out_m for s in plan.spends)
    assert all(s.until_pct <= s.start_pct for s in plan.spends)
    assert plan.start_pct == 100


def test_the_race_plan_keeps_a_reserve_so_it_spends_less_than_qualifying():
    quali = ers.make_plan(laps(), corner_map(), ers.QUALIFYING)
    race = ers.make_plan(laps(), corner_map(), ers.RACE)
    assert sum(s.mj for s in race.spends) <= sum(HARVEST) - ers.RACE_RESERVE_MJ
    assert len(race.spends) <= len(quali.spends)


def test_recovery_is_the_run_of_corners_that_harvest_a_lot():
    plan = ers.make_plan(laps(), corner_map(), ers.QUALIFYING)
    [recover] = plan.recovers
    assert (recover.first.label, recover.last.label) == ("3", "4")


def test_too_few_laps_or_no_battery_data_or_no_simulation_give_no_plan_and_say_why():
    assert ers.make_plan(laps(2), corner_map(), ers.RACE) == ers.NoPlan("few_laps", 2)
    assert ers.make_plan(laps(4, simulated=False), corner_map(), ers.RACE).reason == "not_simulated"
    bare = [dataclasses.replace(x, ers_store_pct=None) for x in laps(4)]
    assert ers.make_plan(bare, corner_map(), ers.RACE).reason == "no_data"


def test_the_plan_is_figures_for_the_model():
    plan = ers.make_plan(laps(), corner_map(), ers.QUALIFYING)
    data = ers.plan_data(plan, lambda corner: None)
    assert data["mode"] == "qualifying" and data["clean_laps"] == 4
    assert data["straights"][0]["then"] == "medium"
    assert {"after_corner", "overtake_until_pct", "battery_at_start_pct"} <= set(
        data["straights"][0]
    )


# --- the other cars ------------------------------------------------------------------------


def state_with(mine, ahead=None, behind=None, gap_ahead_ms=800, gap_behind_ms=900):
    base = sample_race_state()
    player = dataclasses.replace(
        base.player, ers_store_pct=mine, gap_to_ahead_ms=gap_ahead_ms, position=5
    )
    cars = [player]
    if ahead is not None:
        cars.append(
            dataclasses.replace(base.cars[0], ers_store_pct=ahead, position=4, is_player=False)
        )
    if behind is not None:
        cars.append(
            dataclasses.replace(
                base.cars[1],
                ers_store_pct=behind,
                position=6,
                is_player=False,
                gap_to_ahead_ms=gap_behind_ms,
            )
        )
    return dataclasses.replace(base, cars=tuple(cars), player=player)


def hide_behind(state):
    cars = tuple(
        dataclasses.replace(c, ers_store_pct=None) if c.position == 6 else c for c in state.cars
    )
    return dataclasses.replace(state, cars=cars)


def test_a_close_car_with_much_more_battery_is_found_on_either_side():
    found = ers.rival_with_more_battery(state_with(40.0, behind=75.0))
    assert found is not None and found[1] == "behind" and found[2] == pytest.approx(35.0)
    found = ers.rival_with_more_battery(state_with(40.0, ahead=70.0))
    assert found is not None and found[1] == "ahead"


def test_nothing_is_said_for_a_small_lead_a_far_car_or_unknown_battery():
    assert ers.rival_with_more_battery(state_with(40.0, behind=50.0)) is None
    assert ers.rival_with_more_battery(state_with(40.0, behind=90.0, gap_behind_ms=4000)) is None
    assert ers.rival_with_more_battery(hide_behind(state_with(40.0, behind=90.0))) is None
    assert ers.rival_with_more_battery(state_with(None, behind=90.0)) is None


def test_ers_of_tells_me_against_the_cars_next_to_me():
    out = ERS_OF.run(state_with(40.0, ahead=30.0, behind=75.0), {})
    assert out["behind"]["battery_pct"] == 75 and out["me"]["battery_pct"] == 40
    assert out["most_battery"] == out["behind"]["driver"]
    hidden = ERS_OF.run(hide_behind(state_with(40.0, behind=75.0)), {})
    assert "note" in hidden and hidden["behind"]["battery_pct"] is None


def test_ers_of_a_named_driver_and_an_unknown_name():
    state = state_with(40.0, ahead=30.0)
    name = state.cars[1].driver_name.split()[-1]
    assert ERS_OF.run(state, {"who": name})["cars"][0]["battery_pct"] == 30
    assert "note" in ERS_OF.run(state, {"who": "Nobody Atall"})


def test_the_plan_tool_says_why_there_is_none(monkeypatch):
    from muretto.coach.tools import latest

    monkeypatch.setattr(latest, "library", SimpleNamespace(laps=lambda track: []))
    state = sample_race_state()
    out = ENERGY_PLAN.run(state, {"mode": "race"})
    assert "no saved" in out["note"]
    monkeypatch.setattr(latest, "library", None)
    assert "note" in ENERGY_PLAN.run(state, {})


# --- the module: the plan once, a reminder, a rival's charge -----------------------------------

import asyncio  # noqa: E402

from muretto.aids.module import (  # noqa: E402
    PLAN_AFTER_S,
    PLAN_VALID_S,
    RIVAL_EVERY_LAPS,
    AidsModule,
)
from muretto.app import AppContext  # noqa: E402
from muretto.core.bus import ENGINEER_EVENT, STATE_UPDATED, EventBus  # noqa: E402
from muretto.core.catalog import Catalog  # noqa: E402
from muretto.core.config import Config  # noqa: E402
from muretto.core.types import Priority, SafetyCarStatus, SessionType  # noqa: E402


def module_with_plan(tmp_path, catalog=None, **aids):
    bus = EventBus()
    raw = {"aids": aids, "coach": {"library_directory": str(tmp_path)}}
    module = AidsModule(
        AppContext(config=Config(path=None, raw=raw), bus=bus, catalog=catalog or Catalog({}))
    )
    module._energy_plan = ers.make_plan(laps(), corner_map(), ers.RACE)
    spoken = []
    bus.subscribe(ENGINEER_EVENT, spoken.append)
    return module, bus, spoken


def race_state(mine=60.0, distance=50.0, **cars):
    state = state_with(mine, **cars)
    player = dataclasses.replace(state.player, lap_distance_m=distance, current_lap=3)
    session = dataclasses.replace(
        state.session,
        session_uid=9,
        session_type=SessionType.RACE,
        track_name="Silverstone",
        track_length_m=LENGTH,
    )
    return dataclasses.replace(state, player=player, session=session)


async def feed(module, bus, *states):
    await module.start()
    try:
        for state in states:
            await bus.publish(STATE_UPDATED, state)
        await asyncio.sleep(0.05)
    finally:
        await module.stop()


async def test_the_plan_is_said_once_as_one_talk_after_the_briefing(tmp_path):
    module, bus, spoken = module_with_plan(tmp_path, catalog=Catalog.load())
    now = [100.0]
    module._clock = lambda: now[0]
    module._session_uid = 9
    await module.start()
    try:
        await bus.publish(STATE_UPDATED, race_state())
        await asyncio.sleep(0.02)
        assert spoken == []  # the briefing goes first
        now[0] += PLAN_AFTER_S
        for _ in range(3):
            await bus.publish(STATE_UPDATED, race_state())
        await asyncio.sleep(0.02)
    finally:
        await module.stop()
    assert [e.type for e in spoken] == ["ers.plan.talk"]
    assert spoken[0].priority is Priority.NORMAL
    assert spoken[0].expires_at - spoken[0].timestamp == pytest.approx(PLAN_VALID_S)
    assert spoken[0].data["text"].count(".") >= 3  # mode, straights, what to keep
    assert spoken[0].dedupe_key.startswith("landmarks.")


async def test_the_plan_is_not_said_where_the_aid_is_off(tmp_path):
    module, bus, spoken = module_with_plan(tmp_path, ers={"race": "off"})
    module._session_uid = 9
    await feed(module, bus, race_state())
    assert spoken == []


async def test_a_reminder_comes_before_a_straight_when_far_under_the_plan_and_only_once(tmp_path):
    module, bus, spoken = module_with_plan(tmp_path)
    module._session_uid = 9
    module._plan_told = True
    spend = module._energy_plan.spends[0]
    near = spend.start_m - 100.0
    low = spend.start_pct - 30.0
    await feed(
        module,
        bus,
        race_state(mine=spend.start_pct, distance=near),  # on the plan: nothing
        race_state(mine=low, distance=near),
        race_state(mine=low, distance=near + 20.0),  # same zone: not again
    )
    reminders = [e for e in spoken if e.type == "ers.reminder"]
    assert len(reminders) == 1
    assert reminders[0].data["planned_pct"] == spend.start_pct
    assert reminders[0].data["actual_pct"] == round(low)


async def test_a_rival_with_much_more_battery_is_told_once_until_the_lead_is_gone(tmp_path):
    module, bus, spoken = module_with_plan(tmp_path)
    module._session_uid = 9
    module._plan_told = True
    far = 2000.0  # nowhere near a straight with a plan

    def lap(number, behind):
        state = race_state(mine=40.0, distance=far, behind=behind)
        return dataclasses.replace(
            state, player=dataclasses.replace(state.player, current_lap=number)
        )

    await feed(
        module,
        bus,
        lap(3, 80.0),
        lap(3, 82.0),  # still ahead of me: no second call
        lap(3, 44.0),  # lead gone: armed again
        lap(4, 75.0),  # too soon after the last word about a battery
        lap(3 + RIVAL_EVERY_LAPS, 75.0),
    )
    calls = [e for e in spoken if e.type == "ers.rival_more_battery.behind"]
    assert len(calls) == 2
    assert calls[0].data["diff_pct"] == 40


@pytest.mark.parametrize("state_change", ["safety_car", "first_lap", "last_lap"])
async def test_no_battery_reminder_behind_a_safety_car_or_on_the_first_and_last_lap(
    tmp_path, state_change
):
    module, bus, spoken = module_with_plan(tmp_path)
    module._session_uid = 9
    module._plan_told = True
    spend = module._energy_plan.spends[0]
    state = race_state(mine=spend.start_pct - 30.0, distance=spend.start_m - 100.0)
    if state_change == "safety_car":
        session = dataclasses.replace(state.session, safety_car=SafetyCarStatus.VIRTUAL)
        state = dataclasses.replace(state, session=session)
    else:
        session = dataclasses.replace(state.session, total_laps=20)
        player = dataclasses.replace(
            state.player, current_lap=1 if state_change == "first_lap" else 20
        )
        state = dataclasses.replace(state, session=session, player=player)
    await feed(module, bus, state)
    assert spoken == []


@pytest.mark.parametrize("lang", ["it", "en"])
def test_every_battery_phrase_renders_with_the_data_the_module_gives(lang):
    catalog = Catalog.load()
    data = {
        "ers.plan.qualifying": {},
        "ers.plan.race": {},
        "ers.plan.talk": {"text": "Piano."},
        "ers.plan.main": {"until_pct": 25},
        "ers.plan.spend": {"corner": "6", "until_pct": 40},
        "ers.plan.recover": {"first": "11", "last": "13"},
        "ers.plan.recover_one": {"corner": "9"},
        "ers.plan.defend": {"reserve_pct": 60},
        "ers.reminder": {"corner": "6", "planned_pct": 70, "actual_pct": 40},
        "ers.rival_more_battery.behind": {"driver": "Russell", "diff_pct": 30},
        "ers.rival_more_battery.ahead": {"driver": "Russell", "diff_pct": 30},
    }
    for kind, values in data.items():
        assert catalog.render(kind, values, lang)
    assert set(data) == {t for t in catalog.types(lang) if t.startswith("ers.")}


def test_the_sample_plan_answers_the_tool_and_the_eval_scenario_has_the_batteries(monkeypatch):
    from muretto.aids import tools
    from muretto.conversation import evals

    monkeypatch.setattr(tools, "_sample", None)
    state = evals.scenario("ers")  # makes the sample plan
    try:
        out = ENERGY_PLAN.run(state, {})
        assert out["straights"] and out["straights"][0]["main_straight"] is True
        assert out["mode"] in ("race", "qualifying")
        battery = {c.driver_name.split()[-1]: c.ers_store_pct for c in state.cars}
        assert battery["Verstappen"] == 40.0 and battery["Antonelli"] == 85.0
    finally:
        tools._sample = None
