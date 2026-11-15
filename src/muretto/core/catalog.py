"""Phrase catalog: turns an event type plus data into a sentence.

Layout: one folder per language, any number of TOML files inside, so areas that
write phrases in parallel never touch the same file::

    catalog/it/strategy.toml
    catalog/it/system.toml
    catalog/en/...

Inside a file, the table name is the event type and ``variants`` lists the
sentences. Placeholders use Python format syntax and are filled from the data::

    [gap.ahead_closing]
    variants = [
        "Stai recuperando su {driver}, distacco {gap_s:.1f} secondi.",
        "{driver} è a {gap_s:.1f}. Continua così.",
    ]

Some data values are words the game uses in English (a compound, a wheel). A
``[terms.<name>]`` table translates them, in any file of the language::

    [terms.compound]
    soft = "morbide"
    medium = "medie"

The table is chosen by the name of the data key: ``compound`` uses
``terms.compound``, and so do ``new_compound`` or ``from_compound`` (the longest
``_``-separated ending that has a table). A value missing from its table is a
``CatalogError``: the sentence would otherwise speak English. Enum values are
looked up by their ``value``. A table name is unique across the files of a language.
"""

from __future__ import annotations

import random
import string
import tomllib
from collections.abc import Mapping
from enum import Enum
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path(__file__).resolve().parent.parent / "catalog"
REFERENCE_LANG = "it"


class CatalogError(Exception):
    """A phrase file is malformed, or a phrase cannot be rendered."""


class Catalog:
    def __init__(
        self,
        phrases: Mapping[str, Mapping[str, tuple[str, ...]]],
        rng: random.Random | None = None,
        terms: Mapping[str, Mapping[str, Mapping[str, str]]] | None = None,
    ) -> None:
        self._phrases = {lang: dict(types) for lang, types in phrases.items()}
        # lang -> table -> game value -> word
        self._terms = {
            lang: {table: dict(words) for table, words in tables.items()}
            for lang, tables in (terms or {}).items()
        }
        self._rng = rng or random.Random()
        self._last: dict[tuple[str, str], int] = {}

    @classmethod
    def load(cls, root: Path | str | None = None, rng: random.Random | None = None) -> Catalog:
        """Load every ``<root>/<lang>/*.toml``. The default root ships with the package."""
        root = Path(root) if root is not None else DEFAULT_ROOT
        phrases: dict[str, dict[str, tuple[str, ...]]] = {}
        terms: dict[str, dict[str, dict[str, str]]] = {}
        if root.is_dir():
            for folder in sorted(p for p in root.iterdir() if p.is_dir()):
                types: dict[str, tuple[str, ...]] = {}
                tables: dict[str, dict[str, str]] = {}
                origin: dict[str, Path] = {}
                for file in sorted(folder.glob("*.toml")):
                    file_types, file_terms = _read_file(file)
                    for event_type, variants in file_types.items():
                        if event_type in types:
                            raise CatalogError(
                                f"{file}: '{event_type}' is already defined in {origin[event_type]}"
                            )
                        types[event_type] = variants
                        origin[event_type] = file
                    for table, words in file_terms.items():
                        name = f"terms.{table}"
                        if name in origin:
                            raise CatalogError(
                                f"{file}: '{name}' is already defined in {origin[name]}"
                            )
                        tables[table] = words
                        origin[name] = file
                phrases[folder.name] = types
                terms[folder.name] = tables
        return cls(phrases, rng, terms)

    @property
    def languages(self) -> tuple[str, ...]:
        return tuple(sorted(self._phrases))

    def types(self, lang: str) -> frozenset[str]:
        return frozenset(self._phrases.get(lang, {}))

    def terms(self, lang: str, table: str) -> Mapping[str, str]:
        """The words of ``[terms.<table>]`` in ``lang``, empty if there is no such table."""
        return dict(self._terms.get(lang, {}).get(table, {}))

    def render(self, event_type: str, data: Mapping[str, Any] | None, lang: str) -> str:
        """Pick a variant (not the one used last time) and fill in the data."""
        try:
            variants = self._phrases[lang][event_type]
        except KeyError:
            raise CatalogError(f"no phrase for '{event_type}' in language '{lang}'") from None
        last = self._last.get((lang, event_type))
        choices = [i for i in range(len(variants)) if i != last] or [0]
        index = self._rng.choice(choices)
        self._last[(lang, event_type)] = index
        values = {key: self._translate(event_type, lang, key, v) for key, v in (data or {}).items()}
        try:
            return variants[index].format_map(values)
        except KeyError as exc:
            raise CatalogError(
                f"phrase '{event_type}' ({lang}) needs {exc.args[0]!r}, missing from the data"
            ) from None
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            raise CatalogError(f"phrase '{event_type}' ({lang}) cannot be rendered: {exc}") from exc

    def _translate(self, event_type: str, lang: str, key: str, value: Any) -> Any:
        tables = self._terms.get(lang, {})
        parts = key.split("_")
        for start in range(len(parts)):
            table = "_".join(parts[start:])
            if table in tables:
                word = value.value if isinstance(value, Enum) else value
                try:
                    return tables[table][str(word)]
                except KeyError:
                    raise CatalogError(
                        f"phrase '{event_type}' ({lang}): no word for {key}={word!r} "
                        f"in [terms.{table}]"
                    ) from None
        return value

    def placeholders(self, event_type: str, lang: str) -> frozenset[str]:
        """Every data key used by any variant of the phrase."""
        return frozenset(
            name
            for variant in self._phrases.get(lang, {}).get(event_type, ())
            for name in _placeholders(variant)
        )

    def check_languages(
        self, languages: tuple[str, ...] = ("it", "en"), reference: str = REFERENCE_LANG
    ) -> list[str]:
        """Problems that make the catalog inconsistent. An empty list means all good.

        Every type of the reference language must exist in the others, and no other
        language may use a placeholder the reference does not provide. The same goes
        for the ``terms`` tables and their words.
        """
        problems: list[str] = []
        for lang in languages:
            if lang not in self._phrases:
                problems.append(f"language '{lang}' has no phrases")
        for lang in languages:
            if lang == reference or lang not in self._phrases:
                continue
            for event_type in sorted(self.types(reference) - self.types(lang)):
                problems.append(f"'{event_type}' is missing in '{lang}'")
            for event_type in sorted(self.types(lang) - self.types(reference)):
                problems.append(f"'{event_type}' is in '{lang}' but not in '{reference}'")
            for event_type in sorted(self.types(lang) & self.types(reference)):
                extra = self.placeholders(event_type, lang) - self.placeholders(
                    event_type, reference
                )
                if extra:
                    problems.append(
                        f"'{event_type}' in '{lang}' uses {sorted(extra)}, unknown to '{reference}'"
                    )
            problems.extend(self._check_terms(lang, reference))
        return problems

    def _check_terms(self, lang: str, reference: str) -> list[str]:
        problems: list[str] = []
        ours, theirs = self._terms.get(reference, {}), self._terms.get(lang, {})
        for table in sorted(set(ours) | set(theirs)):
            if table not in theirs:
                problems.append(f"'terms.{table}' is missing in '{lang}'")
            elif table not in ours:
                problems.append(f"'terms.{table}' is in '{lang}' but not in '{reference}'")
            else:
                for word in sorted(set(ours[table]) - set(theirs[table])):
                    problems.append(f"'terms.{table}.{word}' is missing in '{lang}'")
                for word in sorted(set(theirs[table]) - set(ours[table])):
                    problems.append(
                        f"'terms.{table}.{word}' is in '{lang}' but not in '{reference}'"
                    )
        return problems


def _read_file(file: Path) -> tuple[dict[str, tuple[str, ...]], dict[str, dict[str, str]]]:
    """The phrases and the ``terms`` tables of one file."""
    try:
        with file.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise CatalogError(f"{file}: not valid TOML: {exc}") from exc
    terms = _read_terms(file, data.pop("terms", {}))
    found: dict[str, tuple[str, ...]] = {}
    _flatten(file, "", data, found)
    return found, terms


def _read_terms(file: Path, node: Any) -> dict[str, dict[str, str]]:
    if not isinstance(node, Mapping):
        raise CatalogError(f"{file}: 'terms' must be a table of tables")
    tables: dict[str, dict[str, str]] = {}
    for table, words in node.items():
        if not isinstance(words, Mapping) or not words:
            raise CatalogError(f"{file}: 'terms.{table}' must be a non-empty table of words")
        for word, text in words.items():
            if not isinstance(text, str) or not text.strip():
                raise CatalogError(f"{file}: 'terms.{table}.{word}' must be a non-empty string")
        tables[table] = dict(words)
    return tables


def _flatten(file: Path, prefix: str, node: Mapping[str, Any], found: dict) -> None:
    """``[tyre.wear_high]`` arrives as nested tables: walk down to each ``variants``."""
    if "variants" in node:
        variants = node["variants"]
        if (
            not isinstance(variants, list)
            or not variants
            or not all(isinstance(v, str) and v.strip() for v in variants)
        ):
            raise CatalogError(f"{file}: '{prefix}' variants must be a non-empty list of strings")
        for variant in variants:
            try:
                _placeholders(variant)
            except ValueError as exc:
                raise CatalogError(f"{file}: '{prefix}' has a broken placeholder: {exc}") from exc
        extra = sorted(set(node) - {"variants"})
        if extra:
            raise CatalogError(f"{file}: '{prefix}' has unexpected key '{extra[0]}'")
        found[prefix] = tuple(variants)
        return
    for key, value in node.items():
        name = f"{prefix}.{key}" if prefix else key
        if not isinstance(value, Mapping):
            raise CatalogError(f"{file}: '{name}' must be a table with a 'variants' list")
        _flatten(file, name, value, found)


def _placeholders(text: str) -> set[str]:
    names: set[str] = set()
    for _, field_name, _, _ in string.Formatter().parse(text):
        if field_name:
            # "driver.name" or "laps[0]" read the "driver" / "laps" key.
            names.add(field_name.replace("[", ".").split(".")[0])
    return names
