"""Unlocking the personal vault: passkey (WebAuthn) and/or an authenticator-app code (TOTP), sessions that auto-lock,
and a device list where any session can be signed out.

No passwords exist, so there is nothing to phish or leak. Secrets (the TOTP seed, passkey public keys) live inside
the encrypted vault. Session tokens are 256-bit random values; only their SHA-256 is stored, so a copy of the vault
can't be used to sign in. Failed codes are rate-limited (5 tries, then 5 minutes locked).
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass

import pyotp

from .vault import Vault

IDLE_LOCK_SECONDS = 10 * 60        # auto-lock after 10 minutes without activity (changeable in settings, max 60)
MAX_SESSION_SECONDS = 12 * 3600    # sign in again at least twice a day
MAX_FAILS, LOCKOUT_SECONDS = 5, 300
RP_NAME = "Bonrein"

AUTH_SCHEMA = """
create table if not exists auth_sessions(token_hash text primary key, device text, created real, last_seen real, method text);
create table if not exists auth_passkeys(id text primary key, public_key blob, sign_count integer, device text, created real);
create table if not exists auth_fails(at real);
"""


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def device_name(user_agent: str) -> str:
    """'Chrome on Windows' — coarse, never the full user-agent string."""
    ua = (user_agent or "").lower()
    br = next((n for k, n in (("edg/", "Edge"), ("firefox", "Firefox"), ("chrome", "Chrome"), ("safari", "Safari")) if k in ua), "Browser")
    os_ = next((n for k, n in (("android", "Android"), ("iphone", "iPhone"), ("ipad", "iPad"), ("windows", "Windows"),
                               ("mac os", "Mac"), ("linux", "Linux")) if k in ua), "device")
    return f"{br} on {os_}"


@dataclass
class Auth:
    vault: Vault

    def __post_init__(self):
        self.vault.c.executescript(AUTH_SCHEMA)
        self._challenges: dict[str, tuple[bytes, float]] = {}

    # ------------------------------------------------------------ status
    def methods(self) -> dict:
        return {"passkeys": len(self.vault.q("select id from auth_passkeys")), "totp": bool(self.vault.setting("totp_secret"))}

    def is_set_up(self) -> bool:
        m = self.methods()
        return m["passkeys"] > 0 or m["totp"]

    def idle_limit(self) -> int:
        return min(3600, max(60, int(self.vault.setting("idle_lock_seconds", IDLE_LOCK_SECONDS))))

    # ------------------------------------------------------------ rate limit
    def _locked_out(self) -> int:
        now = time.time()
        self.vault.c.execute("delete from auth_fails where at < ?", (now - LOCKOUT_SECONDS,))
        fails = self.vault.q("select at from auth_fails order by at")
        if len(fails) >= MAX_FAILS:
            return int(fails[-MAX_FAILS]["at"] + LOCKOUT_SECONDS - now) + 1
        return 0

    def _fail(self):
        self.vault.c.execute("insert into auth_fails(at) values(?)", (time.time(),))
        self.vault.log("auth", "failed sign-in")

    # ------------------------------------------------------------ TOTP
    def totp_begin(self) -> dict:
        """New secret for the authenticator app. Stored only after the first correct code (totp_confirm)."""
        secret = pyotp.random_base32()
        self._challenges["totp_pending"] = (secret.encode(), time.time())
        uri = pyotp.TOTP(secret).provisioning_uri(name="Bonrein vault", issuer_name=RP_NAME)
        try:
            import segno
            qr = segno.make(uri, error="m").svg_inline(scale=5, dark="#10262B", light="#ffffff", border=2)
        except Exception:
            qr = None
        return {"secret": secret, "uri": uri, "qr_svg": qr}

    def totp_confirm(self, code: str) -> bool:
        p = self._challenges.pop("totp_pending", None)
        if not p or time.time() - p[1] > 600:
            return False
        secret = p[0].decode()
        if pyotp.TOTP(secret).verify(str(code).strip(), valid_window=1):
            self.vault.set_setting("totp_secret", secret)
            self.vault.log("auth", "authenticator app added")
            return True
        self._challenges["totp_pending"] = p
        return False

    def verify_current_totp(self, code: str | None) -> bool:
        secret = self.vault.setting("totp_secret")
        return bool(secret and code and pyotp.TOTP(secret).verify(str(code).strip(), valid_window=1))

    def sign_out_others(self, keep_token: str) -> int:
        """After a sign-in method changes, every other session ends (a thief's included)."""
        n = self.vault.c.execute("delete from auth_sessions where token_hash != ?", (_h(keep_token),)).rowcount
        self.vault.log("auth", f"sign-in method changed; {n} other session(s) signed out")
        return n

    def login_totp(self, code: str, user_agent: str = "") -> str | None:
        if self._locked_out():
            return None
        secret = self.vault.setting("totp_secret")
        last = self.vault.setting("totp_last_step", 0)
        t = pyotp.TOTP(secret) if secret else None
        code = str(code).strip()
        if t and code.isdigit():
            for step_off in (-1, 0, 1):
                step = int(time.time() // 30) + step_off
                if step > last and secrets.compare_digest(t.at(step * 30), code):
                    self.vault.set_setting("totp_last_step", step)    # a code works once only (no replay)
                    return self._new_session(user_agent, "authenticator")
        self._fail()
        return None

    # ------------------------------------------------------------ passkeys (WebAuthn)
    def passkey_register_options(self, rp_id: str) -> str:
        from webauthn import generate_registration_options, options_to_json
        from webauthn.helpers.structs import (AuthenticatorSelectionCriteria, PublicKeyCredentialDescriptor,
                                              ResidentKeyRequirement, UserVerificationRequirement)
        uid = self.vault.setting("webauthn_user_id")
        if not uid:
            uid = _b64(secrets.token_bytes(16))
            self.vault.set_setting("webauthn_user_id", uid)
        existing = [PublicKeyCredentialDescriptor(id=base64.urlsafe_b64decode(r["id"] + "==")) for r in self.vault.q("select id from auth_passkeys")]
        opts = generate_registration_options(
            rp_id=rp_id, rp_name=RP_NAME, user_name="me", user_id=uid.encode(), user_display_name="Me",
            exclude_credentials=existing,
            authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.PREFERRED,
                                                                   user_verification=UserVerificationRequirement.REQUIRED))
        self._challenges["reg"] = (opts.challenge, time.time())
        return options_to_json(opts)

    def passkey_register_verify(self, credential: dict | str, rp_id: str, origin: str, user_agent: str = "") -> bool:
        from webauthn import verify_registration_response
        ch = self._challenges.pop("reg", None)
        if not ch or time.time() - ch[1] > 300:
            return False
        try:
            v = verify_registration_response(credential=credential, expected_challenge=ch[0], expected_rp_id=rp_id,
                                             expected_origin=origin, require_user_verification=True)
        except Exception:
            self._fail()
            return False
        with self.vault.tx() as c:
            c.execute("insert into auth_passkeys(id, public_key, sign_count, device, created) values(?,?,?,?,?)",
                      (_b64(v.credential_id), v.credential_public_key, v.sign_count, device_name(user_agent), time.time()))
        self.vault.log("auth", "passkey added")
        return True

    def passkey_login_options(self, rp_id: str) -> str:
        from webauthn import generate_authentication_options, options_to_json
        from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement
        allow = [PublicKeyCredentialDescriptor(id=base64.urlsafe_b64decode(r["id"] + "==")) for r in self.vault.q("select id from auth_passkeys")]
        opts = generate_authentication_options(rp_id=rp_id, allow_credentials=allow, user_verification=UserVerificationRequirement.REQUIRED)
        self._challenges["auth"] = (opts.challenge, time.time())
        return options_to_json(opts)

    def login_passkey(self, credential: dict, rp_id: str, origin: str, user_agent: str = "") -> str | None:
        from webauthn import verify_authentication_response
        if self._locked_out():
            return None
        ch = self._challenges.pop("auth", None)
        row = self.vault.q("select * from auth_passkeys where id=?", (str(credential.get("id", "")),))
        if not ch or time.time() - ch[1] > 300 or not row:
            self._fail()
            return None
        try:
            v = verify_authentication_response(credential=credential, expected_challenge=ch[0], expected_rp_id=rp_id, expected_origin=origin,
                                               credential_public_key=row[0]["public_key"], credential_current_sign_count=row[0]["sign_count"],
                                               require_user_verification=True)
        except Exception:
            self._fail()
            return None
        self.vault.c.execute("update auth_passkeys set sign_count=? where id=?", (v.new_sign_count, row[0]["id"]))
        return self._new_session(user_agent, "passkey")

    # ------------------------------------------------------------ sessions
    def _new_session(self, user_agent: str, method: str) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        self.vault.c.execute("insert into auth_sessions(token_hash, device, created, last_seen, method) values(?,?,?,?,?)",
                             (_h(token), device_name(user_agent), now, now, method))
        self.vault.c.execute("delete from auth_fails")
        self.vault.log("auth", f"signed in ({method})")
        return token

    def check(self, token: str | None, touch: bool = True) -> bool:
        if not token:
            return False
        r = self.vault.q("select * from auth_sessions where token_hash=?", (_h(token),))
        now = time.time()
        if not r:
            return False
        s = r[0]
        if now - s["last_seen"] > self.idle_limit() or now - s["created"] > MAX_SESSION_SECONDS:
            self.vault.c.execute("delete from auth_sessions where token_hash=?", (s["token_hash"],))
            self.vault.log("auth", "auto-locked")
            return False
        if touch:
            self.vault.c.execute("update auth_sessions set last_seen=? where token_hash=?", (now, s["token_hash"]))
        return True

    def lock(self, token: str | None):
        if token:
            self.vault.c.execute("delete from auth_sessions where token_hash=?", (_h(token),))
            self.vault.log("auth", "locked")

    def purge_expired(self) -> int:
        """Sessions are otherwise removed only when their own browser comes back; abandoned ones must not pile up
        in the device list (or stay usable on paper)."""
        now = time.time()
        n = self.vault.c.execute("delete from auth_sessions where ? - last_seen > ? or ? - created > ?",
                                 (now, self.idle_limit(), now, MAX_SESSION_SECONDS)).rowcount
        if n:
            self.vault.log("auth", f"{n} expired session(s) removed")
        return n

    def devices(self, current: str | None = None) -> list[dict]:
        self.purge_expired()
        cur = _h(current) if current else None
        return [{"id": r["token_hash"][:12], "device": r["device"], "method": r["method"], "signed_in": r["created"],
                 "last_seen": r["last_seen"], "this_device": r["token_hash"] == cur}
                for r in self.vault.q("select * from auth_sessions order by last_seen desc")]

    def sign_out_device(self, short_id: str):
        if len(short_id) == 12 and all(ch in "0123456789abcdef" for ch in short_id):
            self.vault.c.execute("delete from auth_sessions where substr(token_hash, 1, 12)=?", (short_id,))
            self.vault.log("auth", "device signed out")

    def sign_out_everywhere(self):
        self.vault.c.execute("delete from auth_sessions")
        self.vault.log("auth", "signed out everywhere")
