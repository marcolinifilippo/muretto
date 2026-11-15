import dataclasses

import pytest

from muretto.conversation.local import RadioCommand, answer, match, normalize
from muretto.core.catalog import Catalog
from muretto.core.testing import sample_race_state
from muretto.core.types import ForecastSample, Weather


@pytest.fixture(scope="module")
def catalog():
    return Catalog.load()


def test_normalize():
    assert normalize("  Com'è il METEO? Più tardi…") == "com e il meteo piu tardi"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Quanto distacco ho dalla macchina davanti?", "conversation.gap_ahead"),
        ("chi c'è dietro di me", "conversation.gap_behind"),
        ("quanto ho davanti e dietro", "conversation.gaps"),
        ("che distacchi ci sono", "conversation.gaps"),
        ("Come stanno le gomme?", "conversation.tyres_age"),
        ("quanta benzina mi resta", "conversation.fuel_plus"),
        ("in che posizione sono", "conversation.position"),
        ("Com'è il meteo?", "conversation.weather_forecast"),
        ("how far is the car ahead", "conversation.gap_ahead"),
        ("quanto mi manca dal primo", "conversation.gap_leader"),
    ],
)
def test_common_questions_are_local(question, expected, catalog):
    result = answer(question, sample_race_state())
    assert result is not None and result.type == expected
    for lang in ("it", "en"):
        assert catalog.render(result.type, result.data, lang)


@pytest.mark.parametrize(
    "question",
    [
        "Conviene passare alle intermedie se arriva la pioggia?",
        "quando devo fermarmi ai box",
        "come sta andando la gara",
        "gomme e benzina come siamo messi",
        "",
    ],
)
def test_advice_and_mixed_questions_go_to_model(question):
    assert match(question) is None


@pytest.mark.parametrize(
    ("question", "command"),
    [
        ("puoi ripetere?", "repeat"),
        ("silenzio radio", "mute"),
        ("stai zitto un attimo", "mute"),
        ("riattiva la radio", "unmute"),
        ("parla di meno", "less"),
        ("parla di più per favore", "more"),
    ],
)
def test_radio_commands(question, command):
    assert answer(question, None) == RadioCommand(command)


def test_without_state(catalog):
    result = answer("come sono le gomme", None)
    assert result.type == "conversation.no_data"
    assert "dato" in catalog.render(result.type, result.data, "it")


def test_missing_values_are_said_missing():
    state = sample_race_state()
    player = dataclasses.replace(
        state.player, gap_to_ahead_ms=None, wear_pct=None, fuel_remaining_laps=None
    )
    state = dataclasses.replace(state, player=player)
    for question in ("distacco davanti", "gomme", "benzina"):
        assert answer(question, state).type == "conversation.no_data"


def test_leader_and_last():
    first = sample_race_state(player_position=1)
    assert answer("chi ho davanti", first).type == "conversation.leading"
    last = sample_race_state(player_position=20)
    assert answer("chi ho dietro", last).type == "conversation.last"


def test_fuel_short(catalog):
    state = sample_race_state()
    state = dataclasses.replace(
        state, player=dataclasses.replace(state.player, fuel_remaining_laps=-0.8)
    )
    result = answer("benzina?", state)
    assert result.type == "conversation.fuel_minus"
    assert "0.8" in catalog.render(result.type, result.data, "it")


def test_weather_with_forecast(catalog):
    state = sample_race_state()
    session = dataclasses.replace(
        state.session,
        weather_now=Weather.OVERCAST,
        forecast=(
            ForecastSample(minutes_ahead=5, rain_probability_pct=10),
            ForecastSample(minutes_ahead=15, rain_probability_pct=60),
        ),
    )
    result = answer("piove?", dataclasses.replace(state, session=session))
    assert result.data["rain_pct"] == 60 and result.data["minutes"] == 15
    text = catalog.render(result.type, result.data, "it")
    assert "coperto" in text and "60" in text
