"""Job-board search.

Uses JSearch (RapidAPI), which pulls from Google for Jobs and so covers
LinkedIn, Indeed, Glassdoor, ZipRecruiter and company career pages through
one legitimate API, instead of scraping sites whose terms forbid it.
Adzuna is an optional second source with a free API.

For demos and tests, `postings_file` in the config points at a JSON Lines file
of postings that is used instead of the APIs (see examples/sample_postings.jsonl).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import requests

from cache import cached
from redact import redact


@dataclass
class Job:
    source: str
    job_id: str
    title: str
    company: str
    location: str
    remote: bool
    description: str
    board_url: str
    board_posted: datetime | None
    company_website: str | None = None
    salary: str = ""
    publisher: str = ""
    # filled in later
    verified: str = "Unverified"
    company_url: str = ""
    company_posted: datetime | None = None
    verify_notes: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Dedup key that survives the same job appearing on several boards."""
        norm = lambda s: " ".join("".join(c.lower() if c.isalnum() else " " for c in s).split())
        return f"{norm(self.company)}|{norm(self.title)}"

    def age_days(self) -> int | None:
        d = self.company_posted or self.board_posted
        if not d:
            return None
        return (datetime.now(UTC) - d).days


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, tz=UTC)
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)
    except (ValueError, OSError):
        return None


def search_jsearch(query: str, location: str, cfg: dict) -> list[Job]:
    key = os.environ.get("RAPIDAPI_KEY")
    if not key:
        return []
    params = {
        "query": f"{query} in {location}",
        "page": 1,
        "num_pages": max(1, cfg.get("max_results_per_query", 20) // 10),
        "date_posted": cfg.get("date_posted", "week"),
        "country": cfg.get("country", "us"),
    }
    if cfg.get("remote_only"):
        params["remote_jobs_only"] = "true"

    def fetch():
        r = requests.get(
            "https://jsearch.p.rapidapi.com/search-v2",
            headers={"X-RapidAPI-Key": key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"},
            params=params,
            timeout=30,
        )
        r.raise_for_status()
        return r.json()

    data = cached("search", {"api": "jsearch", **params}, fetch).get("data") or []  # key not in the cache key
    jobs = []
    for d in (data.get("jobs", []) if isinstance(data, dict) else data):  # v2 nests the list
        lo, hi = d.get("job_min_salary"), d.get("job_max_salary")
        salary = f"{lo:,.0f}–{hi:,.0f} {d.get('job_salary_period') or ''}".strip() if lo and hi else ""
        city_state = ", ".join(x for x in (d.get("job_city"), d.get("job_state")) if x)
        loc = city_state or d.get("job_location") or d.get("job_country", "")
        jobs.append(Job(
            source="JSearch",
            job_id=str(d.get("job_id")),
            title=d.get("job_title", ""),
            company=d.get("employer_name", ""),
            location=loc,
            remote=bool(d.get("job_is_remote")),
            description=d.get("job_description", "") or "",
            board_url=d.get("job_apply_link", "") or "",
            board_posted=_parse_dt(d.get("job_posted_at_datetime_utc")),
            company_website=d.get("employer_website"),
            salary=salary,
            publisher=d.get("job_publisher", "") or "",
        ))
    return jobs


def search_adzuna(query: str, location: str, cfg: dict) -> list[Job]:
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        return []
    days = {"today": 1, "3days": 3, "week": 7, "month": 30}.get(str(cfg.get("date_posted")), 30)
    public = {"what": query, "where": location, "results_per_page": cfg.get("max_results_per_query", 20),
              "max_days_old": days, "content-type": "application/json"}
    url = f"https://api.adzuna.com/v1/api/jobs/{cfg.get('country', 'us')}/search/1"

    def fetch():
        r = requests.get(url, params={"app_id": app_id, "app_key": app_key, **public}, timeout=30)
        if not r.ok:
            # Not raise_for_status(): its message includes the URL, and the URL carries app_key.
            raise requests.HTTPError(f"Adzuna returned HTTP {r.status_code}")
        return r.json()

    payload = cached("search", {"api": "adzuna", "url": url, **public}, fetch)  # credentials not in the key
    jobs = []
    for d in payload.get("results", []):
        lo, hi = d.get("salary_min"), d.get("salary_max")
        jobs.append(Job(
            source="Adzuna",
            job_id=str(d.get("id")),
            title=d.get("title", ""),
            company=(d.get("company") or {}).get("display_name", ""),
            location=(d.get("location") or {}).get("display_name", ""),
            remote="remote" in (d.get("title", "") + d.get("description", "")).lower(),
            description=d.get("description", "") or "",
            board_url=d.get("redirect_url", ""),
            board_posted=_parse_dt(d.get("created")),
            salary=f"{lo:,.0f}–{hi:,.0f}" if lo and hi else "",
            publisher="Adzuna",
        ))
    return jobs


def load_postings_file(path: str) -> list[Job]:
    """Read postings from a JSON Lines file, one object per line.

    Fields match Job: title, company, location, remote, description, board_url,
    board_posted (ISO date or null), company_website, salary. Blank lines and lines
    starting with # are skipped."""
    jobs = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValueError(f"{path}:{n}: not valid JSON ({e.msg})") from None
        jobs.append(Job(
            source="File",
            job_id=str(d.get("job_id") or n),
            title=d.get("title", ""),
            company=d.get("company", ""),
            location=d.get("location", ""),
            remote=bool(d.get("remote")),
            description=d.get("description", ""),
            board_url=d.get("board_url", ""),
            board_posted=_parse_dt(d.get("board_posted")),
            company_website=d.get("company_website"),
            salary=d.get("salary", ""),
            publisher=d.get("publisher", "") or Path(path).name,
        ))
    return jobs


def search(query: str, location: str, cfg: dict) -> list[Job]:
    """One query on every configured source, filtered and de-duplicated. With
    `postings_file` set, the file's postings are returned instead (the query is ignored)."""
    found: dict[str, Job] = {}
    if cfg.get("postings_file"):
        results = load_postings_file(cfg["postings_file"])
    else:
        results = []
        for fn in (search_jsearch, search_adzuna):
            try:
                results += fn(query, location, cfg)
            except requests.RequestException as e:
                print(f"  ! {fn.__name__} failed for '{query}': {redact(e)}")
    for job in results:
        if _passes_filters(job, cfg) and job.key not in found:
            found[job.key] = job
    return list(found.values())


def find_jobs(cfg: dict) -> list[Job]:
    """Run every configured search, filter, and dedupe. With `postings_file` set, read that
    file instead and call no APIs."""
    if cfg.get("postings_file"):
        return search("", "", cfg)
    found: dict[str, Job] = {}
    for s in cfg["searches"]:
        for job in search(s["query"], s.get("location", ""), cfg):
            found.setdefault(job.key, job)
    return list(found.values())


_SUFFIXES = {"lp", "llp", "llc", "inc", "ltd", "corp", "corporation", "co", "company", "plc"}


def company_norm(name: str) -> str:
    """'Acme L.P.', 'Acme LP' and 'Acme' all become 'acme'."""
    words = "".join(c.lower() if c.isalnum() or c.isspace() else (" " if c in ",&-/" else "")
                    for c in name).split()
    while words and words[-1] in _SUFFIXES:
        words.pop()
    return " ".join(words)


def _passes_filters(job: Job, cfg: dict) -> bool:
    if not job.title or not job.company:
        return False
    excluded = {company_norm(c) for c in cfg.get("exclude_companies", [])}
    if company_norm(job.company) in excluded:
        return False
    # Whole-word match, ignoring punctuation: "vp" catches "VP, Security" but not "MVP".
    words = lambda s: " " + " ".join("".join(c.lower() if c.isalnum() else " " for c in s).split()) + " "
    title = words(job.title)
    if any(words(k) in title for k in cfg.get("exclude_title_keywords", []) if k.strip()):
        return False
    if cfg.get("remote_only") and not job.remote:
        return False
    age = job.age_days()
    return age is None or age <= cfg.get("max_age_days", 999)
