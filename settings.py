"""Load config.yaml with an optional personal overlay (config.local.yaml).

config.yaml is committed and, as shipped, runs on the fictional sample in
examples/. config.local.yaml is gitignored and holds your own resume link,
tracker and exclusions. Keys in the overlay win: nested mappings merge,
everything else (lists, strings, null) replaces.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

LOCAL_NAME = "config.local.yaml"


def deep_merge(base: dict, override: dict) -> dict:
    """Return a new dict: override on top of base, merging nested dicts."""
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a YAML mapping at the top level")
    return data


def load_config(path: str = "config.yaml", local: str | None = "auto") -> tuple[dict[str, Any], list[str]]:
    """Load path, then layer the overlay on top.

    local="auto" uses config.local.yaml next to path if it exists; None skips the
    overlay; any other value is an explicit overlay path, which must exist.
    Returns (config, list of files loaded) so callers can say what was used.
    """
    base_path = Path(path)
    cfg = _read_yaml(base_path)
    used = [str(base_path)]
    if local is None:
        return cfg, used
    local_path = base_path.with_name(LOCAL_NAME) if local == "auto" else Path(local)
    if local != "auto" and not local_path.exists():
        raise FileNotFoundError(f"Overlay config not found: {local_path}")
    if local_path.exists():
        cfg = deep_merge(cfg, _read_yaml(local_path))
        used.append(str(local_path))
    return cfg, used
