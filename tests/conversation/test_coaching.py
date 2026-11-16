from dataclasses import replace

import pytest

from muretto.conversation import coaching
from muretto.core.testing import sample_coach_summary


@pytest.mark.parametrize(
    "question",
    [
        "Dove sto sbagliando?",
        "dove perdo tempo",
        "Dove posso migliorare?",
        "where am I losing time",
    ],
)
def test_questions_about_the_losses(question):
    assert coaching.topic(question) == coaching.LOSSES_TOPIC


@pytest.mark.parametrize(
    "question", ["come faccio la curva 15?", "frenavo troppo presto?", "how is my braking"]
)
def test_other_questions_about_the_driving(question):
    assert coaching.topic(question) == coaching.DRIVING_TOPIC


@pytest.mark.parametrize(
    "question",
    ["chi ho davanti?", "quando mi fermo ai box?", "uscita dai box?", "come va la gara?"],
)
def test_race_questions_are_not_for_the_coach(question):
    assert coaching.topic(question) is None


def test_the_answer_names_the_corners_worth_saying():
    phrases = coaching.losses_answer(sample_coach_summary())
    assert phrases == [
        ("coach.answer_intro", {"reference": "ideal"}),
        ("coach.finding", {"corner": "15", "loss_s": 0.34, "cause": "brakes_early"}),
        ("coach.finding_time", {"corner": "7", "loss_s": 0.18}),
    ]


def test_without_a_lap_or_without_losses():
    assert coaching.losses_answer(None) == [("coach.answer_none", {})]
    clean = replace(sample_coach_summary(), findings=())
    assert coaching.losses_answer(clean) == [("coach.answer_clean", {"reference": "ideal"})]
