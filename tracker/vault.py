"""The encrypted personal vault: every rupee, account and goal lives here, on this computer only.

* File: data/vault.db, encrypted with SQLCipher (AES-256 per page + HMAC). Without the key it is random bytes.
* Key: 32 random bytes made on first run and kept in the operating system keychain (Windows Credential Manager)
  under service "Bonrein vault". It is never written to a file, a log, a URL or an AI request.
* Money: integer paise, so totals are exact to the paisa.
* If SQLCipher is missing or the key is wrong, the vault refuses to open. It never falls back to plain SQLite.
* Access log: every read/write of personal data is logged (what, when, which device), kept 1 year (DPDP).
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import sqlcipher3

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PATH = ROOT / "data" / "vault.db"
SERVICE = "Bonrein vault"
LOG_KEEP_DAYS = 366


class VaultLocked(RuntimeError):
    pass


def _keyring():
    import keyring
    return keyring


def get_or_create_key(name: str = "vault-key", create: bool = True) -> bytes:
    kr = _keyring()
    hexkey = kr.get_password(SERVICE, name)
    if hexkey is None:
        if not create:
            raise VaultLocked("No vault key in the system keychain.")
        hexkey = secrets.token_hex(32)
        kr.set_password(SERVICE, name, hexkey)
    return bytes.fromhex(hexkey)


SCHEMA = """
create table if not exists accounts(
  id integer primary key, kind text not null, name text not null, institution text, mask text,
  currency text default 'INR', opening_paise integer default 0, created text, archived integer default 0);
create table if not exists transactions(
  id integer primary key, account_id integer references accounts(id), date text not null, amount_paise integer not null,
  description text, category text, ref text, fingerprint text unique, source text, created text, note text);
create table if not exists holdings(
  id integer primary key, account_id integer references accounts(id), kind text not null, symbol text, name text,
  isin text, units text not null, cost_paise integer, as_of text, unique(account_id, kind, symbol));
create table if not exists assets(
  id integer primary key, kind text not null, name text not null, value_paise integer not null, as_of text,
  rate_pct real, maturity text, note text);
create table if not exists liabilities(
  id integer primary key, kind text not null, name text not null, outstanding_paise integer not null, rate_pct real,
  emi_paise integer, as_of text, note text);
create table if not exists goals(
  id integer primary key, name text not null, target_paise integer not null, target_date text, saved_paise integer default 0,
  monthly_paise integer default 0, priority integer default 1);
create table if not exists subscriptions(
  id integer primary key, name text, amount_paise integer, every text, next_date text, account_id integer);
create table if not exists journal(
  id integer primary key, created text, ticker text, decision text, reason text, model_p_up real, horizon_days integer,
  price_then real, checked_on text, price_after real);
create table if not exists policies(
  id integer primary key, kind text not null, name text not null, insurer text, cover_paise integer not null default 0,
  premium_paise integer not null default 0, every text not null default 'year', next_due text, ends text,
  value_paise integer, value_as_of text, created text);
create table if not exists watchlist(id integer primary key, ticker text unique, added text);
create table if not exists settings(k text primary key, v text);
create table if not exists consents(id integer primary key, purpose text, granted integer, at text);
create table if not exists access_log(id integer primary key, at text, device text, action text, what text);
create table if not exists imports(id integer primary key, at text, filename_hash text, source text, added integer, skipped integer);
"""


class Vault:
    """Thread-safe wrapper. Use `with vault.tx() as c:` for writes."""

    def __init__(self, path: Path | str = DEFAULT_PATH, key: bytes | None = None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._key = key if key is not None else get_or_create_key()
        if len(self._key) != 32:
            raise VaultLocked("Vault key must be 256 bits.")
        self._lock = threading.RLock()
        self.c = self._open()
        self.device = "this computer"

    def _open(self):
        c = sqlcipher3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        c.execute(f"pragma key = \"x'{self._key.hex()}'\"")
        try:
            c.execute("select count(*) from sqlite_master").fetchone()
        except sqlcipher3.DatabaseError as e:
            c.close()
            raise VaultLocked("The vault could not be opened with the key in the keychain.") from e
        ver = c.execute("pragma cipher_version").fetchone()
        if not ver or not ver[0]:
            c.close()
            raise VaultLocked("SQLCipher is not active; refusing to store data unencrypted.")
        c.execute("pragma foreign_keys = ON")
        c.execute("pragma journal_mode = WAL")
        c.executescript(SCHEMA)
        return c

    def close(self):
        with self._lock:
            self.c.close()

    @contextmanager
    def tx(self):
        with self._lock:
            self.c.execute("begin immediate")
            try:
                yield self.c
                self.c.execute("commit")
            except BaseException:
                self.c.execute("rollback")
                raise

    def q(self, sql, args=()):
        with self._lock:
            cur = self.c.execute(sql, args)
            cols = [d[0] for d in cur.description] if cur.description else []
            return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ---------------------------------------------------------------- audit + consent (DPDP)
    def log(self, action: str, what: str):
        """What was touched, never the values themselves."""
        now = datetime.now(timezone.utc)
        with self._lock:
            self.c.execute("insert into access_log(at, device, action, what) values(?,?,?,?)",
                           (now.isoformat(timespec="seconds"), self.device, action, what[:80]))
            self.c.execute("delete from access_log where at < ?", ((now - timedelta(days=LOG_KEEP_DAYS)).isoformat(),))

    def consent(self, purpose: str, granted: bool):
        with self.tx() as c:
            c.execute("insert into consents(purpose, granted, at) values(?,?,?)",
                      (purpose, int(granted), datetime.now(timezone.utc).isoformat(timespec="seconds")))

    def has_consent(self, purpose: str) -> bool:
        r = self.q("select granted from consents where purpose=? order by id desc limit 1", (purpose,))
        return bool(r and r[0]["granted"])

    def setting(self, k, default=None):
        r = self.q("select v from settings where k=?", (k,))
        return json.loads(r[0]["v"]) if r else default

    def set_setting(self, k, v):
        with self.tx() as c:
            c.execute("insert into settings(k, v) values(?, ?) on conflict(k) do update set v=excluded.v", (k, json.dumps(v)))

    # ---------------------------------------------------------------- accounts + transactions
    def add_account(self, kind, name, institution=None, mask=None, opening_paise=0, currency="INR") -> int:
        if mask and len("".join(ch for ch in mask if ch.isdigit())) > 4:
            raise ValueError("Store only the last 4 digits of an account number.")
        with self.tx() as c:
            cur = c.execute("insert into accounts(kind, name, institution, mask, currency, opening_paise, created) values(?,?,?,?,?,?,?)",
                            (kind, name, institution, mask, currency, int(opening_paise), _now()))
        self.log("add", "account")
        return cur.lastrowid

    def add_transactions(self, account_id: int, txns, source="manual") -> tuple[int, int]:
        """Insert transactions; rows whose fingerprint already exists are skipped. Returns (added, skipped)."""
        added = skipped = 0
        with self.tx() as c:
            for t in txns:
                fp = _get(t, "fingerprint") or _manual_fp(account_id, t)
                try:
                    c.execute("insert into transactions(account_id, date, amount_paise, description, category, ref, fingerprint, source, created, note)"
                              " values(?,?,?,?,?,?,?,?,?,?)",
                              (account_id, str(_get(t, "date")), int(_get(t, "amount_paise")), _get(t, "description"), _get(t, "category"),
                               _get(t, "ref"), fp, source, _now(), _get(t, "note")))
                    added += 1
                except sqlcipher3.IntegrityError:
                    skipped += 1
        self.log("import" if source != "manual" else "add", f"{added} transactions")
        return added, skipped

    def balance_paise(self, account_id: int) -> int:
        r = self.q("select a.opening_paise + coalesce((select sum(amount_paise) from transactions t where t.account_id=a.id), 0) b"
                   " from accounts a where a.id=?", (account_id,))
        return int(r[0]["b"]) if r else 0

    # ---------------------------------------------------------------- privacy actions
    def export_all(self) -> dict:
        """Everything about the user, readable (one tap: Export everything)."""
        out = {}
        for (t,) in self.c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'").fetchall():
            out[t] = self.q(f"select * from {t}")  # table names come from sqlite_master, not user input
        self.log("export", "everything")
        return out

    def delete_everything(self):
        """One tap: Delete everything. Closes the vault, deletes the file and its WAL, and forgets the key."""
        with self._lock:
            self.c.close()
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(self.path) + suffix)
                if p.exists():
                    p.unlink()
        try:
            _keyring().delete_password(SERVICE, "vault-key")
        except Exception:
            pass


def _get(t, k):
    return t.get(k) if isinstance(t, dict) else getattr(t, k, None)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _manual_fp(account_id, t):
    """Manual entries get a random fingerprint: two identical coffees on the same day are both real."""
    return "m:" + secrets.token_hex(16)


MAX_PAISE = 10 ** 12          # Rs 1,000 crore per entry. A million such rows still sum below SQLite's int64 limit,
                              # so no total can overflow and brick the Home / Accounts / Tax screens.
_AMOUNT = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


def paise(rupees: str | int | float) -> int:
    """'1,23,456.78' -> 12345678. Decimal only, never float arithmetic on money. ASCII digits only (Decimal would also
    take '١٢٣'); anything above MAX_PAISE is refused."""
    from decimal import ROUND_HALF_UP, Decimal
    s = str(rupees).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
    if not _AMOUNT.fullmatch(s):
        raise ValueError("Not an amount")
    p = int((Decimal(s) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if abs(p) > MAX_PAISE:
        raise ValueError("Amount too large")
    return p


def rupees(p: int) -> str:
    """Indian grouping: 12345678 paise -> '₹1,23,456.78'."""
    neg, p = p < 0, abs(int(p))
    r, ps = divmod(p, 100)
    s = str(r)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups + [tail])
    return ("-" if neg else "") + f"₹{s}.{ps:02d}"
