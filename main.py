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
from pydantic import ValidationError

import cache
from budget import BudgetedClient, TokenBudget, log_usage
from extraction import extract_requirements
from facts import load_usable_facts
from redact import redact
from scoring import score_fit
from settings import load_config
from sources import find_jobs
from tailor import load_resume, tailor_or_skip, write_tailoring_note
from tracker import open_tracker
from verifier import verify
from watchlist import find_watched, max_age_days


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]  # show progress live when piped to tee or a log
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--limit", type=int, default=0, help="max new jobs to process this run")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--local", default="auto",
                    help="personal overlay config (default: config.local.yaml next to --config, if present)")
    ap.add_argument("--no-local", action="store_true", help="don't load the personal overlay")
    ap.add_argument("--no-cache", action="store_true", help="don't use or update the posting cache (.cache/)")
    ap.add_argument("--agent", action="store_true",
                    help="let Claude orchestrate the run with tools (see agent.py); --limit caps saved jobs")
    args = ap.parse_args()

    load_dotenv()
    cfg, used = load_config(args.config, None if args.no_local else args.local)
    print("Config: " + " + ".join(used))
    do_verify = cfg.get("verify", True) and not args.no_verify

    if not cfg.get("facts_path"):
        sys.exit("Set facts_path in your config (see examples/facts.yaml).")
    facts = load_usable_facts(cfg["facts_path"])

    cache.configure(cfg, enabled=not args.no_cache)
    # Every Claude call goes through this wrapper, which counts tokens for the cost summary
    # (and, in agent mode, enforces the token budget).
    client = BudgetedClient(Anthropic(), TokenBudget(None))  # Anthropic() reads ANTHROPIC_API_KEY
    pricing = cfg.get("pricing", {})
    resume = load_resume(cfg["resume_path"], cfg.get("google_credentials", "google-service-account.json"))
    tracker = open_tracker(cfg)
    seen = tracker.keys()

    if args.agent:
        run_agent(cfg, client, facts, resume, tracker, args.limit, do_verify)
        return

    print(f"Reading postings from {cfg['postings_file']}…" if cfg.get("postings_file") else "Searching job boards…")
    # Watched companies' own boards first: when the same job also comes from an aggregator,
    # the pre-verified copy with the full description wins the dedup.
    if cfg.get("watch_companies") and not cfg.get("postings_file"):
        print(f"Checking {len(cfg['watch_companies'])} watched company boards…")
    found: dict = {}
    for j in find_watched(cfg) + find_jobs(cfg):
        found.setdefault(j.key, j)
    jobs = [j for j in found.values() if j.key not in seen]
    if not jobs:
        print("No new postings matched your criteria.")
        log_usage(cfg.get("usage_log"), {"mode": "pipeline", "jobs_added": 0, **client.budget.record(pricing),
                                         "cache": cache.stats()})
        return
    if args.limit:
        jobs = jobs[: args.limit]
    print(f"{len(jobs)} new postings to process.\n")

    added = 0
    for i, job in enumerate(jobs, 1):
        print(f"[{i}/{len(jobs)}] {job.title} — {job.company}")
        before = (client.budget.used, client.budget.cost(pricing))
        try:
            if do_verify and job.source != "Watchlist":  # watch-list jobs come from the company's own board
                verify(job, client, cfg)
            if do_verify or job.source == "Watchlist":
                print(f"    {job.verified}" + (f" (posted {job.company_posted.date()})" if job.company_posted else ""))
            age = job.age_days()
            if age is not None and age > max_age_days(job, cfg):
                print(f"    skipped: {age} days old on the company site")
                continue
            reqs = extract_requirements(job, client, cfg)
            result = score_fit(reqs, facts, cfg.get("scoring"))
            s = tailor_or_skip(job, resume, facts, reqs, result, client, cfg)
            write_tailoring_note(job, s, cfg["tailoring_dir"])
            print(f"    fit {result.score}/10 ({result.verdict}); " + (
                "not tailored" if s.get("tailoring_skipped") else
                f"{len(s['tweaks'])} suggestions kept, {len(s['rejected'])} rejected by grounding check"))
            if s["injection_signals"]:
                print(f"    ⚠ posting text addresses an AI tool: {'; '.join(s['injection_signals'])}")
            for r in s["rejected"]:
                print(f"    ✗ rejected {r.kind} #{r.index}: {r.reason}")
            tracker.add(job, s)
            added += 1
            spent = client.budget.cost(pricing)
            print(f"    ({client.budget.used - before[0]:,} tokens"
                  + (f", ~${spent - before[1]:.3f})" if spent is not None and before[1] is not None else ")"))
        except PermissionError:
            sys.exit(f"\nCan't write {tracker.describe()} — close it in Excel and run again.")
        except ValidationError as e:  # model output outside a schema: say which fields, on one line
            fields = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()[:3])
            print(f"    ! {e.title} rejected ({e.error_count()} field(s) outside the schema): {redact(fields)}")
        except Exception as e:  # keep going if one job fails
            print(f"    ! error: {redact(e)}")

    print(f"\nDone. Added {added} jobs to {tracker.describe()}; notes in {cfg['tailoring_dir']}/")
    print(f"Usage: {client.budget.describe(pricing)}; cache {cache.stats()['hits']} hits, "
          f"{cache.stats()['misses']} misses")
    log_usage(cfg.get("usage_log"), {"mode": "pipeline", "jobs_added": added, **client.budget.record(pricing),
                                     "cache": cache.stats(), "versions": _versions()})


def _versions() -> dict:
    from agent import AGENT_PROMPT_VERSION
    from extraction import EXTRACTION_VERSION
    from tailor import PROMPT_VERSION
    return {"tailor": PROMPT_VERSION, "extraction": EXTRACTION_VERSION, "agent": AGENT_PROMPT_VERSION}


def run_agent(cfg, client, facts, resume, tracker, limit: int, do_verify: bool) -> None:
    from agent import AgentRun

    cfg = {**cfg, "verify": do_verify}
    run = AgentRun(client, cfg, facts, resume, tracker)
    if limit:
        run.limits["max_jobs"] = limit
    run.client.budget.limit = run.limits["token_budget"]
    print(f"Agent mode: up to {run.limits['max_jobs']} jobs, {run.limits['max_steps']} steps, "
          f"{run.limits['token_budget']:,} tokens, {run.limits['max_searches']} searches\n")
    run.run()
    b, pricing = run.client.budget, cfg.get("pricing", {})
    print(f"\nStopped ({run.stop_reason}) after {run.steps} steps. Saved {run.saved_count()} jobs to "
          f"{tracker.describe()}; {b.describe(pricing)}.")
    if run.summary:
        print(f"Agent's summary: {run.summary}")
    log_usage(cfg.get("usage_log"), {"mode": "agent", "jobs_added": run.saved_count(), "steps": run.steps,
                                     "stop_reason": run.stop_reason, **b.record(pricing),
                                     "cache": cache.stats(), "versions": _versions()})


if __name__ == "__main__":
    main()
