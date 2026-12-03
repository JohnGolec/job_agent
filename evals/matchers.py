"""Matchers: given a posting, produce a verdict plus the reasoning behind it.

Each matcher takes (job, ctx) and returns {"predicted", "score", "reasoning"}. ctx holds
the client, config, facts and resume. Register new ones in MATCHERS so run_eval can
compare them on the same labels.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from evals.metrics import verdict_from_score
from extraction import extract_requirements
from facts import Facts
from sources import Job
from tailor import suggest_tweaks


@dataclass
class Context:
    client: Any
    cfg: dict
    facts: Facts
    resume: str

    @property
    def thresholds(self) -> dict:
        return self.cfg.get("eval_thresholds", {"strong_fit": 8, "stretch": 5})


def llm_matcher(job: Job, ctx: Context) -> dict:
    """The pipeline as it runs today: extraction, then the tailoring call's LLM fit score."""
    reqs = extract_requirements(job, ctx.client, ctx.cfg)
    s = suggest_tweaks(job, ctx.resume, ctx.facts, reqs, ctx.client, ctx.cfg)
    return {
        "predicted": verdict_from_score(s["fit_score"], ctx.thresholds),
        "score": s["fit_score"],
        "reasoning": {
            "summary": s["summary"],
            "red_flags": s["red_flags"],
            "gaps": s["gaps"],
            "extracted": {"remote_policy": reqs.remote_policy, "seniority": reqs.seniority,
                          "required_skills": reqs.required_skills},
        },
    }


MATCHERS: dict[str, Callable[[Job, Context], dict]] = {"llm": llm_matcher}
