"""``docs/CONTRACTS.md`` lists the event types the rules produce: keep the two in step."""

import re
from pathlib import Path

from muretto.strategy.rules import all_specs

CONTRACTS = Path(__file__).parents[2] / "docs" / "CONTRACTS.md"
ROW = re.compile(r"^\| `([a-z_.]+)` \| ([A-Z]+) \| (.+) \|$")


def documented() -> dict[str, tuple[str, tuple[str, ...]]]:
    """type -> (priority, data keys), read from the rows of section 3."""
    text = CONTRACTS.read_text(encoding="utf-8")
    section = text.split("## 3. EngineerEvent", 1)[1].split("## 4.", 1)[0]
    rows = {}
    for line in section.splitlines():
        match = ROW.match(line)
        if match:
            kind, priority, keys = match.groups()
            assert kind not in rows, f"{kind} is listed twice"
            rows[kind] = (
                priority,
                () if keys == "nessuna" else tuple(re.findall(r"`(\w+)`", keys)),
            )
    return rows


def test_every_event_type_is_documented_with_its_priority_and_data_keys():
    expected = {
        spec.type: (spec.priority.name, tuple(sorted(spec.example))) for spec in all_specs()
    }
    rows = documented()
    assert sorted(set(expected) - set(rows)) == [], "missing from CONTRACTS.md section 3"
    assert sorted(set(rows) - set(expected)) == [], "listed in CONTRACTS.md but not produced"
    assert rows == expected
