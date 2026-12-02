"""Brake bias and differential: advice from declared rules, and the effect of a change."""

from __future__ import annotations

from dataclasses import replace

import pytest

from muretto.coach import setup
from muretto.coach.analysis import review, track_map
from muretto.coach.corners import corner_map
from muretto.coach.session import SessionCoach
from muretto.core.testing import sample_lap_trace
from muretto.core.types import CarSetup, VisualCompound

MAP = corner_map([sample_lap_trace()])  # one corner: braking from 400 m


def with_wheels(trace, names, value, start_m, end_m):
    values = []
    for d, wheels in zip(trace.distance_m, trace.wheel_slip_ratio, strict=True):
        if start_m <= d < end_m:
            wheels = replace(wheels, **dict.fromkeys(names, value))
        values.append(wheels)
    return replace(trace, wheel_slip_ratio=tuple(values))


def run(
    number,
    *,
    bias=58.0,
    diff=50.0,
    front_lock=0.0,
    rear_lock=0.0,
    spin=0.0,
    changed=False,
    pace=0.0,
    compound=VisualCompound.SOFT,
):
    """A lap of the player with the settings it started with and what it did to the tyres:
    metres of locked front wheels, locked rear wheels, rear wheelspin."""
    lap = sample_lap_trace(lap=number, brake_at_m=400.0 + pace)
    if front_lock:
        lap = with_wheels(lap, ("front_left", "front_right"), -0.6, 405.0, 405.0 + front_lock)
    if rear_lock:
        lap = with_wheels(lap, ("rear_left", "rear_right"), -0.6, 405.0, 405.0 + rear_lock)
    if spin:
        lap = with_wheels(lap, ("rear_left", "rear_right"), 0.35, 700.0, 700.0 + spin)
    context = replace(
        lap.context,
        session_uid=1,
        compound_visual=compound,
        setup=CarSetup(front_brake_bias_pct=bias, diff_on_throttle_pct=diff),
        setup_changed=changed,
        lap_time_ms=round(lap.time_s[-1] * 1000),
    )
    return replace(lap, context=context)


def advice(laps):
    return setup.report(laps, MAP).advice


def test_front_lockups_lap_after_lap_say_bias_to_the_rear():
    found = advice([run(n, front_lock=30.0) for n in range(1, 5)])
    assert found.rule == setup.FRONT_LOCKUPS
    assert (found.laps, found.of) == (4, 4)
    assert found.metres == pytest.approx(60.0)  # two front wheels, 30 m each
    assert found.brake_bias_pct == 58.0 and found.suggested == 56.0


def test_rear_lockups_say_bias_to_the_front():
    found = advice([run(n, rear_lock=30.0) for n in range(1, 5)])
    assert found.rule == setup.REAR_LOCKUPS and found.suggested == 60.0


def test_rear_wheelspin_says_a_more_open_differential():
    found = advice([run(n, spin=40.0) for n in range(1, 5)])
    assert found.rule == setup.EXIT_WHEELSPIN
    assert found.diff_on_throttle_pct == 50.0 and found.suggested == 45.0


def test_one_bad_lap_says_nothing():
    laps = [run(1), run(2, front_lock=30.0), run(3), run(4)]
    assert advice(laps) is None
    assert advice([run(1, front_lock=30.0), run(2, front_lock=30.0)]) is None  # too few laps


def test_both_axles_locking_is_not_a_matter_of_bias():
    laps = [run(n, front_lock=30.0, rear_lock=30.0) for n in range(1, 5)]
    assert advice(laps) is None
    with_spin = [run(n, front_lock=30.0, rear_lock=30.0, spin=40.0) for n in range(1, 5)]
    assert advice(with_spin).rule == setup.EXIT_WHEELSPIN


def test_only_laps_with_the_present_settings_count():
    laps = [run(n, front_lock=30.0, bias=58.0) for n in (1, 2, 3)]
    laps += [run(4, bias=56.0), run(5, bias=56.0)]
    assert advice(laps) is None  # two laps at 56: not enough yet
    laps += [run(6, bias=56.0)]
    assert advice(laps) is None  # three laps, none locking


def test_a_lap_where_a_setting_changed_is_left_out():
    laps = [run(n, front_lock=30.0) for n in (1, 2, 3)] + [run(4, front_lock=30.0, changed=True)]
    assert advice(laps).laps == 3
    assert setup.report([run(1, changed=True)], MAP) == setup.SetupReport()


def test_the_effect_of_a_bias_change_is_told_with_numbers():
    before = [run(n, front_lock=30.0, bias=58.0) for n in (1, 2, 3)]
    changed = [run(4, front_lock=30.0, bias=58.0, changed=True)]  # the lap of the change
    after = [run(n, front_lock=5.0, bias=56.0, pace=-5.0) for n in (5, 6)]
    effect = setup.report([*before, *changed, *after], MAP).effect
    assert effect.changed == "brake_bias" and effect.target == "front_lock_m"
    assert (effect.before[0], effect.after[0]) == (58.0, 56.0)
    assert (effect.laps_before, effect.laps_after) == (3, 2)
    assert effect.figures_before.front_lock_m == pytest.approx(60.0)
    assert effect.figures_after.front_lock_m == pytest.approx(10.0)
    assert effect.verdict == "better"
    assert effect.time_delta_s is not None and effect.time_delta_s > 0  # braking earlier here


def test_a_change_that_does_not_move_the_figure_is_unclear():
    before = [run(n, front_lock=30.0, bias=58.0) for n in (1, 2)]
    after = [run(n, front_lock=30.0, bias=56.0) for n in (4, 5)]
    effect = setup.report([*before, run(3, bias=58.0, changed=True), *after], MAP).effect
    assert effect.verdict == "unclear"
    worse = [run(n, front_lock=60.0, bias=56.0) for n in (4, 5)]
    assert setup.report([*before, *worse], MAP).effect.verdict == "worse"


def test_the_differential_change_aims_at_wheelspin():
    before = [run(n, spin=60.0, diff=60.0) for n in (1, 2)]
    after = [run(n, spin=10.0, diff=50.0) for n in (3, 4)]
    effect = setup.report([*before, *after], MAP).effect
    assert effect.changed == "diff_on_throttle" and effect.target == "rear_spin_m"
    assert effect.verdict == "better"
    both = [run(n, spin=10.0, diff=50.0, bias=56.0) for n in (3, 4)]
    assert setup.report([*before, *both], MAP).effect.changed == "both"
    assert setup.report([*before, *both], MAP).effect.verdict == "unclear"  # two changes at once


def test_no_effect_without_two_laps_on_each_side_or_without_a_change():
    assert setup.report([run(1), run(2), run(3)], MAP).effect is None
    assert setup.report([run(1), run(2, bias=56.0), run(3, bias=56.0)], MAP).effect is None
    assert setup.report([run(1), run(2), run(3, bias=56.0)], MAP).effect is None


def test_the_time_is_compared_only_on_the_same_compound():
    before = [run(n, bias=58.0) for n in (1, 2)]
    after = [run(n, bias=56.0, compound=VisualCompound.HARD) for n in (3, 4)]
    assert setup.report([*before, *after], MAP).effect.time_delta_s is None


def test_a_lap_without_wheel_slip_has_no_figures():
    lap = replace(run(1), wheel_slip_ratio=None, wheel_slip_angle_deg=None)
    assert setup.figures(lap, MAP) is None
    assert setup.report([lap, lap, lap], MAP) == setup.SetupReport()


def test_the_session_coach_tells_the_advice_in_the_summary():
    coach = SessionCoach()
    summary = None
    for n in range(1, 6):
        summary = coach.add(run(n, front_lock=30.0, pace=-5.0 * (n % 2)))
    finding = next(f for f in summary.findings if f.kind == "setup")
    assert finding.cause == setup.FRONT_LOCKUPS
    assert finding.data["suggested_bias_pct"] == 56.0 and finding.data["laps"] == 4
    assert "brake bias" in summary.text and "front" in summary.text


def test_the_session_coach_tells_the_effect_in_the_summary():
    coach = SessionCoach()
    laps = [run(n, front_lock=30.0, pace=-5.0 * (n % 2)) for n in (1, 2, 3)]
    laps += [run(n, front_lock=0.0, bias=56.0, pace=-5.0 * (n % 2)) for n in (4, 5)]
    summary = None
    for lap in laps:
        summary = coach.add(lap)
    effect = next(f for f in summary.findings if f.kind == "setup_effect")
    assert effect.data["verdict"] == "better" and effect.data["laps_after"] == 2
    assert effect.data["front_lock_m_before"] == pytest.approx(60.0)
    assert "56" in summary.text


def test_review_is_untouched_by_the_setup(request):
    lap = run(1)
    corners = track_map(lap, [lap])
    assert review(lap, [lap, run(2, pace=-20.0)], corners=corners) is not None


# ------------------------------------------------------------ radio, tool, command


def _session_of(laps):
    coach = SessionCoach()
    summary = None
    for lap in laps:
        summary = coach.add(lap)
    return coach, summary


def _wobble(n):
    return -5.0 * (n % 2)  # a little change of pace, so each lap has something to compare with


def test_the_radio_tells_the_advice_once_and_the_effect_once():
    from muretto.coach.summary import setup_event
    from muretto.core.catalog import Catalog
    from muretto.core.types import SessionType

    told: set = set()
    laps = [run(n, front_lock=30.0, pace=_wobble(n)) for n in (1, 2, 3, 4)]
    _, summary = _session_of(laps)
    event, key = setup_event(summary, told, SessionType.PRACTICE, speak_in_race=True)
    assert event.type == "coach.setup.front_lockups" and event.data["suggested"] == 56.0
    assert "56" in Catalog.load().render(event.type, dict(event.data), "it")
    told.add(key)
    assert setup_event(summary, told, SessionType.PRACTICE, speak_in_race=True) is None
    # The driver follows the advice: two laps later the effect is told, in numbers.
    more = [run(n, bias=56.0, pace=_wobble(n)) for n in (5, 6, 7)]
    _, summary = _session_of([*laps, run(5, front_lock=30.0, changed=True), *more])
    event, key = setup_event(summary, told, SessionType.PRACTICE, speak_in_race=True)
    assert event.type == "coach.setup_effect.better"
    assert event.data["before_m"] == 60 and event.data["after_m"] == 0
    text = Catalog.load().render(event.type, dict(event.data), "it")
    assert "ripartizione" in text and "60" in text
    told.add(key)
    assert setup_event(summary, told, SessionType.PRACTICE, speak_in_race=True) is None
    # In a race it speaks only when the driver allows it.
    assert setup_event(summary, set(), SessionType.RACE, speak_in_race=False) is None


def test_two_settings_changed_together_are_said_to_be_mixed():
    from muretto.coach.summary import setup_event
    from muretto.core.catalog import Catalog
    from muretto.core.types import SessionType

    laps = [run(n, front_lock=30.0, spin=50.0, pace=_wobble(n)) for n in (1, 2)]
    laps += [run(n, bias=56.0, diff=45.0, pace=_wobble(n)) for n in (3, 4)]
    _, summary = _session_of(laps)
    event, _ = setup_event(summary, set(), SessionType.PRACTICE, speak_in_race=True)
    assert event.type == "coach.setup_effect.mixed"
    assert "una cosa per volta" in Catalog.load().render(event.type, dict(event.data), "it")


async def test_the_module_fills_a_lap_without_advice_with_the_setting(tmp_path):
    from muretto.core.bus import ENGINEER_EVENT, LAP_COMPLETED
    from tests.coach.test_module import make_module

    module, bus = make_module(tmp_path)
    events = []
    bus.subscribe(ENGINEER_EVENT, events.append)
    await module.start()
    for n in (1, 2, 3, 4):
        await bus.publish(LAP_COMPLETED, run(n, front_lock=30.0, pace=_wobble(n)))
    await module.stop()
    assert [e.type for e in events if e.type.startswith("coach.setup")] == [
        "coach.setup.front_lockups"
    ]  # once, though three laps showed it


def test_the_tool_answers_what_to_change():
    from muretto.coach import tools as coach_tools
    from muretto.conversation.tools import default_registry
    from muretto.core.testing import sample_race_state

    coach = SessionCoach()
    for n in (1, 2, 3, 4):
        coach.add(run(n, front_lock=30.0, pace=_wobble(n)))
    coach_tools.latest.comparison = coach.last_comparison
    try:
        assert "coach_setup" in default_registry().names()
        result = default_registry().call("coach_setup", {}, sample_race_state())
        assert result["advice"]["rule"] == "front_lockups"
        assert result["advice"]["suggested_bias_pct"] == 56.0
        assert result["effect_of_last_change"] is None
    finally:
        coach_tools.latest.comparison = None


def test_the_command_prints_each_lap_and_the_advice():
    import argparse
    import contextlib
    import io
    from pathlib import Path

    from muretto.coach.commands import cmd_setup
    from tests.coach.conftest import SAMPLE

    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = cmd_setup(argparse.Namespace(recording=Path(SAMPLE), config=None))
    assert code == 0
    assert "qualifying lap  1 1:29.905" in out.getvalue()
    assert "front lock" in out.getvalue()
