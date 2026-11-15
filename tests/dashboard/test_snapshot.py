import json
from dataclasses import replace

from muretto.core.testing import fake_engineer_events, sample_race_state
from muretto.core.types import EngineerEvent, MessageSource, Priority, RadioMessage, Wheels
from muretto.dashboard.snapshot import DashboardData, GapTrend, jsonable


def test_missing_values_stay_none_never_zero():
    state = sample_race_state(player_position=6)
    player = replace(state.player, fuel_kg=None, wear_pct=None, gap_to_ahead_ms=None)
    cars = tuple(player if c.is_player else c for c in state.cars)
    data = DashboardData()
    data.on_state(replace(state, player=player, cars=cars), now=100.0)
    out = data.payload(100.0)["state"]
    assert out["player"]["fuel_kg"] is None
    assert out["player"]["wear_pct"] is None
    assert out["ahead"]["gap_ms"] is None
    json.dumps(out, allow_nan=False)  # fully serialisable


def test_wheels_and_enums_become_plain_values():
    out = jsonable(sample_race_state().player)
    assert out["compound_visual"] == "medium"
    assert set(out["wear_pct"]) >= {"front_left", "rear_right", "max"}
    assert jsonable(Wheels(1, 2, 3, 4))["max"] == 4


def test_standings_are_in_position_order_with_the_player_marked():
    out = DashboardData()
    out.on_state(sample_race_state(player_position=6), 0.0)
    rows = out.payload(0.0)["state"]["standings"]
    assert [r["position"] for r in rows] == list(range(1, 21))
    assert [r["is_player"] for r in rows].count(True) == 1
    assert rows[19]["tyre_age_laps"] is not None  # restricted cars still have the age


def test_no_state_yet():
    out = DashboardData().payload(5.0)
    assert out["state"] is None
    assert out["links"]["telemetry"] is False


def test_telemetry_link_goes_down_when_states_stop():
    data = DashboardData()
    data.on_state(sample_race_state(), 100.0)
    assert data.payload(101.0)["links"]["telemetry"] is True
    assert data.payload(110.0)["links"]["telemetry"] is False


def test_model_link_is_unknown_not_down():
    assert DashboardData().payload(0.0)["links"]["model"] is None


def test_gap_trend():
    trend = GapTrend()
    assert trend.update(0.0, 2000) is None  # not enough history yet
    assert trend.update(9.0, 1500) == "closing"
    assert trend.update(18.0, 1500 + 20) == "steady"
    assert trend.update(27.0, 3000) == "opening"
    assert trend.update(28.0, None) is None
    assert trend.update(29.0, 3000) is None  # series restarted after the hole


def test_radio_log_keeps_the_last_messages():
    data = DashboardData()
    for n in range(25):
        data.on_radio(
            RadioMessage(
                text=f"msg {n}",
                lang="it",
                priority=Priority.NORMAL,
                valid_for_s=10.0,
                source=MessageSource.RULE,
            ),
            n,
        )
    log = data.payload(30.0)["radio"]
    assert len(log) == 20 and log[-1]["text"] == "msg 24"
    assert log[-1]["priority"] == "NORMAL"
    assert data.payload(30.0)["links"]["audio"] is True


def test_pit_events_are_kept_until_they_expire():
    data = DashboardData()
    pit = EngineerEvent(
        type="pit.window_open",
        priority=Priority.NORMAL,
        timestamp=0.0,
        valid_for_s=60.0,
        dedupe_key="pit",
        data={"lap": 14},
        lap=12,
    )
    other = next(e for e in fake_engineer_events() if not e.type.startswith("pit."))
    data.on_engineer_event(pit, 10.0)
    data.on_engineer_event(other, 10.0)
    assert [p["type"] for p in data.payload(20.0)["pit_plan"]] == ["pit.window_open"]
    assert data.payload(80.0)["pit_plan"] == []


def test_new_session_clears_the_plan_and_trends():
    data = DashboardData()
    state = sample_race_state()
    data.on_state(state, 0.0)
    data.on_engineer_event(
        EngineerEvent(
            type="pit.x", priority=Priority.LOW, timestamp=0.0, valid_for_s=999.0, dedupe_key="k"
        ),
        0.0,
    )
    new = replace(state, session=replace(state.session, session_uid=42))
    data.on_state(new, 1.0)
    assert data.payload(1.0)["pit_plan"] == []
