"""The candidate's verified facts: the only things resume suggestions may rely on.

facts.yaml lists experience, skills, tools, certifications and education, each
with a stable ID, plus a `do_not_claim` list of things the candidate must never
appear to have. Suggestions from the LLM cite these IDs, and grounding.py
checks every suggestion against this file. See examples/facts.yaml.
"""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

ID_PATTERN = r"^[a-z0-9][a-z0-9._-]*$"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TextFact(_Strict):
    """A statement that is true as written (an accomplishment, a role, a degree)."""
    id: str = Field(pattern=ID_PATTERN)
    text: str = Field(min_length=1)
    employer: str = ""
    dates: str = ""

    def corpus(self) -> str:
        return " ".join(x for x in (self.text, self.employer, self.dates) if x)


class NamedFact(_Strict):
    """A skill, tool or certification the candidate genuinely has."""
    id: str = Field(pattern=ID_PATTERN)
    name: str = Field(min_length=1)
    aliases: list[str] = []
    evidence: str = ""  # optional note on where it was used

    def names(self) -> list[str]:
        return [self.name, *self.aliases]

    def corpus(self) -> str:
        return " ".join([*self.names(), self.evidence])


class DoNotClaim(_Strict):
    term: str = Field(min_length=1)
    aliases: list[str] = []
    reason: str = ""

    def names(self) -> list[str]:
        return [self.term, *self.aliases]


class Facts(_Strict):
    candidate: str = ""
    years_experience: float | None = None  # total relevant years; used to check "N+ years" requirements
    experience: list[TextFact] = []
    education: list[TextFact] = []
    skills: list[NamedFact] = []
    tools: list[NamedFact] = []
    certifications: list[NamedFact] = []
    do_not_claim: list[DoNotClaim] = []

    @model_validator(mode="after")
    def _check(self) -> Facts:
        seen: set[str] = set()
        for f in self.all():
            if f.id in seen:
                raise ValueError(f"duplicate fact id '{f.id}'")
            seen.add(f.id)
        claimed = {n.lower() for f in self.named() for n in f.names()}
        for d in self.do_not_claim:
            clash = claimed & {n.lower() for n in d.names()}
            if clash:
                raise ValueError(f"'{sorted(clash)[0]}' is both a fact and on do_not_claim")
        return self

    def named(self) -> list[NamedFact]:
        return [*self.skills, *self.tools, *self.certifications]

    def all(self) -> list[TextFact | NamedFact]:
        return [*self.experience, *self.education, *self.named()]

    def by_id(self) -> dict[str, TextFact | NamedFact]:
        return {f.id: f for f in self.all()}

    def for_prompt(self) -> str:
        """Facts as ID-tagged lines for the LLM. do_not_claim is listed too, so the
        model knows to steer clear, but it has no IDs and can't be cited."""
        lines = []
        for title, items in (("EXPERIENCE", self.experience), ("EDUCATION", self.education)):
            lines += [f"{title}:"] + [
                f"- [{f.id}] {f.text}" + (f" ({', '.join(x for x in (f.employer, f.dates) if x)})"
                                          if f.employer or f.dates else "")
                for f in items]
        for title, named in (("SKILLS", self.skills), ("TOOLS", self.tools),
                             ("CERTIFICATIONS", self.certifications)):
            lines += [f"{title}:"] + [
                f"- [{f.id}] {f.name}" + (f" (also: {', '.join(f.aliases)})" if f.aliases else "")
                + (f": {f.evidence}" if f.evidence else "")
                for f in named]
        lines += ["DO NOT CLAIM (the candidate does not have these; never suggest them):"]
        lines += [f"- {d.term}" + (f" ({d.reason})" if d.reason else "") for d in self.do_not_claim]
        return "\n".join(lines)


def load_facts(path: str) -> Facts:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Facts file not found: {p.resolve()} (set facts_path in your config)")
    with p.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return Facts.model_validate(data)


def load_usable_facts(path: str) -> Facts:
    """load_facts, then exit with a clear message if the file can't back any suggestion."""
    import sys
    try:
        facts = load_facts(path)
    except (OSError, ValueError) as e:  # pydantic's ValidationError is a ValueError
        sys.exit(f"Can't use facts file {path}:\n{e}")
    if not facts.experience:
        sys.exit(f"{path} has no experience entries yet. Resume suggestions are only allowed when "
                 f"backed by facts, so fill it in first (see examples/facts.yaml).")
    return facts
