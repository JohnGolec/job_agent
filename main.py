"""Job-search agent: find → verify → tailor → track.

Usage:
    python main.py                # normal run
    python main.py --limit 5      # process at most 5 new jobs (good for a first test)
    python main.py --no-verify    # skip company-site verification
    python main.py --no-local     # ignore config.local.yaml (runs the committed sample setup)
"""
from __future__ import annotations

import argparse
import sys

from anthropic import Anthropic
from dotenv import load_dotenv

from extraction import extract_requirements
from facts import load_facts
from redact import redact
from settings import load_config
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
    ap.add_argument("--local", default="auto",
                    help="personal overlay config (default: config.local.yaml next to --config, if present)")
    ap.add_argument("--no-local", action="store_true", help="don't load the personal overlay")
    args = ap.parse_args()

    load_dotenv()
    cfg, used = load_config(args.config, None if args.no_local else args.local)
    print("Config: " + " + ".join(used))
    do_verify = cfg.get("verify", True) and not args.no_verify

    if not cfg.get("facts_path"):
        sys.exit("Set facts_path in your config (see examples/facts.yaml).")
    try:
        facts = load_facts(cfg["facts_path"])
    except (OSError, ValueError) as e:  # pydantic's ValidationError is a ValueError
        sys.exit(f"Can't use facts file {cfg['facts_path']}:\n{e}")
    if not facts.experience:
        sys.exit(f"{cfg['facts_path']} has no experience entries yet. Resume suggestions are only "
                 f"allowed when backed by facts, so fill it in first (see examples/facts.yaml).")

    client = Anthropic()  # reads ANTHROPIC_API_KEY
    resume = load_resume(cfg["resume_path"], cfg.get("google_credentials", "google-service-account.json"))
    tracker = open_tracker(cfg)
    seen = tracker.keys()

    print(f"Reading postings from {cfg['postings_file']}…" if cfg.get("postings_file") else "Searching job boards…")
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
            if do_verify:
                verify(job, client, cfg)
                print(f"    {job.verified}" + (f" (posted {job.company_posted.date()})" if job.company_posted else ""))
            age = job.age_days()
            if age is not None and age > cfg.get("max_age_days", 999):
                print(f"    skipped: {age} days old on the company site")
                continue
            reqs = extract_requirements(job, client, cfg)
            s = suggest_tweaks(job, resume, facts, reqs, client, cfg)
            write_tailoring_note(job, s, cfg["tailoring_dir"])
            print(f"    fit {s.get('fit_score', '?')}/10; {len(s['tweaks'])} suggestions kept, "
                  f"{len(s['rejected'])} rejected by grounding check")
            if s["injection_signals"]:
                print(f"    ⚠ posting text addresses an AI tool: {'; '.join(s['injection_signals'])}")
            for r in s["rejected"]:
                print(f"    ✗ rejected {r.kind} #{r.index}: {r.reason}")
            tracker.add(job, s)
            added += 1
        except PermissionError:
            sys.exit(f"\nCan't write {tracker.describe()} — close it in Excel and run again.")
        except Exception as e:  # keep going if one job fails
            print(f"    ! error: {redact(e)}")

    print(f"\nDone. Added {added} jobs to {tracker.describe()}; notes in {cfg['tailoring_dir']}/")


if __name__ == "__main__":
    main()
