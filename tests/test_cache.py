import json
from types import SimpleNamespace

import pytest

import cache
import sources


@pytest.fixture
def on(tmp_path):
    cache.configure({"cache": {"dir": str(tmp_path), "ttl_hours": {"search": 1}}})
    yield tmp_path
    cache.disable()


class counter:
    def __init__(self, value):
        self.value, self.n = value, 0

    def __call__(self):
        self.n += 1
        return self.value


def test_disabled_by_default_calls_through():
    f = counter({"a": 1})
    cache.cached("search", {"q": "x"}, f)
    cache.cached("search", {"q": "x"}, f)
    assert f.n == 2


def test_hit_miss_and_expiry(on, monkeypatch):
    f = counter({"a": 1})
    t = [1000.0]
    monkeypatch.setattr(cache.time, "time", lambda: t[0])
    assert cache.cached("search", {"q": "x"}, f) == {"a": 1}
    assert cache.cached("search", {"q": "x"}, f) == {"a": 1}
    assert f.n == 1 and cache.stats() == {"hits": 1, "misses": 1}
    cache.cached("search", {"q": "other"}, f)
    assert f.n == 2
    t[0] += 3601  # past the 1-hour TTL
    cache.cached("search", {"q": "x"}, f)
    assert f.n == 3


def test_failures_are_not_cached(on):
    def boom():
        raise RuntimeError("API down")
    with pytest.raises(RuntimeError):
        cache.cached("search", {"q": "x"}, boom)
    assert cache.cached("search", {"q": "x"}, lambda: [1]) == [1]


def test_corrupt_entry_is_refetched(on):
    cache.cached("posting", {"id": 1}, lambda: "old")
    for p in on.rglob("*.json"):
        p.write_text("{not json", encoding="utf-8")
    assert cache.cached("posting", {"id": 1}, lambda: "new") == "new"


def test_search_results_are_cached_without_api_keys(on, monkeypatch):
    monkeypatch.setenv("RAPIDAPI_KEY", "rapid-secret-123")
    monkeypatch.setenv("ADZUNA_APP_ID", "adz-id-456")
    monkeypatch.setenv("ADZUNA_APP_KEY", "adz-secret-789")
    calls = []

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append(url)
        body: dict = {"data": {"jobs": []}} if "jsearch" in url else {"results": []}
        return SimpleNamespace(ok=True, status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(sources.requests, "get", fake_get)
    cfg = {"date_posted": "week", "country": "us", "max_results_per_query": 20}
    for _ in range(3):
        sources.search_jsearch("appsec", "United States", cfg)
        sources.search_adzuna("appsec", "United States", cfg)
    assert len(calls) == 2  # one request per API; the rest came from the cache
    on_disk = " ".join(p.read_text(encoding="utf-8") for p in on.rglob("*.json"))
    assert json.loads(next(on.rglob("*.json")).read_text())["key"]
    for secret in ("rapid-secret-123", "adz-id-456", "adz-secret-789"):
        assert secret not in on_disk
