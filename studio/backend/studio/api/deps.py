"""Request dependencies: database sessions, the signed-in user, CSRF checks and client IPs."""

from dataclasses import dataclass
from typing import Annotated, Iterator

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..common.config import get_settings
from ..common.db import session_factory
from ..common.models import User, UserSession
from .security import constant_equal, is_expired, token_hash

SESSION_COOKIE = "rs_session"
CSRF_COOKIE = "rs_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def get_db() -> Iterator[Session]:
    db = session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


DB = Annotated[Session, Depends(get_db)]


def client_ip(request: Request) -> str:
    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def load_session(request: Request, db: Session) -> UserSession | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 200:
        return None
    session = db.scalar(select(UserSession).where(UserSession.token_hash == token_hash(token)))
    if session is None or is_expired(session.expires_at):
        return None
    return session


@dataclass
class AuthContext:
    user: User
    session: UserSession


def auth_context(request: Request, db: DB) -> AuthContext:
    session = load_session(request, db)
    if session is None:
        raise HTTPException(401, "sign in first")
    user = session.user
    if user.disabled:
        raise HTTPException(403, "this account is disabled")
    if request.method not in SAFE_METHODS:
        header = request.headers.get(CSRF_HEADER, "")
        if not header or not constant_equal(header, session.csrf_token):
            raise HTTPException(403, "missing or wrong CSRF token")
    return AuthContext(user=user, session=session)


Auth = Annotated[AuthContext, Depends(auth_context)]


def admin_context(auth: Auth) -> AuthContext:
    if not auth.user.is_admin:
        raise HTTPException(403, "admins only")
    return auth


Admin = Annotated[AuthContext, Depends(admin_context)]
