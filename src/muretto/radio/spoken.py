"""Numbers written out in words, for the voices only.

Italian voices (Piper above all) read "1:20.407" or "0.4" badly, so every sentence
goes through :func:`speak_numbers` just before synthesis. Logs, ``radio.jsonl``,
reports and the panel keep the written text.

Deliberately left as digits: turn designations ("4b", "10B"), ranges of turns
("alla 14-15"), tyre compounds ("C3") and digits inside names ("Felix1907").
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from muretto.core.interfaces import AudioClip, TextToSpeech

from .speech import close_speech

_IT_UNITS = [
    "zero",
    "uno",
    "due",
    "tre",
    "quattro",
    "cinque",
    "sei",
    "sette",
    "otto",
    "nove",
    "dieci",
    "undici",
    "dodici",
    "tredici",
    "quattordici",
    "quindici",
    "sedici",
    "diciassette",
    "diciotto",
    "diciannove",
]
_IT_TENS = [
    "venti",
    "trenta",
    "quaranta",
    "cinquanta",
    "sessanta",
    "settanta",
    "ottanta",
    "novanta",
]
_EN_UNITS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_EN_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _italian(n: int) -> str:
    if n < 20:
        return _IT_UNITS[n]
    if n < 100:
        tens, unit = _IT_TENS[n // 10 - 2], n % 10
        if not unit:
            return tens
        if unit in (1, 8):
            tens = tens[:-1]
        return tens + ("tré" if unit == 3 else _IT_UNITS[unit])
    if n < 1000:
        head = ("" if n < 200 else _IT_UNITS[n // 100]) + "cento"
        rest = n % 100
        if not rest:
            return head
        tail = _italian(rest)
        if tail.startswith(("otto", "ottanta")):
            head = head[:-1]
        return head + ("tré" if tail == "tre" else tail)
    head = "mille" if n < 2000 else _italian(n // 1000) + "mila"
    return head + (_italian(n % 1000) if n % 1000 else "")


def _english(n: int) -> str:
    if n < 20:
        return _EN_UNITS[n]
    if n < 100:
        return _EN_TENS[n // 10 - 2] + (f"-{_EN_UNITS[n % 10]}" if n % 10 else "")
    if n < 1000:
        rest = f" {_english(n % 100)}" if n % 100 else ""
        return f"{_EN_UNITS[n // 100]} hundred{rest}"
    rest = f" {_english(n % 1000)}" if n % 1000 else ""
    return f"{_english(n // 1000)} thousand{rest}"


def _digits(digits: str, lang: str) -> str:
    """One word per digit; in English a zero after the point is "oh"."""
    if lang == "it":
        return " ".join(_IT_UNITS[int(d)] for d in digits)
    return " ".join("oh" if d == "0" else _EN_UNITS[int(d)] for d in digits)


def _integer(digits: str, lang: str) -> str:
    if len(digits) > 6 or (len(digits) > 1 and digits[0] == "0"):
        return _digits(digits, lang)
    return (_italian if lang == "it" else _english)(int(digits))


def _ordinal(n: int, lang: str, feminine: bool = False) -> str:
    if lang == "en":
        words = _english(n)
        cut = max(words.rfind(" "), words.rfind("-")) + 1
        head, last = words[:cut], words[cut:]
        irregular = {
            "one": "first", "two": "second", "three": "third", "five": "fifth",
            "eight": "eighth", "nine": "ninth", "twelve": "twelfth",
        }  # fmt: skip
        if last in irregular:
            return head + irregular[last]
        return head + (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    first = [
        "primo",
        "secondo",
        "terzo",
        "quarto",
        "quinto",
        "sesto",
        "settimo",
        "ottavo",
        "nono",
        "decimo",
    ]
    if 1 <= n <= 10:
        word = first[n - 1]
    else:
        word = _italian(n)
        if word.endswith("tré"):
            word = word[:-1] + "e"
        elif not word.endswith("sei"):
            word = word[:-1]
        word += "esimo"
    return word[:-1] + "a" if feminine else word


def _lap_time(minutes: int, seconds: int, fraction: str, lang: str) -> str:
    if lang == "it":
        head = _italian(seconds)
        if minutes:
            padded = head if seconds >= 10 else f"zero {head}"
            head = f"{_italian(minutes)} e {padded}"
        if not fraction:
            return head
        if len(fraction) == 1:
            return f"{head} e {_digits(fraction, lang)}"
        return f"{head}, {_digits(fraction, lang)}"
    head = _english(seconds)
    if minutes:
        if seconds < 10:
            head = f"oh {_digits(str(seconds), lang)}"
        head = f"{_english(minutes)} {head}"
    return f"{head} point {_digits(fraction, lang)}" if fraction else head


_SPACES = re.compile("[\u00a0\u2007\u2009\u202f]")
_HYPHENS = re.compile("[\u2010\u2011\u2212]|(?<=\\d)[\u2013\u2014](?=\\d)")
_POSITION = re.compile(r"(?<!\w)([PQ])\s?(\d{1,2})(?![\w]|[.,:]\d)")
_TIME = re.compile(r"(?<![\w:.,])(\d{1,2}):([0-5]\d)(?:[.,](\d{1,3}))?(?![\d:])(?:\s?s(?![\w']))?")
_RANGE = re.compile(r"(?<![\w.,])(\d{1,3})-(\d{1,3})(?![\w]|[.,]\d)")
# A range is a pair of turns when a word for turns (and maybe a list of turns) leads to it.
_TURNS_BEFORE = re.compile(
    r"(?:\b(?:curva|curve|chicane|alla|dalla|nella|sulla|la|le|turns?|corners?|into|at)\s+"
    r"(?:\d{1,2}[a-cA-C]?(?:-\d{1,2}[a-cA-C]?)?(?:\s*,\s*|\s+(?:e|and)\s+))*"
    r"|\b\d{1,2}[a-cA-C]\s*,\s*|\d-\d{1,2}[a-cA-C]?\s*,\s*)$",
    re.IGNORECASE,
)
_ORDINAL = re.compile(r"(?<![\w.,])(\d{1,3})(?:\s?([ªº°])(\s?C\b)?|(esim[aoie])\b|(st|nd|rd|th)\b)")
_NUMBER = re.compile(
    r"(?<![\w])(?<!\d[.,])(?P<sign>(?<![\d\-])[+\-](?=\d))?"
    r"(?P<int>\d+)(?:[.,](?P<dec>\d+))?(?P<attached>[^\W\d_]*)"
)
_SECONDS = r"secondi|secondo|seconds|second|s(?![\w'])"
_UNIT = re.compile(
    rf"\s*(?P<unit>{_SECONDS}|%|per cento\b|percent\b|MJ\b|megajoules?\b|min\b|giri\b|giro\b|"
    r"laps?\b|km\b|chilometri\b|kilometres?\b|metri\b|metres?\b|meters?\b|m\b|gradi\b|"
    r"degrees\b|kg\b|litri\b|volte\b|bar\b|psi\b)"
)
# Words that make a number with three decimals a lap or sector time.
_TIME_BEFORE = re.compile(
    r"\b(?:giro|giri|tempo|settore|migliore|riferimento|fantasma|girato|gira|taglio|"
    r"lap|time|sector|best|reference|ghost|cut)\b",
    re.IGNORECASE,
)
# "1 giri" is said "un giro": plural found in the text -> article and singular.
_ONE_IT = {
    "giri": "un giro", "giro": "un giro", "secondi": "un secondo", "secondo": "un secondo",
    "minuti": "un minuto", "minuto": "un minuto", "decimi": "un decimo",
    "decimo": "un decimo", "metri": "un metro", "metro": "un metro", "avvisi": "un avviso",
    "soste": "una sosta", "sosta": "una sosta", "curve": "una curva", "set": "un set",
}  # fmt: skip
_ONE_EN = {
    "laps": "lap", "seconds": "second", "minutes": "minute", "tenths": "tenth",
    "metres": "metre", "stops": "stop",
}  # fmt: skip
_FRACTIONS = {
    "it": {1: ("decimo", "decimi"), 2: ("centesimo", "centesimi"), 3: ("millesimo", "millesimi")},
    "en": {
        1: ("tenth", "tenths"),
        2: ("hundredth", "hundredths"),
        3: ("thousandth", "thousandths"),
    },
}


def _range(match: re.Match[str], lang: str, kept: list[str]) -> str:
    before = match.string[: match.start()]
    if _TURNS_BEFORE.search(before):
        kept.append(match[0])
        return chr(0xE000 + len(kept) - 1)
    low, high = _integer(match[1], lang), _integer(match[2], lang)
    if re.search(r"\b(?:tra|fra|between)\b(?:\s+\w+){0,2}\s+$", before, re.IGNORECASE):
        return f"{low} {'e' if lang == 'it' else 'and'} {high}"
    if re.search(r"\b(?:giri|giro|laps?)\s+$", before, re.IGNORECASE):
        return f"{low} {'a' if lang == 'it' else 'to'} {high}"
    return f"{low}, {high}" if lang == "it" else f"{low} to {high}"


def _ordinal_match(match: re.Match[str], lang: str) -> str:
    number = int(match[1])
    mark, celsius, suffix = match[2], match[3], match[4]
    if suffix:
        word = _ordinal(number, "it", suffix.endswith(("a", "e")))
        return word[:-1] + suffix[-1] if lang == "it" else match[0]
    if match[5]:
        return _ordinal(number, lang) if lang == "en" else match[0]
    degrees = "gradi" if lang == "it" else "degrees"
    after = match.string[match.end() :]
    if mark == "°" and (celsius or not re.match(r"\s*(?:posizione|posto|giro|tempo)\b", after)):
        return f"{_integer(match[1], lang)} {degrees}"
    feminine = mark == "ª" or bool(re.match(r"\s*posizione\b", after))
    return _ordinal(number, lang, feminine)


def _number(match: re.Match[str], lang: str) -> tuple[str, int]:
    """The words for one number, and where in the text they stop replacing."""
    text, end = match.string, match.end()
    whole, dec, attached = match["int"], match["dec"] or "", match["attached"]
    unit = ""
    if attached:
        if attached not in ("s", "m", "km", "min", "MJ"):
            return match[0], end  # "4b", "3D": a name or a turn, not a quantity
        unit = attached
    elif found := _UNIT.match(text, end):
        unit, end = found["unit"], found.end()
    sign = ""
    if match["sign"]:
        plus = match["sign"] == "+"
        sign = ("più " if plus else "meno ") if lang == "it" else ("plus " if plus else "minus ")

    # "1.449 metri" is a thousands separator, not a decimal.
    if unit in ("m", "metri", "metres", "meters") and len(dec) == 3 and 0 < int(whole) < 10:
        whole, dec = whole + dec, ""

    seconds = re.fullmatch(_SECONDS, unit) is not None
    value_is_one = int(whole) == 1 and not dec.strip("0")
    if (
        len(dec) == 3
        and int(whole) >= 15
        and (not unit or seconds)
        and _TIME_BEFORE.search(text[max(0, match.start() - 80) : match.start()])
    ):
        return sign + _lap_time(0, int(whole), dec, lang), end
    if dec and int(whole) == 0 and (seconds or not unit) and len(dec) <= 3:
        count = int(dec)
        if not count:
            return "zero", end
        singular, plural = _FRACTIONS[lang][len(dec)]
        if count == 1:
            one = "un" if lang == "it" else "one"
            return f"{sign}{one} {singular}", end
        return f"{sign}{_integer(str(count), lang)} {plural}", end

    words = _integer(whole, lang)
    if dec.strip("0"):
        if len(dec) > 1:
            dec = dec.rstrip("0") if len(dec.rstrip("0")) > 1 else dec[:2]
        if lang == "en":
            words += f" point {_digits(dec, lang)}"
        elif dec.startswith("0") or len(dec) > 3:
            words += f" virgola {_digits(dec, lang)}"
        else:
            words += f" virgola {_italian(int(dec))}"

    if not unit:
        following = re.match(r"\s+([^\W\d_]+)", text[end:])
        noun = following[1] if following else ""
        if value_is_one and lang == "it" and noun in _ONE_IT:
            return sign + _ONE_IT[noun], end + following.end()
        if value_is_one and lang == "en" and noun in _ONE_EN:
            return f"{sign}one {_ONE_EN[noun]}", end + following.end()
        return sign + words, end

    it = lang == "it"
    if unit == "s":
        unit = ("secondo" if it else "second") if value_is_one else ("secondi" if it else "seconds")
    elif unit == "min":
        unit = ("minuto" if it else "minute") if value_is_one else ("minuti" if it else "minutes")
    elif unit == "m":
        unit = ("metro" if it else "metre") if value_is_one else ("metri" if it else "metres")
    elif unit == "MJ":
        unit = "megajoule" if it or value_is_one else "megajoules"
    elif unit == "%":
        unit = "per cento" if it else "percent"
    if value_is_one:
        if it and unit in _ONE_IT:
            return sign + _ONE_IT[unit], end
        if it and unit == "megajoule":
            return f"{sign}un megajoule", end
        if not it:
            unit = _ONE_EN.get(unit, unit)
    return f"{sign}{words} {unit}", end


# "alla otto" is said "all'otto", "al ottantacinque" "all'ottantacinque".
_ELISION = re.compile(
    r"\b(al|alla|dal|dalla|del|della|nel|nella|il) (?=(?:otto|ottant\w+|undici)\b)", re.IGNORECASE
)


def _elide(match: re.Match[str]) -> str:
    stem = match[1].casefold()
    elided = {"il": "l'", "al": "all'", "alla": "all'", "dal": "dall'", "dalla": "dall'",
              "del": "dell'", "della": "dell'", "nel": "nell'", "nella": "nell'"}[stem]  # fmt: skip
    return elided.capitalize() if match[1][0].isupper() else elided


def speak_numbers(text: str, lang: str) -> str:
    """``text`` as it should be read aloud: the same sentence, numbers in words."""
    if lang not in ("it", "en"):
        return text
    text = _HYPHENS.sub("-", _SPACES.sub(" ", text)).replace(
        "≈", "circa " if lang == "it" else "about "
    )
    text = text.replace("circa  ", "circa ").replace("about  ", "about ")
    text = _POSITION.sub(lambda m: f"{m[1]} {_integer(m[2], lang)}", text)
    text = _TIME.sub(
        lambda m: _lap_time(int(m[1]), int(m[2]), m[3] or "", lang), text
    )  # fmt: skip
    kept: list[str] = []
    text = _RANGE.sub(lambda m: _range(m, lang, kept), text)
    text = _ORDINAL.sub(lambda m: _ordinal_match(m, lang), text)

    pieces, done = [], 0
    for match in _NUMBER.finditer(text):
        if match.start() < done:
            continue
        words, end = _number(match, lang)
        pieces += [text[done : match.start()], words]
        done = end
    text = "".join(pieces) + text[done:]

    text = re.sub(r"\s*%", " per cento" if lang == "it" else " percent", text)
    text = re.sub(r"\bMJ\b", "megajoule" if lang == "it" else "megajoules", text)
    if lang == "it":
        text = _ELISION.sub(_elide, text)
        text = re.sub(r"\b(un (?:decimo|centesimo|millesimo)) persi\b", r"\1 perso", text)
    for index, original in enumerate(kept):
        text = text.replace(chr(0xE000 + index), original)
    return text


class SpokenSpeech:
    """Writes the numbers out before ``inner`` sees the text, so a cache inside it
    holds the spoken form. Callers keep, log and show the text they passed in."""

    def __init__(self, inner: TextToSpeech) -> None:
        self._inner = inner

    def synthesize(self, text: str, lang: str) -> AudioClip:
        return self._inner.synthesize(speak_numbers(text, lang), lang)

    def prewarm(self, phrases: Sequence[tuple[str, str]]) -> None:
        for text, lang in phrases:
            self.synthesize(text, lang)

    def close(self) -> None:
        close_speech(self._inner)
