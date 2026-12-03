"""Add a labeled posting (your own verdict) for the eval.

    python -m evals.add_label                         # asks for everything; paste the description
    python -m evals.add_label --url https://boards.greenhouse.io/acme/jobs/123
    python -m evals.add_label --url https://jobs.lever.co/acme/<id> --verdict skip --reason "Hybrid, 3 days"
    python -m evals.add_label --description-file posting.txt --title "AppSec Engineer" --company Acme
    python -m evals.add_label --list                  # show what's labeled so far

By default it writes to your private file, evals/labeled_postings.local.jsonl (gitignored).
--sample writes to the committed seeds instead (only for the fictional sample candidate).
Greenhouse, Lever and Ashby links are read through their official public job-board APIs.
Edit or delete entries by hand in the file: one JSON object per line.
"""
from __future__ import annotations

import argparse
import html
import re
import sys
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from evals.labels import MY_LABELS, SAMPLE_LABELS, VERDICTS, LabeledPosting, PostingIn, append_label, load_labels, next_id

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
    for source, rx in _PATTERNS:
        m = rx.match(url.strip())
        if not m:
            continue
        board, job_id = m.groups()
        if source == "greenhouse":
            r = get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}", timeout=20)
            r.raise_for_status()
            d = r.json()
            loc = (d.get("location") or {}).get("name", "")
            return source, PostingIn(title=d["title"], company=d.get("company_name") or board, location=loc,
                                     remote="remote" in loc.lower(), description=_text(d.get("content", "")),
                                     board_url=d.get("absolute_url") or url)
        if source == "lever":
            r = get(f"https://api.lever.co/v0/postings/{board}/{job_id}", timeout=20)
            r.raise_for_status()
            d = r.json()
            parts = [d.get("descriptionPlain", "")]
            parts += [f"{x.get('text', '')}:\n{_text(x.get('content', ''))}" for x in d.get("lists", [])]
            parts.append(d.get("additionalPlain", ""))
            cats = d.get("categories") or {}
            return source, PostingIn(title=d["text"], company=board, location=cats.get("location", ""),
                                     remote=d.get("workplaceType") == "remote",
                                     description="\n\n".join(p for p in parts if p).strip(),
                                     board_url=d.get("hostedUrl") or url)
        if source == "ashby":
            r = get(f"https://api.ashbyhq.com/posting-api/job-board/{board}",
                    params={"includeCompensation": "true"}, timeout=20)
            r.raise_for_status()
            d = next((j for j in r.json().get("jobs", []) if j.get("id") == job_id), None)
            if not d:
                raise ValueError("That job isn't on the company's Ashby board (it may have closed).")
            comp = (d.get("compensation") or {}).get("compensationTierSummary", "")
            return source, PostingIn(title=d["title"], company=board, location=d.get("location", ""),
                                     remote=bool(d.get("isRemote")) or d.get("workplaceType") == "Remote",
                                     description=d.get("descriptionPlain") or _text(d.get("descriptionHtml", "")),
                                     board_url=d.get("jobUrl") or url, salary=comp)
    raise ValueError("Only Greenhouse, Lever and Ashby job links can be fetched. "
                     "For other sites, save the description to a file and use --description-file.")


def _ask(prompt: str, default: str = "", choices: tuple[str, ...] = ()) -> str:
    hint = f" [{'/'.join(choices)}]" if choices else (f" [{default}]" if default else "")
    while True:
        ans = input(f"{prompt}{hint}: ").strip() or default
        if ans and (not choices or ans in choices):
            return ans
        if choices:
            print(f"  choose one of: {', '.join(choices)}")


def _ask_description() -> str:
    print("Paste the job description, then press Ctrl-D (Ctrl-Z then Enter on Windows):")
    return sys.stdin.read().strip()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url")
    ap.add_argument("--description-file")
    ap.add_argument("--title")
    ap.add_argument("--company")
    ap.add_argument("--location", default=None)
    ap.add_argument("--remote", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--verdict", choices=VERDICTS)
    ap.add_argument("--reason", help="one line: why you'd apply, stretch, or skip")
    ap.add_argument("--id")
    ap.add_argument("--sample", action="store_true", help="write to the committed seed file instead")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    path = SAMPLE_LABELS if args.sample else MY_LABELS
    if args.list:
        items = load_labels(path)
        for x in items:
            print(f"{x.id:34} {x.verdict:10} {x.posting.title[:40]:40} {x.posting.company[:24]:24} {x.reason[:60]}")
        print(f"{len(items)} labeled in {path.name}")
        return

    source = "manual"
    if args.url:
        source, posting = fetch_posting(args.url)
        print(f"Fetched from {source}: {posting.title} — {posting.company} ({posting.location or 'no location'})")
        updates = {k: v for k, v in (("title", args.title), ("company", args.company),
                                     ("location", args.location), ("remote", args.remote)) if v is not None}
        posting = posting.model_copy(update=updates)
    else:
        description = (Path(args.description_file).read_text(encoding="utf-8").strip()
                       if args.description_file else _ask_description())
        posting = PostingIn(
            title=args.title or _ask("Title"),
            company=args.company or _ask("Company"),
            location=args.location if args.location is not None else _ask("Location", "Remote, US"),
            remote=args.remote if args.remote is not None else _ask("Listed as remote?", "y", ("y", "n")) == "y",
            description=description)

    verdict = args.verdict or _ask("Your verdict", choices=VERDICTS)
    reason = args.reason or _ask("One-line reason")
    item = LabeledPosting(id=args.id or next_id(path, posting.company), added=date.today().isoformat(),
                          verdict=verdict, reason=reason, source=source, posting=posting)
    append_label(path, item)
    print(f"Added {item.id} ({verdict}) to {path.name}; {len(load_labels(path))} labeled.")


if __name__ == "__main__":
    main()
