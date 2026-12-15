"""Every tool, run the way the page runs it (prefill, then run), must either return a result that serialises and exports,
or fail with a plain-English ValueError: never a KeyError/TypeError traceback."""
import json

import pytest

import bonrein.ib.api  # noqa: F401  (registers every tool)
from bonrein.ib.core import REGISTRY, jsonable

SLOW = {"pitchbook", "note", "football"}  # covered by their own tests


def run_like_page(t, ticker):
    x = t.inputs({"ticker": ticker} if any(f.name == "ticker" for f in t.fields) else {})
    if t.prefill:
        pre = t.prefill(x) or {}
        x = t.inputs({**x, **{k: v for k, v in pre.items() if not k.startswith("_")}})
    return t.run(x)


@pytest.mark.parametrize("tid", sorted(set(REGISTRY) - SLOW))
def test_tool_on_demo_data(tid):
    t = REGISTRY[tid]
    try:
        r = run_like_page(t, "DEMO")
    except ValueError:
        return  # a clear message for missing inputs is acceptable
    json.dumps(jsonable(r.to_json()))
    if r.tables:
        assert r.to_excel()[:2] == b"PK"


@pytest.mark.parametrize("tid", sorted(tid for tid in set(REGISTRY) - SLOW if any(f.name == "ticker" for f in REGISTRY[tid].fields)))
def test_tool_on_unknown_ticker(tid):
    t = REGISTRY[tid]
    try:
        r = run_like_page(t, "ZZNOTREAL99")
    except ValueError as e:
        assert str(e)  # message for the user
        return
    json.dumps(jsonable(r.to_json()))


def test_every_tool_has_help():
    for t in REGISTRY.values():
        assert t.desc and len(t.desc) > 30, t.id
        assert t.group and t.name
        for f in t.fields:
            assert f.label, (t.id, f.name)
