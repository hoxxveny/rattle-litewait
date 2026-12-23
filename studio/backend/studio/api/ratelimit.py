"""Fixed-window rate limits on Redis."""

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..common.queue import client
from .audit import record


def hit(key: str, limit: int, window_seconds: int) -> bool:
    """Counts one request. Returns False once the window's limit is exceeded."""
    r = client()
    full_key = f"studio:rl:{key}"
    pipe = r.pipeline()
    pipe.incr(full_key)
    pipe.expire(full_key, window_seconds, nx=True)
    count, _ = pipe.execute()
    return int(count) <= limit


def enforce(key: str, limit: int, window_seconds: int, *, db: Session | None = None, user_id: str | None = None,
            ip: str = "", action: str = "rate_limited") -> None:
    if hit(key, limit, window_seconds):
        return
    if db is not None:
        record(db, action, user_id=user_id, ip=ip, target=key.split(":")[0], suspicious=True,
               detail={"limit": limit, "window_seconds": window_seconds})
        db.commit()
    raise HTTPException(429, "too many requests, try again later")
