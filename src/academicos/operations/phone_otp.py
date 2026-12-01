"""Parent sign-in by a code sent to their mobile (ONB-5).

Many schools hold a parent's mobile number and no email (see the reference ERP review). A parent
asks for a code with their number, gets it by SMS through MSG91, and signs in with it. Nothing else
about the flow is new: it mirrors the emailed code (sign_in_codes.py) so the same care applies.

  POST /api/v1/auth/phone/request   {phone}        send a code (the answer never says if the number is known)
  POST /api/v1/auth/phone/verify    {phone, code}  sign in

Who may sign in. A number is eligible when exactly one parent account holds it (a number the parent
added to their own account), or when it is the parent mobile on active students of exactly one school.
In the second case the first sign-in makes the parent's account (named `<number>@parents.<school>`)
and links it to every active student at that school with that number, so siblings arrive together.
A number shared by two accounts, or found at two schools, is refused with a pointer to email sign-in:
guessing which family someone means would show them another family's child.

Safety. Off unless ACOS_PHONE_OTP=on, because every code is an SMS the platform pays for. A code is
six digits, lives ten minutes, allows five tries and is stored only as a hash. Requests are limited per
client, per number and per number per day; tries per number per day; the same limits as the emailed
code. A number nobody holds is sent nothing, so the route cannot be used to text strangers.

The DLT template: the school's own (`communication.otp_template_id` in its onboarding answers) or the
platform's `ACOS_SMS_OTP_TEMPLATE_ID`. The template text carries one variable, named by
`ACOS_SMS_OTP_VAR` (default `otp`). The authkey is the platform's `ACOS_SMS_AUTHKEY`, never a school's.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field

from ..api.rate_limit import RateLimiter, get_client_ip
from ..assessment.schemas import Camel
from .student_profile import clean_phone

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth/phone")

PHONE_OTP_SCHEMA = """
CREATE TABLE IF NOT EXISTS phone_otps (
    phone TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""
LIFETIME = timedelta(minutes=10)
MAX_ATTEMPTS = 5

_request_limiter = RateLimiter(max_requests=5, window_seconds=600, name="phone_request")
_ip_limiter = RateLimiter(max_requests=20, window_seconds=600, name="phone_request_ip")
_daily_send_limiter = RateLimiter(max_requests=8, window_seconds=86400, name="phone_send_daily")
_verify_limiter = RateLimiter(max_requests=20, window_seconds=600, name="phone_verify")
_daily_verify_limiter = RateLimiter(max_requests=30, window_seconds=86400, name="phone_verify_daily")


def enabled() -> bool:
    return os.environ.get("ACOS_PHONE_OTP", "").strip().lower() in ("on", "1", "true", "yes")


def gateway_ready() -> bool:
    """The platform's MSG91 key is set, and there is a platform template (a school may bring its own)."""
    return bool(_cred("ACOS_SMS_AUTHKEY"))


def _hash(phone: str, code: str) -> str:
    return hashlib.sha256(f"{phone}:{code}".encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _cred(name: str) -> str:
    from .messaging import _cred
    return _cred(name)


def send_otp_sms(phone: str, code: str, template_id: str) -> tuple[str, Optional[str]]:
    """(status, error) from MSG91's flow API with the DLT template `template_id`."""
    import requests
    payload = {"template_id": template_id, "short_url": "0",
               "recipients": [{"mobiles": "91" + phone, os.environ.get("ACOS_SMS_OTP_VAR", "otp"): code}]}
    try:
        r = requests.post("https://control.msg91.com/api/v5/flow", json=payload, timeout=10,
                          headers={"authkey": _cred("ACOS_SMS_AUTHKEY"), "accept": "application/json"})
        data = r.json() if r.content else {}
        if r.status_code >= 300 or (isinstance(data, dict) and data.get("type") == "error"):
            return "failed", f"{r.status_code} {str(data)[:200]}"
        return "sent", None
    except Exception as exc:  # noqa: BLE001 - reported to the parent as "could not send", never as the cause
        return "failed", str(exc)[:200]


# What the route calls to send; a test swaps it so no SMS is sent.
_sender: Callable[[str, str, str], tuple[str, Optional[str]]] = send_otp_sms


class PhoneOtpMixin:
    """Added to OperationsStore."""

    def issue_phone_otp(self, phone: str) -> str:
        code = f"{secrets.randbelow(10**6):06d}"
        now = _now()
        with self._conn_lock:
            self.conn.execute(
                "INSERT INTO phone_otps (phone, code_hash, expires_at, attempts, created_at) VALUES (?,?,?,0,?)"
                " ON CONFLICT(phone) DO UPDATE SET code_hash=excluded.code_hash, expires_at=excluded.expires_at,"
                " attempts=0, created_at=excluded.created_at",
                (phone, _hash(phone, code), (now + LIFETIME).isoformat(), now.isoformat()))
            self._commit()
        return code

    def check_phone_otp(self, phone: str, code: str) -> bool:
        """True once, for the right unexpired code. One statement per outcome, as in sign_in_codes.py,
        so two tries at the same moment cannot both pass and wrong tries are counted in place."""
        now = _now()
        with self._conn_lock:
            claimed = self.conn.execute(
                "DELETE FROM phone_otps WHERE phone=? AND code_hash=? RETURNING expires_at",
                (phone, _hash(phone, code))).fetchone()
            if claimed is not None:
                self._commit()
                return datetime.fromisoformat(claimed["expires_at"]) > now
            row = self.conn.execute(
                "UPDATE phone_otps SET attempts=attempts+1 WHERE phone=? RETURNING attempts, expires_at",
                (phone,)).fetchone()
            if row is not None and (row["attempts"] >= MAX_ATTEMPTS
                                    or datetime.fromisoformat(row["expires_at"]) <= now):
                self.conn.execute("DELETE FROM phone_otps WHERE phone=?", (phone,))
            self._commit()
        return False

    def active_students_of_parent_phone(self, phone: str) -> list[dict]:
        return self._fetchall("SELECT school_id, student_id FROM student_profiles WHERE parent_phone=? "
                              "AND status='active' ORDER BY school_id, student_id", (phone,))

    def contact_users_with_phone(self, e164: str) -> list[str]:
        return [r["user_id"] for r in self._fetchall("SELECT user_id FROM contact_numbers WHERE phone=?", (e164,))]


class Who:
    """What a number stands for: an account, accounts to make, or why not."""

    def __init__(self, kind: str, user=None, school_id: str = "", student_ids: Optional[list[str]] = None):
        self.kind, self.user, self.school_id, self.student_ids = kind, user, school_id, student_ids or []


def parent_login(school_id: str, phone: str) -> str:
    return f"{phone}@parents.{school_id}"


def resolve(ops, users, phone: str) -> Who:
    """kind is "account", "claim", "none" or "ambiguous"."""
    from .messaging import normalize_mobile
    parents = []
    for uid in ops.contact_users_with_phone(normalize_mobile(phone)):
        u = users.get(uid)
        if u is not None and u.role == "parent":
            parents.append(u)
    if len(parents) == 1:
        return Who("account", parents[0], parents[0].school_id)
    if len(parents) > 1:
        return Who("ambiguous")
    rows = ops.active_students_of_parent_phone(phone)
    schools = sorted({r["school_id"] for r in rows})
    if not schools:
        return Who("none")
    if len(schools) > 1:
        return Who("ambiguous")
    school = schools[0]
    existing = users.get_by_email(parent_login(school, phone))
    ids = [r["student_id"] for r in rows]
    if existing is not None:
        return Who("account", existing, school, ids)
    return Who("claim", None, school, ids)


def template_for(ops, school_id: str) -> str:
    answers = ops.onboarding_answers(school_id).get("communication", {}).get("data", {})
    return (answers.get("otp_template_id") or "").strip() or _cred("ACOS_SMS_OTP_TEMPLATE_ID")


class PhoneRequest(Camel):
    phone: str = Field(min_length=7, max_length=20)


class PhoneVerify(Camel):
    phone: str = Field(min_length=7, max_length=20)
    code: str = Field(min_length=6, max_length=6)


def _store():
    from .routes import _cfg, store
    if _cfg is None:
        raise HTTPException(503, "sign-in by phone is not initialised")
    return store()


def _number(raw: str) -> str:
    n, why = clean_phone(raw)
    if why:
        raise HTTPException(422, "enter the 10-digit mobile number the school has for you")
    return n


NEUTRAL = {"detail": "If this number is on a school's list, a code is on its way by SMS. It works for 10 minutes."}


@router.post("/request")
def request_code(req: PhoneRequest, request: Request) -> dict:
    from ..assessment import auth_routes
    from ..curriculum import routes as cr
    if not enabled():
        raise HTTPException(503, "sign-in by phone is not switched on; use your email or ask the school")
    phone = _number(req.phone)
    _ip_limiter.check(f"ip:{get_client_ip(request)}")
    _request_limiter.check(f"phone:{phone}")
    s = _store()
    who = resolve(s, auth_routes._require(), phone)
    if who.kind not in ("account", "claim"):
        return NEUTRAL                                   # nothing is sent to a number nobody holds
    template = template_for(s, who.school_id)
    if not template or not _cred("ACOS_SMS_AUTHKEY"):
        raise HTTPException(503, "sign-in by phone is not set up yet; use your email or ask the school")
    _daily_send_limiter.check(f"phone:{phone}")
    code = s.issue_phone_otp(phone)
    status, err = _sender(phone, code, template)
    if status != "sent":
        log.warning("otp sms for a parent was not sent: %s", (err or "")[:120])      # no number, no code in logs
        raise HTTPException(503, "we could not send the code just now; try again in a few minutes")
    return NEUTRAL


@router.post("/verify")
def verify_code(req: PhoneVerify, request: Request):
    from ..assessment import auth_routes
    if not enabled():
        raise HTTPException(503, "sign-in by phone is not switched on; use your email or ask the school")
    phone = _number(req.phone)
    _verify_limiter.check(f"ip:{get_client_ip(request)}")
    _daily_verify_limiter.check(f"phone:{phone}")
    s = _store()
    users = auth_routes._require()
    if not s.check_phone_otp(phone, req.code.strip()):
        raise HTTPException(401, "that code is not right or has expired; ask for a new one")
    who = resolve(s, users, phone)
    if who.kind not in ("account", "claim"):
        raise HTTPException(409, "this number is shared by more than one account; sign in with your email")
    user = who.user
    if who.kind == "claim":
        from ..curriculum import routes as cr
        login = parent_login(who.school_id, phone)
        user = users.register_phone_parent(school_id=who.school_id, login=login, name="Parent " + phone[-4:])
    for sid in who.student_ids:
        if s.guardianship(user.id, sid) is None:          # never re-link one the school ended
            s.link_guardian(parent_id=user.id, student_id=sid, school_id=user.school_id, relation="guardian",
                            created_by="phone-sign-in")
    token = users.create_session(user.id)
    return auth_routes.AuthResponse(user=auth_routes._to_response(user), token=token)
