"""Job-search agent: find → verify → tailor → track.

Usage:
    python main.py                # normal run
    python main.py --limit 5      # process at most 5 new jobs (good for a first test)
    python main.py --no-verify    # skip company-site verification
"""
from __future__ import annotations

import argparse
import sys

import yaml
from anthropic import Anthropic
from dotenv import load_dotenv

from sources import find_jobs
from tailor import load_resume, suggest_tweaks, write_tailoring_note
from tracker import open_tracker
from verifier import verify


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # show progress live when piped to tee or a log
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--limit", type=int, default=0, help="max new jobs to process this run")
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args()

    load_dotenv()
    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    client = Anthropic()  # reads ANTHROPIC_API_KEY
    resume = load_resume(cfg["resume_path"], cfg.get("google_credentials", "google-service-account.json"))
    tracker = open_tracker(cfg)
    seen = tracker.keys()

    print("Searching job boards…")
    jobs = [j for j in find_jobs(cfg) if j.key not in seen]
    if not jobs:
        print("No new postings matched your criteria.")
        return
    if args.limit:
        jobs = jobs[: args.limit]
    print(f"{len(jobs)} new postings to process.\n")

    added = 0
    for i, job in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] {job.title} — {job.company}")
        try:
            if not args.no_verify:
                verify(job, client, cfg)
                print(f"    {job.verified}" + (f" (posted {job.company_posted.date()})" if job.company_posted else ""))
            age = job.age_days()
            if age is not None and age > cfg.get("max_age_days", 999):
                print(f"    skipped: {age} days old on the company site")
                continue
            s = suggest_tweaks(job, resume, client, cfg)
            write_tailoring_note(job, s, cfg["tailoring_dir"])
            print(f"    fit {s.get('fit_score', '?')}/10")
            tracker.add(job, s)
            added += 1
        except PermissionError:
            sys.exit(f"\nCan't write {tracker.describe()} — close it in Excel and run again.")
        except Exception as e:  # keep going if one job fails
            print(f"    ! error: {e}")

    print(f"\nDone. Added {added} jobs to {tracker.describe()}; notes in {cfg['tailoring_dir']}/")


if __name__ == "__main__":
    main()
