"""Deterministic fit scoring: extracted requirements + your facts + weights -> score.

score_fit() is a pure function. It makes no API calls and uses no randomness, clock or
I/O, so the same inputs always give the same score. Every adjustment is recorded as a
Rule, so you can see exactly why a posting scored what it did, and the rules' effects add
up to the final score.

How it works:
1. Each required and preferred item from the extraction gets a status:
   - blocked: it names something on your do_not_claim list
   - missing: it asks for more years than you have, or names only tools/skills your facts
     don't contain, or few of its words appear anywhere in your facts
   - partial: it names some tools/skills you have and some you don't, or about half of its
     words appear in your facts
   - met: everything it names is in your facts (or most of its words are)
   - ignored: a generic soft-skill item ("excellent communication skills", "comfort with
     ambiguity") that names no skill or tool. It is listed but left out of coverage.
2. Coverage = (met + partial_credit * partial) / count, separately for required and
   preferred. Base score = 1 + 9 * (w_required * required + w_preferred * preferred).
3. Adjustments: a penalty per blocked required item; a seniority outside your targets; an
   unstated remote policy; pay below your floor.
4. Dealbreakers (e.g. hybrid/onsite, a people-manager role) cap the score, so the verdict
   is skip whatever the skills say.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from extraction import PostingRequirements
from facts import Facts
from grounding import Lexicon, load_lexicon, mentions
from settings import deep_merge

DEFAULT_WEIGHTS: dict = {
    "weights": {"required": 0.8, "preferred": 0.2},
    "partial_credit": 0.5,
    "token_match": {"met": 0.6, "partial": 0.3},
    "blocked_required_penalty": 1.5,
    "dealbreakers": {"remote_policy": ["hybrid", "onsite"], "seniority": ["manager", "director", "executive"]},
    "dealbreaker_cap": 3.0,
    "unspecified_remote_penalty": 0.5,
    "target_seniority": ["mid", "senior", "lead", "unspecified"],
    "seniority_penalty": 1.0,
    "min_salary": None,
    "low_salary_penalty": 1.0,
    "thresholds": {"strong_fit": 8, "stretch": 5},
    # Requirements built around one of these phrases, naming no skill or tool, are ignored.
    # Set ignore_generic to false to score them like any other item.
    "ignore_generic": True,
    "generic_phrases": [
        "communication", "communicator", "collaboration", "collaborative", "collaborate", "interpersonal",
        "team player", "teamwork", "self-starter", "self starter", "self-motivated", "proactive",
        "ambiguity", "fast-paced", "fast paced", "attention to detail", "detail-oriented", "problem-solving",
        "problem solving", "critical thinking", "curiosity", "curious", "passion", "passionate",
        "growth mindset", "work independently", "ownership", "adaptable", "adaptability",
        "learn quickly", "eager to learn", "positive attitude", "influence without authority",
        "without authority", "iterate quickly", "iterating quickly",
    ],
}

_STOPWORDS = frozenset({
    "a", "an", "the", "and", "or", "of", "in", "on", "at", "to", "for", "with", "from", "by", "as", "is",
    "are", "be", "being", "your", "our", "their", "this", "that", "these", "those", "experience", "experienced",
    "hands", "hands-on", "strong", "solid", "deep", "proven", "working", "knowledge", "familiarity", "familiar",
    "understanding", "ability", "able", "skills", "skill", "background", "including", "include", "such",
    "e", "g", "eg", "etc", "plus", "preferred", "required", "requirement", "requirements", "must", "nice",
    "have", "having", "good", "great", "excellent", "expertise", "expert", "proficiency", "proficient",
    "years", "year", "yrs", "using", "use", "used", "similar", "related", "relevant", "equivalent", "across",
    "within", "one", "more", "least",
})
_YEARS = re.compile(r"(\d+)\s*\+?\s*(?:-\s*\d+\s*)?(?:years?|yrs?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class ItemStatus:
    kind: str       # "required" or "preferred"
    text: str
    status: str     # met | partial | missing | blocked | ignored
    reason: str


@dataclass(frozen=True)
class Rule:
    rule: str
    effect: float   # points added to the score (negative for penalties); caps are recorded as the drop
    detail: str


@dataclass(frozen=True)
class ScoreResult:
    score: float
    verdict: str
    rules: tuple[Rule, ...]
    items: tuple[ItemStatus, ...]
    red_flags: tuple[str, ...] = field(default=())

    def explain(self) -> list[str]:
        return [f"{r.effect:+.1f}  {r.rule}: {r.detail}" for r in self.rules]


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9][a-z0-9+#]*", text.lower()) if t not in _STOPWORDS and not t.isdigit()}


class _Matcher:
    """What the facts file says about a requirement phrase."""

    def __init__(self, facts: Facts, lexicon: Lexicon, w: dict):
        self.facts, self.lexicon, self.w = facts, lexicon, w
        self.corpus = " \n ".join(f.corpus() for f in facts.all())
        self.corpus_tokens = _tokens(self.corpus)
        self.names = sorted({n for f in facts.named() for n in f.names()}, key=str.lower)

    def _has(self, phrase: str, term: str) -> bool:
        return mentions(phrase, term, case_sensitive=term in self.lexicon.case_sensitive)

    def classify(self, kind: str, phrase: str) -> ItemStatus:
        for d in self.facts.do_not_claim:
            for name in d.names():
                if mentions(phrase, name):
                    return ItemStatus(kind, phrase, "blocked", f"'{name}' is on your do-not-claim list")
        m = _YEARS.search(phrase)
        if m and self.facts.years_experience is not None and int(m.group(1)) > self.facts.years_experience:
            return ItemStatus(kind, phrase, "missing",
                              f"asks for {m.group(1)}+ years; you have {self.facts.years_experience:g}")
        years_ok = (f"{self.facts.years_experience:g} >= {m.group(1)} years; "
                    if m and self.facts.years_experience is not None else "")
        known = [n for n in self.names if self._has(phrase, n)]
        known += [t for t in self.lexicon.found_in(phrase) if t not in known and mentions(self.corpus, t)]
        unknown = [t for t in self.lexicon.found_in(phrase) if not mentions(self.corpus, t)]
        if not m and not known and not unknown and self.w["ignore_generic"]:
            generic = [g for g in self.w["generic_phrases"] if mentions(phrase, g)]
            if generic:
                return ItemStatus(kind, phrase, "ignored", f"generic requirement ('{generic[0]}'), not scored")
        if known and not unknown:
            return ItemStatus(kind, phrase, "met", f"{years_ok}you have {', '.join(sorted(set(known), key=str.lower))}")
        if known and unknown:
            return ItemStatus(kind, phrase, "partial", f"you have {', '.join(sorted(set(known), key=str.lower))}; "
                                                       f"not {', '.join(sorted(set(unknown), key=str.lower))}")
        if unknown:
            missing = ", ".join(sorted(set(unknown), key=str.lower))
            return ItemStatus(kind, phrase, "missing", f"not in your facts: {missing}")
        toks = _tokens(phrase)
        if not toks:
            return ItemStatus(kind, phrase, "met", f"{years_ok}nothing more specific asked")
        share = len(toks & self.corpus_tokens) / len(toks)
        tm = self.w["token_match"]
        status = "met" if share >= tm["met"] else "partial" if share >= tm["partial"] else "missing"
        return ItemStatus(kind, phrase, status, f"{years_ok}{share:.0%} of its words appear in your facts")


def _coverage(items: list[ItemStatus], partial_credit: float) -> float | None:
    items = [i for i in items if i.status != "ignored"]
    if not items:
        return None
    pts = sum(1.0 if i.status == "met" else partial_credit if i.status == "partial" else 0.0 for i in items)
    return pts / len(items)


def verdict_for(score: float, thresholds: dict) -> str:
    if score >= thresholds["strong_fit"]:
        return "strong_fit"
    if score >= thresholds["stretch"]:
        return "stretch"
    return "skip"


def score_fit(reqs: PostingRequirements, facts: Facts, weights: dict | None = None,
              lexicon: Lexicon | None = None) -> ScoreResult:
    w = deep_merge(DEFAULT_WEIGHTS, weights or {})
    m = _Matcher(facts, lexicon or load_lexicon(), w)
    items = [m.classify("required", s) for s in reqs.required_skills]
    items += [m.classify("preferred", s) for s in reqs.preferred_skills]
    req = [i for i in items if i.kind == "required"]
    pref = [i for i in items if i.kind == "preferred"]

    # 1-2. Base score from coverage. With nothing listed, that half counts as neutral (0.5).
    rc, pc = _coverage(req, w["partial_credit"]), _coverage(pref, w["partial_credit"])
    raw = (w["weights"]["required"] * (0.5 if rc is None else rc)
           + w["weights"]["preferred"] * (0.5 if pc is None else pc))
    rules = [Rule("base", 1 + 9 * raw,
                  f"required {_fmt_cov(req, rc)}, preferred {_fmt_cov(pref, pc)} "
                  f"(weights {w['weights']['required']}/{w['weights']['preferred']})")]
    flags: list[str] = []

    # 3. Adjustments.
    blocked = [i for i in req if i.status == "blocked"]
    if blocked:
        rules.append(Rule("do-not-claim requirements", -w["blocked_required_penalty"] * len(blocked),
                          "; ".join(f"{i.text} ({i.reason})" for i in blocked)))
        flags.append("Requires " + ", ".join(i.text for i in blocked) + ", which is on your do-not-claim list")
    if reqs.seniority not in w["target_seniority"] and reqs.seniority not in w["dealbreakers"].get("seniority", []):
        rules.append(Rule("seniority", -w["seniority_penalty"],
                          f"{reqs.seniority} is outside your targets ({', '.join(w['target_seniority'])})"))
    if reqs.remote_policy == "unspecified" and "unspecified" not in w["dealbreakers"].get("remote_policy", []):
        rules.append(Rule("remote policy unstated", -w["unspecified_remote_penalty"],
                          "the posting doesn't say whether it's remote"))
    floor = w.get("min_salary")
    pay = reqs.salary_range
    if floor and pay is not None and pay.max is not None and pay.period == "year" and pay.max < floor:
        top = pay.max
        rules.append(Rule("pay below floor", -w["low_salary_penalty"], f"top of range {top:,.0f} < {floor:,.0f}"))
        flags.append(f"Pay tops out at {top:,.0f}, below your floor of {floor:,.0f}")

    # 4. Dealbreakers cap the score.
    breakers = []
    if reqs.remote_policy in w["dealbreakers"].get("remote_policy", []):
        breakers.append(f"remote policy is {reqs.remote_policy}")
        flags.append(f"Not fully remote: the posting is {reqs.remote_policy} ({reqs.location})")
    if reqs.seniority in w["dealbreakers"].get("seniority", []):
        breakers.append(f"seniority is {reqs.seniority}")
        flags.append(f"Not an individual-contributor role: seniority is {reqs.seniority}")

    total = sum(r.effect for r in rules)
    clamped = min(max(total, 1.0), 10.0)
    if clamped != total:
        rules.append(Rule("clamp to 1-10", clamped - total, f"{total:.2f} is outside 1-10"))
    if breakers and clamped > w["dealbreaker_cap"]:
        rules.append(Rule("dealbreaker cap", w["dealbreaker_cap"] - clamped,
                          f"{'; '.join(breakers)}: capped at {w['dealbreaker_cap']:g}"))
    score = round(sum(r.effect for r in rules), 1)
    return ScoreResult(score=score, verdict=verdict_for(score, w["thresholds"]), rules=tuple(rules),
                       items=tuple(items), red_flags=tuple(flags))


def _fmt_cov(items: list[ItemStatus], cov: float | None) -> str:
    if cov is None:
        return "none listed (counted as 50%)"
    counts = {s: sum(i.status == s for i in items) for s in ("met", "partial", "missing", "blocked", "ignored")}
    detail = ", ".join(f"{n} {s}" for s, n in counts.items() if n)
    return f"{cov:.0%} ({detail})"
