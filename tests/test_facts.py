import pytest
import yaml
from pydantic import ValidationError

from facts import Facts, load_facts


def test_example_facts_load(facts):
    ids = facts.by_id()
    assert "harborline-semgrep" in ids and "tool-semgrep" in ids
    assert {d.term for d in facts.do_not_claim} == {"Kubernetes", "AWS", "bug bounty"}


def test_prompt_lists_ids_and_do_not_claim(facts):
    text = facts.for_prompt()
    assert "[harborline-semgrep]" in text and "[cert-gwapt]" in text
    assert "DO NOT CLAIM" in text and "Kubernetes" in text


def test_duplicate_ids_rejected():
    with pytest.raises(ValidationError, match="duplicate fact id"):
        Facts.model_validate({"experience": [{"id": "a", "text": "x"}],
                              "skills": [{"id": "a", "name": "Python"}]})


def test_fact_on_do_not_claim_list_rejected():
    with pytest.raises(ValidationError, match="both a fact and on do_not_claim"):
        Facts.model_validate({"tools": [{"id": "t", "name": "AWS"}],
                              "do_not_claim": [{"term": "aws"}]})


def test_unknown_sections_and_bad_ids_rejected():
    with pytest.raises(ValidationError):
        Facts.model_validate({"hobbies": []})
    with pytest.raises(ValidationError):
        Facts.model_validate({"experience": [{"id": "Has Spaces", "text": "x"}]})


def test_missing_file_is_clear(tmp_path):
    with pytest.raises(FileNotFoundError, match="facts_path"):
        load_facts(str(tmp_path / "nope.yaml"))


def test_empty_file_is_valid_but_empty(tmp_path):
    p = tmp_path / "f.yaml"
    p.write_text(yaml.safe_dump({}), encoding="utf-8")
    assert load_facts(str(p)).experience == []
