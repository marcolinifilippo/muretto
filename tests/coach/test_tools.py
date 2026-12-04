"""The coach's tools for the language model, on the Spa laps with two mistakes."""

from pathlib import Path

import pytest

from muretto.coach import tools as coach_tools
from muretto.coach.analysis import review, track_map
from muretto.coach.lapfile import read_lap
from muretto.conversation.tools import default_registry
from muretto.core.testing import sample_race_state

DATA = Path(__file__).parent / "data" / "spa"


@pytest.fixture
def spa():
    laps = {n: read_lap(DATA / f"spa_lap{n}.mulap").trace for n in (1, 2, 4, 5)}
    others = [laps[n] for n in (1, 2, 4)]
    corners = track_map(laps[5], list(laps.values()))
    comparison = review(laps[5], others, corners=corners, order=("ideal",))
    coach_tools.latest.comparison = comparison
    yield comparison
    coach_tools.latest.comparison = None


def call(name, args=None):
    return default_registry().call(name, args or {}, sample_race_state())


def test_the_tools_are_offered_to_the_model():
    names = default_registry().names()
    assert "coach_lap_losses" in names and "coach_corner_detail" in names


def test_before_any_lap_the_tools_say_so():
    coach_tools.latest.comparison = None
    assert "no lap compared yet" in call("coach_lap_losses")["note"]
    assert "no lap compared yet" in call("coach_corner_detail", {"corner": "1"})["note"]


def test_where_the_lap_lost_time(spa):
    result = call("coach_lap_losses")
    assert result["lap"] == 5 and result["track"] == "Spa"
    assert result["reference"].startswith("the driver's ideal lap")
    assert result["reference_driver"] is None  # the ideal is made of several laps
    # One mistake only: Pouhon, slow at the apex and carried through three corners.
    mistake = result["mistake"]
    assert mistake["corner"] == "10"
    assert mistake["problem"]["cause"] == "slow at the apex"
    assert mistake["impact"]["where"] == "at the apex" and mistake["impact"]["speed_lost_kph"] > 40
    consequence = mistake["consequence"]
    assert consequence["time_lost_s"] == 0.73
    assert consequence["carried_through_corners"][:2] == ["11", "12-13"]
    assert result["other_mistakes"] >= 2


def test_one_corner_in_detail(spa):
    result = call("coach_corner_detail", {"corner": "curva 1"})
    assert result["corner"] == "1"
    assert result["causes"][0] == "brakes early"
    assert result["lap"]["braking_point_m"] == result["reference"]["braking_point_m"] - 15
    assert result["entry_loss_s"] > 0.4
    assert result["lift_after"]["label"] == "2"
    assert "front left" in result["tyres"]  # lap files saved before the forces: no work
    assert result["tyres"]["front left"]["work_kj"] is None


@pytest.mark.parametrize(
    ("asked", "label"), [("13", "12-13"), ("turn 18", "18-19"), ("13b", "13b"), ("11", "11")]
)
def test_corners_are_found_as_a_driver_names_them(spa, asked, label):
    assert call("coach_corner_detail", {"corner": asked})["corner"] == label


def test_eau_rouge_is_the_lift(spa):
    result = call("coach_corner_detail", {"corner": "2"})
    assert result["lift"]["label"] == "2" and result["lift"]["loss_s"] == 0.54


def test_a_corner_not_on_the_map(spa):
    result = call("coach_corner_detail", {"corner": "4"})
    assert "no corner '4'" in result["note"]
    assert result["corners"][0] == "1"


def test_the_sample_spells_out_the_locked_wheel():
    coach_tools.use_sample()
    try:
        result = call("coach_corner_detail", {"corner": "1"})
        assert result["tyre_events"] == ["front right tyre locked 30 m under braking"]
        assert result["causes"][:2] == ["locks a wheel under braking", "brakes early"]
        losses = call("coach_lap_losses")
        mistake = losses["mistake"]
        assert mistake["problem"]["tyre_events"] == ["front right tyre locked 30 m under braking"]
        assert (losses["lap"], losses["reference_driver"], losses["reference_lap"]) == (
            4,
            "Leclerc",
            3,
        )
    finally:
        coach_tools.latest.comparison = None


def test_the_energy_of_the_last_lap():
    assert "coach_energy" in default_registry().names()
    coach_tools.use_sample()
    try:
        result = call("coach_energy")
        assert result["lap"]["deployed_mj"] == 1.2 and result["lap"]["balance_pct"] == -20
        # A time trial lap of the sample leaves 2.4 MJ unspent at the line.
        [issue] = result["issues"]
        assert issue["unspent_mj"] == 2.4 and "left unspent" in issue["issue"]
        assert result["most_deployed"][0]["corner"] == "1"
    finally:
        coach_tools.latest.comparison = None


def test_no_energy_where_the_game_does_not_simulate_it(spa):
    # The Spa time trial: battery at 100% all lap, nothing spent.
    assert "does not simulate" in call("coach_energy")["note"]


def _with_sectors(comparison, times):
    from dataclasses import replace

    context = replace(comparison.lap.context, sector_times_ms=times)
    return replace(comparison, lap=replace(comparison.lap, context=context))


def test_tyres_by_corner_and_sector():
    comparison = coach_tools.use_sample()
    coach_tools.latest.comparison = _with_sectors(comparison, (6000, 6000, 4962))
    try:
        assert "coach_tyres" in default_registry().names()
        result = call("coach_tyres")
        assert result["hardest_worked_tyre"] in WHEEL_NAMES
        top = result["corners_costing_most"][0]
        assert top["phase"] and top["work_kj"] is not None
        assert top["sector"] in (1, 2, 3)
        assert result["sectors"] and result["heaviest_sector"] in (1, 2, 3)
        assert sum(s["share_of_lap_pct"] for s in result["sectors"]) == pytest.approx(
            100.0, abs=1.0
        )
        # the lockup of the sample lap is told as a braking phase
        assert any("locked" in e for c in result["lockups_and_wheelspin"] for e in c["events"])
        assert comparison.tyres is not None
    finally:
        coach_tools.latest.comparison = None


def test_tyres_without_sector_times_still_gives_corners():
    comparison = coach_tools.use_sample()
    try:
        coach_tools.latest.comparison = _with_sectors(comparison, None)
        result = call("coach_tyres")
        assert result["corners_costing_most"] and result["sectors"] is None
        assert "no sector times" in result["note"]
    finally:
        coach_tools.latest.comparison = None


WHEEL_NAMES = ("front left", "front right", "rear left", "rear right")


def test_tyres_before_any_lap_says_so():
    coach_tools.latest.comparison = None
    assert "no lap compared yet" in call("coach_tyres")["note"]


def test_lap_losses_tool_says_it_is_not_for_tyres():
    from muretto.coach.tools import LAP_LOSSES, TYRES_TOOL

    assert "coach_tyres" in LAP_LOSSES.description
    assert "tyre" in TYRES_TOOL.description
