from datetime import UTC, datetime, timedelta

import pytest
import requests

import verifier
from ats import is_ats_url
from evals.labels import PostingIn
from watchlist import country_wide, find_watched, max_age_days, outside_country, title_matches

UUID = "0b7d3e8e-1111-4a5b-9c2d-3e4f5a6b7c8d"
RECENT = (datetime.now(UTC) - timedelta(days=2)).isoformat()
CFG = {
    "searches": [{"query": "application security"}, {"query": "appsec"}],
    "remote_only": True,
    "exclude_companies": ["Excluded Co"],
    "exclude_title_keywords": ["manager"],
    "max_age_days": 21,
    "watch_companies": [{"name": "Acme", "provider": "greenhouse", "board": "acme"}],
}


def listing(*rows):
    return [{"id": str(i), "title": t, "url": f"https://acme.example/careers/{i}", "posted": RECENT, "location": loc}
            for i, t, loc in rows]


class Fetch:
    """Stands in for ats.fetch_posting: returns a posting built from the job id in the URL."""

    def __init__(self, postings):
        self.postings, self.urls = postings, []

    def __call__(self, url):
        self.urls.append(url)
        job_id = url.rstrip("/").rsplit("/", 1)[-1]
        if job_id not in self.postings:
            raise ValueError("not found")
        return "greenhouse", PostingIn(description="Own the SAST program.", **self.postings[job_id])


def test_title_keywords_default_to_search_queries_and_match_whole_words():
    rows = listing(("1", "Senior Application Security Engineer", "Remote - US"),
                   ("2", "AppSec Engineer", "Remote"),
                   ("3", "Account Executive", "Remote"),
                   ("4", "Snappsec Analyst", "Remote"))
    fetch = Fetch({"1": {"title": "Senior Application Security Engineer", "company": "acme", "location": "Remote - US",
                         "remote": True},
                   "2": {"title": "AppSec Engineer", "company": "acme", "location": "Remote", "remote": True}})
    jobs = find_watched(CFG, list_jobs=lambda p, b: rows, fetch=fetch)
    assert sorted(j.title for j in jobs) == ["AppSec Engineer", "Senior Application Security Engineer"]
    assert len(fetch.urls) == 2  # non-matching titles are never fetched
    assert title_matches("Staff AppSec Engineer", ["appsec"]) and not title_matches("Snappsec", ["appsec"])


def test_watch_title_keywords_override_the_queries():
    rows = listing(("1", "Product Security Engineer", "Remote"), ("2", "AppSec Engineer", "Remote"))
    fetch = Fetch({"1": {"title": "Product Security Engineer", "company": "acme", "location": "Remote",
                         "remote": True}})
    jobs = find_watched({**CFG, "watch_title_keywords": ["product security"]}, lambda p, b: rows, fetch)
    assert [j.title for j in jobs] == ["Product Security Engineer"]


def test_jobs_are_marked_verified_with_ats_urls_and_the_configured_name():
    rows = listing(("123", "AppSec Engineer", "Remote"))
    fetch = Fetch({"123": {"title": "AppSec Engineer", "company": "acme-board", "location": "Remote",
                           "remote": True, "salary": "$150K – $180K"}})
    (job,) = find_watched(CFG, lambda p, b: rows, fetch)
    assert fetch.urls == ["https://boards.greenhouse.io/acme/jobs/123"] and all(map(is_ats_url, fetch.urls))
    assert job.company == "Acme" and job.source == "Watchlist" and job.publisher == "Greenhouse"
    assert job.verified == "Verified" and job.company_url == "https://acme.example/careers/123"
    assert job.job_id == "greenhouse:acme:123" and job.salary == "$150K – $180K" and job.company_posted


@pytest.mark.parametrize("provider, job_id, url", [
    ("lever", UUID, f"https://jobs.lever.co/acme/{UUID}"),
    ("ashby", UUID, f"https://jobs.ashbyhq.com/acme/{UUID}"),
])
def test_lever_and_ashby_postings_are_fetched_by_their_ats_urls(provider, job_id, url):
    rows = listing((job_id, "AppSec Engineer", "Remote"))
    fetch = Fetch({job_id: {"title": "AppSec Engineer", "company": "acme", "location": "Remote", "remote": True}})
    cfg = {**CFG, "watch_companies": [{"provider": provider, "board": "acme"}]}
    (job,) = find_watched(cfg, lambda p, b: rows, fetch)
    assert fetch.urls == [url] and is_ats_url(url) and job.company == "acme"


def test_one_fetch_per_title_preferring_a_remote_location():
    rows = listing(("1", "AppSec Engineer", "San Francisco, CA"), ("2", "AppSec Engineer", "Remote - US"),
                   ("3", "AppSec Engineer", "New York, NY"))
    fetch = Fetch({"2": {"title": "AppSec Engineer", "company": "acme", "location": "Remote - US", "remote": True}})
    jobs = find_watched(CFG, lambda p, b: rows, fetch)
    assert fetch.urls == ["https://boards.greenhouse.io/acme/jobs/2"] and len(jobs) == 1


def test_remote_only_keeps_remote_and_country_wide_locations_but_drops_cities():
    rows = listing(("1", "AppSec Engineer I", "Remote"), ("2", "AppSec Engineer II", "United States"),
                   ("3", "AppSec Engineer III", "Austin, TX"))
    fetch = Fetch({"1": {"title": "AppSec Engineer I", "company": "acme", "location": "Remote", "remote": True},
                   "2": {"title": "AppSec Engineer II", "company": "acme", "location": "United States"},
                   "3": {"title": "AppSec Engineer III", "company": "acme", "location": "Austin, TX"}})
    jobs = {j.title: j for j in find_watched(CFG, lambda p, b: rows, fetch)}
    assert set(jobs) == {"AppSec Engineer I", "AppSec Engineer II"}
    assert jobs["AppSec Engineer II"].remote is False  # not claimed as remote; the posting text decides
    assert "only a country" in jobs["AppSec Engineer II"].verify_notes
    assert country_wide("United States") and country_wide("US") and not country_wide("Austin, TX")


def test_usual_filters_apply():
    rows = listing(("1", "AppSec Manager", "Remote"), ("2", "AppSec Engineer", "Remote"))
    fetch = Fetch({"1": {"title": "AppSec Manager", "company": "acme", "location": "Remote", "remote": True},
                   "2": {"title": "AppSec Engineer", "company": "acme", "location": "Remote", "remote": True}})
    cfg = {**CFG, "watch_companies": [{"name": "Excluded Co", "provider": "greenhouse", "board": "acme"},
                                      {"name": "Acme", "provider": "greenhouse", "board": "acme"}]}
    jobs = find_watched(cfg, lambda p, b: rows, fetch)
    assert [(j.company, j.title) for j in jobs] == [("Acme", "AppSec Engineer")]


def test_old_listings_are_skipped_before_fetching():
    old = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    rows = [{"id": "1", "title": "AppSec Engineer", "url": "", "posted": old, "location": "Remote"}]
    fetch = Fetch({})
    assert find_watched(CFG, lambda p, b: rows, fetch) == [] and fetch.urls == []


def test_bad_entries_empty_boards_and_fetch_errors_are_reported_and_skipped(capsys):
    rows = listing(("1", "AppSec Engineer", "Remote"), ("2", "AppSec Lead", "Remote"))
    fetch = Fetch({"2": {"title": "AppSec Lead", "company": "acme", "location": "Remote", "remote": True}})
    cfg = {**CFG, "watch_companies": [{"provider": "workday", "board": "acme"}, {"provider": "lever"}, None,
                                      {"name": "Empty", "provider": "ashby", "board": "empty"},
                                      {"name": "Acme", "provider": "greenhouse", "board": "acme"}]}
    jobs = find_watched(cfg, lambda p, b: [] if b == "empty" else rows, fetch)
    out = capsys.readouterr().out
    assert [j.title for j in jobs] == ["AppSec Lead"]
    assert out.count("entry skipped") == 3 and "Empty: no open jobs" in out and "couldn't fetch 'AppSec Engineer'" in out


def test_nothing_is_fetched_in_postings_file_mode_or_without_a_list():
    boom = lambda *a: pytest.fail("network call")
    assert find_watched({**CFG, "postings_file": "examples/sample_postings.jsonl"}, boom, boom) == []
    assert find_watched({**CFG, "watch_companies": []}, boom, boom) == []


def test_ats_listing_includes_job_ids(monkeypatch):
    class Resp:
        status_code = 200

        def json(self):
            return {"jobs": [{"id": 42, "title": "AppSec Engineer", "absolute_url": "https://x.example/42",
                              "first_published": RECENT, "location": {"name": "Remote"}}]}

    monkeypatch.setattr(verifier.requests, "get", lambda *a, **k: Resp())
    assert verifier._ats_jobs("greenhouse", "acme")[0]["id"] == "42"


def test_listing_request_errors_mean_an_empty_board(monkeypatch):
    def fail(*a, **k):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(verifier.requests, "get", fail)
    assert verifier._ats_jobs("lever", "acme") == []


def test_watched_jobs_can_have_their_own_age_limit():
    posted = (datetime.now(UTC) - timedelta(days=60)).isoformat()
    rows = [{"id": "1", "title": "AppSec Engineer", "url": "", "posted": posted, "location": "Remote"}]
    fetch = Fetch({"1": {"title": "AppSec Engineer", "company": "acme", "location": "Remote", "remote": True}})
    (job,) = find_watched({**CFG, "watch_max_age_days": 90}, lambda p, b: rows, fetch)
    assert max_age_days(job, {**CFG, "watch_max_age_days": 90}) == 90
    assert max_age_days(job, CFG) == 21  # unset: the usual limit
    job.source = "JSearch"
    assert max_age_days(job, {**CFG, "watch_max_age_days": 90}) == 21  # aggregator jobs keep the usual limit


def test_jobs_outside_the_us_are_dropped_before_fetching():
    rows = listing(("1", "AppSec Engineer I", "Remote - Mexico"), ("2", "AppSec Engineer II", "London, UK; Remote - UK"),
                   ("3", "AppSec Engineer III", "Remote - US: Select locations"), ("4", "AppSec Engineer IV", "US-CA-Dublin"),
                   ("5", "AppSec Engineer V", "Toronto; Remote - United States"))
    fetch = Fetch({k: {"title": f"AppSec Engineer {r}", "company": "acme", "location": loc, "remote": True}
                   for k, r, loc in [("3", "III", "Remote - US: Select locations"), ("4", "IV", "US-CA-Dublin"),
                                     ("5", "V", "Toronto; Remote - United States")]})
    jobs = find_watched({**CFG, "country": "us"}, lambda p, b: rows, fetch)
    assert sorted(j.title for j in jobs) == ["AppSec Engineer III", "AppSec Engineer IV", "AppSec Engineer V"]
    assert len(fetch.urls) == 3  # the foreign listings were never fetched
    assert outside_country("Remote - Costa Rica", "us") and not outside_country("Remote - Costa Rica", "de")
    assert not outside_country("San Francisco, CA", "us")


def test_listing_remote_flag_picks_the_remote_copy_of_a_multi_city_role():
    rows = [{"id": UUID, "title": "Staff Product Security Engineer", "url": "", "posted": RECENT, "location": "New York",
             "remote": False},
            {"id": UUID.replace("1111", "2222"), "title": "Staff Product Security Engineer", "url": "", "posted": RECENT,
             "location": "San Francisco", "remote": True}]
    fetch = Fetch({UUID.replace("1111", "2222"): {"title": "Staff Product Security Engineer", "company": "acme",
                                                  "location": "San Francisco", "remote": True}})
    cfg = {**CFG, "watch_companies": [{"provider": "ashby", "board": "acme"}],
           "watch_title_keywords": ["product security"]}
    (job,) = find_watched(cfg, lambda p, b: rows, fetch)
    assert fetch.urls == [f"https://jobs.ashbyhq.com/acme/{UUID.replace('1111', '2222')}"] and job.remote
