"""Toolchains and health."""

from fastapi import APIRouter
from sqlalchemy import select, text

from ...common import queue
from ...common.config import UPSTREAM_COMMIT, UPSTREAM_REPO
from ...common.models import Toolchain
from ...common.storage import get_store
from ..deps import DB
from ..services import default_toolchain, iso

router = APIRouter(prefix="/api", tags=["system"])


def toolchain_json(toolchain: Toolchain, workers: list[dict]) -> dict:
    online = [w for w in workers if toolchain.version in w.get("toolchains", [])]
    return {
        "version": toolchain.version, "upstream_commit": toolchain.upstream_commit,
        "rattle_sha256": toolchain.rattle_sha256, "image_sha256": toolchain.image_sha256,
        "status": toolchain.status, "is_default": toolchain.is_default, "created_at": iso(toolchain.created_at),
        "workers_online": len(online),
        "bazel_version": (toolchain.manifest or {}).get("bazel_version"),
    }


@router.get("/toolchains")
def toolchains(db: DB):
    try:
        workers = queue.live_workers()
    except Exception:
        workers = []
    rows = db.scalars(select(Toolchain).where(Toolchain.status == "active").order_by(Toolchain.created_at.desc()))
    chosen = default_toolchain(db)
    return {
        "toolchains": [toolchain_json(t, workers) for t in rows],
        "default": chosen.version if chosen else None,
        "upstream": {"repository": UPSTREAM_REPO, "commit": UPSTREAM_COMMIT},
        "workers_online": len(workers),
    }


@router.get("/health")
def health(db: DB):
    checks = {}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "down"
    try:
        queue.client().ping()
        checks["redis"] = "ok"
        workers = queue.live_workers()
    except Exception:
        checks["redis"] = "down"
        workers = []
    checks["storage"] = "ok" if get_store().health() else "down"
    chosen = default_toolchain(db) if checks["database"] == "ok" else None
    healthy = all(value == "ok" for value in checks.values())
    return {
        "status": "ok" if healthy else "degraded",
        "checks": checks,
        "workers_online": len(workers),
        "default_toolchain": chosen.version if chosen else None,
        "builds_available": bool(chosen) and len(workers) > 0,
    }
