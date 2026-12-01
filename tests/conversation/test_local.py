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


def test_gap_to_a_named_driver(catalog):
    state = sample_race_state()
    behind = state.car_at(state.player.position + 2)
    surname = behind.driver_name.split()[-1]
    result = answer(f"Dimmi il distacco da {surname}", state)
    assert result.type == "conversation.gap_behind"
    assert result.data["gap_s"] == pytest.approx(
        (behind.gap_to_leader_ms - state.player.gap_to_leader_ms) / 1000
    )
    leader = state.car_at(1).driver_name.split()[-1]
    assert answer(f"quanto ho su {leader}", state).type == "conversation.gap_ahead"


def test_other_questions_about_a_named_driver_go_to_the_model():
    state = sample_race_state()
    surname = state.car_at(state.player.position + 1).driver_name.split()[-1]
    assert answer(f"come sta andando {surname}", state) is None
    assert answer(f"conviene attaccare {surname}", state) is None


def test_tyres_and_position_of_a_named_driver_are_local():
    state = sample_race_state()
    surname = state.car_at(state.player.position + 1).driver_name.split()[-1]
    assert answer(f"che gomme monta {surname}", state).type.startswith("conversation.driver_tyres")
    assert answer(f"in che posizione è {surname}", state).type.startswith(
        "conversation.driver_position"
    )


def test_capital_names_are_written_normally():
    state = sample_race_state()
    ahead = state.car_at(state.player.position - 1)
    cars = tuple(
        dataclasses.replace(c, driver_name=c.driver_name.upper()) if c is ahead else c
        for c in state.cars
    )
    state = dataclasses.replace(state, cars=cars)
    assert answer("chi ho davanti", state).data["driver"] == ahead.driver_name


@pytest.mark.parametrize(
    "question",
    [
        "Quindi non mi fermo neanche se la ala è danneggiata?",
        "Se mi fermo adesso cosa succede?",
        "Perché le gomme sono così consumate?",
        "E se piove tra cinque minuti?",
        "What if I stay out?",
    ],
)
def test_reasoning_goes_to_the_model(question):
    assert answer(question, sample_race_state()) is None


def test_words_that_contain_se_are_still_data_requests():
    state = sample_race_state()
    assert answer("posizione", state).type == "conversation.position"


def _weather_state(forecast, now=Weather.LIGHT_CLOUD, compound=None):
    state = sample_race_state()
    session = dataclasses.replace(state.session, weather_now=now, forecast=tuple(forecast))
    player = state.player
    if compound is not None:
        player = dataclasses.replace(player, compound_visual=compound)
    cars = tuple(player if c.is_player else c for c in state.cars)
    return dataclasses.replace(state, session=session, player=player, cars=cars)


def test_the_weather_says_when_the_rain_first_arrives_not_the_last_sample(catalog):
    from muretto.conversation.local import render_answer
    from muretto.core.types import VisualCompound

    forecast = [
        ForecastSample(minutes_ahead=0, weather=Weather.LIGHT_CLOUD, rain_probability_pct=10),
        ForecastSample(minutes_ahead=5, weather=Weather.OVERCAST, rain_probability_pct=40),
        ForecastSample(minutes_ahead=10, weather=Weather.LIGHT_RAIN, rain_probability_pct=70),
        ForecastSample(minutes_ahead=30, weather=Weather.STORM, rain_probability_pct=95),
    ]
    state = _weather_state(forecast, compound=VisualCompound.MEDIUM)
    result = answer("previsioni meteo", state)
    assert result.data["minutes"] == 10 and result.data["rain_pct"] == 70
    text = render_answer(catalog, result, "it")
    assert "10" in text and "30" not in text and "intermedie" in text


def test_dry_forecast_and_wet_tyres_say_nothing_about_tyres(catalog):
    from muretto.conversation.local import render_answer
    from muretto.core.types import VisualCompound

    forecast = [ForecastSample(minutes_ahead=m, rain_probability_pct=5) for m in (5, 15, 30)]
    state = _weather_state(forecast, compound=VisualCompound.INTERMEDIATE)
    result = answer("che tempo farà", state)
    assert result.type == "conversation.weather_dry_ahead" and not result.then
    assert "intermedie" not in render_answer(catalog, result, "it")


def test_raining_now_on_slicks_suggests_intermediates(catalog):
    from muretto.conversation.local import render_answer
    from muretto.core.types import VisualCompound

    state = _weather_state([], now=Weather.LIGHT_RAIN, compound=VisualCompound.SOFT)
    text = render_answer(catalog, answer("com'è il meteo", state), "it")
    assert "intermedie" in text


def _with_team(team_name="Haas"):
    state = sample_race_state()
    cars = [dataclasses.replace(c, team="Ferrari") for c in state.cars]
    picked = [i for i, c in enumerate(cars) if not c.is_player][:2]
    for n, i in enumerate(picked):
        cars[i] = dataclasses.replace(
            cars[i], team=team_name, driver_name=("HULKENBERG", "BEARMAN")[n]
        )
    return dataclasses.replace(state, cars=tuple(cars))


def test_a_question_for_a_team_lists_its_drivers(catalog):
    from muretto.conversation.local import render_answer

    state = _with_team()
    text = render_answer(catalog, answer("posizioni dei piloti della Haas", state), "it")
    assert "Hulkenberg" in text and "Bearman" in text


def test_a_team_question_about_tyres(catalog):

    state = _with_team()
    result = answer("che gomme hanno quelli della Haas", state)
    assert result.type.startswith("conversation.driver_tyres")
    assert len(result.then) == 1


def test_a_team_not_in_the_session_goes_to_the_model():
    assert answer("posizioni dei piloti della Toyota", _with_team()) is None
