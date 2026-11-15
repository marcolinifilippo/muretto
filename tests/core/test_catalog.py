import itertools
import random
from pathlib import Path

import pytest

from muretto.core.catalog import Catalog, CatalogError


def make_catalog(tmp_path: Path, files: dict[str, str]) -> Catalog:
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return Catalog.load(tmp_path, rng=random.Random(1))


GAP_IT = (
    "[gap.ahead_closing]\n"
    'variants = ["Sei a {gap_s:.1f} da {driver}.", "{driver} a {gap_s:.1f}."]\n'
)
GAP_EN = '[gap.ahead_closing]\nvariants = ["{gap_s:.1f} to {driver}."]\n'


def test_shipped_catalog_is_consistent():
    catalog = Catalog.load()
    assert catalog.check_languages() == []
    assert "Fil" in catalog.render("system.radio_check", {"driver": "Fil"}, "it")


def test_render_fills_placeholders(tmp_path):
    catalog = make_catalog(tmp_path, {"en/a.toml": GAP_EN})
    text = catalog.render("gap.ahead_closing", {"gap_s": 1.234, "driver": "Leclerc"}, "en")
    assert text == "1.2 to Leclerc."


def test_render_does_not_repeat_the_last_variant(tmp_path):
    catalog = make_catalog(tmp_path, {"it/a.toml": GAP_IT})
    data = {"gap_s": 1.0, "driver": "Leclerc"}
    spoken = [catalog.render("gap.ahead_closing", data, "it") for _ in range(20)]
    assert all(a != b for a, b in itertools.pairwise(spoken))


def test_missing_data_is_a_clear_error(tmp_path):
    catalog = make_catalog(tmp_path, {"en/a.toml": GAP_EN})
    with pytest.raises(CatalogError, match="needs 'driver'"):
        catalog.render("gap.ahead_closing", {"gap_s": 1.0}, "en")


def test_unknown_type_or_language(tmp_path):
    catalog = make_catalog(tmp_path, {"en/a.toml": GAP_EN})
    with pytest.raises(CatalogError, match="no phrase for 'nope'"):
        catalog.render("nope", {}, "en")
    with pytest.raises(CatalogError, match="language 'de'"):
        catalog.render("gap.ahead_closing", {}, "de")


def test_files_of_one_language_are_merged(tmp_path):
    catalog = make_catalog(
        tmp_path, {"it/a.toml": GAP_IT, "it/b.toml": '[pit.window_open]\nvariants = ["Box."]\n'}
    )
    assert catalog.types("it") == {"gap.ahead_closing", "pit.window_open"}


def test_duplicate_type_across_files_is_rejected(tmp_path):
    with pytest.raises(CatalogError, match="already defined"):
        make_catalog(tmp_path, {"it/a.toml": GAP_IT, "it/b.toml": GAP_IT})


@pytest.mark.parametrize(
    "text",
    [
        "[a.b]\nvariants = []\n",
        '[a.b]\nvariants = "x"\n',
        "[a]\nb = 1\n",
        '[a.b]\nvariants = ["{x"]\n',
    ],
)
def test_malformed_files_are_rejected(tmp_path, text):
    with pytest.raises(CatalogError):
        make_catalog(tmp_path, {"it/a.toml": text})


def test_check_languages_reports_gaps(tmp_path):
    catalog = make_catalog(
        tmp_path,
        {
            "it/a.toml": GAP_IT + '[pit.window_open]\nvariants = ["Box."]\n',
            "en/a.toml": '[gap.ahead_closing]\nvariants = ["{gap_s} to {name}."]\n'
            '[only.english]\nvariants = ["Hi."]\n',
        },
    )
    problems = "\n".join(catalog.check_languages())
    assert "'pit.window_open' is missing in 'en'" in problems
    assert "'only.english' is in 'en' but not in 'it'" in problems
    assert "uses ['name']" in problems


def test_check_languages_reports_a_missing_language(tmp_path):
    catalog = make_catalog(tmp_path, {"it/a.toml": GAP_IT})
    assert "language 'en' has no phrases" in catalog.check_languages()


TERMS_IT = (
    "[terms.compound]\n"
    'soft = "morbide"\n'
    'medium = "medie"\n'
    "[pit.box]\n"
    'variants = ["Box, montiamo le {compound}."]\n'
    "[pit.swap]\n"
    'variants = ["Dalle {from_compound} alle {to_compound}, giro {lap}."]\n'
)


def test_terms_translate_the_values_of_the_data(tmp_path):
    catalog = make_catalog(tmp_path, {"it/a.toml": TERMS_IT})
    assert catalog.render("pit.box", {"compound": "soft"}, "it") == "Box, montiamo le morbide."
    text = catalog.render(
        "pit.swap", {"from_compound": "soft", "to_compound": "medium", "lap": 3}, "it"
    )
    assert text == "Dalle morbide alle medie, giro 3."
    assert catalog.terms("it", "compound") == {"soft": "morbide", "medium": "medie"}
    assert catalog.terms("it", "nope") == {}
    assert catalog.types("it") == {"pit.box", "pit.swap"}


def test_terms_accept_enum_values(tmp_path):
    from muretto.core.types import VisualCompound

    catalog = make_catalog(tmp_path, {"it/a.toml": TERMS_IT})
    text = catalog.render("pit.box", {"compound": VisualCompound.MEDIUM}, "it")
    assert text == "Box, montiamo le medie."


def test_a_value_without_its_word_is_a_clear_error(tmp_path):
    catalog = make_catalog(tmp_path, {"it/a.toml": TERMS_IT})
    with pytest.raises(CatalogError, match=r"no word for compound='hard' in \[terms.compound\]"):
        catalog.render("pit.box", {"compound": "hard"}, "it")


def test_terms_may_live_in_another_file_but_only_once(tmp_path):
    catalog = make_catalog(
        tmp_path,
        {
            "it/a.toml": '[terms.wheel]\nfront_left = "anteriore sinistra"\n',
            "it/b.toml": '[tyre.check]\nvariants = ["Gomma {wheel} da controllare."]\n',
        },
    )
    text = catalog.render("tyre.check", {"wheel": "front_left"}, "it")
    assert text == "Gomma anteriore sinistra da controllare."
    with pytest.raises(CatalogError, match=r"'terms.wheel' is already defined"):
        make_catalog(
            tmp_path / "twice",
            {"it/a.toml": '[terms.wheel]\na = "x"\n', "it/b.toml": '[terms.wheel]\nb = "y"\n'},
        )


@pytest.mark.parametrize(
    "text",
    ['terms = "x"\n', "[terms.compound]\n", '[terms]\ncompound = "x"\n', "[terms.c]\nsoft = 1\n"],
)
def test_malformed_terms_are_rejected(tmp_path, text):
    with pytest.raises(CatalogError, match="terms"):
        make_catalog(tmp_path, {"it/a.toml": text})


def test_check_languages_reports_missing_terms(tmp_path):
    catalog = make_catalog(
        tmp_path,
        {
            "it/a.toml": '[terms.compound]\nsoft = "morbide"\nhard = "dure"\n'
            '[terms.wheel]\nfront_left = "anteriore sinistra"\n',
            "en/a.toml": '[terms.compound]\nsoft = "softs"\nwet = "full wets"\n'
            '[terms.flag]\nblue = "blue flag"\n',
        },
    )
    problems = catalog.check_languages()
    assert "'terms.compound.hard' is missing in 'en'" in problems
    assert "'terms.compound.wet' is in 'en' but not in 'it'" in problems
    assert "'terms.wheel' is missing in 'en'" in problems
    assert "'terms.flag' is in 'en' but not in 'it'" in problems
