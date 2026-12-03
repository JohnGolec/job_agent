from types import SimpleNamespace

import pytest

from budget import BudgetedClient, BudgetExceeded, TokenBudget


def usage(i=0, o=0, cw=0, cr=0):
    return SimpleNamespace(input_tokens=i, output_tokens=o, cache_creation_input_tokens=cw, cache_read_input_tokens=cr)


class Inner:
    def __init__(self, u):
        self.u, self.n = u, 0

    def create(self, **kw):
        self.n += 1
        return SimpleNamespace(usage=self.u)

    parse = create


def test_counts_every_call_by_model():
    b = TokenBudget(limit=None)
    c = BudgetedClient(SimpleNamespace(messages=Inner(usage(100, 20, 5, 50))), b)
    c.messages.create(model="m1")
    c.messages.parse(model="m2")
    assert b.calls == 2 and b.used == 350 and b.remaining is None
    assert b.by_model["m1"] == {"input": 100, "cache_write": 5, "cache_read": 50, "output": 20}


def test_refuses_calls_once_the_budget_is_spent():
    inner = Inner(usage(600, 0))
    b = TokenBudget(limit=1000)
    c = BudgetedClient(SimpleNamespace(messages=inner), b)
    c.messages.create(model="m")        # 600 used
    c.messages.create(model="m")        # starts under budget, ends at 1200
    with pytest.raises(BudgetExceeded):
        c.messages.parse(model="m")
    assert inner.n == 2 and b.remaining == 0


PRICING = {"claude-sonnet-5-5": {"input": 2.0, "output": 10.0, "cache_write": 2.5, "cache_read": 0.2}}


def test_cost_estimate():
    b = TokenBudget(limit=None)
    b.add("claude-sonnet-5-5", usage(i=1_000_000, o=100_000, cw=0, cr=500_000))
    assert b.cost(PRICING) == pytest.approx(2.0 + 1.0 + 0.1)
    assert "~$3.10" in b.describe(PRICING)
    assert b.record(PRICING)["est_cost_usd"] == 3.1
    b.add("unknown-model", usage(i=1))
    assert b.cost(PRICING) is None and "~$" not in b.describe(PRICING)


def test_usage_log_appends_json_lines(tmp_path):
    from budget import log_usage
    p = tmp_path / "logs" / "usage.jsonl"
    log_usage(p, {"mode": "pipeline", "calls": 3})
    log_usage(p, {"mode": "eval", "calls": 5})
    lines = [__import__("json").loads(x) for x in p.read_text().splitlines()]
    assert [x["mode"] for x in lines] == ["pipeline", "eval"] and all("ts" in x for x in lines)
    log_usage(None, {"mode": "x"})  # disabled: no error
