import json
from typing import Any

import pytest

from evals.labels import SAMPLE_LABELS, VERDICTS, LabeledPosting, append_label, load_labels, next_id

ITEM: dict[str, Any] = {"id": "acme-1", "verdict": "skip", "reason": "Hybrid.",
        "posting": {"title": "AppSec Engineer", "company": "Acme", "description": "Do security."}}


def test_seed_labels_cover_every_verdict():
    seeds = load_labels(SAMPLE_LABELS)
    assert len(seeds) == 5
    assert {s.verdict for s in seeds} == set(VERDICTS)
    assert all(s.source == "synthetic" for s in seeds)
    job = seeds[0].to_job()
    assert job.title and job.description and job.key


def test_append_and_next_id(tmp_path):
    p = tmp_path / "labels.jsonl"
    assert load_labels(p) == []
    append_label(p, LabeledPosting.model_validate(ITEM))
    assert next_id(p, "Acme") == "acme-2"
    with pytest.raises(ValueError, match="already exists"):
        append_label(p, LabeledPosting.model_validate(ITEM))


@pytest.mark.parametrize("bad", [
    {**ITEM, "verdict": "maybe"},
    {**ITEM, "reason": ""},
    {**ITEM, "extra": 1},
    {**ITEM, "posting": {**ITEM["posting"], "description": ""}},
])
def test_invalid_entries_are_reported_with_line_number(tmp_path, bad):
    p = tmp_path / "labels.jsonl"
    p.write_text("# comment\n" + json.dumps(bad) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="labels.jsonl:2"):
        load_labels(p)


def test_duplicate_ids_in_file(tmp_path):
    p = tmp_path / "labels.jsonl"
    p.write_text(json.dumps(ITEM) + "\n" + json.dumps(ITEM) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate id"):
        load_labels(p)
