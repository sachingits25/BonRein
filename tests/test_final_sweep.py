"""Final sweep (2026-12-25): impossible inputs are refused with a reason instead of giving a confident wrong number."""
import pytest

import bonrein.ib.api  # noqa: F401  (registers the tools)
from bonrein.ib import data
from bonrein.ib.core import REGISTRY


def run(tool, **x):
    t = REGISTRY[tool]
    pre = {k: v for k, v in t.prefill(t.inputs(dict(x))).items() if not k.startswith("_")}
    return t.run(t.inputs({**pre, **x}))


@pytest.fixture(autouse=True)
def offline():
    was = data.is_offline()
    data.set_offline(True)
    yield
    data.set_offline(was)


@pytest.mark.parametrize("bad, msg", [
    ({"base_revenue": -1000}, "revenue can't be negative"),
    ({"tax_rate": 1.5}, "Tax rate"),
    ({"tax_rate": -0.1}, "Tax rate"),
    ({"tv_method": "Exit multiple", "exit_multiple": -5}, "exit EV/EBITDA multiple"),
    ({"tv_method": "Average of both", "exit_multiple": 0}, "exit EV/EBITDA multiple"),
])
def test_dcf_refuses_impossible_inputs(bad, msg):
    with pytest.raises(ValueError, match=msg):
        run("dcf", ticker="DEMO", **bad)


def test_dcf_normal_inputs_still_work():
    r = run("dcf", ticker="DEMO")
    assert next(m for m in r.metrics if m["label"] == "Value per share")["value"] > 0
    # an exit multiple is irrelevant (and may be blank) under Gordon growth
    assert run("dcf", ticker="DEMO", tv_method="Gordon growth", exit_multiple=0).metrics
