import time

import pyotp
import pytest

from tracker import auth as A
from tracker import vault as V


@pytest.fixture
def auth(tmp_path, monkeypatch):
    store = {}

    class KR:
        def get_password(self, s, n): return store.get((s, n))
        def set_password(self, s, n, v): store[(s, n)] = v
        def delete_password(self, s, n): store.pop((s, n))
    monkeypatch.setattr(V, "_keyring", lambda: KR())
    v = V.Vault(tmp_path / "v.db")
    yield A.Auth(v)
    v.close()


def setup_totp(auth):
    s = auth.totp_begin()["secret"]
    assert auth.totp_confirm(pyotp.TOTP(s).now())
    return pyotp.TOTP(s)


def test_totp_needs_a_correct_first_code(auth):
    s = auth.totp_begin()["secret"]
    wrong = str((int(pyotp.TOTP(s).now()) + 1) % 1_000_000).zfill(6)
    assert not auth.totp_confirm(wrong)
    assert not auth.is_set_up()
    assert auth.totp_confirm(pyotp.TOTP(s).now()) and auth.methods()["totp"]


def test_totp_login_and_no_replay(auth):
    t = setup_totp(auth)
    auth.vault.set_setting("totp_last_step", 0)
    code = t.now()
    tok = auth.login_totp(code, "Mozilla/5.0 (Windows NT 10.0) Chrome/120")
    assert tok and auth.check(tok)
    assert auth.login_totp(code) is None          # the same code can't be used twice


def test_wrong_codes_lock_out(auth):
    t = setup_totp(auth)
    for _ in range(A.MAX_FAILS):
        assert auth.login_totp("12345x") is None
    assert auth.login_totp(t.now()) is None       # even the right code is refused while locked out
    assert auth._locked_out() > 0


def test_tokens_are_stored_hashed(auth):
    setup_totp(auth)
    auth.vault.set_setting("totp_last_step", 0)
    tok = auth.login_totp(pyotp.TOTP(auth.vault.setting("totp_secret")).now())
    rows = auth.vault.q("select token_hash from auth_sessions")
    assert rows and tok not in str(rows)


def test_idle_auto_lock_and_device_list(auth, monkeypatch):
    t = setup_totp(auth)
    auth.vault.set_setting("totp_last_step", 0)
    tok = auth.login_totp(t.now(), "Mozilla/5.0 (Linux; Android 14) Chrome/120 Mobile")
    d = auth.devices(tok)
    assert d[0]["device"] == "Chrome on Android" and d[0]["this_device"]
    real = time.time
    monkeypatch.setattr(A.time, "time", lambda: real() + A.IDLE_LOCK_SECONDS + 5)
    assert not auth.check(tok)
    assert auth.devices() == []


def test_sign_out_one_device(auth):
    t = setup_totp(auth)
    auth.vault.set_setting("totp_last_step", 0)
    tok = auth.login_totp(t.now())
    auth.sign_out_device(auth.devices()[0]["id"])
    assert not auth.check(tok)
    auth.sign_out_device("'; drop table auth_sessions; --")   # junk ids are ignored
    assert auth.vault.q("select count(*) n from auth_sessions")[0]["n"] == 0


def test_passkey_options_and_bad_credential_rejected(auth):
    import json
    o = json.loads(auth.passkey_register_options("localhost"))
    assert o["rp"]["id"] == "localhost" and o["authenticatorSelection"]["userVerification"] == "required"
    assert not auth.passkey_register_verify({"id": "x", "rawId": "x", "type": "public-key", "response": {}}, "localhost", "http://localhost:8000")
    auth.passkey_login_options("localhost")
    assert auth.login_passkey({"id": "nope"}, "localhost", "http://localhost:8000") is None


def test_device_name_is_coarse():
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36 Edg/131.0"
    assert A.device_name(ua) == "Edge on Windows"


def test_abandoned_sessions_leave_the_device_list(auth, monkeypatch):
    """Beginner review: ~20 copies of 'Edge on Windows' from browsers that never came back."""
    t = setup_totp(auth)
    old = []
    for k in range(3):
        auth.vault.set_setting("totp_last_step", 0)
        old.append(auth.login_totp(t.now(), "Mozilla/5.0 (Windows NT 10.0) Edg/120"))
    real = time.time
    monkeypatch.setattr(A.time, "time", lambda: real() + A.IDLE_LOCK_SECONDS + 5)
    auth.vault.set_setting("totp_last_step", 0)
    fresh = auth.login_totp(t.now(), "Mozilla/5.0 (Windows NT 10.0) Edg/120")
    d = auth.devices(fresh)                       # the three abandoned ones were never checked again
    assert len(d) == 1 and d[0]["this_device"]
    assert all(not auth.check(x) for x in old)
