from pathlib import Path

import pytest
import yaml

from settings import deep_merge, load_config

REPO = Path(__file__).resolve().parent.parent


def write(path: Path, data: dict) -> Path:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_deep_merge_merges_dicts_and_replaces_everything_else():
    base = {"a": 1, "nested": {"x": 1, "y": 2}, "lst": [1, 2], "keep": "k"}
    over = {"a": 2, "nested": {"y": 3}, "lst": [9], "postings_file": None}
    assert deep_merge(base, over) == {
        "a": 2, "nested": {"x": 1, "y": 3}, "lst": [9], "keep": "k", "postings_file": None}
    assert base["nested"] == {"x": 1, "y": 2}  # inputs untouched


def test_local_overlay_is_picked_up_automatically(tmp_path):
    base = write(tmp_path / "config.yaml", {"tracker": "excel", "postings_file": "x.jsonl"})
    write(tmp_path / "config.local.yaml", {"tracker": "google", "postings_file": None})
    cfg, used = load_config(str(base))
    assert cfg == {"tracker": "google", "postings_file": None}
    assert used == [str(base), str(tmp_path / "config.local.yaml")]


def test_no_overlay_when_absent_or_disabled(tmp_path):
    base = write(tmp_path / "config.yaml", {"tracker": "excel"})
    assert load_config(str(base)) == ({"tracker": "excel"}, [str(base)])
    write(tmp_path / "config.local.yaml", {"tracker": "google"})
    assert load_config(str(base), local=None)[0] == {"tracker": "excel"}


def test_explicit_overlay_must_exist(tmp_path):
    base = write(tmp_path / "config.yaml", {})
    with pytest.raises(FileNotFoundError):
        load_config(str(base), local=str(tmp_path / "missing.yaml"))


def test_committed_config_has_no_personal_data_and_points_at_examples():
    """Guard: the committed config must run on the fictional sample, not anyone's real data."""
    text = (REPO / "config.yaml").read_text(encoding="utf-8")
    assert "docs.google.com" not in text
    cfg, _ = load_config(str(REPO / "config.yaml"), local=None)
    assert cfg["exclude_companies"] == []
    assert cfg["resume_path"].startswith("examples/")
    assert cfg["postings_file"].startswith("examples/")
    assert cfg["tracker"] == "excel"
    assert (REPO / cfg["resume_path"]).exists()
    assert (REPO / cfg["postings_file"]).exists()
