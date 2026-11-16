"""Questions about the driving, answered from the coach (area 9) instead of the race.

The coach publishes a ``CoachSummary`` after each lap of the player. Two kinds of
question use it:
- "where am I losing time", "what am I doing wrong": answered here, without a
  model, with the corners that cost the most;
- any other question about the driving (a corner, the braking, the line, how to
  improve): the language model gets the coach's summary instead of the race brief.
"""

from __future__ import annotations

from muretto.core.types import CoachSummary

from .local import _has, normalize

# Asked for the losses: answered locally.
LOSSES = (
    "dove perdo", "dove sto perdendo", "dove sbaglio", "dove sto sbagliando", "dove ho sbagliato",
    "dove ho perso", "dove vado piano", "dove sono lento", "dove posso migliorare",
    "dove miglior", "cosa sbaglio", "cosa sto sbagliando", "dove lascio",
    "where am i losing", "where do i lose", "where did i lose", "what am i doing wrong",
    "where can i improve", "where am i slow",
)  # fmt: skip
# About the driving in general: for the model, with the coach's summary. Not
# "uscita" or "ingresso": "uscita dai box" is a question for the race engineer.
DRIVING = (
    "curva", "curve", "frenat", "frena", "staccata", "traiettori", "gas", "apice", "guida",
    "giro ideale", "riferimento",
    "corner", "turn ", "brake", "braking", "line", "throttle", "apex", "driving", "ideal lap",
)  # fmt: skip

LOSSES_TOPIC, DRIVING_TOPIC = "losses", "driving"
MIN_TOLD_S = 0.1  # corners losing less than this are not worth saying
MAX_TOLD = 3


def topic(question: str) -> str | None:
    """``losses``, ``driving``, or None for a question the coach has nothing to do with."""
    text = normalize(question)
    if _has(text, LOSSES):
        return LOSSES_TOPIC
    if _has(text, DRIVING):
        return DRIVING_TOPIC
    return None


def losses_answer(summary: CoachSummary | None) -> list[tuple[str, dict]]:
    """The phrases (catalog type, data) that answer "where am I losing time"."""
    if summary is None or summary.reference is None:
        return [("coach.answer_none", {})]
    told = [
        f
        for f in summary.findings
        if f.kind == "time" and f.loss_s is not None and f.loss_s >= MIN_TOLD_S
    ][:MAX_TOLD]
    if not told:
        return [("coach.answer_clean", {"reference": summary.reference})]
    phrases: list[tuple[str, dict]] = [("coach.answer_intro", {"reference": summary.reference})]
    for finding in told:
        data = {"corner": finding.corner, "loss_s": finding.loss_s}
        if finding.cause:
            phrases.append(("coach.finding", {**data, "cause": finding.cause}))
        else:
            phrases.append(("coach.finding_time", data))
    return phrases
