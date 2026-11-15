"""The kinds of ``EngineerEvent`` the rules may produce.

Every event type is declared once, as an ``EventSpec``: its priority, how long it
stays worth saying, how long before the same thing may be said again, and an
example of its data. The example fixes the data keys: an event built with other
keys, or with a ``None`` value, is a bug and is refused. The tests render every
phrase of the catalog with the example, so phrases and data cannot drift apart.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from muretto.core.types import EngineerEvent, Priority, RaceState

ONCE = math.inf  # cooldown of an event said at most once per session


@dataclass(frozen=True, slots=True, kw_only=True)
class EventSpec:
    type: str  # also the key of the phrase in the catalog
    priority: Priority
    valid_for_s: float  # after this the message makes no sense any more
    cooldown_s: float  # the same dedupe key is not repeated within this time
    example: Mapping[str, Any] = field(default_factory=dict)  # every data key, with a sample

    def __post_init__(self) -> None:
        if self.valid_for_s <= 0:
            raise ValueError(f"{self.type}: valid_for_s must be positive")
        if self.cooldown_s < 0:
            raise ValueError(f"{self.type}: cooldown_s must be 0 or more")
        if any(value is None for value in self.example.values()):
            raise ValueError(f"{self.type}: the example must not contain None")
        object.__setattr__(self, "example", MappingProxyType(dict(self.example)))

    def make(
        self,
        state: RaceState,
        data: Mapping[str, Any] | None = None,
        *,
        key: str | None = None,
        priority: Priority | None = None,
        timestamp: float | None = None,
    ) -> EngineerEvent:
        """Build the event for ``state``.

        ``key`` tells apart events of the same type that are about different things
        (a car, a wheel): the dedupe key becomes ``type:key``. ``priority`` overrides
        the default when the same fact can be more or less urgent. ``timestamp``
        defaults to the state's, and is given for events caused by a game event.
        """
        values = dict(data or {})
        if set(values) != set(self.example):
            missing = sorted(set(self.example) - set(values))
            extra = sorted(set(values) - set(self.example))
            raise ValueError(f"{self.type}: data keys wrong (missing {missing}, extra {extra})")
        empty = sorted(name for name, value in values.items() if value is None)
        if empty:
            raise ValueError(f"{self.type}: data must not contain None ({', '.join(empty)})")
        return EngineerEvent(
            type=self.type,
            priority=self.priority if priority is None else priority,
            timestamp=state.timestamp if timestamp is None else timestamp,
            valid_for_s=self.valid_for_s,
            dedupe_key=self.type if key is None else f"{self.type}:{key}",
            data=MappingProxyType(values),
            lap=state.player.current_lap,
        )


def index_specs(specs: tuple[EventSpec, ...]) -> dict[str, EventSpec]:
    """Specs by type. Two specs with the same type are a bug."""
    found: dict[str, EventSpec] = {}
    for spec in specs:
        if spec.type in found:
            raise ValueError(f"event type '{spec.type}' is declared twice")
        found[spec.type] = spec
    return found
