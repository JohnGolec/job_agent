from pathlib import Path
from types import SimpleNamespace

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
    """Stands in for client.messages: returns a canned model output and records the call."""

    def __init__(self, raw_json: str | None, stop_reason: str = "end_turn"):
        self.raw_json, self.stop_reason, self.calls = raw_json, stop_reason, []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        fmt = kwargs["output_format"]
        parsed = fmt.model_validate_json(self.raw_json) if self.raw_json is not None else None
        return SimpleNamespace(parsed_output=parsed, stop_reason=self.stop_reason)


def fake_client(raw_json: str | None, stop_reason: str = "end_turn"):
    return SimpleNamespace(messages=FakeMessages(raw_json, stop_reason))


@pytest.fixture
def invented_output_json() -> str:
    return (FIXTURES / "llm_invents_experience.json").read_text(encoding="utf-8")


@pytest.fixture
def invented_output(invented_output_json) -> TailoringOutput:
    return TailoringOutput.model_validate_json(invented_output_json)
