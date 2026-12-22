"""Whether the driver really asked for a radio command.

The model may call ``radio_control`` for any angry word, and a "talk less" nobody asked
for silences a whole race. So the tool is offered only when the question has one of these
words, and only for the command they mean.
"""

from __future__ import annotations

import re

from .textnorm import normalize

# Patterns on normalized text: lower case, no accents, no punctuation.
_PATTERNS = {
    "repeat": (
        r"\bripet|\bridi(mmi|llo)?\b|come hai detto|non ho (sentito|capito)|puoi ridire|"
        r"\brepeat\b|say (that|it) again|what did you say"
    ),
    "mute": (
        r"\bsilenzio\b|\bzitto\b|\btaci\b|non parlare|non (mi )?parlarmi|smettila di parlare|"
        r"smetti di parlare|\bmuto\b|\bmutati\b|\bmute\b|be quiet|shut up|radio off|stop talking"
    ),
    "unmute": (
        r"puoi parlare(?! (di )?(meno|piu))|parla pure|riattiva|torna a parlare|riprendi a parlare|"
        r"riaccendi|\bunmute\b|radio on|you can talk|talk again"
    ),
    "less": (
        r"(parla|parlare|parlami|chiacchiera|chiamami)\w* (di )?meno|"
        r"meno (messaggi|chiacchiere|parole|informazioni|avvisi|chiamate|roba)|"
        r"(solo|soltanto) (l essenziale|l indispensabile|le cose (importanti|critiche))|"
        r"talk less|less (talk|talking|messages|chatter|radio)|(only )?the essentials"
    ),
    "more": (
        r"(parla|parlare|parlami|chiacchiera|chiamami)\w* (di )?piu\b|"
        r"piu (messaggi|informazioni|avvisi|chiamate|dettagli)|raccontami tutto|"
        r"talk more|more (info|messages|updates|radio)|tell me everything"
    ),
}
_COMPILED = {command: re.compile(pattern) for command, pattern in _PATTERNS.items()}


def asked_commands(question: str) -> frozenset[str]:
    """The radio commands the words of ``question`` ask for; empty for anything else."""
    text = normalize(question)
    return frozenset(command for command, found in _COMPILED.items() if found.search(text))
