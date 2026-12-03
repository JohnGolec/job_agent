import pytest

from evals.metrics import agreement, confusion, format_report, verdict_from_score

T = {"strong_fit": 8, "stretch": 5}


@pytest.mark.parametrize("score, verdict", [(10, "strong_fit"), (8, "strong_fit"), (7.9, "stretch"),
                                            (5, "stretch"), (4, "skip"), (1, "skip")])
def test_verdict_thresholds(score, verdict):
    assert verdict_from_score(score, T) == verdict


def test_confusion_and_agreement():
    pairs = [("strong_fit", "strong_fit"), ("skip", "stretch"), ("skip", "skip"), ("stretch", "strong_fit")]
    m = confusion(pairs)
    assert m["skip"]["stretch"] == 1 and m["skip"]["skip"] == 1 and m["stretch"]["strong_fit"] == 1
    assert sum(sum(r.values()) for r in m.values()) == 4
    assert agreement(pairs) == 0.5
    assert agreement([]) == 0.0


def test_report_lists_disagreements_with_reasoning():
    run = {
        "run_id": "r1", "matcher": "llm", "model": "m", "prompt_version": "p", "extraction_version": "e",
        "thresholds": T, "labels": {"name": "sample", "count": 3},
        "items": [
            {"id": "a", "title": "T", "company": "C", "label": "skip", "reason": "Hybrid",
             "predicted": "stretch", "score": 7, "reasoning": {"summary": "Good skills", "red_flags": ["Hybrid"]}},
            {"id": "b", "title": "T", "company": "C", "label": "skip", "reason": "x", "predicted": "skip", "score": 2},
            {"id": "c", "title": "T", "company": "C", "label": "stretch", "reason": "x", "error": "Boom"},
        ],
    }
    text = format_report(run)
    assert "Agreement: 1/2 = 50%" in text and "Errors: 1" in text
    assert "you: skip (Hybrid)" in text and "tool: stretch (score 7)" in text
    assert "red flag: Hybrid" in text and "c: ERROR Boom" in text
