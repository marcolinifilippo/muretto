from dataclasses import replace

from muretto.core.catalog import Catalog
from muretto.core.testing import sample_lap_trace, sample_race_state
from muretto.core.types import PitStatus
from muretto.engineer import undercut

CATALOG = Catalog.load()


def lap_of(car, number, time_ms, *, pit=False, session=1):
    trace = sample_lap_trace(lap=number)
    context = replace(
        trace.context,
        car_index=car,
        is_player=False,
        session_uid=session,
        lap_time_ms=time_ms,
        valid=True,
        pit_lane=pit,
    )
    return replace(trace, context=context)


def book_with_stops(gains, *, base=90_000):
    """One car per gain: laps 1-4 at base, pit laps 5 and 6, then laps 7-8 ``gain`` s faster."""
    book = undercut.PaceBook()
    for car, gain in enumerate(gains):
        for number in (1, 2, 3, 4):
            book.add(lap_of(car, number, base))
        for number in (5, 6):
            book.add(lap_of(car, number, base + 20_000, pit=True))
        for number in (7, 8):
            book.add(lap_of(car, number, base - round(gain * 1000)))
    return book


def test_the_fresh_gain_is_the_median_over_the_stops_seen_in_the_session():
    gain = book_with_stops([1.0, 1.2, 0.8, 1.4, 0.6]).fresh_gain()
    assert gain.measured and gain.samples == 5 and gain.seconds == 1.0


def test_no_visible_gain_is_zero_not_negative():
    gain = book_with_stops([-0.4, -0.6, 0.1, -0.2, 0.0]).fresh_gain()
    assert gain.measured and gain.seconds == 0.0


def test_too_few_stops_fall_back_to_the_guess_and_say_so():
    gain = book_with_stops([1.0, 1.0]).fresh_gain()
    assert not gain.measured and gain.seconds == undercut.GUESS_GAIN_S and gain.samples == 2


def test_a_new_session_forgets_the_laps_of_the_old_one():
    book = book_with_stops([1.0] * 5)
    book.add(lap_of(0, 1, 90_000, session=2))
    assert book.gains() == []


def test_the_first_laps_of_a_race_and_laps_in_the_pits_are_not_pace():
    book = undercut.PaceBook()
    for number, pit in ((1, False), (2, True), (3, True), (4, False), (5, False)):
        book.add(lap_of(0, number, 90_000, pit=pit))
    assert book.gains() == []  # the "before" laps would be lap 0 and 1


# --- the radar


def race_with_gaps(player_gap, other_gap, *, other_in_pit=False):
    """The player P10 at ``player_gap`` s from the leader, car 1 at ``other_gap``."""
    base = sample_race_state(player_position=10)
    other = next(c for c in base.cars if not c.is_player)
    cars = []
    for c in base.cars:
        if c.is_player:
            c = replace(c, gap_to_leader_ms=round(player_gap * 1000), pit_status=PitStatus.NONE)
        elif c.index == other.index:
            c = replace(
                c,
                gap_to_leader_ms=round(other_gap * 1000),
                pit_status=PitStatus.PITTING if other_in_pit else PitStatus.NONE,
                driver_name="Norris",
                pit_stops=1 if other_in_pit else 0,
            )
        else:
            c = replace(c, gap_to_leader_ms=60_000 + c.index * 1000, pit_status=PitStatus.NONE)
        cars.append(c)
    player = next(c for c in cars if c.is_player)
    return replace(base, cars=tuple(cars), player=player), other.index


def feed(radar, book, *states, plan=None):
    out = []
    for state in states:
        out += radar.update(state, book, CATALOG, "it", lambda: plan)
    return out


GAIN_1 = book_with_stops([1.0] * 5)  # a fresh set is worth 1 s


def test_a_car_behind_that_stops_and_would_not_get_past_if_we_cover():
    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 23.0)
    after, _ = race_with_gaps(20.0, 23.0, other_in_pit=True)  # 3 s behind, 1 s of fresh gain
    (event,) = feed(radar, GAIN_1, before, after)
    text = CATALOG.render(event.type, event.data, "it")
    assert event.type == "undercut.radar" and event.priority.name == "HIGH"
    assert text == (
        "Norris si è fermato: se ti fermi al prossimo giro rientri davanti di circa 2.0 secondi."
    )


def test_a_car_behind_that_would_get_past_even_if_we_cover():
    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 20.4)
    after, _ = race_with_gaps(20.0, 20.4, other_in_pit=True)  # 0.4 s behind, 1 s of fresh gain
    (event,) = feed(radar, GAIN_1, before, after)
    assert "ti passa di circa 0.6 secondi" in event.data["text"]


def test_a_car_ahead_that_stops_is_told_as_information_with_the_plan():
    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 17.0)
    after, _ = race_with_gaps(20.0, 17.0, other_in_pit=True)  # 3 s ahead
    (event,) = feed(radar, GAIN_1, before, after, plan=14)
    text = event.data["text"]
    assert "davanti a te, a 3.0 secondi" in text and "4.0 secondi dietro di lui" in text
    assert text.endswith("Il piano diceva il giro 14.")


def test_a_guess_is_said_to_be_a_guess():
    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 23.0)
    after, _ = race_with_gaps(20.0, 23.0, other_in_pit=True)
    (event,) = feed(radar, undercut.PaceBook(), before, after)
    assert "a occhio circa 2.3 secondi" in event.data["text"]


def test_a_stop_far_from_us_is_not_followed():
    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 50.0)
    after, _ = race_with_gaps(20.0, 50.0, other_in_pit=True)
    assert feed(radar, GAIN_1, before, after) == []


def test_each_stop_is_said_once_and_not_when_we_are_in_the_pits_ourselves():
    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 23.0)
    after, _ = race_with_gaps(20.0, 23.0, other_in_pit=True)
    assert len(feed(radar, GAIN_1, before, after, after, after)) == 1
    radar = undercut.Radar(clock=lambda: 100.0)
    ours = replace(after, player=replace(after.player, pit_status=PitStatus.PITTING))
    assert feed(radar, GAIN_1, before, ours) == []


def test_a_car_already_in_the_pits_when_we_first_see_it_is_not_news():
    radar = undercut.Radar(clock=lambda: 100.0)
    after, _ = race_with_gaps(20.0, 23.0, other_in_pit=True)
    assert feed(radar, GAIN_1, after) == []


def test_only_races_have_a_radar():
    from muretto.core.types import SessionType

    radar = undercut.Radar(clock=lambda: 100.0)
    before, _ = race_with_gaps(20.0, 23.0)
    after, _ = race_with_gaps(20.0, 23.0, other_in_pit=True)
    quali = [
        replace(s, session=replace(s.session, session_type=SessionType.QUALIFYING))
        for s in (before, after)
    ]
    assert feed(radar, GAIN_1, *quali) == []


# --- "if I stop now, do I come out ahead of X?"


def test_stopping_now_against_a_car_that_is_far_enough_behind():
    state, other = race_with_gaps(20.0, 60.0)
    car = next(c for c in state.cars if c.index == other)
    out = undercut.rejoin(state, car, 20.0)
    assert out["comes_out_ahead_of_them"] is True and out["margin_s"] == 20.0
    assert out["driver"] == "Norris" and "caveat" in out  # he has not stopped yet


def test_stopping_now_against_a_car_that_is_too_close():
    state, other = race_with_gaps(20.0, 30.0)
    car = next(c for c in state.cars if c.index == other)
    out = undercut.rejoin(state, car, 20.0)
    assert out["comes_out_ahead_of_them"] is False and out["margin_s"] == 10.0
    assert out["rejoin_position"] == 2  # only that car is less than 40 s from the leader


def test_without_the_gaps_it_does_not_guess():
    state, other = race_with_gaps(20.0, 30.0)
    state = replace(state, player=replace(state.player, gap_to_leader_ms=None))
    car = next(c for c in state.cars if c.index == other)
    assert "note" in undercut.rejoin(state, car, 20.0)
