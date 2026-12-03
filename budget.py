"""A per-run token budget enforced on every Claude call.

BudgetedClient wraps the Anthropic client. Each messages.create / messages.parse call is
checked against the budget before it is sent, and its usage is added after. Because
extraction, tailoring and the verifier all call through the same client object, one budget
covers the whole run, including calls made inside agent tools.

The budget counts input tokens (uncached, cache writes and cache reads) plus output tokens.
A call that starts under budget may finish over it; the next call is refused.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class TokenBudget:
    limit: int | None
    calls: int = 0
    by_model: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def used(self) -> int:
        return sum(sum(v.values()) for v in self.by_model.values())

    @property
    def remaining(self) -> int | None:
        return None if self.limit is None else max(self.limit - self.used, 0)

    def check(self) -> None:
        if self.limit is not None and self.used >= self.limit:
            raise BudgetExceeded(f"token budget used up ({self.used:,} of {self.limit:,})")

    def cost(self, pricing: dict) -> float | None:
        """Estimated USD cost from per-million-token prices; None if a model has no price."""
        total = 0.0
        for model, t in self.by_model.items():
            p = (pricing or {}).get(model)
            if not p:
                return None
            total += sum(t[k] * p.get(k, 0.0) for k in ("input", "cache_write", "cache_read", "output")) / 1e6
        return total

    def describe(self, pricing: dict) -> str:
        c = self.cost(pricing)
        return f"{self.used:,} tokens in {self.calls} Claude calls" + (f", ~${c:.2f}" if c is not None else "")

    def record(self, pricing: dict) -> dict:
        c = self.cost(pricing)
        return {"calls": self.calls, "total_tokens": self.used, "by_model": self.by_model,
                "est_cost_usd": None if c is None else round(c, 4)}

    def add(self, model: str, usage) -> None:
        self.calls += 1
        m = self.by_model.setdefault(model, {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0})
        m["input"] += getattr(usage, "input_tokens", 0) or 0
        m["cache_write"] += getattr(usage, "cache_creation_input_tokens", 0) or 0
        m["cache_read"] += getattr(usage, "cache_read_input_tokens", 0) or 0
        m["output"] += getattr(usage, "output_tokens", 0) or 0


class _Messages:
    def __init__(self, inner, budget: TokenBudget):
        self._inner, self._budget = inner, budget

    def _call(self, method: str, **kwargs):
        self._budget.check()
        resp = getattr(self._inner, method)(**kwargs)
        self._budget.add(kwargs.get("model", "?"), getattr(resp, "usage", None))
        return resp

    def create(self, **kwargs):
        return self._call("create", **kwargs)

    def parse(self, **kwargs):
        return self._call("parse", **kwargs)


class BudgetedClient:
    def __init__(self, client, budget: TokenBudget):
        self.budget = budget
        self.messages = _Messages(client.messages, budget)


def log_usage(path: str | Path | None, entry: dict) -> None:
    """Append one JSON line per run (no personal data: counts, versions, cost)."""
    if not path:
        return
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": datetime.now(UTC).isoformat(timespec="seconds"), **entry}) + "\n")
