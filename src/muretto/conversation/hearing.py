"""What was heard: the speech-to-text hint, name fixes and "does this make sense".

Whisper writes "Hers" for ERS and "Daniel Lala" for a surname it does not know. The
fixes here are deterministic and cheap: a hint with the drivers of the session and the
words of the sport (sent to Whisper as its prompt), a fuzzy match of the words of the
transcript against the drivers present, and a few rules to tell a usable question from
a cut-off sentence, a hallucination on silence or a plain "thanks".
"""

from __future__ import annotations

import array
import difflib
import math
import re

from muretto.core.interfaces import AudioClip
from muretto.core.types import RaceState

from .textnorm import normalize

# Words of the sport Whisper tends to get wrong, by language.
VOCABULARY = {
    "it": (
        "Ingegnere di pista, F1. ERS, DRS, safety car, virtual safety car, bandiera rossa, "
        "ala anteriore, ala posteriore, fondo, gomme morbide, medie, dure, intermedie, "
        "meteo, box, pit stop, distacco, settore, giro più veloce, strategia."
    ),
    "en": (
        "Race engineer, F1. ERS, DRS, safety car, virtual safety car, red flag, front wing, "
        "rear wing, floor, soft, medium, hard, intermediate tyres, weather, box, pit stop, "
        "gap, sector, fastest lap, strategy."
    ),
}

# Whisper phrases that come out of silence or noise.
HALLUCINATIONS = (
    "sottotitoli",
    "amara org",
    "iscriviti al canale",
    "grazie a tutti",
    "grazie per la visione",
    "thanks for watching",
    "subtitles by",
    "alla prossima",
)
# Said to be polite: not a question, no need for a reply.
THANKS = (
    "grazie",
    "grazie mille",
    "ok grazie",
    "okay grazie",
    "va bene grazie",
    "perfetto grazie",
    "grazie ingegnere",
    "grazie mille ingegnere",
    "ok",
    "okay",
    "ricevuto",
    "capito",
    "perfetto",
    "va bene",
    "thanks",
    "thank you",
)
# A sentence that ends on one of these was cut off.
DANGLING = frozenset(
    {
        "a",
        "ad",
        "al",
        "alla",
        "alle",
        "ai",
        "con",
        "da",
        "dal",
        "dei",
        "del",
        "della",
        "delle",
        "di",
        "e",
        "ed",
        "il",
        "la",
        "lo",
        "le",
        "i",
        "gli",
        "in",
        "ma",
        "o",
        "per",
        "se",
        "su",
        "tra",
        "fra",
        "che",
        "un",
        "una",
        "uno",
        "non",
        "mi",
        "ti",
        "ci",
        "e'",
        "ho",
        "ha",
        "hai",
        "and",
        "the",
        "of",
        "to",
    }
)
ONE_WORD_OK = frozenset(
    {
        "ripeti",
        "ripetere",
        "posizione",
        "distacco",
        "gomme",
        "gomma",
        "carburante",
        "benzina",
        "meteo",
        "pioggia",
        "danni",
        "strategia",
        "giri",
        "settori",
        "ers",
        "drs",
        "box",
        "stato",
        "repeat",
        "position",
        "gap",
        "tyres",
        "fuel",
        "weather",
        "damage",
    }
)

# Spoken acronyms and compound words Whisper splits or spells out.
FIXES: tuple[tuple[str, str], ...] = (
    (r"\b(?:hers?|ers|e\.?r\.?s\.?|erse)\b", "ERS"),
    (r"\b(?:d\.?r\.?s\.?|drss)\b", "DRS"),
    (r"\b(?:ass|aas|haz)\b", "Haas"),  # the team, as Whisper hears it
    (r"\bsafety (?:card|cart|carr|kar)\b", "safety car"),
    (r"\bvirtual safety (?:card|cart)\b", "virtual safety car"),
)

MIN_NAME_LEN = 4
NAME_CUTOFF = 0.83
# Everyday Italian (and sport) words that must never become a surname, however close:
# "capito" is not "Colapinto", "pieno" is not "Piastri".
COMMON_WORDS = frozenset(
    normalize(w)
    for w in ["capito", "capita", "capire", "pieno", "piena", "pieni", "piene", "prima", "primo", "prime", "primi", "pista", "piste", "passo", "passi", "pasta", "posto", "posti", "punto", "punti", "punta", "curva", "curve", "carico", "carica", "carlo", "carta", "casa", "caso", "causa", "chiaro", "chiara", "chiusa", "chiuso", "colpo", "colpa", "corsa", "corse", "corto", "corta", "cosa", "cose", "dietro", "davanti", "dentro", "fuori", "dopo", "adesso", "ancora", "allora", "avanti", "avere", "avuto", "bene", "bella", "bello", "buona", "buono", "caldo", "calda", "freddo", "fredda", "dammi", "dimmi", "dire", "dato", "dati", "dava", "dove", "dovrei", "dovuto", "fare", "fatto", "fatta", "forse", "forte", "frena", "frenata", "gara", "gare", "giro", "giri", "giusto", "grande", "grandi", "guida", "guido", "lento", "lenta", "lungo", "lunga", "livello", "macchina", "macchine", "media", "medie", "medio", "meglio", "meno", "mezzo", "mezza", "minuto", "minuti", "molto", "nella", "nello", "nelle", "nuovo", "nuova", "nuove", "ottimo", "ottima", "parte", "parti", "passa", "passato", "pensi", "pensa", "perso", "persa", "perde", "perdo", "piano", "piove", "pioggia", "poco", "poca", "pochi", "porta", "possibile", "posso", "potrei", "prendo", "presto", "prova", "provare", "quale", "quali", "quanto", "quanta", "quanti", "quante", "quando", "quindi", "rapido", "resta", "resto", "rimane", "rispetto", "sbaglio", "sbagliato", "scusa", "secondo", "seconda", "sempre", "sento", "sicuro", "solo", "sono", "stato", "stata", "stare", "strada", "stretto", "subito", "sulla", "sullo", "tanto", "tempo", "tenere", "torna", "tutto", "tutta", "tutti", "tutte", "ultimo", "ultima", "usare", "usura", "vedere", "vengo", "venire", "verso", "vicino", "vicina", "volta", "volte", "vorrei", "ottimo", "avanti", "indietro", "gomme", "gomma", "morbide", "morbida", "dure", "dura", "soft", "medium", "hard", "pitstop", "sosta", "soste", "strategia", "settore", "settori", "distacco", "carburante", "benzina", "danni", "danno", "ala", "ali", "fondo", "motore", "cambio", "freni", "freno", "batteria", "energia", "sorpasso", "sorpassi", "penalita", "incidente", "contatto", "ritiro", "ritirato", "vicino", "squadra", "compagno", "stato", "stati", "classifica", "posizione", "posizioni", "qualifica", "qualifiche"]
)


def session_names(state: RaceState | None) -> list[str]:
    """Surnames of the other drivers present, as the game writes them, in title case."""
    if state is None:
        return []
    names = []
    for car in state.cars:
        if car.is_player or not car.driver_name:
            continue
        name = car.driver_name.title() if car.driver_name.isupper() else car.driver_name
        if name not in names:
            names.append(name)
    return names


def hint(state: RaceState | None, lang: str) -> str:
    """The prompt for Whisper: the vocabulary and the drivers of the session."""
    base = VOCABULARY.get(lang, VOCABULARY["en"])
    names = session_names(state)
    teams = sorted({c.team for c in state.cars if c.team}) if state is not None else []
    if teams:
        base = f"{base} Squadre: {', '.join(teams)}."
    if not names:
        return base
    return f"{base} Piloti: {', '.join(names)}."


def fix_text(text: str, state: RaceState | None) -> str:
    """Spoken acronyms fixed, words close to a driver of the session written as the driver."""
    for pattern, replacement in FIXES:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    surnames = {normalize(n): n for n in session_names(state)}
    if not surnames:
        return text

    def fix_word(match: re.Match[str]) -> str:
        word = match.group(0)
        plain = normalize(word)
        if len(plain) < MIN_NAME_LEN or plain in surnames:
            return surnames.get(plain, word)
        if plain in COMMON_WORDS:
            return word
        # Same first letter: a real mishearing keeps it, an unrelated word rarely does.
        pool = [n for n in surnames if n[:1] == plain[:1]]
        close = difflib.get_close_matches(plain, pool, n=1, cutoff=NAME_CUTOFF)
        return surnames[close[0]] if close else word

    return re.sub(r"[^\W\d_]+", fix_word, text)


def is_noise(text: str) -> bool:
    """Empty, or a phrase Whisper makes up out of silence."""
    plain = normalize(text)
    return not plain or any(h in plain for h in HALLUCINATIONS)


def is_thanks(text: str) -> bool:
    """A polite closing that needs no answer."""
    return normalize(text) in THANKS


def makes_sense(text: str) -> bool:
    """False for a cut-off sentence or a single stray word: better to ask again."""
    stripped = text.strip()
    if stripped.endswith(("...", "…")) or stripped.endswith(","):
        return False
    words = normalize(text).split()
    if not words:
        return False
    if words[-1] in DANGLING:
        return False
    return not (len(words) == 1 and words[0] not in ONE_WORD_OK)


# --- recordings without a voice ------------------------------------------------

BLOCK_S = 0.02


def voice_seconds(clip: AudioClip, min_dbfs: float) -> float:
    """Seconds of the recording whose 20 ms blocks are louder than ``min_dbfs``."""
    if not clip.pcm or clip.channels != 1:
        return 0.0
    samples = array.array("h")
    samples.frombytes(clip.pcm[: len(clip.pcm) // 2 * 2])
    size = max(1, int(clip.sample_rate_hz * BLOCK_S))
    loud = 0
    for start in range(0, len(samples) - size + 1, size):
        block = samples[start : start + size]
        rms = math.sqrt(sum(v * v for v in block) / size)
        if rms > 0 and 20 * math.log10(rms / 32768) > min_dbfs:
            loud += 1
    return loud * BLOCK_S


def level_dbfs(clip: AudioClip) -> float | None:
    """Loudest 20 ms block of the recording in dBFS, for the log."""
    if not clip.pcm:
        return None
    samples = array.array("h")
    samples.frombytes(clip.pcm[: len(clip.pcm) // 2 * 2])
    size = max(1, int(clip.sample_rate_hz * BLOCK_S))
    best = 0.0
    for start in range(0, len(samples) - size + 1, size):
        block = samples[start : start + size]
        best = max(best, math.sqrt(sum(v * v for v in block) / size))
    return 20 * math.log10(best / 32768) if best > 0 else None
