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
