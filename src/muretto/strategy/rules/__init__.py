"""The rules, one module per family (start and finish, gaps, tyres...).

Each family module declares ``SPECS`` (the event types it produces, see
``muretto.strategy.events``) and ``RULES``, and is listed in ``FAMILIES``.
"""

from __future__ import annotations

from types import ModuleType

from muretto.strategy.engine import Rule
from muretto.strategy.events import EventSpec
from muretto.strategy.rules import (
    fuel,
    gaps,
    pace,
    penalties,
    pits,
    race,
    safety,
    session,
    tyres,
    weather,
)

FAMILIES: tuple[ModuleType, ...] = (race, gaps, tyres, fuel, weather, safety, penalties, pits, pace,
                                     session)  # fmt: skip


def all_rules() -> tuple[Rule, ...]:
    return tuple(rule for family in FAMILIES for rule in family.RULES)


def all_specs() -> tuple[EventSpec, ...]:
    return tuple(spec for family in FAMILIES for spec in family.SPECS)
