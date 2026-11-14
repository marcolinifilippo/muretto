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
"""

from __future__ import annotations

import random
import string
import tomllib
from collections.abc import Mapping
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
    ) -> None:
        self._phrases = {lang: dict(types) for lang, types in phrases.items()}
        self._rng = rng or random.Random()
        self._last: dict[tuple[str, str], int] = {}

    @classmethod
    def load(cls, root: Path | str | None = None, rng: random.Random | None = None) -> Catalog:
        """Load every ``<root>/<lang>/*.toml``. The default root ships with the package."""
        root = Path(root) if root is not None else DEFAULT_ROOT
        phrases: dict[str, dict[str, tuple[str, ...]]] = {}
        if root.is_dir():
            for folder in sorted(p for p in root.iterdir() if p.is_dir()):
                types: dict[str, tuple[str, ...]] = {}
                origin: dict[str, Path] = {}
                for file in sorted(folder.glob("*.toml")):
                    for event_type, variants in _read_file(file).items():
                        if event_type in types:
                            raise CatalogError(
                                f"{file}: '{event_type}' is already defined in {origin[event_type]}"
                            )
                        types[event_type] = variants
                        origin[event_type] = file
                phrases[folder.name] = types
        return cls(phrases, rng)

    @property
    def languages(self) -> tuple[str, ...]:
        return tuple(sorted(self._phrases))

    def types(self, lang: str) -> frozenset[str]:
        return frozenset(self._phrases.get(lang, {}))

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
        try:
            return variants[index].format_map(data or {})
        except KeyError as exc:
            raise CatalogError(
                f"phrase '{event_type}' ({lang}) needs {exc.args[0]!r}, missing from the data"
            ) from None
        except (ValueError, TypeError, IndexError, AttributeError) as exc:
            raise CatalogError(f"phrase '{event_type}' ({lang}) cannot be rendered: {exc}") from exc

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
        language may use a placeholder the reference does not provide.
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
        return problems


def _read_file(file: Path) -> dict[str, tuple[str, ...]]:
    try:
        with file.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise CatalogError(f"{file}: not valid TOML: {exc}") from exc
    found: dict[str, tuple[str, ...]] = {}
    _flatten(file, "", data, found)
    return found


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
