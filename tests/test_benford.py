"""Benford's Law fraud checker: expected proportions, digit extraction, MAD verdicts and the planted fraud in the sample."""
import numpy as np
import pandas as pd
import pytest

from bonrein.ib import benford as b


def test_expected_proportions():
    e = b.expected()
    assert e[1] == pytest.approx(0.30103, abs=1e-5)
    assert e[9] == pytest.approx(0.04576, abs=1e-5)
    assert e.sum() == pytest.approx(1.0)
    assert b.expected("two").sum() == pytest.approx(1.0)
    assert b.expected("two")[10] == pytest.approx(np.log10(1 + 1 / 10))


def test_leading_digits():
    assert b.leading([123, 0.0456, 9.99, 3, -7000, 0, None, "abc"]).tolist() == [1, 4, 9, 3, 7]
    assert b.leading([1234, 99.5, 10, 5], "two").tolist() == [12, 99, 10]  # 5 dropped: below 10
    assert b.leading([0.3, 3000, 300000]).tolist() == [3, 3, 3]  # float error does not turn 3 into 2


def test_benford_data_conforms_and_flat_data_does_not():
    rng = np.random.default_rng(1)
    good = b.analyse(10 ** rng.uniform(0, 5, 20000))
    assert good["verdict"] == "Close conformity"
    flat = b.analyse(rng.uniform(1000, 9999, 5000))  # every first digit equally likely: not Benford
    assert flat["verdict"] == "Nonconformity"
    assert flat["mad"] > 0.015


def test_verdict_thresholds():
    assert b.verdict(0.005) == "Close conformity"
    assert b.verdict(0.010) == "Acceptable conformity"
    assert b.verdict(0.013) == "Marginally acceptable"
    assert b.verdict(0.020) == "Nonconformity"
    assert b.verdict(0.0015, "two") == "Acceptable conformity"


def test_sample_ledger_catches_planted_vendor():
    r = b.run_benford({"test": "First digit", "min_amount": 10})
    flags = next(t for t in r.tables if t.name == "Digit analysis").df
    assert flags.loc[flags["Digit"] == 4, "Flag"].item() == "Too many"
    by = next(t for t in r.tables if t.name.startswith("By ")).df
    assert by.iloc[0]["Vendor"] == "Sunrise Traders"


def test_column_detection_and_errors(tmp_path):
    df = pd.DataFrame({"Invoice No": range(100), "Party": ["A", "B"] * 50, "Net Amount": 10 ** np.linspace(1, 4, 100)})
    assert b.pick_column(df, "", "amount") == "Net Amount"
    assert b.pick_column(df, "", "group") == "Party"
    assert b.pick_column(df, "amount", "amount") == "Net Amount"
    with pytest.raises(ValueError):
        b.pick_column(df, "nope", "amount")
