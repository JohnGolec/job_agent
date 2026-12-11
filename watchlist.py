"""Watched companies: search a fixed list of companies' own job boards.

Greenhouse, Lever and Ashby publish each company's open jobs through public JSON APIs (the
same ones the verifier uses), so a company on one of them can be searched directly: one
cached request lists the board, titles are matched locally, and only matching postings are
fetched in full. This uses no job-board quota, and the jobs come pre-verified because they
are on the company's own board. Companies on Workday, iCIMS or custom careers sites have no
such API and stay aggregator-only.

Board names come from config; listing fields (ids, titles, URLs) come from the API and are
untrusted. A posting is fetched only through ats.fetch_posting, which accepts nothing but
the fixed ATS URL patterns, so a malformed id is refused rather than followed.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime

import requests

from ats import fetch_posting
from redact import redact
from sources import Job, _parse_dt, _passes_filters
from verifier import PROVIDERS, ats_jobs

_POSTING_URL = {
    "greenhouse": "https://boards.greenhouse.io/{board}/jobs/{id}",
    "lever": "https://jobs.lever.co/{board}/{id}",
    "ashby": "https://jobs.ashbyhq.com/{board}/{id}",
}
# A location that names only the country usually means "anywhere in it". Such jobs are kept
# even with remote_only; extraction then reads the posting's own remote policy, and hybrid or
# onsite roles are capped by the scoring dealbreakers.
_COUNTRY_WIDE = {"united states", "united states of america", "us", "usa", "u s", "north america",
                 "americas", "us remote", "remote us"}


def _words(s: str) -> str:
    return " " + " ".join("".join(c.lower() if c.isalnum() else " " for c in s).split()) + " "


def title_matches(title: str, keywords: list[str]) -> bool:
    """Whole-word phrase match, ignoring case and punctuation: 'appsec' matches
    'AppSec Engineer', 'security engineer' matches 'Senior Security Engineer, Cloud'."""
    t = _words(title)
    return any(_words(k) in t for k in keywords if k.strip())


def country_wide(location: str) -> bool:
    return _words(location).strip() in _COUNTRY_WIDE


# Remote roles abroad pass remote_only, and extraction would score them as remote, so with
# country "us" a watched job whose location names only places outside the US is dropped.
_ABROAD = re.compile(
    r"\b(canada|toronto|vancouver|montreal|mexico|costa rica|brazil|argentina|colombia|chile|"
    r"united kingdom|uk|england|scotland|london|ireland|france|paris|germany|berlin|munich|"
    r"netherlands|amsterdam|belgium|spain|madrid|barcelona|portugal|lisbon|italy|poland|warsaw|"
    r"krakow|croatia|finland|helsinki|sweden|stockholm|norway|denmark|copenhagen|switzerland|"
    r"zurich|austria|czech|prague|romania|israel|tel aviv|india|bangalore|bengaluru|hyderabad|"
    r"pune|singapore|japan|tokyo|korea|seoul|australia|sydney|melbourne|new zealand|china|"
    r"hong kong|taiwan|philippines|emea|apac|latam|europe)\b", re.I)
_US = re.compile(r"united states|\busa?\b|\bu\.s\.", re.I)


def outside_country(location: str, country: str | None) -> bool:
    """True when country is "us" and the location names only places outside the US."""
    if (country or "").lower() != "us" or not location:
        return False
    return bool(_ABROAD.search(location)) and not _US.search(location)


def _is_remote_hint(location: str) -> bool:
    return "remote" in location.lower() or country_wide(location)


def _listed_remote(p: dict) -> bool:
    """Remote per the listing: Ashby and Lever flag it, Greenhouse only says so in the location."""
    return bool(p.get("remote")) or _is_remote_hint(p.get("location", ""))


def max_age_days(job: Job, cfg: dict) -> int:
    """Age limit for a job. Company boards keep roles listed for months while they're open, so
    watched jobs can have their own limit (watch_max_age_days); it defaults to max_age_days."""
    limit = cfg.get("watch_max_age_days") if job.source == "Watchlist" else None
    return limit or cfg.get("max_age_days", 999)


def find_watched(cfg: dict, list_jobs=ats_jobs, fetch=fetch_posting) -> list[Job]:
    """Matching, filtered jobs from every board in `watch_companies`. With `postings_file`
    set, nothing is fetched (the sample run calls no APIs)."""
    entries = cfg.get("watch_companies") or []
    if cfg.get("postings_file") or not entries:
        return []
    keywords = cfg.get("watch_title_keywords") or [s["query"] for s in cfg.get("searches", [])]
    max_age = cfg.get("watch_max_age_days") or cfg.get("max_age_days", 999)
    found: dict[str, Job] = {}
    for entry in entries:
        provider, board = (entry or {}).get("provider"), (entry or {}).get("board")
        if provider not in PROVIDERS or not isinstance(board, str) or not board:
            print(f"  ! watch_companies entry skipped (needs provider {'/'.join(PROVIDERS)} and board): {entry}")
            continue
        name = entry.get("name") or ""
        listing = list_jobs(provider, board)
        if not listing:
            print(f"  ! {name or board}: no open jobs on {provider} board '{board}' (check the board name)")
            continue
        # Greenhouse lists one entry per location; fetch each title once, preferring a remote one.
        picked: dict[str, dict] = {}
        for p in listing:
            if not title_matches(p.get("title", ""), keywords):
                continue
            if outside_country(p.get("location", ""), cfg.get("country")):
                continue
            posted = _parse_dt(p.get("posted"))
            if posted and (datetime.now(UTC) - posted).days > max_age:  # skip before fetching
                continue
            t = _words(p["title"])
            if t not in picked or (_listed_remote(p) and not _listed_remote(picked[t])):
                picked[t] = p
        for p in picked.values():
            job = _to_job(provider, board, name, p, fetch)
            if job is None or outside_country(job.location, cfg.get("country")):
                continue
            wide = country_wide(job.location)
            if _passes_filters(job, {**cfg, "remote_only": cfg.get("remote_only") and not wide,
                                     "max_age_days": max_age}):
                found.setdefault(job.key, job)
    return list(found.values())


def _to_job(provider: str, board: str, name: str, p: dict, fetch) -> Job | None:
    url = _POSTING_URL[provider].format(board=board, id=p.get("id", ""))
    try:
        _, post = fetch(url)
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"  ! {name or board}: couldn't fetch '{p.get('title', '')}': {redact(e)}")
        return None
    posted = _parse_dt(p.get("posted"))
    listed = p.get("url") or ""
    link = listed if listed.startswith("https://") else url  # often the company's own careers page
    note = f"Listed on the company's own {provider.title()} board (watch list)."
    if not post.remote and country_wide(post.location):
        note += " The location names only a country; remote status comes from the posting text."
    return Job(
        source="Watchlist", job_id=f"{provider}:{board}:{p.get('id', '')}", title=post.title,
        company=name or post.company, location=post.location, remote=post.remote,
        description=post.description, board_url=link, board_posted=posted, salary=post.salary,
        publisher=provider.title(), verified="Verified", company_url=link, company_posted=posted,
        verify_notes=note,
    )
