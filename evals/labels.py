"""Labeled postings: your own verdict on real (or sample) postings, one JSON object per line.

    {"id": "...", "added": "2026-12-03", "verdict": "strong_fit", "reason": "one line",
     "source": "greenhouse|lever|ashby|manual|synthetic",
     "posting": {"title": ..., "company": ..., "location": ..., "remote": true,
                 "description": ..., "board_url": ..., "company_website": ..., "salary": ...}}

evals/labeled_postings.jsonl holds the committed seeds, labeled for the fictional sample
candidate. Your own labels go in evals/labeled_postings.local.jsonl, which is gitignored.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from sources import Job

Verdict = Literal["strong_fit", "stretch", "skip"]
VERDICTS: tuple[Verdict, ...] = ("strong_fit", "stretch", "skip")

EVALS_DIR = Path(__file__).resolve().parent
SAMPLE_LABELS = EVALS_DIR / "labeled_postings.jsonl"
MY_LABELS = EVALS_DIR / "labeled_postings.local.jsonl"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PostingIn(_Strict):
    title: str = Field(min_length=1)
    company: str = Field(min_length=1)
    location: str = ""
    remote: bool = False
    description: str = Field(min_length=1)
    board_url: str = ""
    company_website: str | None = None
    salary: str = ""


class LabeledPosting(_Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    added: str = ""
    verdict: Verdict
    reason: str = Field(min_length=1)
    source: str = "manual"
    posting: PostingIn

    def to_job(self) -> Job:
        p = self.posting
        return Job(source="Eval", job_id=self.id, title=p.title, company=p.company, location=p.location,
                   remote=p.remote, description=p.description, board_url=p.board_url, board_posted=None,
                   company_website=p.company_website, salary=p.salary, publisher="eval")


def load_labels(path: str | Path) -> list[LabeledPosting]:
    path = Path(path)
    if not path.exists():
        return []
    out, seen = [], set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            item = LabeledPosting.model_validate(json.loads(line))
        except (json.JSONDecodeError, ValueError) as e:
            raise ValueError(f"{path.name}:{n}: {e}") from None
        if item.id in seen:
            raise ValueError(f"{path.name}:{n}: duplicate id '{item.id}'")
        seen.add(item.id)
        out.append(item)
    return out


def append_label(path: str | Path, item: LabeledPosting) -> None:
    existing = {x.id for x in load_labels(path)}
    if item.id in existing:
        raise ValueError(f"id '{item.id}' already exists in {Path(path).name}")
    with Path(path).open("a", encoding="utf-8") as f:
        f.write(item.model_dump_json() + "\n")


def next_id(path: str | Path, company: str) -> str:
    stem = "".join(c if c.isalnum() else "-" for c in company.lower()).strip("-")[:30] or "posting"
    taken = {x.id for x in load_labels(path)}
    n = 1
    while f"{stem}-{n}" in taken:
        n += 1
    return f"{stem}-{n}"
