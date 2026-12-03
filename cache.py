"""A small on-disk cache for fetched postings (JSON API responses).

Used for job-board searches (JSearch, Adzuna), single ATS postings, and ATS board
listings, so re-running within a few hours doesn't spend API quota (JSearch's free plan
is 200 requests a month) or hit company ATS APIs again.

Entries live in .cache/<namespace>/<sha256>.json (gitignored) with the time they were
saved. The key is built only from the non-secret request parts (URL, query, location...):
API keys are never part of a key or written to disk. Disabled until configure() is called,
so tests and library use don't touch the disk.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

_state: dict[str, Any] = {"enabled": False, "root": Path(".cache"), "ttl_hours": {}, "hits": 0, "misses": 0}
DEFAULT_TTL_HOURS = {"search": 12, "posting": 24, "ats_board": 6}


def configure(cfg: dict, enabled: bool = True) -> None:
    c = cfg.get("cache") or {}
    _state.update(enabled=enabled and c.get("enabled", True), root=Path(c.get("dir", ".cache")),
                  ttl_hours={**DEFAULT_TTL_HOURS, **(c.get("ttl_hours") or {})}, hits=0, misses=0)


def disable() -> None:
    _state["enabled"] = False


def stats() -> dict[str, int]:
    return {"hits": _state["hits"], "misses": _state["misses"]}


def _path(namespace: str, key: dict) -> Path:
    digest = hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()[:32]
    return _state["root"] / namespace / f"{digest}.json"


def cached(namespace: str, key: dict, fetch: Callable[[], Any]) -> Any:
    """Return the cached value for (namespace, key) if fresh, else fetch(), store and return it.
    fetch() exceptions propagate and nothing is stored, so failures are retried next time."""
    if not _state["enabled"]:
        return fetch()
    path = _path(namespace, key)
    ttl = _state["ttl_hours"].get(namespace, 12) * 3600
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - entry["saved_at"] < ttl:
            _state["hits"] += 1
            return entry["value"]
    except (OSError, ValueError, KeyError):
        pass
    _state["misses"] += 1
    value = fetch()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"saved_at": time.time(), "key": key, "value": value}), encoding="utf-8")
    tmp.replace(path)
    return value
