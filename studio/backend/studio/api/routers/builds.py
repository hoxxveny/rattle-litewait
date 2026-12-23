"""Builds, runs, cancellation, logs, live events and artifacts."""

import asyncio
import json
import time

import redis.asyncio as aioredis
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy import select

from ...common import queue
from ...common.config import get_settings
from ...common.db import session_scope
from ...common.models import Artifact, Build, BuildEvent, Project, User
from ...common.storage import get_store
from ..audit import record
from ..deps import DB, Auth, client_ip, load_session
from ..schemas import BuildIn, RunIn
from ..services import (
    FINAL_STATUSES,
    build_json,
    cancel_build,
    get_owned_project,
    retry_build,
    submit_build,
    submit_run,
)

router = APIRouter(prefix="/api", tags=["builds"])


def owned_build(db, user: User, build_id: str) -> Build:
    build = db.get(Build, build_id) if len(build_id) <= 32 else None
    if build is None or build.user_id != user.id:
        raise HTTPException(404, "build not found")
    return build


@router.post("/projects/{project_id}/build", status_code=202)
def build(project_id: str, body: BuildIn, request: Request, auth: Auth, db: DB):
    project = get_owned_project(db, auth.user, project_id)
    created = submit_build(db, auth.user, project, body.mode, client_ip(request))
    record(db, "build_submitted", user_id=auth.user.id, target=created.id, ip=client_ip(request),
           detail={"mode": body.mode})
    return build_json(db, created)


@router.post("/projects/{project_id}/verify", status_code=202)
def verify(project_id: str, request: Request, auth: Auth, db: DB):
    """The same as a build in verified mode, which is the default."""
    project = get_owned_project(db, auth.user, project_id)
    created = submit_build(db, auth.user, project, "verified", client_ip(request))
    record(db, "build_submitted", user_id=auth.user.id, target=created.id, ip=client_ip(request),
           detail={"mode": "verified"})
    return build_json(db, created)


@router.post("/projects/{project_id}/run", status_code=202)
def run(project_id: str, body: RunIn, request: Request, auth: Auth, db: DB):
    project = get_owned_project(db, auth.user, project_id)
    created = submit_run(db, auth.user, project, body.build_id, body.stdin, client_ip(request))
    record(db, "run_submitted", user_id=auth.user.id, target=created.id, ip=client_ip(request))
    return build_json(db, created)


@router.get("/projects/{project_id}/builds")
def project_builds(project_id: str, auth: Auth, db: DB, limit: int = 50):
    project = get_owned_project(db, auth.user, project_id)
    rows = db.scalars(select(Build).where(Build.project_id == project.id)
                      .order_by(Build.created_at.desc()).limit(max(1, min(limit, 200))))
    return {"builds": [build_json(db, b, with_artifacts=True) for b in rows]}


@router.post("/builds/{build_id}/cancel")
def cancel(build_id: str, request: Request, auth: Auth, db: DB):
    target = owned_build(db, auth.user, build_id)
    cancel_build(db, target)
    record(db, "build_cancelled", user_id=auth.user.id, target=target.id, ip=client_ip(request))
    return build_json(db, target)


@router.post("/builds/{build_id}/retry", status_code=202)
def retry(build_id: str, request: Request, auth: Auth, db: DB):
    target = owned_build(db, auth.user, build_id)
    return build_json(db, retry_build(db, auth.user, target, client_ip(request)))


@router.get("/builds/{build_id}")
def get_build(build_id: str, auth: Auth, db: DB):
    return build_json(db, owned_build(db, auth.user, build_id), with_artifacts=True)


def _live_log(build_id: str, max_bytes: int) -> str:
    lines, size = [], 0
    for _, fields in queue.client().xrange(queue.events_key(build_id)):
        if fields.get("type") == "log":
            line = json.loads(fields.get("data", "{}")).get("line", "")
            size += len(line) + 1
            if size > max_bytes:
                lines.append("[log truncated here]")
                break
            lines.append(line)
    return "\n".join(lines) + ("\n" if lines else "")


@router.get("/builds/{build_id}/logs", response_class=PlainTextResponse)
def logs(build_id: str, auth: Auth, db: DB):
    target = owned_build(db, auth.user, build_id)
    if target.log_key:
        return PlainTextResponse(get_store().get_bytes(target.log_key).decode("utf-8", "replace"))
    return PlainTextResponse(_live_log(target.id, get_settings().max_log_bytes))


@router.get("/builds/{build_id}/artifacts")
def artifacts(build_id: str, auth: Auth, db: DB):
    target = owned_build(db, auth.user, build_id)
    return {"artifacts": build_json(db, target, with_artifacts=True)["artifacts"]}


@router.get("/builds/{build_id}/artifacts/{artifact_id}/download")
def download(build_id: str, artifact_id: str, request: Request, auth: Auth, db: DB):
    target = owned_build(db, auth.user, build_id)
    artifact = db.get(Artifact, artifact_id)
    if artifact is None or artifact.build_id != target.id:
        raise HTTPException(404, "artifact not found")
    record(db, "artifact_downloaded", user_id=auth.user.id, target=artifact.id, ip=client_ip(request))
    store = get_store()
    media = "text/plain; charset=utf-8" if artifact.kind in ("axioms", "log") else "application/octet-stream"
    return StreamingResponse(store.iter_chunks(artifact.storage_key), media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{artifact.name}"',
        "X-Content-Type-Options": "nosniff",
        "X-Rattle-Proved": "true" if artifact.proved else "false",
    })


def _authorize_stream(request: Request, build_id: str) -> dict:
    with session_scope() as db:
        session = load_session(request, db)
        if session is None or session.user.disabled:
            raise HTTPException(401, "sign in first")
        target = owned_build(db, session.user, build_id)
        events = [{"kind": e.kind, "message": e.message} for e in db.scalars(
            select(BuildEvent).where(BuildEvent.build_id == target.id).order_by(BuildEvent.id))]
        return {"status": target.status, "events": events, "build": build_json(db, target)}


def _current_status(build_id: str) -> str:
    with session_scope() as db:
        target = db.get(Build, build_id)
        return target.status if target else "error"


def _sse(event_id: str | None, kind: str, data: dict) -> str:
    head = f"id: {event_id}\n" if event_id else ""
    return f"{head}event: {kind}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"


@router.get("/builds/{build_id}/events")
async def events(build_id: str, request: Request):
    """Server-Sent Events: the worker's real events and log lines, as they happen.

    Each SSE id is the Redis stream id, so a browser that reconnects resumes where it stopped.
    """
    state = await run_in_threadpool(_authorize_stream, request, build_id)
    key = queue.events_key(build_id)
    last_id = request.headers.get("last-event-id") or "0-0"
    settings = get_settings()

    async def stream():
        r = aioredis.from_url(settings.redis_url, decode_responses=True, socket_timeout=30, socket_connect_timeout=5)
        try:
            yield _sse(None, "build", state["build"])
            exists = await r.exists(key)
            if not exists and state["status"] in FINAL_STATUSES:
                # The live stream has expired: replay the stored events, and point at the stored log.
                for event in state["events"]:
                    yield _sse(None, event["kind"], {"message": event["message"], "replayed": True})
                yield _sse(None, "end", {"status": state["status"], "log": f"/api/builds/{build_id}/logs"})
                return
            cursor, started, idle_checks = last_id, time.monotonic(), 0
            while time.monotonic() - started < 3 * 3600:
                if await request.is_disconnected():
                    return
                response = await r.xread({key: cursor}, count=500, block=10000)
                if not response:
                    yield ": keep-alive\n\n"
                    idle_checks += 1
                    # If the build is over but no 'finished' event arrived (say, the worker was lost), stop.
                    if idle_checks % 3 == 0:
                        status = await run_in_threadpool(_current_status, build_id)
                        if status in FINAL_STATUSES:
                            yield _sse(None, "end", {"status": status})
                            return
                    continue
                idle_checks = 0
                for _, entries in response:
                    for entry_id, fields in entries:
                        cursor = entry_id
                        kind = fields.get("type", "message")
                        try:
                            data = json.loads(fields.get("data", "{}"))
                        except ValueError:
                            data = {}
                        data["ts"] = fields.get("ts")
                        yield _sse(entry_id, kind, data)
                        if kind == "finished":
                            yield _sse(None, "end", {"status": data.get("status")})
                            return
                await asyncio.sleep(0)
        finally:
            await r.aclose()

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})
