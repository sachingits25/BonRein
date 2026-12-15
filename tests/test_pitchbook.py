import io

from openpyxl import load_workbook
from pptx import Presentation

from bonrein.ib import pitchbook as pb
from bonrein.ib.export import Deck


def test_pitchbook_demo_builds_all_files():
    from bonrein.ib.core import REGISTRY
    import bonrein.ib.api  # noqa: F401
    t = REGISTRY["pitchbook"]
    r = t.run(t.inputs({"ticker": "DEMO", "banker": "Test Banker", "sec_lbo": True}))
    prs = Presentation(io.BytesIO(r.data["pptx"]))
    texts = " ".join(sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame)
    assert len(prs.slides) >= 10 and "Test Banker" in texts and "Not investment advice" in texts
    assert r.data["pdf"][:4] == b"%PDF"
    wb = load_workbook(io.BytesIO(r.excel))
    assert len(wb.sheetnames) == len(set(wb.sheetnames)) >= 5
    assert any(n.startswith("dcf") for n in wb.sheetnames)


def test_section_failure_is_skipped(monkeypatch):
    real = pb.run_section

    def boom(tid, ticker):
        if tid == "comps":
            raise RuntimeError("no peers")
        return real(tid, ticker)
    monkeypatch.setattr(pb, "run_section", boom)
    res, errs = pb.gather("DEMO", ["tearsheet", "comps"])
    assert list(res) == ["tearsheet"] and "no peers" in errs[0]


def test_deck_with_template(tmp_path):
    p = tmp_path / "t.pptx"
    Presentation().save(p)
    d = Deck(str(p))
    d.bullets("x", ["a"])
    assert len(Presentation(io.BytesIO(d.save())).slides) == 1


def test_slide_columns_keeps_multiples():
    import pandas as pd
    from bonrein.ib.core import Table
    df = pd.DataFrame({c: [1] for c in ["Ticker", "Company", "Market cap", "EV", "Revenue", "EBITDA", "Net income", "Revenue growth", "EBITDA margin",
                                         "EV/EBITDA", "EV/Revenue", "P/E", "P/B"]})
    cols = list(pb.slide_columns(Table("x", df)).df.columns)
    assert "EV/EBITDA" in cols and "P/E" in cols and len(cols) <= 9
