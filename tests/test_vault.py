"""The vault is encrypted on disk, refuses wrong keys, stores money exactly, dedupes imports, and can export/delete all."""
import secrets

import pytest

from tracker import vault as V


@pytest.fixture
def mem_keyring(monkeypatch):
    store = {}

    class KR:
        def get_password(self, s, n): return store.get((s, n))
        def set_password(self, s, n, v): store[(s, n)] = v
        def delete_password(self, s, n): store.pop((s, n))
    monkeypatch.setattr(V, "_keyring", lambda: KR())
    return store


@pytest.fixture
def vault(tmp_path, mem_keyring):
    v = V.Vault(tmp_path / "v.db")
    yield v
    try:
        v.close()
    except Exception:
        pass


def test_file_on_disk_is_unreadable(vault, tmp_path):
    a = vault.add_account("bank", "Savings", "Example Bank", "XXXX4321")
    vault.add_transactions(a, [{"date": "2026-01-05", "amount_paise": 123456, "description": "SWIGGY BANGALORE"}])
    vault.c.execute("pragma wal_checkpoint(TRUNCATE)")
    raw = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert b"SWIGGY" not in raw and b"Savings" not in raw and b"SQLite format" not in raw
    assert b"4321" not in raw


def test_wrong_key_refuses_to_open(vault, tmp_path):
    vault.add_account("bank", "Savings")
    vault.close()
    with pytest.raises(V.VaultLocked):
        V.Vault(tmp_path / "v.db", key=secrets.token_bytes(32))


def test_plain_sqlite_cannot_read_it(vault, tmp_path):
    import sqlite3
    vault.add_account("bank", "Savings")
    vault.close()
    with pytest.raises(sqlite3.DatabaseError):
        sqlite3.connect(tmp_path / "v.db").execute("select * from accounts").fetchall()


def test_key_lives_in_keychain_not_on_disk(vault, mem_keyring, tmp_path):
    (k,) = mem_keyring.values()
    assert len(bytes.fromhex(k)) == 32
    raw = b"".join(p.read_bytes() for p in tmp_path.iterdir())
    assert k.encode() not in raw and bytes.fromhex(k) not in raw


def test_full_account_numbers_are_refused(vault):
    with pytest.raises(ValueError):
        vault.add_account("bank", "Savings", mask="123456789012")


def test_reimport_creates_no_duplicates_but_manual_twins_survive(vault):
    a = vault.add_account("bank", "Savings", opening_paise=V.paise("10,000"))
    rows = [{"date": "2026-01-0%d" % i, "amount_paise": -i * 100, "description": "x", "fingerprint": f"fp{i}"} for i in range(1, 6)]
    assert vault.add_transactions(a, rows, source="import") == (5, 0)
    assert vault.add_transactions(a, rows, source="import") == (0, 5)
    coffee = {"date": "2026-01-10", "amount_paise": -12000, "description": "Coffee"}
    vault.add_transactions(a, [coffee]); vault.add_transactions(a, [coffee])
    # 10,000.00 - (1+2+3+4+5) - 120 - 120 = 9,745.00
    assert vault.balance_paise(a) == 974500


def test_money_is_exact():
    assert V.paise("1,23,456.78") == 12345678
    assert V.paise("0.1") + V.paise("0.2") == V.paise("0.3")
    assert V.rupees(12345678) == "₹1,23,456.78"
    assert V.rupees(-500) == "-₹5.00"
    assert V.rupees(100000000000) == "₹1,00,00,00,000.00"


def test_export_and_delete_everything(vault, mem_keyring, tmp_path):
    vault.add_account("bank", "Savings")
    vault.consent("store_personal_data", True)
    e = vault.export_all()
    assert e["accounts"][0]["name"] == "Savings" and e["consents"][0]["granted"] == 1
    assert any(r["action"] == "export" for r in vault.export_all()["access_log"])
    vault.delete_everything()
    assert not any(tmp_path.iterdir()) and not mem_keyring


def test_access_log_never_holds_values(vault):
    a = vault.add_account("bank", "Secret Savings", mask="XXXX9876")
    vault.add_transactions(a, [{"date": "2026-01-05", "amount_paise": 987654, "description": "SALARY ACME"}])
    log = str(vault.q("select * from access_log"))
    assert "9876" not in log and "Secret" not in log and "ACME" not in log


def test_consent_latest_wins(vault):
    assert not vault.has_consent("ai")
    vault.consent("ai", True); vault.consent("ai", False)
    assert not vault.has_consent("ai")
