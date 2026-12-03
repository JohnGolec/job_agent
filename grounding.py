"""Grounding guardrail: every resume suggestion must be backed by facts.yaml.

The LLM returns suggestions in a fixed schema (TailoringOutput), each citing the
fact IDs it relies on. check() then rejects, with a reason, any suggestion that:

  1. cites no facts,
  2. cites a fact ID that doesn't exist,
  3. mentions a do_not_claim term (anywhere in its text or rationale),
  4. names a skill, tool or certification that isn't in the facts file, found either
     in the model's own `skills_mentioned` list or by scanning the resume text for
     terms from skills_lexicon.yaml,
  5. states a number (a metric, a count, a year) that none of its cited facts contain.

Keywords get the same treatment: a keyword must cite facts, may not be a
do_not_claim term, and must itself appear in the facts file.

The checks are deliberately conservative. Rejecting a good suggestion costs little;
passing an invented claim to a resume is the failure this exists to prevent.
Known limit: a vague invented claim with no skill name and no number ("led the
security program") can only be caught by rule 1/2 and the model's honesty.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from facts import Facts

LEXICON_PATH = Path(__file__).with_name("skills_lexicon.yaml")


# ---------------- What the LLM must return ----------------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Suggestion(_Strict):
    section: str           # resume section, e.g. "Experience: Harborline Payments"
    resume_text: str       # the exact wording to put on the resume
    rationale: str         # why, tied to the posting
    fact_ids: list[str]    # facts this relies on
    skills_mentioned: list[str]  # every skill/tool/certification named in resume_text


class Keyword(_Strict):
    term: str
    fact_ids: list[str]


class TailoringOutput(_Strict):
    fit_score: int
    summary: str
    red_flags: list[str]
    suggestions: list[Suggestion]
    keywords: list[Keyword]
    gaps: list[str]


# ---------------- Matching helpers ----------------

def _pattern(term: str, case_sensitive: bool = False) -> re.Pattern[str]:
    """Whole-term match that also works for terms like 'C++', 'CI/CD', 'Node.js'."""
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(term.strip()) + r"(?![A-Za-z0-9])", flags)


def mentions(text: str, term: str, case_sensitive: bool = False) -> bool:
    return bool(term.strip()) and bool(_pattern(term, case_sensitive).search(text))


_COMPOUND_SPLIT = re.compile(r"[()/,;]|\band\b")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> set[str]:
    return {n.replace(",", "").rstrip(".") for n in _NUMBER.findall(text)}


@dataclass(frozen=True)
class Lexicon:
    terms: tuple[str, ...]
    case_sensitive: frozenset[str]

    def found_in(self, text: str) -> list[str]:
        return [t for t in self.terms if mentions(text, t, t in self.case_sensitive)]

    def strip_from(self, text: str, extra: list[str] = ()) -> str:
        """Remove known names, longest first, so 'OWASP Top 10' or 'ISO 27001' isn't
        mistaken for a metric by the number check."""
        for t in sorted([*self.terms, *extra], key=len, reverse=True):
            text = _pattern(t, t in self.case_sensitive).sub(" ", text)
        return text


@lru_cache(maxsize=4)
def load_lexicon(path: str = str(LEXICON_PATH)) -> Lexicon:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    cs = data.get("case_sensitive", []) or []
    return Lexicon(tuple(data.get("terms", []) or []) + tuple(cs), frozenset(cs))


# ---------------- The checks ----------------

@dataclass
class Rejection:
    kind: str      # "suggestion" or "keyword"
    index: int     # 1-based position in the model's list
    reason: str
    item: Suggestion | Keyword


@dataclass
class GroundingResult:
    suggestions: list[Suggestion]
    keywords: list[Keyword]
    rejected: list[Rejection]


class Grounder:
    def __init__(self, facts: Facts, lexicon: Lexicon | None = None):
        self.facts = facts
        self.by_id = facts.by_id()
        self.lexicon = lexicon or load_lexicon()
        # Everything the facts file says, for "is this term backed anywhere?"
        self.corpus = " \n ".join(f.corpus() for f in facts.all())
        self.fact_names = [n for f in facts.named() for n in f.names()]

    def forbidden_term(self, text: str) -> str | None:
        for d in self.facts.do_not_claim:
            for name in d.names():
                if mentions(text, name):
                    return name
        return None

    def covered(self, term: str) -> bool:
        """True if the facts file backs this term. A compound the model writes as one
        item, like "GIAC Web Application Penetration Tester (GWAPT)" or "Python/Go",
        is backed when every part of it is."""
        if mentions(self.corpus, term):
            return True
        parts = [p.strip() for p in _COMPOUND_SPLIT.split(term) if p.strip()]
        return len(parts) > 1 and all(mentions(self.corpus, p) for p in parts)

    def _citation_problem(self, fact_ids: list[str]) -> str | None:
        if not fact_ids:
            return "cites no facts"
        unknown = [i for i in fact_ids if i not in self.by_id]
        if unknown:
            return f"cites unknown fact id(s): {', '.join(unknown)}"
        return None

    def check_suggestion(self, s: Suggestion) -> str | None:
        """Return the reason to reject, or None if the suggestion is grounded."""
        problem = self._citation_problem(s.fact_ids)
        if problem:
            return problem
        bad = self.forbidden_term(" ".join([s.section, s.resume_text, s.rationale, *s.skills_mentioned]))
        if bad:
            return f"mentions do-not-claim term '{bad}'"
        for term in [*s.skills_mentioned, *self.lexicon.found_in(s.resume_text)]:
            if not self.covered(term):
                return f"mentions '{term}', which is not in the facts file"
        cited = " ".join(self.by_id[i].corpus() for i in s.fact_ids)
        stated = self.lexicon.strip_from(s.resume_text, self.fact_names)
        unsupported = sorted(numbers_in(stated) - numbers_in(cited))
        if unsupported:
            return f"states number(s) {', '.join(unsupported)} not found in the cited facts"
        return None

    def check_keyword(self, k: Keyword) -> str | None:
        problem = self._citation_problem(k.fact_ids)
        if problem:
            return problem
        bad = self.forbidden_term(k.term)
        if bad:
            return f"is do-not-claim term '{bad}'"
        if not self.covered(k.term):
            return f"'{k.term}' is not in the facts file"
        return None

    def check(self, out: TailoringOutput) -> GroundingResult:
        res = GroundingResult([], [], [])
        for i, s in enumerate(out.suggestions, 1):
            reason = self.check_suggestion(s)
            if reason:
                res.rejected.append(Rejection("suggestion", i, reason, s))
            else:
                res.suggestions.append(s)
        for i, k in enumerate(out.keywords, 1):
            reason = self.check_keyword(k)
            if reason:
                res.rejected.append(Rejection("keyword", i, reason, k))
            else:
                res.keywords.append(k)
        return res
