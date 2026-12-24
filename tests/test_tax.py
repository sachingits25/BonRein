"""Income tax estimate, FY 2025-26 rules, checked by hand."""
from tracker import tax as T

R = 100  # paise per rupee


def test_new_regime_nil_up_to_12_lakh_taxable():
    # 12,75,000 salary - 75,000 standard deduction = 12,00,000 taxable -> rebate -> nil
    assert T.regime_tax(1_275_000 * R, "new")["tax_paise"] == 0


def test_new_regime_15_lakh():
    # taxable 14,25,000: 4-8L 5% = 20,000; 8-12L 10% = 40,000; 12-14.25L 15% = 33,750 -> 93,750 + 4% cess 3,750 = 97,500
    r = T.regime_tax(1_500_000 * R, "new")
    assert r["taxable_paise"] == 1_425_000 * R and r["tax_paise"] == 97_500 * R


def test_new_regime_marginal_relief():
    # taxable 12,10,000: slab tax 61,500 but tax may not exceed the 10,000 earned above 12L -> 10,000 + cess 400
    assert T.regime_tax(1_285_000 * R, "new")["tax_paise"] == 10_400 * R


def test_old_regime_with_deductions():
    # 10,00,000 - 50,000 std - 1,50,000 (80C) - 25,000 (80D) = 7,75,000 taxable
    # 2.5-5L 5% = 12,500; 5-7.75L 20% = 55,000 -> 67,500 + cess 2,700 = 70,200
    e = T.estimate(1_000_000 * R, c80_paise=200_000 * R, d80_paise=30_000 * R)
    assert e["old"]["taxable_paise"] == 775_000 * R and e["old"]["tax_paise"] == 70_200 * R
    assert e["deductions_used"]["80C"] == 150_000 * R                 # capped at 1.5 lakh
    assert e["new"]["tax_paise"] == 0 and e["lower"] == "new" and e["saving_paise"] == 70_200 * R
    assert e["year"] == "FY 2025-26"


def test_old_regime_can_win_with_big_deductions():
    # 25L salary: new taxable 24.25L -> 20k+40k+60k+80k+100k + 30% of 25k (7,500) = 3,07,500 + cess 12,300 = 3,19,800
    e = T.estimate(2_500_000 * R, c80_paise=150_000 * R, d80_paise=25_000 * R, nps_paise=50_000 * R)
    assert e["new"]["tax_paise"] == 319_800 * R
    # old: 25L - 50k - 2.25L = 22.25L: 12,500 + 1,00,000 + 30% of 12.25L (3,67,500) = 4,80,000 + cess 19,200 = 4,99,200
    assert e["old"]["tax_paise"] == 499_200 * R and e["lower"] == "new"


def test_surcharge_is_flagged_not_hidden():
    assert any("Surcharge applies" in n for n in T.estimate(6_000_000 * R)["notes"])


def test_mid_year_salary_is_projected_to_twelve_months(tmp_path):
    """Beginner review: 9 months of salary (Rs 6.65 L) showed Rs 0 tax; the year's salary is ~Rs 8.9 L."""
    from datetime import date as _d
    from tracker import tax as T
    from tracker.vault import Vault
    v = Vault(tmp_path / "v.db", key=b"t" * 32)
    with v.tx() as c:
        c.execute("insert into accounts(kind, name) values('bank','A')")
        for i, m in enumerate([4, 5, 6, 7, 8, 9, 10, 11, 12]):
            c.execute("insert into transactions(account_id, date, amount_paise, category, fingerprint) values(1,?,?,?,?)",
                      (f"2026-{m:02d}-01", 73_889_00, "Salary", f"s{i}"))
    seen = T.from_vault(v, "2026-04-01", "2027-03-31", today=_d(2026, 12, 21))
    assert seen["projected"] and seen["salary_months"] == 9
    assert seen["salary_seen_paise"] == 9 * 73_889_00 and seen["salary_paise"] == 12 * 73_889_00
    # second beginner pass: the note wrote "Rs 665,001" and "2026-04-01" beside "₹6,65,001" on the same card
    assert "₹6,65,001" in seen["source"] and "1 Apr 2026 to 31 Mar 2027" in seen["source"]
    assert "Rs " not in seen["source"] and "2026-04-01" not in seen["source"]
    done = T.from_vault(v, "2026-04-01", "2027-03-31", today=_d(2027, 4, 5))       # year over: what was paid, no projection
    assert not done["projected"] and done["salary_paise"] == 9 * 73_889_00
    v.close()
