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
    comparison = review(laps[5], others, corners=track_map(laps[5], list(laps.values())))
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
    first, second, _ = result["costliest"]
    assert (first["corner"], first["loss_s"]) == ("2", 0.54)
    assert first["cause"].startswith("lifts")
    assert first["for_m"] >= 100
    assert (second["corner"], second["cause"]) == ("1", "brakes early")
    assert second["braking_point_m_vs_reference"] == -15.0
    assert result["corners_losing_time"] >= 5
    pouhon, la_source, eau_rouge = result["mistakes"]
    assert pouhon["corner"] == "10" and pouhon["carried_through_corners"][:2] == ["11", "12-13"]
    assert (la_source["corner"], la_source["cause"]) == ("1", "brakes early")
    assert eau_rouge["corner"] == "2" and eau_rouge["cost_s"] > 0.45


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
        assert (losses["lap"], losses["reference_driver"], losses["reference_lap"]) == (
            4,
            "Leclerc",
            3,
        )
    finally:
        coach_tools.latest.comparison = None
