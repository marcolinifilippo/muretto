from __future__ import annotations

import pytest

from muretto.conversation.radio_words import asked_commands


@pytest.mark.parametrize(
    ("question", "command"),
    [
        ("Puoi ripetere?", "repeat"),
        ("Silenzio per favore", "mute"),
        ("puoi parlare", "unmute"),
        ("parla di meno", "less"),
        ("solo l'essenziale", "less"),
        ("parla di più", "more"),
        ("talk less please", "less"),
    ],
)
def test_an_explicit_request_is_recognised(question, command):
    assert asked_commands(question) == {command}


@pytest.mark.parametrize(
    "question",
    [
        "Ficato di merda.",
        "Che cazzo di gara.",
        "Quanto perdo se mi fermo adesso?",
        "Le gomme calano meno di prima?",
        "Grazie.",
    ],
)
def test_anything_else_asks_for_no_radio_command(question):
    assert asked_commands(question) == frozenset()
