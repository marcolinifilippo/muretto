import random
from types import SimpleNamespace

import pytest

from muretto.core.catalog import Catalog
from muretto.radio.module import RadioModule, _tidy

BRAKES_EARLY = {
    "corner": "6",
    "brake_m": 12.0,
    "impact_kph": 8.0,
    "impact_at": "braking",
    "cost_s": 0.4,
    "through": "0",
}


def spoken(lang: str, event_type: str, data: dict) -> str:
    catalog = Catalog.load(rng=random.Random(1))
    module = SimpleNamespace(_catalog=catalog, _lang=lang)
    return _tidy(catalog.render(event_type, RadioModule._spoken(module, data), lang))


def test_the_short_form_goes_with_the_number():
    text = spoken("it", "coach.mistake.brakes_early", {**BRAKES_EARLY, "corner_shape": "left_2"})
    assert "6, la sinistra in seconda," in text
    assert ",," not in text


def test_in_english_too():
    text = spoken("en", "coach.mistake.brakes_early", {**BRAKES_EARLY, "corner_shape": "right_3"})
    assert "6, the right in third," in text


@pytest.mark.parametrize("event_type", ["coach.lap_loss", "coach.lap_loss_time"])
def test_every_phrase_of_the_coach_reads_well_with_it(event_type):
    data = {"corner": "6", "loss_s": 0.4, "corner_shape": "right_4"}
    if event_type == "coach.lap_loss":
        data["cause"] = "brakes_early"
    for _ in range(4):
        text = spoken("it", event_type, data)
        assert "6, la destra in quarta" in text
        assert ",," not in text and ",." not in text and ",:" not in text


def test_without_a_shape_the_phrase_is_what_it_was():
    text = spoken("it", "coach.mistake.brakes_early", BRAKES_EARLY)
    assert "6" in text and "sinistra" not in text and "destra" not in text


def test_the_catalog_is_complete_in_both_languages():
    catalog = Catalog.load()
    assert catalog.check_languages() == []
    for lang in ("it", "en"):
        words = catalog.terms(lang, "shape")
        assert len(words) == 16 and all(words.values())
