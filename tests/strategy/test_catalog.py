"""Every event type of the rules has its phrases, and the phrases fit the data."""

import tomllib

import pytest

from muretto.core.catalog import DEFAULT_ROOT, Catalog
from muretto.core.types import VisualCompound
from muretto.strategy.rules import all_specs

LANGUAGES = ("it", "en")
SPECS = all_specs()


def strategy_types(lang: str) -> set[str]:
    """The tables of the strategy phrase file (nested names joined with dots)."""
    with (DEFAULT_ROOT / lang / "strategy.toml").open("rb") as handle:
        data = tomllib.load(handle)
    data.pop("terms", None)  # words for the data values, not phrases
    found: set[str] = set()

    def walk(prefix: str, node: dict) -> None:
        for name, value in node.items():
            path = f"{prefix}{name}"
            if "variants" in value:
                found.add(path)
            else:
                walk(f"{path}.", value)

    walk("", data)
    return found


@pytest.mark.parametrize("lang", LANGUAGES)
def test_the_phrase_file_has_only_declared_types(lang):
    assert strategy_types(lang) <= {spec.type for spec in SPECS}


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.type)
def test_every_variant_renders_with_the_example_data(spec, lang):
    catalog = Catalog.load()
    assert spec.type in catalog.types(lang), f"no phrase for {spec.type} in {lang}"
    assert catalog.placeholders(spec.type, lang) <= set(spec.example)
    variants = len(strategy_variants(spec.type, lang))
    for _ in range(variants * 4):  # render() picks at random: go round them all
        assert catalog.render(spec.type, spec.example, lang).strip()


# Data keys whose values are game words, with every value they can take.
TERMS = {
    "compound": {compound.value for compound in VisualCompound},
    "wheel": {"front_left", "front_right", "rear_left", "rear_right"},
    "wing": {"front", "rear"},
    "stops": {"0", "1", "2"},
}


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("table", sorted(TERMS))
def test_every_game_word_has_its_term(table, lang):
    assert set(Catalog.load().terms(lang, table)) == TERMS[table]


@pytest.mark.parametrize("spec", SPECS, ids=lambda spec: spec.type)
def test_italian_phrases_have_more_than_one_variant(spec):
    assert len(strategy_variants(spec.type, "it")) >= 2


def strategy_variants(event_type: str, lang: str) -> list[str]:
    with (DEFAULT_ROOT / lang / "strategy.toml").open("rb") as handle:
        node = tomllib.load(handle)
    for part in event_type.split("."):
        node = node[part]
    return node["variants"]
