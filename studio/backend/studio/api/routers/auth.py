"""Registration, login, email verification, password reset and profile."""

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import delete, select

from ...common.config import get_settings
from ...common.models import EmailToken, Invite, User, UserSession
from .. import emailer
from ..audit import record
from ..deps import CSRF_COOKIE, DB, SESSION_COOKIE, Auth, client_ip, load_session
from ..ratelimit import enforce
from ..schemas import ChangePasswordIn, EmailIn, LoginIn, ProfileIn, RegisterIn, ResetConfirmIn, TokenIn
from ..security import (
    check_password_rules,
    expires_in,
    hash_password,
    is_expired,
    needs_rehash,
    new_token,
    token_hash,
    verify_password,
)
from ..services import iso, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_json(user: User) -> dict:
    return {"id": user.id, "email": user.email, "display_name": user.display_name, "role": user.role,
            "email_verified": user.email_verified_at is not None, "created_at": iso(user.created_at)}


def _start_session(db, response: Response, request: Request, user: User) -> UserSession:
    settings = get_settings()
    token = new_token()
    session = UserSession(user_id=user.id, token_hash=token_hash(token), csrf_token=new_token(),
                          expires_at=expires_in(days=settings.session_days), ip=client_ip(request),
                          user_agent=request.headers.get("user-agent", "")[:255])
    db.add(session)
    db.flush()
    max_age = settings.session_days * 86400
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=settings.cookie_secure,
                        samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, session.csrf_token, max_age=max_age, httponly=False,
                        secure=settings.cookie_secure, samesite="lax", path="/")
    return session


def _issue_email_token(db, user: User, kind: str, hours: int) -> str:
    token = new_token()
    db.add(EmailToken(user_id=user.id, kind=kind, token_hash=token_hash(token), expires_at=expires_in(hours=hours)))
    return token


def _consume_email_token(db, token: str, kind: str) -> EmailToken:
    row = db.scalar(select(EmailToken).where(EmailToken.token_hash == token_hash(token), EmailToken.kind == kind))
    if row is None or row.used_at is not None or is_expired(row.expires_at):
        raise HTTPException(400, "this link is invalid or has expired")
    row.used_at = utcnow()
    return row


@router.get("/config")
def public_config():
    s = get_settings()
    return {"registration_mode": s.registration_mode, "require_verified_email_for_builds":
            s.require_verified_email_for_builds}


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response, db: DB):
    settings = get_settings()
    ip = client_ip(request)
    enforce(f"register:{ip}", 10, 3600, db=db, ip=ip)
    if settings.registration_mode == "closed":
        raise HTTPException(403, "registration is closed")
    email = body.email.lower().strip()
    try:
        check_password_rules(body.password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    invite = None
    if settings.registration_mode == "invite":
        invite = db.scalar(select(Invite).where(Invite.code_hash == token_hash(body.invite_code or "")))
        if invite is None or invite.used_at is not None or is_expired(invite.expires_at):
            raise HTTPException(403, "a valid invite code is required")
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(409, "an account with this email already exists")
    user = User(email=email, password_hash=hash_password(body.password),
                display_name=body.display_name.strip() or email.split("@")[0])
    db.add(user)
    db.flush()
    if invite is not None:
        invite.used_by, invite.used_at = user.id, utcnow()
    token = _issue_email_token(db, user, "verify", hours=24)
    session = _start_session(db, response, request, user)
    record(db, "register", user_id=user.id, ip=ip)
    db.commit()
    emailer.send_verification(email, token)
    return {"user": user_json(user), "csrf_token": session.csrf_token}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: DB):
    ip = client_ip(request)
    email = body.email.lower().strip()
    enforce(f"login-ip:{ip}", 30, 600, db=db, ip=ip)
    enforce(f"login-email:{email}", 10, 600, db=db, ip=ip)
    user = db.scalar(select(User).where(User.email == email))
    if not verify_password(user.password_hash if user else None, body.password) or user is None:
        record(db, "login_failed", user_id=user.id if user else None, ip=ip, target=email)
        db.commit()
        raise HTTPException(401, "wrong email or password")
    if user.disabled:
        raise HTTPException(403, "this account is disabled")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    user.last_login_at = utcnow()
    session = _start_session(db, response, request, user)
    record(db, "login", user_id=user.id, ip=ip)
    return {"user": user_json(user), "csrf_token": session.csrf_token}


@router.post("/logout")
def logout(request: Request, response: Response, db: DB):
    session = load_session(request, db)
    if session is not None:
        db.delete(session)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(auth: Auth):
    return {"user": user_json(auth.user), "csrf_token": auth.session.csrf_token}


@router.post("/verify-email")
def verify_email(body: TokenIn, request: Request, db: DB):
    enforce(f"verify:{client_ip(request)}", 30, 600, db=db, ip=client_ip(request))
    row = _consume_email_token(db, body.token, "verify")
    user = db.get(User, row.user_id)
    if user is not None and user.email_verified_at is None:
        user.email_verified_at = utcnow()
        record(db, "email_verified", user_id=user.id, ip=client_ip(request))
    return {"ok": True}


@router.post("/resend-verification")
def resend_verification(auth: Auth, request: Request, db: DB):
    enforce(f"resend:{auth.user.id}", 3, 3600, db=db, user_id=auth.user.id, ip=client_ip(request))
    if auth.user.email_verified_at is not None:
        return {"ok": True, "already_verified": True}
    token = _issue_email_token(db, auth.user, "verify", hours=24)
    db.commit()
    emailer.send_verification(auth.user.email, token)
    return {"ok": True}


@router.post("/password-reset/request", status_code=202)
def password_reset_request(body: EmailIn, request: Request, db: DB):
    ip = client_ip(request)
    enforce(f"reset-ip:{ip}", 10, 3600, db=db, ip=ip)
    email = body.email.lower().strip()
    enforce(f"reset-email:{email}", 3, 3600, db=db, ip=ip)
    user = db.scalar(select(User).where(User.email == email))
    if user is not None and not user.disabled:
        token = _issue_email_token(db, user, "reset", hours=1)
        record(db, "password_reset_requested", user_id=user.id, ip=ip)
        db.commit()
        emailer.send_password_reset(email, token)
    # The same answer whether or not the account exists.
    return {"ok": True}


@router.post("/password-reset/confirm")
def password_reset_confirm(body: ResetConfirmIn, request: Request, db: DB):
    enforce(f"reset-confirm:{client_ip(request)}", 20, 3600, db=db, ip=client_ip(request))
    try:
        check_password_rules(body.new_password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    row = _consume_email_token(db, body.token, "reset")
    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(400, "this link is invalid or has expired")
    user.password_hash = hash_password(body.new_password)
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    record(db, "password_reset", user_id=user.id, ip=client_ip(request))
    return {"ok": True}


@router.put("/profile")
def update_profile(body: ProfileIn, auth: Auth):
    auth.user.display_name = body.display_name.strip()
    return {"user": user_json(auth.user)}


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, response: Response, auth: Auth, db: DB):
    enforce(f"change-password:{auth.user.id}", 10, 3600, db=db, user_id=auth.user.id, ip=client_ip(request))
    if not verify_password(auth.user.password_hash, body.current_password):
        raise HTTPException(400, "the current password is wrong")
    try:
        check_password_rules(body.new_password)
    except ValueError as error:
        raise HTTPException(400, str(error))
    auth.user.password_hash = hash_password(body.new_password)
    # Sign out everywhere else.
    db.execute(delete(UserSession).where(UserSession.user_id == auth.user.id, UserSession.id != auth.session.id))
    record(db, "password_changed", user_id=auth.user.id, ip=client_ip(request))
    return {"ok": True}
