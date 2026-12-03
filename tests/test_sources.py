import json
from pathlib import Path

import pytest
import requests

import sources
from sources import company_norm, find_jobs, load_postings_file, search_adzuna

REPO = Path(__file__).resolve().parent.parent
SAMPLE = REPO / "examples" / "sample_postings.jsonl"

BASE_CFG = {
    "searches": [{"query": "appsec", "location": "United States"}],
    "remote_only": True,
    "exclude_companies": [],
    "exclude_title_keywords": ["manager", "hybrid"],
    "max_age_days": 21,
}


def test_sample_postings_load():
    jobs = load_postings_file(str(SAMPLE))
    assert len(jobs) == 4
    assert all(j.source == "File" and j.title and j.company and j.description for j in jobs)


def test_postings_file_mode_calls_no_apis_and_applies_filters(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("network call in postings_file mode")
    monkeypatch.setattr(sources.requests, "get", boom)
    jobs = find_jobs({**BASE_CFG, "postings_file": str(SAMPLE)})
    titles = {j.title for j in jobs}
    assert "Security Engineering Manager, AppSec" not in titles  # title filter applied
    assert len(jobs) == 3


def test_postings_file_reports_bad_line(tmp_path):
    f = tmp_path / "p.jsonl"
    f.write_text('# comment\n\n{"title": "A", "company": "B"}\n{not json\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"p.jsonl:4"):
        load_postings_file(str(f))


def test_exclude_companies_uses_normalized_names(tmp_path):
    f = tmp_path / "p.jsonl"
    f.write_text(json.dumps({"title": "AppSec Engineer", "company": "Acme L.P.", "remote": True}) + "\n",
                 encoding="utf-8")
    assert find_jobs({**BASE_CFG, "postings_file": str(f), "exclude_companies": ["Acme LP"]}) == []
    assert company_norm("Acme, Inc.") == company_norm("acme") == "acme"


def test_adzuna_error_does_not_contain_key(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "my-app-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "my-secret-key")

    class Resp:
        ok, status_code = False, 401

    monkeypatch.setattr(sources.requests, "get", lambda *a, **kw: Resp())
    with pytest.raises(requests.HTTPError) as exc:
        search_adzuna("appsec", "United States", BASE_CFG)
    assert "my-secret-key" not in str(exc.value) and "my-app-id" not in str(exc.value)
    assert "401" in str(exc.value)
