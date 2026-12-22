# ruff: noqa: E501 - a table of written and spoken forms reads best one per line
import json
import os
import re
import string
import tomllib
from pathlib import Path

import pytest

from muretto.core.catalog import DEFAULT_ROOT
from muretto.core.interfaces import AudioClip
from muretto.radio.config import RadioConfig, build_speech
from muretto.radio.speech import CachedSpeech
from muretto.radio.spoken import SpokenSpeech, speak_numbers

ITALIAN = [
    # lap times: every digit is said
    ("1:20.407", "uno e venti, quattro zero sette"),
    ("1:05.032", "uno e zero cinque, zero tre due"),
    ("1:32.9", "uno e trentadue e nove"),
    ("1:32.45", "uno e trentadue, quattro cinque"),
    ("1:10.0", "uno e dieci e zero"),
    ("1:00.000", "uno e zero zero, zero zero zero"),
    ("2:03,500", "due e zero tre, cinque zero zero"),
    ("1:20", "uno e venti"),
    ("0:58.214", "cinquantotto, due uno quattro"),
    ("Giro in 58.214, primo tempo.", "Giro in cinquantotto, due uno quattro, primo tempo."),
    ("Settore 1: ultimo giro 32.632.", "Settore uno: ultimo giro trentadue, sei tre due."),
    ("Riferimento: il giro di Utente, 1:17.8.", "Riferimento: il giro di Utente, uno e diciassette e otto."),
    ("La curva misura 58.214 di media.", "La curva misura cinquantotto virgola duecentoquattordici di media."),
    # gaps under a second
    ("0.4", "quattro decimi"),
    ("0.1", "un decimo"),
    ("0,4", "quattro decimi"),
    ("0.42", "quarantadue centesimi"),
    ("0.40", "quaranta centesimi"),
    ("0.01", "un centesimo"),
    ("0.016", "sedici millesimi"),
    ("0.001", "un millesimo"),
    ("0.0", "zero"),
    ("0.4 secondi", "quattro decimi"),
    ("0,1 s rispetto al piano", "un decimo rispetto al piano"),
    ("circa 0,5 s.", "circa cinque decimi."),
    ("Albon sotto il secondo, 0.4. Copri.", "Albon sotto il secondo, quattro decimi. Copri."),
    ("Guadagni 0.5 al giro.", "Guadagni cinque decimi al giro."),
    ("0.7 persi fino alla curva dopo", "sette decimi persi fino alla curva dopo"),
    ("+0,2 s", "più due decimi"),
    ("-0.3", "meno tre decimi"),
    # other decimals
    ("6.8 secondi", "sei virgola otto secondi"),
    ("7,0", "sette"),
    ("17.0", "diciassette"),
    ("1.0 secondi", "un secondo"),
    ("20,0 s", "venti secondi"),
    ("1.5 secondi", "uno virgola cinque secondi"),
    ("2.652 dalla vetta", "due virgola seicentocinquantadue dalla vetta"),
    ("2.05", "due virgola zero cinque"),
    ("1.1 persi", "uno virgola uno persi"),
    ("8.8s", "otto virgola otto secondi"),
    ("0.6 giri in più", "zero virgola sei giri in più"),
    ("0.71 MJ", "zero virgola settantuno megajoule"),
    ("1,0 MJ", "un megajoule"),
    ("conserva MJ", "conserva megajoule"),
    ("4.0 per cento", "quattro per cento"),
    # units, signs, spaces
    ("56 %", "cinquantasei per cento"),
    ("56\u202f%", "cinquantasei per cento"),
    ("100%", "cento per cento"),
    ("+14.2 s", "più quattordici virgola due secondi"),
    ("+16 s", "più sedici secondi"),
    ("1 s", "un secondo"),
    ("14 min 23 s", "quattordici minuti ventitré secondi"),
    ("1449 metri", "millequattrocentoquarantanove metri"),
    ("1.449 metri", "millequattrocentoquarantanove metri"),
    ("3030 metri", "tremilatrenta metri"),
    ("26 gradi", "ventisei gradi"),
    ("34 °C", "trentaquattro gradi"),
    ("166 km/h", "centosessantasei km/h"),
    # positions and ordinals
    ("sei P12.", "sei P dodici."),
    ("rientri in P 11.", "rientri in P undici."),
    ("Q2", "Q due"),
    ("19ª", "diciannovesima"),
    ("7ª", "settima"),
    ("23ª", "ventitreesima"),
    ("in 20° posizione", "in ventesima posizione"),
    ("al 85 per cento", "all'ottantacinque per cento"),
    ("Alla 8 e alla 11", "All'otto e all'undici"),
    ("il 80%", "l'ottanta per cento"),
    ("0.1 persi", "un decimo perso"),
    ("1 set", "un set"),
    ("usura ≈ 21 %", "usura circa ventuno per cento"),
    ("in 20esima posizione", "in ventesima posizione"),
    # ranges
    ("7-12", "sette, dodici"),
    ("tra i giri 7\u201112", "tra i giri sette e dodici"),
    ("da giro 7,0 a 12,0", "da giro sette a dodici"),
    ("i giri 7-12", "i giri sette a dodici"),
    ("riserva il 10\u201112 %", "riserva il dieci, dodici per cento"),
    # singular
    ("con 1 giri", "con un giro"),
    ("1 sosta", "una sosta"),
    ("ti mancano 1 decimi", "ti mancano un decimo"),
    # integers, sentence periods, lists
    ("Posizione 1 su 20.", "Posizione uno su venti."),
    ("al 15, 22, 17 e 18 per cento", "al quindici, ventidue, diciassette e diciotto per cento"),
    ("21, 28, 33, 101, 108, 180, 2000", "ventuno, ventotto, trentatré, centouno, centotto, centottanta, duemila"),
    # turns, compounds and names stay as written
    ("Alla 4b sei lento.", "Alla 4b sei lento."),
    ("La 10B è lenta.", "La 10B è lenta."),
    ("Alla 14-15 freni tardi.", "Alla 14-15 freni tardi."),
    ("Sulle curve 1-2 perdi.", "Sulle curve 1-2 perdi."),
    ("in curva 3\u20114 e", "in curva 3-4 e"),
    ("come 6b, 7b, 11-12, 14-15, 15b.", "come 6b, 7b, 11-12, 14-15, 15b."),
    ("Mancano la 3, 5 e 11-12.", "Mancano la tre, cinque e 11-12."),
    ("mescola C3", "mescola C3"),
    ("il giro di Felix1907 e ynic222", "il giro di Felix1907 e ynic222"),
    ("Box, box. Nessuna sosta.", "Box, box. Nessuna sosta."),
]  # fmt: skip

ENGLISH = [
    ("1:20.407", "one twenty point four oh seven"),
    ("1:05.032", "one oh five point oh three two"),
    ("1:32.9", "one thirty-two point nine"),
    ("Best lap 58.214.", "Best lap fifty-eight point two one four."),
    ("0.4 seconds", "four tenths"),
    ("0.1", "one tenth"),
    ("0.42 s", "forty-two hundredths"),
    ("0.016", "sixteen thousandths"),
    ("6.8 seconds", "six point eight seconds"),
    ("7.0", "seven"),
    ("56%", "fifty-six percent"),
    ("0.71 MJ", "zero point seven one megajoules"),
    ("P12, then P1.", "P twelve, then P one."),
    ("19th", "nineteenth"),
    ("between laps 7-12", "between laps seven and twelve"),
    ("1 laps", "one lap"),
    ("At turns 14-15 and 4b.", "At turns 14-15 and 4b."),
    ("+1.5 s", "plus one point five seconds"),
]


@pytest.mark.parametrize("written,spoken", ITALIAN)
def test_italian(written, spoken):
    assert speak_numbers(written, "it") == spoken


@pytest.mark.parametrize("written,spoken", ENGLISH)
def test_english(written, spoken):
    assert speak_numbers(written, "en") == spoken


def test_an_unknown_language_is_left_alone():
    assert speak_numbers("1:20.407", "de") == "1:20.407"


# The only digits a voice may still receive: turn designations and turn ranges,
# tyre compounds, and digits inside a name.
ALLOWED = re.compile(
    r"\b\d{1,2}[a-cA-C]\b"
    r"|\b\d{1,2}[a-cA-C]?-\d{1,2}[a-cA-C]?\b"
    r"|\b[^\W\d_]+_?\d+\w*"
)


def leftover_digits(text, lang):
    return re.findall(r"\d+", ALLOWED.sub("", speak_numbers(text, lang)))


def catalog_sentences():
    for path in sorted(DEFAULT_ROOT.glob("*/*.toml")):
        stack = [tomllib.loads(path.read_text(encoding="utf-8"))]
        while stack:
            table = stack.pop()
            for key, value in table.items():
                if isinstance(value, dict):
                    stack.append(value)
                elif key == "variants":
                    yield from ((path.parent.name, variant) for variant in value)


def sample(name, spec, number):
    """A believable value for a placeholder, from its name and format."""
    if "corner" in name or name in ("first", "last", "left"):
        return ("6", "4b", "14-15")[number % 3]
    if name.endswith("time") or name in ("ideal_time", "cut"):
        return ("1:20.407", "0:58.214", "1:05.0")[number % 3]
    if name == "driver":
        return "Leclerc"
    if spec:
        return (0.4, 1.0, 12.345)[number % 3]
    if name.startswith("gap") or (name.endswith("_s") and name != "total_s"):
        return (0.4, 1.0, 12.3)[number % 3]
    return (1, 7, 12)[number % 3]


def test_no_catalog_sentence_sends_digits_to_the_voice():
    checked, bad = 0, []
    for lang, variant in catalog_sentences():
        for number in range(3):
            text = ""
            for literal, name, spec, _ in string.Formatter().parse(variant):
                text += literal
                if name:
                    value = sample(name, spec, number)
                    text += format(value, spec) if spec else str(value)
            checked += 1
            if leftover_digits(text, lang):
                bad.append((text, speak_numbers(text, lang)))
    assert checked > 600
    assert not bad


def test_recorded_radio_messages_send_no_digits_to_the_voice():
    """Local only: the sessions of this computer, never in the repository."""
    root = Path(os.environ.get("MURETTO_SESSIONS") or Path(__file__).parents[2] / "sessions")
    logs = list(root.glob("*/radio.jsonl"))
    if not logs:
        pytest.skip("no recorded sessions here")
    bad = []
    for log in logs:
        for line in log.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            text, lang = record.get("text", ""), record.get("lang", "it")
            if leftover_digits(text, lang):
                bad.append((text, speak_numbers(text, lang)))
    assert not bad


class Inner:
    def __init__(self):
        self.said = []

    def synthesize(self, text, lang):
        self.said.append(text)
        return AudioClip(b"\x00\x00", 22050)


def test_the_voice_and_its_cache_only_see_the_spoken_text():
    inner = Inner()
    speech = SpokenSpeech(CachedSpeech(inner))
    speech.prewarm([("Giro in 1:20.407.", "it")])
    speech.synthesize("Giro in 1:20.407.", "it")
    speech.synthesize("Giro in uno e venti, quattro zero sette.", "it")
    assert inner.said == ["Giro in uno e venti, quattro zero sette."]


def test_build_speech_writes_the_numbers_out(monkeypatch):
    class System(Inner):
        rate = 1.0

        def voice_for(self, lang):
            return "fake"

    system = System()
    monkeypatch.setattr("muretto.radio.speech.system_voice", lambda voices: system)
    _, speech = build_speech(RadioConfig(radio_effect=False), "it")
    speech.synthesize("Sei a 0.3 da Albon.", "it")
    assert system.said == ["Sei a tre decimi da Albon."]
