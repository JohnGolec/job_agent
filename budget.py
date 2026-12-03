"""A per-run token budget enforced on every Claude call.

BudgetedClient wraps the Anthropic client. Each messages.create / messages.parse call is
checked against the budget before it is sent, and its usage is added after. Because
extraction, tailoring and the verifier all call through the same client object, one budget
covers the whole run, including calls made inside agent tools.

The budget counts input tokens (uncached, cache writes and cache reads) plus output tokens.
A call that starts under budget may finish over it; the next call is refused.
"""
from __future__ import annotations

from dataclasses import dataclass, field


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
