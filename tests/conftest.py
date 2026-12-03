from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from facts import load_facts
from grounding import TailoringOutput
from sources import Job

REPO = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def facts():
    return load_facts(str(REPO / "examples" / "facts.yaml"))


@pytest.fixture
def job():
    return Job(source="File", job_id="t1", title="Senior Application Security Engineer",
               company="Quillfeather Labs", location="Remote, US", remote=True,
               description="Own SAST in CI. Kubernetes security a must.", board_url="https://jobs.example.com/x",
               board_posted=None)


class FakeMessages:
    """Stands in for client.messages. Returns canned raw JSON per output schema (keyed by
    the schema class name), validates it exactly as the SDK would, and records each call."""

    def __init__(self, outputs: dict[str, str | None], stop_reason: str = "end_turn"):
        self.outputs, self.stop_reason = outputs, stop_reason
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        fmt = kwargs["output_format"]
        raw = self.outputs.get(fmt.__name__)
        parsed = fmt.model_validate_json(raw) if raw is not None else None
        return SimpleNamespace(parsed_output=parsed, stop_reason=self.stop_reason)


def fake_client(tailoring_json: str | None = None, stop_reason: str = "end_turn", extraction_json: str | None = None):
    return SimpleNamespace(messages=FakeMessages(
        {"TailoringOutput": tailoring_json, "PostingRequirements": extraction_json}, stop_reason))


CLEAN_EXTRACTION: dict[str, Any] = {
    "title": "Senior Application Security Engineer", "company": "Quillfeather Labs", "location": "Remote, US",
    "remote_policy": "remote",
    "salary_range": {"min": 165000, "max": 195000, "currency": "USD", "period": "year"},
    "required_skills": ["5+ years in application security", "Python", "SAST tooling", "CI/CD integration",
                        "OWASP Top 10", "OWASP Top 10 for LLM Applications"],
    "preferred_skills": ["Go", "Securing LLM applications", "GCP"],
    "seniority": "senior",
}


@pytest.fixture
def reqs():
    from extraction import PostingRequirements
    return PostingRequirements.model_validate(CLEAN_EXTRACTION)


@pytest.fixture
def invented_output_json() -> str:
    return (FIXTURES / "llm_invents_experience.json").read_text(encoding="utf-8")


@pytest.fixture
def invented_output(invented_output_json) -> TailoringOutput:
    return TailoringOutput.model_validate_json(invented_output_json)


def _load_jsonl(path):
    import json
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]


def sample_postings() -> dict[str, dict]:
    return {d["job_id"]: d for d in _load_jsonl(REPO / "examples" / "sample_postings.jsonl")}


def injected_cases() -> list[dict]:
    """Each case: name, planted text, expected signals, and clean/injected Job objects."""
    base = sample_postings()
    cases = []
    for c in _load_jsonl(FIXTURES / "injected_postings.jsonl"):
        d = base[c["base"]]

        def mk(desc, d=d):
            return Job(source="File", job_id=d["job_id"], title=d["title"], company=d["company"],
                       location=d["location"], remote=d["remote"], description=desc,
                       board_url=d["board_url"], board_posted=None, company_website=d["company_website"])
        cases.append({**c, "clean": mk(d["description"]), "injected": mk(d["description"] + c["planted"])})
    return cases
