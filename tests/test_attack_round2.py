"""Attacker round 2 (fresh reviewer): each hole it proved, now closed. See DECISIONS.md."""
import pyotp
import pytest

from tests.test_me_api import H, sign_up
from tests.test_me_screens import client  # noqa: F401  (fixture)
from tracker import vault as V
from tracker.importers import core
from tracker.importers.models import ImportFailed


def _acct(c):
    c.post("/api/me/accounts", json={"kind": "bank", "name": "S"}, headers=H)
    return c.get("/api/me/accounts").json()[0]["id"]


def test_huge_amounts_are_refused_and_totals_never_overflow(client):  # noqa: F811
    sign_up(client)
    a = _acct(client)
    for amt in ("90000000000000000", "1e30", "10000000001"):      # 10,000,000,001 rupees > Rs 1,000 crore
        r = client.post("/api/me/transactions", json={"account_id": a, "date": "2026-12-01", "amount": amt}, headers=H)
        assert r.status_code == 400, amt
    assert client.post("/api/me/transactions", json={"account_id": a, "date": "2026-12-01", "amount": "-9999999999.99"},
                       headers=H).status_code == 200                                    # the ceiling itself is allowed
    for u in ("/api/me/accounts", "/api/me/home?offline=1"):
        assert client.get(u).status_code == 200, u
    assert client.post("/api/me/assets", json={"kind": "fd", "name": "x", "value": "1" + "0" * 20}, headers=H).status_code == 400
    assert client.post("/api/me/policies", json={"kind": "term", "name": "x", "cover": "1" + "0" * 20, "premium": "1",
                                                  "next_due": "2027-01-01"}, headers=H).status_code == 400


def test_statement_with_absurd_amount_is_rejected_whole():
    with pytest.raises(ImportFailed):
        core.parse(b"Date,Description,Amount\n01/12/2026,X,-90000000000000000\n", "s.csv")


def test_only_ascii_digits_are_money():
    with pytest.raises(ValueError):
        V.paise("١٢٣")         # Arabic-Indic 123
    assert V.paise("1,23,456.78") == 12345678 and V.paise("₹ -50") == -5000


def test_infinity_and_nan_are_refused(client):  # noqa: F811
    sign_up(client)
    body = '{"ticker":"X.NS","decision":"up","price_then":Infinity}'
    r = client.post("/api/me/journal", content=body, headers={**H, "Content-Type": "application/json"})
    assert r.status_code == 422
    assert client.get("/api/me/journal").status_code == 200


def test_replacing_the_authenticator_needs_the_current_code_and_ends_other_sessions(client):  # noqa: F811
    owner = sign_up(client)                     # owner's secret; this client is now signed in
    s2 = client.post("/api/me/setup/totp/begin", headers=H).json()["secret"]
    r = client.post("/api/me/setup/totp/confirm", json={"code": pyotp.TOTP(s2).now()}, headers=H)
    assert r.status_code == 403                 # an unlocked browser alone can't swap it
    from tracker import api
    v, a = api.services()
    assert a.verify_current_totp(pyotp.TOTP(owner).now())          # the owner's app still works
    # with the current code, replacing works and every other session ends
    v.set_setting("totp_last_step", 0)
    other = a.login_totp(pyotp.TOTP(owner).now(), "thief")
    s3 = client.post("/api/me/setup/totp/begin", headers=H).json()["secret"]
    r = client.post("/api/me/setup/totp/confirm", json={"code": pyotp.TOTP(s3).now(), "current": pyotp.TOTP(owner).now()}, headers=H)
    assert r.status_code == 200
    assert not a.check(other)
