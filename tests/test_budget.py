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
