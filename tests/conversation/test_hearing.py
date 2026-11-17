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
