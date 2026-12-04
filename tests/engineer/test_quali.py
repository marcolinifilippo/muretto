from dataclasses import replace

from muretto.core.catalog import Catalog
from muretto.core.testing import sample_race_state
from muretto.core.types import PitStatus, SessionType
from muretto.engineer import quali

LENGTH = 5000.0
CATALOG = Catalog.load()


def say(event, lang="it"):
    return CATALOG.render(event.type, event.data, lang)


def make_state(times, *, part=1, mine=None, one_shot=False, **session):
    """20 cars; ``times[i]`` is the best lap of car i (ms, None for no time). The player is the
    car 'mine' (index in the list) or, when mine is None, the player of the sample."""
    base = sample_race_state(player_position=10)
    cars = []
    for i, car in enumerate(base.cars):
        cars.append(replace(car, best_lap_ms=times[i] if i < len(times) else None))
    player = next(c for c in cars if c.is_player)
    state = replace(base, cars=tuple(cars), player=player)
    info = replace(
        state.session,
        session_type=SessionType.QUALIFYING,
        qualifying_part=part,
        one_shot_qualifying=one_shot,
        session_uid=3,
        track_length_m=LENGTH,
        **session,
    )
    return replace(state, session=info)


def with_player(state, **changes):
    player = replace(state.player, **changes)
    cars = tuple(player if c.index == player.index else c for c in state.cars)
    return replace(state, player=player, cars=cars)


def with_car(state, index, **changes):
    cars = tuple(replace(c, **changes) if c.index == index else c for c in state.cars)
    player = next(c for c in cars if c.is_player)
    return replace(state, cars=cars, player=player)


def others_times(my_ms):
    """19 laps from 83.000 s in 100 ms steps; the player's is ``my_ms``. Index of the player
    is found from the sample, so the list is built after."""
    return [83_000 + 100 * n for n in range(20)]


def state_with_my_best(my_ms, part=1):
    base = sample_race_state(player_position=10)
    laps = [83_000 + 100 * n for n in range(19)]  # the other 19 cars
    times = []
    others = iter(laps)
    for car in base.cars:
        times.append(my_ms if car.is_player else next(others))
    return make_state(times, part=part)


def test_in_q1_15_of_20_go_through_and_the_cut_is_the_15th_time():
    state = state_with_my_best(90_000)
    cut = quali.cut_of(state)
    assert cut.advancing == 15
    assert cut.cut_ms == sorted(c.best_lap_ms for c in state.cars)[14]
    assert cut.through is False and cut.position == 20
    assert quali.cut_of(state_with_my_best(83_050)).through is True


def test_q2_sends_ten_and_q3_or_one_lap_have_no_cut():
    assert quali.cut_of(state_with_my_best(83_000, part=2)).advancing == 10
    assert quali.cut_of(state_with_my_best(83_000, part=3)) is None
    state = state_with_my_best(83_000)
    one_shot = replace(state, session=replace(state.session, one_shot_qualifying=True))
    assert quali.cut_of(one_shot) is None
    race = replace(state, session=replace(state.session, session_type=SessionType.RACE))
    assert quali.cut_of(race) is None


def test_no_cut_while_too_few_cars_have_a_time():
    state = make_state([83_000 + 100 * n for n in range(10)])
    assert quali.cut_of(state) is None


def test_the_first_lap_tells_where_the_driver_stands_in_tenths():
    engineer = quali.QualiEngineer(clock=lambda: 100.0)
    start = state_with_my_best(None)
    first = engineer.update(start)
    assert [e.type for e in first] == ["quali.cut_info"]
    assert engineer.update(start) == []  # said once
    cut = quali.cut_of(start).cut_ms
    mine = state_with_my_best(cut + 200)
    out = engineer.update(mine)
    assert [e.type for e in out] == ["quali.cut_out_tenths"]
    assert out[0].data["tenths"] == 2 and out[0].data["position"] >= 16
    text = say(out[0])
    assert "ti mancano 2 decimi" in text
    assert f"il taglio è {quali.lap_time_text(quali.cut_of(mine).cut_ms)}" in text


def test_a_tenth_and_whole_seconds_have_their_own_words():
    cut = quali.cut_of(state_with_my_best(None)).cut_ms
    one = quali.QualiEngineer(clock=lambda: 1.0).update(state_with_my_best(cut + 100))
    assert one[0].type == "quali.cut_out_one" and "ti manca un decimo" in say(one[0])
    far = quali.QualiEngineer(clock=lambda: 1.0).update(state_with_my_best(cut + 2400))
    assert far[0].type == "quali.cut_out_seconds" and far[0].data["miss_s"] == 2.4


def test_through_is_said_with_the_cut():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    out = engineer.update(state_with_my_best(83_050))
    assert out[0].type == "quali.cut_in" and "dentro" in say(out[0])


def faster_slow_cars(state, count):
    """The ``count`` slowest of the other cars set a very fast time."""
    slow = sorted((c for c in state.cars if not c.is_player), key=lambda c: -c.best_lap_ms)
    chosen = {c.index for c in slow[:count]}
    cars = tuple(
        replace(c, best_lap_ms=82_000 + c.index) if c.index in chosen else c for c in state.cars
    )
    return replace(state, cars=cars)


def test_others_laps_are_told_only_when_they_change_the_situation():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    base = state_with_my_best(83_950)
    assert [e.type for e in engineer.update(base)] == ["quali.cut_in"]
    # a car behind the driver improves: nothing changes for the driver
    assert engineer.update(faster_slow_cars(base, 2)) == []
    # eight cars behind improve: the driver drops below the cut
    flipped = engineer.update(faster_slow_cars(base, 8))
    assert [e.type for e in flipped] == ["quali.now_out_tenths"]
    assert "Attenzione, sei fuori" in say(flipped[0])
    # the same situation is not said again
    assert engineer.update(faster_slow_cars(base, 8)) == []
    back = engineer.update(base)
    assert [e.type for e in back] == ["quali.now_in"]


def test_a_new_part_starts_from_nothing():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    engineer.update(state_with_my_best(None))
    again = engineer.update(state_with_my_best(None, part=2))
    assert [e.type for e in again] == ["quali.cut_info"]


# --- the launch lap


def launch_state(
    distance, *, in_pits=False, speed=150.0, battery=100.0, ahead_m=None, ahead_pit=False
):
    state = state_with_my_best(83_500)
    state = with_player(
        state,
        pit_status=PitStatus.IN_PIT_AREA if in_pits else PitStatus.NONE,
        lap_distance_m=distance,
        speed_kph=speed,
        ers_store_pct=battery,
    )
    other = next(c for c in state.cars if not c.is_player)
    for c in state.cars:  # nobody else is on the lap
        if not c.is_player:
            state = with_car(state, c.index, lap_distance_m=None)
    if ahead_m is not None:
        state = with_car(
            state,
            other.index,
            lap_distance_m=(distance + ahead_m) % LENGTH,
            pit_status=PitStatus.IN_PIT_AREA if ahead_pit else PitStatus.NONE,
        )
    return state


def run_launch(engineer, *states):
    out = []
    for state in states:
        out += [
            e for e in engineer.update(state) if not e.type.startswith(("quali.cut", "quali.now"))
        ]
    return out


def test_clear_track_before_the_line_says_go_with_the_seconds():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    out = run_launch(
        engineer,
        launch_state(0.0, in_pits=True),
        launch_state(10.0),  # left the pits: an out lap
        launch_state(3900.0),  # 1100 m to the line
    )
    assert [e.type for e in out] == ["quali.launch_go"]
    assert out[0].data["seconds"] == 30 and "Via adesso, hai 30 secondi liberi" in say(out[0])


def test_a_car_close_ahead_on_track_says_slow_down_with_its_name_and_gap():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    # 150 km/h = 41.7 m/s: 62 m ahead is 1.5 s
    out = run_launch(
        engineer,
        launch_state(0.0, in_pits=True),
        launch_state(10.0),
        launch_state(3900.0, ahead_m=62.5),
    )
    assert [e.type for e in out] == ["quali.launch_slow"]
    assert out[0].data["gap_s"] == 1.5 and out[0].data["driver"]
    assert say(out[0]).startswith("Rallenta,") and "1.5 secondi davanti" in say(out[0])


def test_when_the_track_clears_after_a_slow_down_it_says_go_once():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    out = run_launch(
        engineer,
        launch_state(0.0, in_pits=True),
        launch_state(10.0),
        launch_state(3900.0, ahead_m=62.5),
        launch_state(3950.0, ahead_m=62.5),  # still held up: nothing new
        launch_state(4000.0),  # clear
        launch_state(4100.0),  # already said
    )
    assert [e.type for e in out] == ["quali.launch_slow", "quali.launch_go"]


def test_the_position_on_the_track_counts_not_the_standing():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    state = launch_state(3900.0, ahead_m=2000.0)  # far ahead on track: free
    behind = quali.nearest_ahead(launch_state(3900.0, ahead_m=LENGTH - 50.0), LENGTH)
    assert behind is None  # a car 50 m BEHIND is not ahead, whatever the standings say
    out = run_launch(engineer, launch_state(0.0, in_pits=True), launch_state(10.0), state)
    assert out[0].type == "quali.launch_go" and out[0].data["seconds"] == 30


def test_a_car_in_the_pits_does_not_hold_the_lap_up():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    out = run_launch(
        engineer,
        launch_state(0.0, in_pits=True),
        launch_state(10.0),
        launch_state(3900.0, ahead_m=62.5, ahead_pit=True),
    )
    assert [e.type for e in out] == ["quali.launch_go"]


def test_a_battery_that_is_not_full_is_said_with_the_free_track():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    out = run_launch(
        engineer,
        launch_state(0.0, in_pits=True),
        launch_state(10.0),
        launch_state(3900.0, battery=64.2),
    )
    assert [e.type for e in out] == ["quali.launch_low_battery"]
    assert out[0].data["pct"] == 64 and "batteria è al 64 per cento" in say(out[0])


def test_a_full_battery_or_an_unknown_one_says_go():
    for battery in (100.0, None):
        engineer = quali.QualiEngineer(clock=lambda: 1.0)
        out = run_launch(
            engineer,
            launch_state(0.0, in_pits=True),
            launch_state(10.0),
            launch_state(3900.0, battery=battery),
        )
        assert [e.type for e in out] == ["quali.launch_go"]


def test_nothing_is_said_far_from_the_line_or_without_leaving_the_pits_first():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    assert run_launch(engineer, launch_state(3900.0), launch_state(4000.0)) == []  # no out lap seen
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    far = run_launch(
        engineer, launch_state(0.0, in_pits=True), launch_state(10.0), launch_state(2000.0)
    )
    assert far == []  # 3000 m to the line: too early
    close = run_launch(engineer, launch_state(4950.0))  # 50 m: too late
    assert close == []


def test_a_new_out_lap_gets_its_own_advice():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    first = run_launch(
        engineer, launch_state(0.0, in_pits=True), launch_state(10.0), launch_state(3900.0)
    )
    crossed = run_launch(engineer, launch_state(4990.0), launch_state(40.0))  # line crossed
    again = run_launch(
        engineer, launch_state(0.0, in_pits=True), launch_state(10.0), launch_state(3900.0)
    )
    assert len(first) == 1 and crossed == [] and len(again) == 1


def test_one_lap_qualifying_says_nothing_at_all():
    engineer = quali.QualiEngineer(clock=lambda: 1.0)
    for state in (
        launch_state(0.0, in_pits=True),
        launch_state(10.0),
        launch_state(3900.0),
        state_with_my_best(90_000),
    ):
        state = replace(state, session=replace(state.session, one_shot_qualifying=True))
        assert engineer.update(state) == []


# --- another lap?


def lap_state(left, *, in_pits=True, distance=None, speed=100.0):
    state = state_with_my_best(83_500)
    state = with_player(
        state,
        pit_status=PitStatus.IN_PIT_AREA if in_pits else PitStatus.NONE,
        lap_distance_m=distance,
        speed_kph=speed,
    )
    return replace(state, session=replace(state.session, time_left_s=left))


def test_time_for_another_lap_from_the_clock_and_the_way_to_the_line():
    assert quali.another_lap(lap_state(300.0))["verdict"] == "yes"
    assert quali.another_lap(lap_state(35.0))["verdict"] == "only_if_you_go_now"
    assert quali.another_lap(lap_state(10.0))["verdict"] == "no"
    out = quali.another_lap(lap_state(300.0))
    assert out["time_left_s"] == 300 and out["lap_time"] == "1:23.5"


def test_on_track_the_distance_to_the_line_counts():
    close = lap_state(40.0, in_pits=False, distance=4500.0, speed=180.0)  # 500 m = 10 s
    assert quali.another_lap(close)["verdict"] == "yes"
    far = lap_state(40.0, in_pits=False, distance=500.0, speed=180.0)  # 4500 m = 90 s
    assert quali.another_lap(far)["verdict"] == "no"


def test_without_a_clock_or_a_lap_time_it_does_not_guess():
    state = lap_state(None)
    assert quali.another_lap(state)["verdict"] == "unknown"
    state = with_player(lap_state(300.0), best_lap_ms=None, last_lap_ms=None)
    assert quali.another_lap(state)["verdict"] == "unknown"


def test_status_for_the_model_has_the_cut_and_the_clock():
    out = quali.status(lap_state(300.0))
    assert out["cut"]["cars_through"] == 15 and out["another_lap"]["verdict"] == "yes"
    race = replace(
        lap_state(300.0), session=replace(lap_state(300.0).session, session_type=SessionType.RACE)
    )
    assert "not known" in quali.status(race)["cut"]
