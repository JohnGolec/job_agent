"""Matchers: given a posting, produce a verdict plus the reasoning behind it.

Each matcher takes (job, ctx) and returns {"predicted", "score", "reasoning"}. ctx holds
the client, config, facts and resume. Register new ones in MATCHERS so run_eval can
compare them on the same labels.

History: until Stage 5 the only matcher was "llm" (the tailoring call's own 1-10 fit
score). Fit scoring is now deterministic, so "rules" is the matcher; saved "llm" runs
stay in evals/runs/ for --diff.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from extraction import extract_requirements
from facts import Facts
from scoring import DEFAULT_WEIGHTS, score_fit
from settings import deep_merge
from sources import Job


@dataclass
class Context:
    client: Any
    cfg: dict
    facts: Facts
    resume: str

    @property
    def scoring(self) -> dict:
        return deep_merge(DEFAULT_WEIGHTS, self.cfg.get("scoring") or {})

    @property
    def thresholds(self) -> dict:
        return self.scoring["thresholds"]


def rules_matcher(job: Job, ctx: Context) -> dict:
    """LLM extraction (quarantined), then the deterministic score. No tailoring call."""
    reqs = extract_requirements(job, ctx.client, ctx.cfg)
    r = score_fit(reqs, ctx.facts, ctx.scoring)
    return {
        "predicted": r.verdict,
        "score": r.score,
        "reasoning": {
            "rules": r.explain(),
            "red_flags": list(r.red_flags),
            "items": [f"{i.kind}: {i.text} -> {i.status} ({i.reason})" for i in r.items],
            "extracted": {"remote_policy": reqs.remote_policy, "seniority": reqs.seniority},
        },
    }


MATCHERS: dict[str, Callable[[Job, Context], dict]] = {"rules": rules_matcher}
