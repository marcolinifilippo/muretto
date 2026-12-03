import asyncio
from dataclasses import replace

from muretto.app import AppContext
from muretto.coach import create_module
from muretto.core.bus import LAP_COMPLETED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.testing import sample_lap_trace


def make_module(tmp_path, **coach):
    raw = {"coach": {"library_directory": str(tmp_path / "laps"), **coach}}
    ctx = AppContext(config=Config(path=None, raw=raw), bus=EventBus(), catalog=Catalog.load())
    return create_module(ctx), ctx.bus


def lap(number, *, car=5, player=False, lap_time_ms=90_000, valid=True, pit=False, complete=True):
    trace = sample_lap_trace(lap=number)
    context = replace(
        trace.context,
        car_index=car,
        is_player=player,
        lap_time_ms=lap_time_ms,
        valid=valid,
        pit_lane=pit,
    )
    trace = replace(trace, context=context)
    if not complete:
        trace = replace(trace, time_s=(None, *trace.time_s[1:]))
    return trace


def kept(module):
    return sorted((e.context.car_index, e.context.lap) for e in module.library.entries())


def test_every_player_lap_is_kept(tmp_path):
    module, _ = make_module(tmp_path, save_other_cars="none")
    for trace in (lap(1, player=True, complete=False), lap(2, player=True, pit=True)):
        module.keep(trace)
    module.keep(lap(3))  # another car, policy "none"
    assert kept(module) == [(5, 1), (5, 2)]


def test_best_keeps_only_the_best_clean_lap_of_each_car(tmp_path):
    module, _ = make_module(tmp_path)  # "best" by default
    module.keep(lap(1, lap_time_ms=92_000))
    module.keep(lap(2, lap_time_ms=91_000))  # better: replaces lap 1
    module.keep(lap(3, lap_time_ms=91_500))  # worse: not kept
    module.keep(lap(4, lap_time_ms=80_000, valid=False))
    module.keep(lap(5, lap_time_ms=80_000, pit=True))
    module.keep(lap(6, lap_time_ms=80_000, complete=False))
    module.keep(lap(7, car=6, lap_time_ms=95_000))
    assert kept(module) == [(5, 2), (6, 7)]


def test_best_does_not_delete_a_reference(tmp_path):
    module, _ = make_module(tmp_path)
    first = module.keep(lap(1, lap_time_ms=92_000))
    module.library.set_reference(first)
    module.keep(lap(2, lap_time_ms=91_000))
    assert kept(module) == [(5, 1), (5, 2)]


def test_all_keeps_every_lap(tmp_path):
    module, _ = make_module(tmp_path, save_other_cars="all")
    module.keep(lap(1, complete=False))
    module.keep(lap(2, pit=True))
    assert kept(module) == [(5, 1), (5, 2)]


def test_a_disk_error_is_logged_not_raised(tmp_path, caplog):
    blocked = tmp_path / "laps"
    blocked.write_text("a file where the folder should be")
    module, _ = make_module(tmp_path)
    assert module.keep(lap(1, player=True)) is None
    assert any("Cannot save lap 1" in r.message for r in caplog.records)


async def test_laps_published_on_the_bus_end_up_on_disk(tmp_path):
    module, bus = make_module(tmp_path)
    await module.start()
    try:
        await bus.publish(LAP_COMPLETED, lap(1, player=True))
        await bus.publish(LAP_COMPLETED, lap(2, player=True))
        async with asyncio.timeout(5):
            while module.saved < 1:
                await asyncio.sleep(0.01)
    finally:
        await module.stop()  # what is still queued is written before stopping
    assert kept(module) == [(5, 1), (5, 2)]
    await module.stop()  # twice is fine


async def test_stop_waits_for_the_lap_being_written(tmp_path):
    module, bus = make_module(tmp_path)
    slow_save = module.keeper._save

    def slow(trace):
        import time

        time.sleep(0.2)  # the worker holds the lap in its thread when stop() comes
        return slow_save(trace)

    module.keeper._save = slow
    await module.start()
    await bus.publish(LAP_COMPLETED, lap(1, player=True))
    await asyncio.sleep(0.05)
    await module.stop()
    assert kept(module) == [(5, 1)]


def test_a_relative_library_counts_replaced_laps_right(tmp_path, monkeypatch):
    from muretto.coach.library import LapLibrary
    from muretto.coach.module import LapKeeper

    monkeypatch.chdir(tmp_path)
    keeper = LapKeeper(LapLibrary("laps"), "best")
    keeper.keep(lap(1, lap_time_ms=92_000))
    keeper.keep(lap(2, lap_time_ms=91_000))
    assert keeper.saved == 2
    assert [p.name for p in keeper.kept] == ["00000000000004d2-car05-lap02.mulap"]
    assert all(p.exists() for p in keeper.kept)


async def test_each_player_lap_gives_a_summary_and_maybe_advice(tmp_path):
    from muretto.core.bus import COACH_SUMMARY, ENGINEER_EVENT

    module, bus = make_module(tmp_path)
    summaries, events = [], []
    bus.subscribe(COACH_SUMMARY, summaries.append)
    bus.subscribe(ENGINEER_EVENT, events.append)
    await module.start()
    first = lap(1, player=True)
    second = replace(sample_lap_trace(lap=2, brake_at_m=370.0),
                     context=replace(first.context, lap=2, lap_time_ms=None))  # fmt: skip
    await bus.publish(LAP_COMPLETED, first)
    await bus.publish(LAP_COMPLETED, second)
    await module.stop()
    assert [s.lap for s in summaries] == [2]
    # Who the lap is compared with (lap 1, braking later, is faster), then the mistake.
    told, event = events
    assert told.type == "coach.reference_own" and told.data == {"reference": "ideal"}
    assert summaries[0].reference == "ideal"
    assert event.type == "coach.mistake.brakes_early" and event.data["brake_m"] == 30.0
    # The model's tools answer from the same comparison.
    from muretto.coach import tools as coach_tools

    assert coach_tools.latest.comparison is module.coach.last_comparison
    assert coach_tools.latest.comparison.lap.context.lap == 2


async def test_a_failing_analysis_does_not_stop_the_library(tmp_path, caplog):
    module, bus = make_module(tmp_path)

    def broken(trace):
        raise RuntimeError("boom")

    module.coach.add = broken
    await module.start()
    await bus.publish(LAP_COMPLETED, lap(1, player=True))
    await bus.publish(LAP_COMPLETED, lap(2, player=True))
    await module.stop()
    assert kept(module) == [(5, 1), (5, 2)]
    assert sum("Coach analysis failed" in r.message for r in caplog.records) == 1


async def test_the_reference_is_told_once_while_it_stays_the_same(tmp_path):
    from muretto.core.bus import ENGINEER_EVENT

    module, bus = make_module(tmp_path)
    events = []
    bus.subscribe(ENGINEER_EVENT, events.append)
    await module.start()
    first = lap(1, player=True)
    for number in (2, 3):
        slower = replace(sample_lap_trace(lap=number, brake_at_m=370.0),
                         context=replace(first.context, lap=number, lap_time_ms=None))  # fmt: skip
        if number == 2:
            await bus.publish(LAP_COMPLETED, first)
        await bus.publish(LAP_COMPLETED, slower)
    await module.stop()
    assert [e.type for e in events].count("coach.reference_own") == 1


async def test_a_faster_ghost_is_proposed_on_the_radio_and_the_reference_stays(tmp_path):
    from muretto.core.bus import ENGINEER_EVENT
    from muretto.core.types import SessionType, TimeTrialLap

    module, bus = make_module(tmp_path)
    events = []
    bus.subscribe(ENGINEER_EVENT, events.append)
    base = lap(1, car=4, lap_time_ms=70_000)
    ghost = replace(
        base,
        context=replace(
            base.context,
            session_type=SessionType.TIME_TRIAL,
            driver_name="Rival",
            time_trial_rival=TimeTrialLap(70_000, (20_000, 30_000, 20_000)),
        ),
    )
    own = module.keep(lap(2, player=True, lap_time_ms=75_000))
    module.library.set_reference(own)
    await module.start()
    await bus.publish(LAP_COMPLETED, ghost)
    await module.stop()
    [told] = [e for e in events if e.type == "coach.ghost_faster"]
    assert told.data["driver"] == "Rival" and told.data["lap_time"] == "1:10.000"
    assert module.library.reference("sample-circuit") == own.resolve()
    assert list(module.library.proposals()) == ["sample-circuit"]


async def test_why_a_lap_was_not_compared_is_logged_once(tmp_path, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="muretto.coach.module")
    module, bus = make_module(tmp_path)
    await module.start()
    await bus.publish(LAP_COMPLETED, lap(1, player=True, pit=True))
    for number in range(2, 8):  # laps ended by other cars: the reason has not changed
        await bus.publish(LAP_COMPLETED, lap(number, car=number))
    await module.stop()
    assert sum("not compared" in r.message for r in caplog.records) == 1
