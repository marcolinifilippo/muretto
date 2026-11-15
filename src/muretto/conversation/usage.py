"""Daily count of language model requests and tokens, per provider.

Kept in a small JSON file so restarts during the day do not reset it. The day
is the local date. When the provider reports its limits in the answer headers
(Groq does), the latest values are kept too: they are the real limits of the
free plan, which change often.
"""

from __future__ import annotations

import datetime
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class UsageCounter:
    def __init__(
        self,
        path: Path | str | None,
        daily_limits: dict[str, int] | None = None,
        warn_at_pct: float = 80.0,
        today: Callable[[], datetime.date] = datetime.date.today,
        on_warning: Callable[[str, int, int], None] | None = None,
    ) -> None:
        self._path = Path(path) if path else None
        self._limits = {k: v for k, v in (daily_limits or {}).items() if v > 0}
        self._warn_at = warn_at_pct
        self._today = today
        self._on_warning = on_warning
        self._lock = threading.Lock()
        self._warned: set[str] = set()
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if self._path is None or not self._path.is_file():
            return {}
        try:
            data = json.loads(self._path.read_text("utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("llm usage file %s unreadable, starting from zero: %s", self._path, exc)
            return {}
        return data if isinstance(data, dict) else {}

    def _day(self) -> dict[str, Any]:
        key = self._today().isoformat()
        if self._data.get("date") != key:
            self._data = {"date": key, "providers": {}}
            self._warned.clear()
        return self._data["providers"]

    def record(
        self,
        provider: str,
        tokens: int,
        limit: int | None = None,
        remaining: int | None = None,
    ) -> None:
        with self._lock:
            entry = self._day().setdefault(provider, {"requests": 0, "tokens": 0})
            entry["requests"] += 1
            entry["tokens"] += max(0, tokens)
            if limit is not None:
                entry["reported_limit"] = limit
            if remaining is not None:
                entry["reported_remaining"] = remaining
            self._save()
            warning = self._check(provider, entry)
        if warning and self._on_warning:
            self._on_warning(*warning)

    def _check(self, provider: str, entry: dict[str, Any]) -> tuple[str, int, int] | None:
        limit = self._limits.get(provider) or entry.get("reported_limit")
        if not limit or provider in self._warned:
            return None
        used = entry["requests"]
        if "reported_remaining" in entry and entry.get("reported_limit") == limit:
            used = max(used, limit - entry["reported_remaining"])
        if used * 100 >= self._warn_at * limit:
            self._warned.add(provider)
            log.warning("llm %s: %d of %d requests used today", provider, used, limit)
            return provider, used, limit
        return None

    def today(self) -> dict[str, dict[str, int]]:
        with self._lock:
            return {name: dict(entry) for name, entry in self._day().items()}

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=1), "utf-8")
            tmp.replace(self._path)
        except OSError as exc:
            log.warning("llm usage file %s not written: %s", self._path, exc)
