from dataclasses import replace

import pytest

from muretto.coach import tools as coach_tools
from muretto.coach.corners import Corner, CornerMap, CornerShape, corner_map
from muretto.coach.library import LapLibrary
from muretto.coach.shape import (
    fields,
    long_form,
    match_corner,
    name_of,
    shape_key,
    short_form,
    with_shapes,
)
from muretto.coach.trackmap import map_path, read_map, stable_map
from muretto.core.testing import sample_lap_trace, sample_race_state


def shaped(**kwargs):
    lap = sample_lap_trace(**kwargs)
    return lap, with_shapes(corner_map([lap]), lap, "Nowhere")


def test_the_sample_corner_is_a_right_hander_in_third():
    _, corners = shaped()
    [corner] = corners.corners
    assert corner.shape.direction == "right"
    assert corner.shape.gear == 3
    assert corner.shape.kind == "medium"  # 120 km/h at the slowest point
    assert shape_key(corner) == "right_3"
    assert short_form(corner) == "the right in 3rd gear"


def test_the_direction_follows_the_steering():
    lap = sample_lap_trace()
    left = replace(lap, steer=tuple(-v if v else v for v in lap.steer))
    corners = with_shapes(corner_map([left]), left, None)
    assert corners.corners[0].shape.direction == "left"
    straight = replace(lap, steer=tuple(0.0 for _ in lap.steer))
    assert with_shapes(corner_map([straight]), straight, None).corners[0].shape.direction is None


def test_without_the_steering_or_the_gear_nothing_is_made_up():
    lap = sample_lap_trace()
    blind = replace(lap, steer=(None,) * len(lap), gear=(None,) * len(lap))
    [corner] = with_shapes(corner_map([lap]), blind, None).corners
    assert corner.shape.direction is None and corner.shape.gear is None
    assert shape_key(corner) is None and short_form(corner) is None
    assert fields(corner)["short"] is None
    assert "right" not in long_form(corner) and "gear" not in long_form(corner)


def test_the_kind_comes_from_the_slowest_speed():
    kinds = {}
    for speed in (50.0, 90.0, 140.0, 200.0, 260.0):
        lap = sample_lap_trace(min_speed_kph=speed)
        # Without the position of the car only a very slow corner is a hairpin.
        lap = replace(lap, x_m=(None,) * len(lap), z_m=(None,) * len(lap))
        kinds[speed] = with_shapes(corner_map([lap]), lap, None).corners[0].shape.kind
    assert kinds == {
        50.0: "hairpin",
        90.0: "slow",
        140.0: "medium",
        200.0: "fast",
        260.0: "almost_flat",
    }


def test_what_comes_before_and_after_is_the_straight_around_the_only_corner():
    _, corners = shaped()
    shape = corners.corners[0].shape
    assert shape.before.what == "long_straight" and shape.after.what == "long_straight"
    assert shape.before.distance_m > 300


def two_corners(gap_m):
    first = Corner(1, 400.0, 320.0, 80.0)
    second = Corner(2, 400.0 + gap_m, 400.0 + gap_m - 50.0, 90.0)
    return CornerMap(2000.0, (first, second))


def test_the_neighbour_corner_is_named_when_the_gap_is_short():
    lap = sample_lap_trace(length_m=2000.0)
    shaped_map = with_shapes(two_corners(120.0), lap, None)
    after = shaped_map.corners[0].shape.after
    assert (after.what, after.corner, after.distance_m) == ("corner", "2", 120)
    before = shaped_map.corners[1].shape.before
    assert (before.what, before.corner) == ("corner", "1")


def test_names_come_from_the_official_turns():
    assert name_of("Silverstone", "9") == "Copse"
    assert name_of("Silverstone", "12-13") == "Becketts"
    assert name_of("Silverstone", "13-14") == "Becketts / Chapel"
    assert name_of("Silverstone", "13b") is None
    assert name_of("Shanghai", "6") is None
    assert name_of(None, "6") is None


def test_a_corner_is_found_as_a_driver_names_it():
    corners = (
        Corner(
            1,
            1.0,
            0.0,
            90.0,
            number="6",
            shape=CornerShape("left", 2, "slow", 90.0, None, None, "Copse"),
        ),
        Corner(2, 2.0, 0.0, 90.0, number="11-12"),
        Corner(3, 3.0, 0.0, 90.0, number="13b"),
    )
    assert match_corner(corners, "6").label == "6"
    assert match_corner(corners, "curva 6").label == "6"
    assert match_corner(corners, "alla 12").label == "11-12"
    assert match_corner(corners, "Copse").label == "6"
    assert match_corner(corners, "13b").label == "13b"
    assert match_corner(corners, "20") is None
    assert match_corner(corners, "") is None


def test_the_shape_survives_the_file(tmp_path):
    library = LapLibrary(tmp_path)
    lap = sample_lap_trace()
    made = stable_map(library, lap, [lap])
    assert made.corners[0].shape.direction == "right"
    stored = read_map(map_path(library, "sample-circuit"))
    assert stored.corners == made
    assert stable_map(library, lap, []) == made


# ------------------------------------------------------------------- the tools


@pytest.fixture
def shanghai():
    coach_tools.use_shanghai()
    state = sample_race_state()
    session = replace(state.session, track_id=2, track_name="Shanghai")
    yield replace(state, session=session)
    coach_tools.latest.corners = None
    coach_tools.latest.comparison = None


def test_corner_info_tells_how_turn_6_is_made(shanghai):
    info = coach_tools.corner_info(shanghai, {"corner": "6"})
    assert info["direction"] == "right" and info["gear_at_apex"] == 1
    assert info["kind"] == "hairpin" and info["min_speed_kph"] == 81
    assert info["before"] == {"what": "straight", "metres": 465}
    assert info["after"]["corner"] == "6b"
    assert info["short"] == "the right in 1st gear"
    assert "hairpin" in info["long"] and "465 m" in info["long"]
    assert info["previous_corner"] == "4" and info["next_corner"] == "11-12"


def test_corner_info_finds_a_corner_inside_a_pair(shanghai):
    assert coach_tools.corner_info(shanghai, {"corner": "11"})["corner"] == "11-12"
    assert coach_tools.corner_info(shanghai, {"corner": "turn 14"})["kind"] == "hairpin"


def test_corner_info_says_when_there_is_no_such_corner(shanghai):
    info = coach_tools.corner_info(shanghai, {"corner": "20"})
    assert "no corner" in info["note"] and "6" in info["corners"]
    assert "direction" not in info


def test_corner_info_without_a_map_describes_nothing():
    coach_tools.latest.corners = None
    coach_tools.latest.comparison = None
    info = coach_tools.corner_info(sample_race_state(), {"corner": "6"})
    assert "no corner map" in info["note"] and "direction" not in info


def test_the_tools_that_name_a_corner_give_its_shape():
    try:
        comparison = coach_tools.use_sample()
        state = sample_race_state()
        losses = coach_tools.LAP_LOSSES.run(state, {})
        detail = coach_tools.CORNER.run(state, {"corner": "1"})
        tyres = coach_tools.TYRES_TOOL.run(state, {})
        corner = comparison.corners[0].corner
        expected = {k: v for k, v in fields(corner).items() if k != "corner"}
        assert losses["mistake"]["shape"] == expected
        assert detail["shape"] == expected
        assert tyres["corners_costing_most"][0]["shape"] == expected
        assert expected["direction"] is not None
    finally:
        coach_tools.latest.comparison = None


def test_the_lap_mistake_event_carries_the_short_form_of_its_corner():
    from muretto.coach.summary import advice, summarize
    from muretto.core.types import SessionType

    try:
        comparison = coach_tools.use_sample()
        event = advice(
            summarize(comparison),
            SessionType.TIME_TRIAL,
            speak_in_race=True,
            min_loss_s=0.0,
        )
        assert event is not None and event.data["corner"] == "1"
        assert event.data["corner_shape"] == "right_3"
    finally:
        coach_tools.latest.comparison = None
