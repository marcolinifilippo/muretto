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
