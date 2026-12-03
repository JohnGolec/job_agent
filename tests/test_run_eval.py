import json

from conftest import CLEAN_EXTRACTION, fake_client

from evals.labels import SAMPLE_LABELS, load_labels
from evals.matchers import Context
from evals.run_eval import evaluate, format_diff, format_history, load_runs, save_run

CFG = {"model": "claude-sonnet-5-5", "candidate_requirements": "IC, remote"}
META = {"labels": {"name": "sample", "file": "x", "count": 5, "sha256": "abc"}, "facts_sha256": "def",
        "git": {"commit": "1234567", "dirty": False}}


def test_evaluate_scores_every_label_and_records_versions(facts, tmp_path):
    # Every posting "extracts" to the same clean, fully-matching requirements: 10/10, strong_fit.
    client = fake_client(extraction_json=json.dumps(CLEAN_EXTRACTION))
    run = evaluate(load_labels(SAMPLE_LABELS), "rules", Context(client, CFG, facts, "resume"), META,
                   progress=lambda *_: None)
    assert run["metrics"]["n_scored"] == 5 and run["metrics"]["n_errors"] == 0
    assert run["metrics"]["agreement"] == 0.4          # the two strong_fit seeds
    assert run["metrics"]["confusion"]["skip"]["strong_fit"] == 2
    assert run["model"] == "claude-sonnet-5-5" and run["prompt_version"] == "n/a (rules)"
    assert run["thresholds"] == {"strong_fit": 8, "stretch": 5}
    assert all(c["messages"] and c["output_format"].__name__ == "PostingRequirements"
               for c in client.messages.calls)  # no tailoring calls in an eval
    assert run["extraction_version"].startswith("extract-") and run["git"]["commit"] == "1234567"
    item = run["items"][1]
    assert item["label"] == "skip" and item["predicted"] == "strong_fit" and item["reasoning"]["rules"]

    path = save_run(run, tmp_path)
    assert path.name.endswith("_rules_sample.json")
    assert load_runs(tmp_path)[0]["run_id"] == run["run_id"]
    assert "40%" in format_history(load_runs(tmp_path))


def test_failures_are_recorded_not_fatal(facts):
    client = fake_client(stop_reason="refusal")  # the extraction comes back empty
    run = evaluate(load_labels(SAMPLE_LABELS)[:2], "rules", Context(client, CFG, facts, "r"), META,
                   progress=lambda *_: None)
    assert run["metrics"]["n_errors"] == 2 and "stop_reason: refusal" in run["items"][0]["error"]


def test_diff_marks_fixed_and_broken():
    def run(rid, preds, agree):
        return {"run_id": rid, "metrics": {"agreement": agree},
                "items": [{"id": i, "label": lab, "predicted": p} for i, lab, p in preds]}
    a = run("A", [("x", "skip", "stretch"), ("y", "strong_fit", "strong_fit"), ("z", "skip", "skip")], 0.67)
    b = run("B", [("x", "skip", "skip"), ("y", "strong_fit", "stretch"), ("z", "skip", "skip")], 0.67)
    out = format_diff(a, b)
    assert "fixed   x" in out and "broke   y" in out and "2 posting(s) changed" in out
