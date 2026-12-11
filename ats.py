"""Read single job postings through the official public ATS APIs (Greenhouse, Lever, Ashby).

These are the companies' own job boards, published for programmatic access, so they are
preferred over scraping anything. Only these fixed API hosts are ever contacted; any other
URL is refused. Used by evals/add_label.py and the agent's fetch_posting tool.
"""
from __future__ import annotations

import html
import re

import requests
from bs4 import BeautifulSoup

from cache import cached
from evals.labels import PostingIn

_BOARD = r"([A-Za-z0-9][A-Za-z0-9._-]{0,79})"
_PATTERNS = [
    ("greenhouse", re.compile(rf"^https?://(?:boards|job-boards)\.greenhouse\.io/{_BOARD}/jobs/(\d+)")),
    ("lever", re.compile(rf"^https?://jobs\.lever\.co/{_BOARD}/([0-9a-fA-F-]{{36}})")),
    ("ashby", re.compile(rf"^https?://jobs\.ashbyhq\.com/{_BOARD}/([0-9a-fA-F-]{{36}})")),
]


def _text(html_or_text: str) -> str:
    soup = BeautifulSoup(html.unescape(html_or_text or ""), "html.parser")
    return "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())


def fetch_posting(url: str, get=requests.get) -> tuple[str, PostingIn]:
    """Return (source, posting) for a Greenhouse, Lever or Ashby job URL."""
    source, board, job_id = _match(url)
    if source == "greenhouse":
        d = cached("posting", {"api": source, "board": board, "id": job_id}, lambda: _json(
            get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}", timeout=20)))
        loc = (d.get("location") or {}).get("name", "")
        return source, PostingIn(title=d["title"], company=d.get("company_name") or board, location=loc,
                                 remote="remote" in loc.lower(), description=_text(d.get("content", "")),
                                 board_url=d.get("absolute_url") or url)
    if source == "lever":
        d = cached("posting", {"api": source, "board": board, "id": job_id}, lambda: _json(
            get(f"https://api.lever.co/v0/postings/{board}/{job_id}", timeout=20)))
        parts = [d.get("descriptionPlain", "")]
        parts += [f"{x.get('text', '')}:\n{_text(x.get('content', ''))}" for x in d.get("lists", [])]
        parts.append(d.get("additionalPlain", ""))
        cats = d.get("categories") or {}
        return source, PostingIn(title=d["text"], company=board, location=cats.get("location", ""),
                                 remote=d.get("workplaceType") == "remote",
                                 description="\n\n".join(p for p in parts if p).strip(),
                                 board_url=d.get("hostedUrl") or url)
    if source == "ashby":
        listing = cached("posting", {"api": source, "board": board}, lambda: _json(
            get(f"https://api.ashbyhq.com/posting-api/job-board/{board}",
                params={"includeCompensation": "true"}, timeout=20)))
        d = next((j for j in listing.get("jobs", []) if j.get("id") == job_id), None)
        if not d:
            raise ValueError("That job isn't on the company's Ashby board (it may have closed).")
        comp = (d.get("compensation") or {}).get("compensationTierSummary") or ""  # null when no pay listed
        return source, PostingIn(title=d["title"], company=board, location=d.get("location", ""),
                                 remote=bool(d.get("isRemote")) or d.get("workplaceType") == "Remote",
                                 description=d.get("descriptionPlain") or _text(d.get("descriptionHtml", "")),
                                 board_url=d.get("jobUrl") or url, salary=comp)
    raise AssertionError(f"unhandled source {source}")


def _match(url: str) -> tuple[str, str, str]:
    for source, rx in _PATTERNS:
        m = rx.match((url or "").strip())
        if m:
            return source, m.group(1), m.group(2)
    raise ValueError("Only Greenhouse, Lever and Ashby job links can be fetched. "
                     "For other sites, save the description to a file and use --description-file.")


def _json(r):
    r.raise_for_status()
    return r.json()


def is_ats_url(url: str) -> bool:
    return any(rx.match((url or "").strip()) for _, rx in _PATTERNS)
