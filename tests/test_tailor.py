import json

import pytest
from pydantic import ValidationError

from conftest import fake_client
from tailor import PROMPT_VERSION, suggest_tweaks, write_tailoring_note
from tracker import build_row

CFG = {"model": "claude-sonnet-5-5", "candidate_requirements": "IC, fully remote"}


def test_mocked_llm_that_invents_experience_is_filtered(job, facts, reqs, invented_output_json):
    client = fake_client(invented_output_json)
    s = suggest_tweaks(job, "resume text", facts, reqs, client, CFG)

    assert len(s["tweaks"]) == 2
    joined = " ".join(s["tweaks"])
    for invented in ("Kubernetes", "Terraform", "300", "85%", "red team", "security program"):
        assert invented not in joined
    assert s["keywords"] == ["Semgrep"]
    assert len(s["rejected"]) == 9
    assert s["prompt_version"] == PROMPT_VERSION
    # Every kept suggestion shows the facts it relies on.
    assert all("[facts: " in t for t in s["tweaks"])


def test_request_uses_structured_output_and_sends_fact_ids(job, facts, reqs, invented_output_json):
    client = fake_client(invented_output_json)
    suggest_tweaks(job, "resume text", facts, reqs, client, CFG)
    call = client.messages.calls[0]
    assert call["output_format"].__name__ == "TailoringOutput"
    prompt = call["messages"][0]["content"]
    assert "[harborline-semgrep]" in prompt and "DO NOT CLAIM" in prompt


def test_no_parsed_output_raises_so_the_job_is_not_saved(job, facts, reqs):
    with pytest.raises(RuntimeError, match="stop_reason: max_tokens"):
        suggest_tweaks(job, "r", facts, reqs, fake_client(None, "max_tokens"), CFG)


def test_output_outside_the_schema_is_rejected(job, facts, reqs, invented_output_json):
    data = json.loads(invented_output_json)
    data["tweaks"] = ["free text from the old format"]
    with pytest.raises(ValidationError):
        suggest_tweaks(job, "r", facts, reqs, fake_client(json.dumps(data)), CFG)


def test_fit_score_is_clamped(job, facts, reqs, invented_output_json):
    data = json.loads(invented_output_json)
    data["fit_score"] = 42
    assert suggest_tweaks(job, "r", facts, reqs, fake_client(json.dumps(data)), CFG)["fit_score"] == 10


def test_note_and_tracker_show_rejections(job, facts, reqs, invented_output_json, tmp_path):
    s = suggest_tweaks(job, "r", facts, reqs, fake_client(invented_output_json), CFG)
    note = write_tailoring_note(job, s, str(tmp_path)).read_text(encoding="utf-8")
    assert "## Rejected by the grounding check" in note
    assert "cites unknown fact id(s): harborline-red-team" in note
    assert "kept 2 suggestion(s) and 1 keyword(s), rejected 9" in note


def test_tracker_explains_when_everything_was_rejected(job, facts, reqs, invented_output_json):
    data = json.loads(invented_output_json)
    data["suggestions"] = [x for x in data["suggestions"] if not x["fact_ids"]]  # only ungrounded ones
    s = suggest_tweaks(job, "r", facts, reqs, fake_client(json.dumps(data)), CFG)
    assert s["tweaks"] == []
    assert build_row(job, s)["Resume Tweaks"].startswith("No suggestions passed the grounding check")
