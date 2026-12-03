"""Run a matcher over labeled postings and report how often it agrees with you.

    python -m evals.run_eval                  # committed seed labels, fictional sample profile
    python -m evals.run_eval --mine           # your labels (labeled_postings.local.jsonl) + config.local.yaml
    python -m evals.run_eval --limit 2        # first 2 postings only
    python -m evals.run_eval --history        # list saved runs
    python -m evals.run_eval --diff A B       # postings whose verdict changed between two runs

Each run is saved to evals/runs/ (gitignored) with the matcher, model, prompt and
extraction versions, thresholds, git commit and a hash of the labels file, so runs made
before and after a prompt change can be compared.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from evals.labels import MY_LABELS, SAMPLE_LABELS, LabeledPosting, load_labels
from evals.matchers import MATCHERS, Context
from evals.metrics import agreement, confusion, format_report
from extraction import EXTRACTION_VERSION
from redact import redact
from tailor import PROMPT_VERSION

RUNS_DIR = Path(__file__).resolve().parent / "runs"
REPO = Path(__file__).resolve().parent.parent


def _sha256(path: str | Path) -> str:
    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else ""


def _git() -> dict:
    git = shutil.which("git")

    def run(*cmd):
        if not git:
            return ""
        try:  # fixed git subcommands, no shell, no user input
            return subprocess.run([git, *cmd], cwd=REPO, capture_output=True,  # noqa: S603
                                  text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return ""
    return {"commit": run("rev-parse", "--short", "HEAD"), "dirty": bool(run("status", "--porcelain"))}


def evaluate(labels: list[LabeledPosting], matcher: str, ctx: Context, meta: dict, progress=print) -> dict:
    """Score every labeled posting and return the run record (not yet saved)."""
    fn = MATCHERS[matcher]
    started = datetime.now(UTC)
    items = []
    for n, lp in enumerate(labels, 1):
        progress(f"[{n}/{len(labels)}] {lp.posting.title} — {lp.posting.company}")
        item = {"id": lp.id, "title": lp.posting.title, "company": lp.posting.company,
                "label": lp.verdict, "reason": lp.reason}
        try:
            item.update(fn(lp.to_job(), ctx))
            progress(f"    you: {lp.verdict}   tool: {item['predicted']} (score {item['score']})")
        except Exception as e:  # one bad posting shouldn't sink the run
            item["error"] = redact(f"{type(e).__name__}: {e}")[:300]
            progress(f"    ! {item['error']}")
        items.append(item)
    pairs = [(i["label"], i["predicted"]) for i in items if i.get("predicted")]
    return {
        "run_id": f"{started.strftime('%Y-%m-%dT%H-%M-%S')}_{matcher}_{meta['labels']['name']}",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "matcher": matcher,
        "model": ctx.cfg["model"],
        "extraction_model": ctx.cfg.get("extraction_model") or ctx.cfg["model"],
        "prompt_version": PROMPT_VERSION if matcher != "rules" else "n/a (rules)",
        "extraction_version": EXTRACTION_VERSION,
        "thresholds": ctx.thresholds,
        **meta,
        "metrics": {"n_scored": len(pairs), "n_errors": len(items) - len(pairs),
                    "agreement": round(agreement(pairs), 4), "confusion": confusion(pairs)},
        "items": items,
    }


def save_run(run: dict, runs_dir: Path = RUNS_DIR) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    path = runs_dir / f"{run['run_id']}.json"
    path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    return path


def load_runs(runs_dir: Path = RUNS_DIR) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(runs_dir.glob("*.json"))]


def format_history(runs: list[dict]) -> str:
    if not runs:
        return "No saved runs yet."
    head = f"{'run':40} {'model':20} {'prompt':22} {'n':>3} {'agree':>6}  commit"
    rows = [head] + [
        f"{r['run_id']:40} {r['model']:20} {r['prompt_version']:22} {r['metrics']['n_scored']:>3} "
        f"{r['metrics']['agreement']:>6.0%}  {r['git']['commit']}{'+' if r['git']['dirty'] else ''}"
        for r in runs]
    return "\n".join(rows)


def format_diff(a: dict, b: dict) -> str:
    bi = {i["id"]: i for i in b["items"]}
    lines = [f"{a['run_id']}  ->  {b['run_id']}",
             f"agreement {a['metrics']['agreement']:.0%} -> {b['metrics']['agreement']:.0%}", ""]
    changed = 0
    for i in a["items"]:
        j = bi.get(i["id"])
        if j and i.get("predicted") != j.get("predicted"):
            changed += 1
            if j.get("predicted") == j["label"]:
                mark = "fixed"
            elif i.get("predicted") == i["label"]:
                mark = "broke"
            else:
                mark = "changed"
            lines.append(f"  {mark:7} {i['id']}: you {i['label']}; {i.get('predicted')} -> {j.get('predicted')}")
    lines.append(f"{changed} posting(s) changed verdict." if changed else "No verdicts changed.")
    return "\n".join(lines)


def _find_run(ref: str, runs: list[dict]) -> dict:
    hits = [r for r in runs if r["run_id"] == ref or r["run_id"].startswith(ref)]
    if len(hits) != 1:
        sys.exit(f"'{ref}' matches {len(hits)} runs; use more of the run id (see --history).")
    return hits[0]


def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mine", action="store_true", help="your private labels and config.local.yaml")
    ap.add_argument("--labels", help="a labels file (overrides --mine's default file)")
    ap.add_argument("--matcher", default="rules", choices=sorted(MATCHERS))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--history", action="store_true")
    ap.add_argument("--diff", nargs=2, metavar=("RUN_A", "RUN_B"))
    args = ap.parse_args()

    if args.history:
        print(format_history(load_runs()))
        return
    if args.diff:
        runs = load_runs()
        print(format_diff(_find_run(args.diff[0], runs), _find_run(args.diff[1], runs)))
        return

    from anthropic import Anthropic
    from dotenv import load_dotenv

    import cache
    from budget import BudgetedClient, TokenBudget, log_usage
    from facts import load_usable_facts
    from settings import load_config
    from tailor import load_resume

    load_dotenv()
    labels_path = Path(args.labels) if args.labels else (MY_LABELS if args.mine else SAMPLE_LABELS)
    labels = load_labels(labels_path)
    if not labels:
        sys.exit(f"No labeled postings in {labels_path}. Add some with: python -m evals.add_label")
    if args.limit:
        labels = labels[: args.limit]
    cfg, used = load_config(str(REPO / "config.yaml"), "auto" if args.mine else None)
    facts = load_usable_facts(cfg["facts_path"])
    resume = load_resume(cfg["resume_path"], cfg.get("google_credentials", "google-service-account.json"))
    print(f"Config: {' + '.join(Path(u).name for u in used)}   labels: {labels_path.name} ({len(labels)})\n")

    meta = {"labels": {"name": "mine" if args.mine else "sample", "file": labels_path.name,
                       "count": len(labels), "sha256": _sha256(labels_path)},
            "facts_sha256": _sha256(cfg["facts_path"]), "git": _git()}
    cache.configure(cfg)
    client = BudgetedClient(Anthropic(), TokenBudget(None))
    pricing = cfg.get("pricing", {})
    run = evaluate(labels, args.matcher, Context(client, cfg, facts, resume), meta)
    run["usage"] = client.budget.record(pricing)
    path = save_run(run)
    print("\n" + format_report(run))
    print(f"\nUsage: {client.budget.describe(pricing)}")
    print(f"Saved {path.relative_to(REPO)}")
    log_usage(cfg.get("usage_log"), {"mode": "eval", "run_id": run["run_id"], **run["usage"]})


if __name__ == "__main__":
    main()
