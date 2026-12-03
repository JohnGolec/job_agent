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
import sys
from datetime import date
from pathlib import Path

from ats import fetch_posting
from evals.labels import (
    MY_LABELS,
    SAMPLE_LABELS,
    VERDICTS,
    LabeledPosting,
    PostingIn,
    append_label,
    load_labels,
    next_id,
)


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
    assert verdict in VERDICTS  # noqa: S101 (argparse choices / _ask enforce it; narrows the type)
    reason = args.reason or _ask("One-line reason")
    item = LabeledPosting(id=args.id or next_id(path, posting.company), added=date.today().isoformat(),
                          verdict=verdict, reason=reason, source=source, posting=posting)
    append_label(path, item)
    print(f"Added {item.id} ({verdict}) to {path.name}; {len(load_labels(path))} labeled.")


if __name__ == "__main__":
    main()
