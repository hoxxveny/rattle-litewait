"""The administrator panel's data. Every route needs the admin role."""

from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import func, select

from ...common import queue
from ...common.models import Artifact, AuditLog, Blob, Build, Invite, Project, Toolchain, User
from ..audit import record
from ..deps import DB, Admin, client_ip
from ..schemas import InviteIn, ToolchainIn
from ..security import expires_in, new_token, token_hash
from ..services import build_json, iso, utcnow
from .auth import user_json
from .system import toolchain_json

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/overview")
def overview(admin: Admin, db: DB):
    day_ago = utcnow() - timedelta(days=1)
    by_status = dict(db.execute(select(Build.status, func.count(Build.id)).group_by(Build.status)).all())
    verified = dict(db.execute(select(Build.verdict, func.count(Build.id)).where(Build.mode == "verified")
                               .group_by(Build.verdict)).all())
    cost_total, cost_day, cpu_total = db.execute(select(
        func.coalesce(func.sum(Build.estimated_cost), 0.0),
        func.coalesce(func.sum(Build.estimated_cost).filter(Build.created_at >= day_ago), 0.0),
        func.coalesce(func.sum(Build.cpu_seconds), 0.0),
    )).one()
    try:
        workers = queue.live_workers()
        pending = queue.pending_jobs()
    except Exception:
        workers, pending = [], 0
    active = db.scalars(select(Build).where(Build.status.in_(("queued", "running")))
                        .order_by(Build.created_at).limit(100))
    errors = db.scalars(select(Build).where(Build.status.in_(("error", "timed_out")))
                        .order_by(Build.created_at.desc()).limit(20))
    suspicious = db.scalars(select(AuditLog).where(AuditLog.suspicious.is_(True))
                            .order_by(AuditLog.created_at.desc()).limit(30))
    from ...common.config import get_settings

    settings = get_settings()
    return {
        "users": db.scalar(select(func.count(User.id))) or 0,
        "users_last_day": db.scalar(select(func.count(User.id)).where(User.created_at >= day_ago)) or 0,
        "projects": db.scalar(select(func.count(Project.id))) or 0,
        "builds_by_status": by_status,
        "verified_builds_by_verdict": verified,
        "builds_last_day": db.scalar(select(func.count(Build.id)).where(Build.created_at >= day_ago)) or 0,
        "queue": {"queued": by_status.get("queued", 0), "claimed_by_workers": pending},
        "active_builds": [build_json(db, b) for b in active],
        "workers": workers,
        "storage": {
            "source_blobs_bytes": db.scalar(select(func.coalesce(func.sum(Blob.size), 0))) or 0,
            "artifacts_bytes": db.scalar(select(func.coalesce(func.sum(Artifact.size), 0))) or 0,
            "logs_bytes": db.scalar(select(func.coalesce(func.sum(Build.log_bytes), 0))) or 0,
        },
        "costs": {
            "currency": settings.cost_currency, "rate_per_vcpu_hour": settings.cost_per_vcpu_hour,
            "estimated_total": round(float(cost_total), 4), "estimated_last_day": round(float(cost_day), 4),
            "cpu_hours_total": round(float(cpu_total) / 3600, 3),
            "note": "Estimates from measured CPU time and your configured price per vCPU-hour, not your bill.",
        },
        "recent_errors": [build_json(db, b) for b in errors],
        "suspicious_activity": [audit_json(a) for a in suspicious],
    }


def audit_json(entry: AuditLog) -> dict:
    return {"id": entry.id, "user_id": entry.user_id, "action": entry.action, "target": entry.target,
            "ip": entry.ip, "detail": entry.detail, "suspicious": entry.suspicious, "at": iso(entry.created_at)}


@router.get("/users")
def users(admin: Admin, db: DB, q: str = "", limit: int = 100):
    query = select(User).order_by(User.created_at.desc()).limit(max(1, min(limit, 500)))
    if q:
        query = query.where(User.email.ilike(f"%{q[:100]}%"))
    result = []
    for user in db.scalars(query):
        item = user_json(user)
        item["disabled"] = user.disabled
        item["projects"] = db.scalar(select(func.count(Project.id)).where(Project.owner_id == user.id)) or 0
        item["builds"] = db.scalar(select(func.count(Build.id)).where(Build.user_id == user.id)) or 0
        result.append(item)
    return {"users": result}


@router.post("/users/{user_id}/{action}")
def user_action(user_id: str, action: str, request: Request, admin: Admin, db: DB):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "no such user")
    if user.id == admin.user.id and action in ("disable", "remove-admin"):
        raise HTTPException(400, "you can't do that to your own account")
    if action == "disable":
        user.disabled = True
    elif action == "enable":
        user.disabled = False
    elif action == "make-admin":
        user.role = "admin"
    elif action == "remove-admin":
        user.role = "user"
    elif action == "verify-email":
        user.email_verified_at = user.email_verified_at or utcnow()
    else:
        raise HTTPException(400, "unknown action")
    record(db, f"admin_{action}", user_id=admin.user.id, target=user.id, ip=client_ip(request))
    return {"ok": True}


@router.get("/builds")
def builds(admin: Admin, db: DB, status: str = "", limit: int = 100):
    query = select(Build).order_by(Build.created_at.desc()).limit(max(1, min(limit, 500)))
    if status:
        query = query.where(Build.status == status)
    return {"builds": [build_json(db, b) for b in db.scalars(query)]}


@router.get("/audit")
def audit(admin: Admin, db: DB, suspicious: bool = False, limit: int = 200):
    query = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(max(1, min(limit, 1000)))
    if suspicious:
        query = query.where(AuditLog.suspicious.is_(True))
    return {"entries": [audit_json(a) for a in db.scalars(query)]}


@router.post("/invites", status_code=201)
def create_invite(body: InviteIn, admin: Admin, db: DB):
    code = new_token()[:24]
    db.add(Invite(code_hash=token_hash(code), created_by=admin.user.id, expires_at=expires_in(days=body.days_valid)))
    return {"code": code, "expires_in_days": body.days_valid}


@router.get("/toolchains")
def list_toolchains(admin: Admin, db: DB):
    try:
        workers = queue.live_workers()
    except Exception:
        workers = []
    return {"toolchains": [toolchain_json(t, workers) | {"manifest": t.manifest} for t in
                           db.scalars(select(Toolchain).order_by(Toolchain.created_at.desc()))]}


def register_toolchain(db, manifest: dict, make_default: bool) -> Toolchain:
    required = ("version", "upstream_commit", "rattle_sha256", "image_sha256")
    missing = [key for key in required if not manifest.get(key)]
    if missing:
        raise HTTPException(400, "the manifest lacks " + ", ".join(missing))
    toolchain = db.get(Toolchain, manifest["version"]) or Toolchain(version=manifest["version"])
    toolchain.upstream_commit = manifest["upstream_commit"]
    toolchain.rattle_sha256 = manifest["rattle_sha256"]
    toolchain.image_sha256 = manifest["image_sha256"]
    toolchain.manifest = manifest
    toolchain.status = "active"
    db.add(toolchain)
    if make_default:
        for other in db.scalars(select(Toolchain).where(Toolchain.is_default.is_(True))):
            other.is_default = False
        toolchain.is_default = True
    db.flush()
    return toolchain


@router.post("/toolchains", status_code=201)
def add_toolchain(body: ToolchainIn, request: Request, admin: Admin, db: DB):
    toolchain = register_toolchain(db, body.manifest, body.make_default)
    record(db, "toolchain_registered", user_id=admin.user.id, target=toolchain.version, ip=client_ip(request))
    return toolchain_json(toolchain, [])


@router.post("/toolchains/{version}/{action}")
def toolchain_action(version: str, action: str, admin: Admin, db: DB):
    toolchain = db.get(Toolchain, version)
    if toolchain is None:
        raise HTTPException(404, "no such toolchain")
    if action == "disable":
        toolchain.status, toolchain.is_default = "disabled", False
    elif action == "enable":
        toolchain.status = "active"
    elif action == "make-default":
        for other in db.scalars(select(Toolchain).where(Toolchain.is_default.is_(True))):
            other.is_default = False
        toolchain.status, toolchain.is_default = "active", True
    else:
        raise HTTPException(400, "unknown action")
    return toolchain_json(toolchain, [])
