import pytest

from muretto.conversation import hearing
from muretto.core.interfaces import AudioClip
from muretto.core.testing import sample_race_state


def test_hint_has_the_drivers_and_the_words_of_the_sport():
    text = hearing.hint(sample_race_state(), "it")
    assert "Russell" in text and "ERS" in text and "safety car" in text
    assert hearing.hint(None, "it").startswith("Ingegnere")


@pytest.mark.parametrize(
    ("heard", "fixed"),
    [
        ("Quanta batteria ho nell'Hers?", "Quanta batteria ho nell'ERS?"),
        ("la safety card dura ancora", "la safety car dura ancora"),
        ("distacco da Rusel", "distacco da Russell"),
        ("distacco da Russell", "distacco da Russell"),
    ],
)
def test_fix_text(heard, fixed):
    assert hearing.fix_text(heard, sample_race_state()) == fixed


def test_common_words_are_not_turned_into_names():
    text = "quanto manca alla fine della gara"
    assert hearing.fix_text(text, sample_race_state()) == text


@pytest.mark.parametrize("text", ["", " ", "Sottotitoli e revisione a cura di X", "Amara.org"])
def test_noise(text):
    assert hearing.is_noise(text)


@pytest.mark.parametrize("text", ["Grazie.", "Ok, grazie!", "ricevuto", "Grazie mille"])
def test_thanks(text):
    assert hearing.is_thanks(text)
    assert not hearing.is_thanks("grazie, e le gomme?")


@pytest.mark.parametrize(
    ("text", "sensible"),
    [
        ("Ho fatto danni con il contatto con", False),
        ("Ma modificate la strategia, adesso dovremo fare...", False),
        ("Quanti?", False),
        ("In che posizione?", True),
        ("Ripeti", True),
        ("Quanti giri mancano?", True),
        ("In che posizione è Hamilton?", True),
    ],
)
def test_makes_sense(text, sensible):
    assert hearing.makes_sense(text) is sensible


def clip(amplitude, seconds=1.0):
    sample = amplitude.to_bytes(2, "little", signed=True)
    return AudioClip(sample * int(16000 * seconds), 16000)


def test_voice_seconds():
    assert hearing.voice_seconds(clip(8000), -46.0) == pytest.approx(1.0, abs=0.05)
    assert hearing.voice_seconds(clip(20), -46.0) == 0.0
    assert hearing.voice_seconds(AudioClip(b"", 16000), -46.0) == 0.0
    assert hearing.level_dbfs(clip(8000)) == pytest.approx(-12.3, abs=0.3)
    assert hearing.level_dbfs(AudioClip(b"", 16000)) is None


def test_the_team_is_in_the_hint_and_misheard_haas_is_fixed():
    state = sample_race_state()
    assert "Squadre:" in hearing.hint(state, "it")
    assert hearing.fix_text("Posizioni dei piroti della ASS", None).endswith("della Haas")


def _state_with(*names: str):
    import dataclasses

    state = sample_race_state()
    cars = [c for c in state.cars if not c.is_player]
    renamed = [dataclasses.replace(c, driver_name=n) for c, n in zip(cars, names, strict=False)]
    mine = [c for c in state.cars if c.is_player]
    return dataclasses.replace(state, cars=mine + renamed)


@pytest.mark.parametrize(
    "text",
    [
        "capito",
        "ok capito grazie",
        "sai quanto manca",
        "il pieno di benzina",
        "dammi lo stato della gara",
        "chi è passato davanti",
        "gomme pilota dietro",
        "carlo è dietro",
    ],
)
def test_common_words_are_not_turned_into_drivers(text):
    state = _state_with("Colapinto", "Sainz", "Piastri", "Verstappen", "Leclerc", "Albon")
    assert hearing.fix_text(text, state) == text


@pytest.mark.parametrize(
    ("heard", "fixed"),
    [
        ("Colapinto", "Colapinto"),
        ("che fa Sainz", "che fa Sainz"),
        ("e Verstapen?", "e Verstappen?"),
        ("Piastry davanti", "Piastri davanti"),
    ],
)
def test_real_names_still_fixed(heard, fixed):
    state = _state_with("Colapinto", "Sainz", "Piastri", "Verstappen", "Leclerc", "Albon")
    assert hearing.fix_text(heard, state) == fixed


def test_the_condition_of_the_front_is_the_front_wing():
    for heard in ("condizioni ad anteriore?", "Condizione dell'anteriore?"):
        assert "dell'ala anteriore" in hearing.fix_text(heard, None)
    for heard in ("condizioni dell'ala anteriore", "condizioni dell'anteriore sinistra"):
        assert hearing.fix_text(heard, None) == heard
