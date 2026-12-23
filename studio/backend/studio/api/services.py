"""Project, snapshot and build logic shared by the API routes and the CLI."""

import io
import json
import zipfile
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..common import queue
from ..common.buildfiles import ConfigError, ProjectConfig, crate_name_from, crate_root, generated_files
from ..common.config import UPSTREAM_COMMIT, get_settings
from ..common.models import (
    Artifact,
    Blob,
    Build,
    BuildEvent,
    Project,
    ProjectFile,
    Snapshot,
    TemplateCheck,
    Toolchain,
    User,
)
from ..common.paths import PathError, check_dir, check_file, language_of, normalize
from ..common.storage import blob_key, get_store, sha256_bytes
from . import templates
from .ratelimit import enforce

ACTIVE_STATUSES = ("queued", "running")
FINAL_STATUSES = ("succeeded", "failed", "cancelled", "timed_out", "error")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.isoformat()


# ---------------------------------------------------------------- projects and files


def get_owned_project(db: Session, user: User, project_id: str) -> Project:
    project = db.get(Project, project_id) if len(project_id) <= 32 else None
    if project is None or project.owner_id != user.id:
        raise HTTPException(404, "project not found")
    return project


def project_files(db: Session, project: Project) -> list[ProjectFile]:
    return list(db.scalars(select(ProjectFile).where(ProjectFile.project_id == project.id).order_by(ProjectFile.path)))


def project_config(project: Project) -> ProjectConfig:
    return ProjectConfig.from_project(project.crate_name, project.kind, project.settings or {})


def _usage(db: Session, project: Project) -> tuple[int, int]:
    count, total = db.execute(
        select(func.count(ProjectFile.id), func.coalesce(func.sum(ProjectFile.size), 0))
        .where(ProjectFile.project_id == project.id, ProjectFile.kind == "file")
    ).one()
    return int(count), int(total)


def _ensure_parent_dirs(db: Session, project: Project, path: str) -> None:
    parts = path.split("/")[:-1]
    for depth in range(1, len(parts) + 1):
        folder = "/".join(parts[:depth])
        exists = db.scalar(select(ProjectFile.id).where(ProjectFile.project_id == project.id,
                                                        ProjectFile.path == folder))
        if exists is None:
            db.add(ProjectFile(project_id=project.id, path=folder, kind="dir", content="", size=0, sha256=""))
            db.flush()


def write_file(db: Session, project: Project, path: str, content: str, base_sha256: str | None = None,
               check_limits: bool = True) -> ProjectFile:
    settings = get_settings()
    try:
        path = check_file(path)
    except PathError as error:
        raise HTTPException(400, str(error))
    data = content.encode("utf-8")
    if len(data) > settings.max_file_bytes:
        raise HTTPException(413, f"a file can be at most {settings.max_file_bytes // 1024} KiB")
    existing = db.scalar(select(ProjectFile).where(ProjectFile.project_id == project.id, ProjectFile.path == path))
    if existing is not None and existing.kind == "dir":
        raise HTTPException(409, "a folder already has that name")
    if existing is not None and base_sha256 and existing.sha256 != base_sha256:
        raise HTTPException(409, "the file changed since you opened it; reload it first")
    if check_limits:
        count, total = _usage(db, project)
        new_total = total - (existing.size if existing else 0) + len(data)
        if new_total > settings.max_project_bytes:
            raise HTTPException(413, f"a project can be at most {settings.max_project_bytes // (1024 * 1024)} MiB")
        if existing is None and count + 1 > settings.max_files_per_project:
            raise HTTPException(413, f"a project can have at most {settings.max_files_per_project} files")
    digest = sha256_bytes(data)
    if existing is None:
        _ensure_parent_dirs(db, project, path)
        existing = ProjectFile(project_id=project.id, path=path, kind="file")
        db.add(existing)
    existing.content = content
    existing.size = len(data)
    existing.sha256 = digest
    existing.updated_at = utcnow()
    project.updated_at = utcnow()
    db.flush()
    return existing


def make_dir(db: Session, project: Project, path: str) -> ProjectFile:
    try:
        path = check_dir(path)
    except PathError as error:
        raise HTTPException(400, str(error))
    existing = db.scalar(select(ProjectFile).where(ProjectFile.project_id == project.id, ProjectFile.path == path))
    if existing is not None:
        if existing.kind != "dir":
            raise HTTPException(409, "a file already has that name")
        return existing
    _ensure_parent_dirs(db, project, path + "/x")
    folder = db.scalar(select(ProjectFile).where(ProjectFile.project_id == project.id, ProjectFile.path == path))
    assert folder is not None
    return folder


def _subtree(db: Session, project: Project, path: str) -> list[ProjectFile]:
    return list(db.scalars(select(ProjectFile).where(
        ProjectFile.project_id == project.id,
        (ProjectFile.path == path) | (ProjectFile.path.startswith(path + "/")),
    )))


def delete_path(db: Session, project: Project, path: str) -> int:
    try:
        path = normalize(path)
    except PathError as error:
        raise HTTPException(400, str(error))
    rows = _subtree(db, project, path)
    if not rows:
        raise HTTPException(404, "no such file or folder")
    for row in rows:
        db.delete(row)
    project.updated_at = utcnow()
    db.flush()
    return len(rows)


def rename_path(db: Session, project: Project, source: str, dest: str) -> None:
    try:
        source, dest = normalize(source), normalize(dest)
    except PathError as error:
        raise HTTPException(400, str(error))
    rows = _subtree(db, project, source)
    if not rows:
        raise HTTPException(404, "no such file or folder")
    if _subtree(db, project, dest):
        raise HTTPException(409, "something already has that name")
    is_dir = any(row.path == source and row.kind == "dir" for row in rows)
    for row in rows:
        new_path = dest + row.path[len(source):]
        try:
            check_dir(new_path) if row.kind == "dir" else check_file(new_path)
        except PathError as error:
            raise HTTPException(400, str(error))
        row.path = new_path
    db.flush()
    _ensure_parent_dirs(db, project, dest + ("/x" if is_dir else ""))
    project.updated_at = utcnow()


def create_project(db: Session, user: User, name: str, kind: str, template_id: str | None) -> Project:
    settings = get_settings()
    owned = db.scalar(select(func.count(Project.id)).where(Project.owner_id == user.id)) or 0
    if owned >= settings.max_projects_per_user:
        raise HTTPException(413, f"you can have at most {settings.max_projects_per_user} projects")
    template_id = template_id or templates.DEFAULT_FOR_KIND[kind]
    template = templates.get(template_id)
    if template is None:
        raise HTTPException(400, "unknown template")
    project = Project(owner_id=user.id, name=name.strip(), kind=template["kind"],
                      crate_name=crate_name_from(name), settings=dict(template["settings"]),
                      template_id=template_id)
    db.add(project)
    db.flush()
    for path, content in templates.files_of(template_id).items():
        write_file(db, project, path, content, check_limits=False)
    return project


def project_json(db: Session, project: Project, with_files: bool = True) -> dict:
    data = {
        "id": project.id,
        "name": project.name,
        "crate_name": project.crate_name,
        "kind": project.kind,
        "settings": project.settings,
        "toolchain_version": project.toolchain_version,
        "template_id": project.template_id,
        "created_at": iso(project.created_at),
        "updated_at": iso(project.updated_at),
    }
    if with_files:
        data["files"] = [
            {"path": f.path, "kind": f.kind, "size": f.size, "sha256": f.sha256, "language": language_of(f.path)}
            for f in project_files(db, project)
        ]
        try:
            data["generated_files"] = generated_files(project_config(project))
        except ConfigError as error:
            data["generated_files"] = {}
            data["config_error"] = str(error)
    return data


# ---------------------------------------------------------------- snapshots, export and import


def take_snapshot(db: Session, project: Project, user: User | None, reason: str, label: str = "") -> Snapshot:
    store = get_store()
    manifest, total = [], 0
    for row in project_files(db, project):
        if row.kind == "dir":
            manifest.append({"path": row.path, "kind": "dir"})
            continue
        data = row.content.encode("utf-8")
        if db.get(Blob, row.sha256) is None:
            store.put_bytes(blob_key(row.sha256), data, "text/plain; charset=utf-8")
            db.add(Blob(sha256=row.sha256, size=len(data)))
            db.flush()
        manifest.append({"path": row.path, "kind": "file", "sha256": row.sha256, "size": len(data)})
        total += len(data)
    snapshot = Snapshot(project_id=project.id, created_by=user.id if user else None, reason=reason,
                        label=label[:120], manifest=manifest, total_bytes=total,
                        project_config={"crate_name": project.crate_name, "kind": project.kind,
                                        "settings": project.settings})
    db.add(snapshot)
    db.flush()
    return snapshot


def restore_snapshot(db: Session, project: Project, snapshot: Snapshot, user: User) -> None:
    take_snapshot(db, project, user, "restore", label="Before restoring an older version")
    store = get_store()
    for row in project_files(db, project):
        db.delete(row)
    db.flush()
    for entry in snapshot.manifest:
        if entry["kind"] == "dir":
            continue
        content = store.get_bytes(blob_key(entry["sha256"])).decode("utf-8")
        write_file(db, project, entry["path"], content, check_limits=False)
    for entry in snapshot.manifest:
        if entry["kind"] == "dir":
            make_dir(db, project, entry["path"])


def export_zip(db: Session, project: Project) -> bytes:
    buffer = io.BytesIO()
    prefix = project.crate_name + "/"
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for row in project_files(db, project):
            if row.kind == "file":
                archive.writestr(prefix + row.path, row.content)
        try:
            for name, content in generated_files(project_config(project), "PATH/TO/anthropics/rattle/rattle").items():
                archive.writestr(prefix + name, content)
        except ConfigError:
            pass
        archive.writestr(prefix + "STUDIO-EXPORT.md", (
            f"# {project.name}\n\nExported from Rattle Studio.\n\n"
            "To build it yourself you need the Rattle compiler, built from "
            f"https://github.com/anthropics/rattle at commit {UPSTREAM_COMMIT}.\n"
            "Edit the path in MODULE.bazel to point at that repository's `rattle/` folder, then run\n"
            f"`bazel build //:{project.crate_name}`.\n\n"
            "Files copied from upstream templates keep their Apache-2.0 headers.\n"))
    return buffer.getvalue()


def import_zip(db: Session, user: User, name: str, data: bytes) -> tuple[Project, list[str]]:
    settings = get_settings()
    if len(data) > settings.max_import_bytes:
        raise HTTPException(413, f"an archive can be at most {settings.max_import_bytes // (1024 * 1024)} MiB")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        entries = [info for info in archive.infolist() if not info.is_dir()]
    except zipfile.BadZipFile:
        raise HTTPException(400, "that isn't a zip archive")
    if len(entries) > settings.max_files_per_project * 2:
        raise HTTPException(413, "the archive has too many files")
    if sum(info.file_size for info in entries) > settings.max_project_bytes * 2:
        raise HTTPException(413, "the archive is too large when unpacked")
    # Archives often wrap everything in one folder; drop it.
    names = [info.filename for info in entries]
    common = names[0].split("/")[0] + "/" if names and all(n.startswith(names[0].split("/")[0] + "/") for n in names) else ""
    owned = db.scalar(select(func.count(Project.id)).where(Project.owner_id == user.id)) or 0
    if owned >= settings.max_projects_per_user:
        raise HTTPException(413, f"you can have at most {settings.max_projects_per_user} projects")
    project = Project(owner_id=user.id, name=name.strip()[:80] or "Imported project", kind="binary",
                      crate_name=crate_name_from(name or "imported"), settings={"deps": ["std"], "o3": False,
                                                                               "const_eval": False, "axioms": []})
    db.add(project)
    db.flush()
    skipped = []
    for info in entries:
        path = info.filename[len(common):]
        if info.file_size > settings.max_file_bytes:
            skipped.append(f"{path} (too large)")
            continue
        try:
            check_file(path)
            content = archive.read(info).decode("utf-8")
        except (PathError, UnicodeDecodeError):
            skipped.append(path)
            continue
        write_file(db, project, path, content)
    paths = {row.path for row in project_files(db, project)}
    if "src/lib.rt" in paths or "src/lib.rs" in paths:
        if "src/main.rt" not in paths and "src/main.rs" not in paths:
            project.kind = "library"
    take_snapshot(db, project, user, "import", label="Imported")
    return project, skipped


# ---------------------------------------------------------------- toolchains and templates


def default_toolchain(db: Session) -> Toolchain | None:
    chosen = db.scalar(select(Toolchain).where(Toolchain.status == "active", Toolchain.is_default.is_(True)))
    return chosen or db.scalar(select(Toolchain).where(Toolchain.status == "active")
                               .order_by(Toolchain.created_at.desc()))


def toolchain_for(db: Session, project: Project) -> Toolchain | None:
    if project.toolchain_version:
        chosen = db.get(Toolchain, project.toolchain_version)
        if chosen is not None and chosen.status == "active":
            return chosen
    return default_toolchain(db)


def templates_with_status(db: Session) -> list[dict]:
    listed = templates.public_list()
    toolchain = default_toolchain(db)
    if toolchain is None:
        return listed
    checks = {c.template_id: c.status for c in db.scalars(
        select(TemplateCheck).where(TemplateCheck.toolchain_version == toolchain.version))}
    for item in listed:
        item["status"] = checks.get(item["id"], "untested")
        item["checked_with"] = toolchain.version if item["id"] in checks else None
    return listed


# ---------------------------------------------------------------- builds


def add_event(db: Session, build_id: str, kind: str, message: str = "", data: dict | None = None) -> None:
    db.add(BuildEvent(build_id=build_id, kind=kind, message=message))
    db.flush()
    try:
        queue.publish(build_id, kind, {"message": message, **(data or {})})
    except Exception:  # The database row is the record; a Redis hiccup only delays the live view.
        pass


def build_limits(mode: str) -> dict:
    s = get_settings()
    if mode == "verified":
        return {"timeout_s": s.verified_timeout_seconds, "memory_mb": s.verified_memory_mb, "vcpus": s.verified_vcpus,
                "disk_mb": s.job_disk_mb, "max_log_bytes": s.max_log_bytes}
    if mode == "unproved":
        return {"timeout_s": s.unproved_timeout_seconds, "memory_mb": s.unproved_memory_mb, "vcpus": s.unproved_vcpus,
                "disk_mb": s.job_disk_mb, "max_log_bytes": s.max_log_bytes}
    return {"timeout_s": s.run_timeout_seconds, "memory_mb": s.run_memory_mb, "vcpus": s.run_vcpus,
            "disk_mb": 1024, "max_log_bytes": s.max_run_output_bytes}


def _check_build_allowed(db: Session, user: User, ip: str) -> None:
    settings = get_settings()
    if settings.require_verified_email_for_builds and user.email_verified_at is None:
        raise HTTPException(403, "verify your email address before building")
    enforce(f"build:{user.id}", 30, 600, db=db, user_id=user.id, ip=ip)
    active = db.scalar(select(func.count(Build.id)).where(Build.user_id == user.id,
                                                         Build.status.in_(ACTIVE_STATUSES))) or 0
    if active >= settings.max_concurrent_builds_per_user:
        raise HTTPException(429, f"you already have {active} builds running; wait for one or cancel it")
    today = db.scalar(select(func.count(Build.id)).where(
        Build.user_id == user.id, Build.created_at >= utcnow() - timedelta(days=1))) or 0
    if today >= settings.max_builds_per_user_per_day:
        raise HTTPException(429, "you've reached today's build limit")
    queued = db.scalar(select(func.count(Build.id)).where(Build.status == "queued")) or 0
    if queued >= settings.max_queued_builds_total:
        raise HTTPException(503, "the build queue is full right now; try again in a few minutes")


def _no_toolchain() -> HTTPException:
    return HTTPException(503, "No Rattle toolchain is installed on this Studio yet, so builds are unavailable. "
                              "An administrator has to build and register one (see docs/DEPLOYMENT.md).")


def submit_build(db: Session, user: User, project: Project, mode: str, ip: str, retry_of: str | None = None) -> Build:
    toolchain = toolchain_for(db, project)
    if toolchain is None:
        raise _no_toolchain()
    try:
        config = project_config(project)
        paths = {row.path for row in project_files(db, project)}
        if config.kind == "binary" or mode == "unproved":
            crate_root(paths, config.kind)
        else:
            crate_root(paths, "library")
        if mode == "unproved" and config.kind != "binary":
            raise ConfigError("unproved builds link an executable, so they need a binary crate (src/main.rt)")
    except ConfigError as error:
        raise HTTPException(400, str(error))
    _check_build_allowed(db, user, ip)
    snapshot = take_snapshot(db, project, user, "build")
    build = Build(project_id=project.id, user_id=user.id, snapshot_id=snapshot.id, mode=mode,
                  toolchain_version=toolchain.version, limits=build_limits(mode), retry_of=retry_of)
    db.add(build)
    db.flush()
    add_event(db, build.id, "submitted", f"{mode} build of snapshot {snapshot.id[:8]} with toolchain {toolchain.version}")
    db.commit()  # The worker must see the row before it sees the job.
    queue.enqueue(build.id)
    add_event(db, build.id, "queued", "waiting for a worker")
    return build


def retry_build(db: Session, user: User, build: Build, ip: str) -> Build:
    """Runs the same snapshot again, with the same mode and toolchain."""
    if build.status in ACTIVE_STATUSES:
        raise HTTPException(409, "the build is still running")
    toolchain = db.get(Toolchain, build.toolchain_version)
    if toolchain is None or toolchain.status != "active":
        raise _no_toolchain()
    _check_build_allowed(db, user, ip)
    retry = Build(project_id=build.project_id, user_id=user.id, snapshot_id=build.snapshot_id, mode=build.mode,
                  toolchain_version=build.toolchain_version, limits=build_limits(build.mode), retry_of=build.id,
                  run_of=build.run_of, stdin=build.stdin)
    db.add(retry)
    db.flush()
    add_event(db, retry.id, "submitted", f"retry of build {build.id[:8]} (same snapshot and toolchain)")
    db.commit()
    queue.enqueue(retry.id)
    add_event(db, retry.id, "queued", "waiting for a worker")
    return retry


def latest_executable_build(db: Session, project: Project) -> Build | None:
    return db.scalar(
        select(Build).join(Artifact, Artifact.build_id == Build.id)
        .where(Build.project_id == project.id, Build.status == "succeeded", Artifact.kind == "executable")
        .order_by(Build.finished_at.desc()).limit(1))


def submit_run(db: Session, user: User, project: Project, run_of: str | None, stdin: str, ip: str) -> Build:
    settings = get_settings()
    if len(stdin.encode("utf-8")) > settings.max_stdin_bytes:
        raise HTTPException(413, f"standard input can be at most {settings.max_stdin_bytes // 1024} KiB")
    source = db.get(Build, run_of) if run_of else latest_executable_build(db, project)
    if source is None or source.project_id != project.id:
        raise HTTPException(404, "build something first: there's no executable to run")
    executable = db.scalar(select(Artifact).where(Artifact.build_id == source.id, Artifact.kind == "executable"))
    if source.status != "succeeded" or executable is None:
        raise HTTPException(400, "that build has no executable to run")
    toolchain = db.get(Toolchain, source.toolchain_version)
    if toolchain is None or toolchain.status != "active":
        raise _no_toolchain()
    _check_build_allowed(db, user, ip)
    build = Build(project_id=project.id, user_id=user.id, snapshot_id=source.snapshot_id, mode="run",
                  toolchain_version=source.toolchain_version, limits=build_limits("run"), run_of=source.id,
                  stdin=stdin)
    db.add(build)
    db.flush()
    label = "a verified" if source.mode == "verified" else "an UNPROVED"
    add_event(db, build.id, "submitted", f"run {label} executable from build {source.id[:8]}")
    db.commit()
    queue.enqueue(build.id)
    add_event(db, build.id, "queued", "waiting for a worker")
    return build


def cancel_build(db: Session, build: Build) -> None:
    if build.status not in ACTIVE_STATUSES:
        raise HTTPException(409, f"the build has already {build.status}")
    build.cancel_requested = True
    queue.request_cancel(build.id)
    if build.status == "queued":
        # No worker has it yet; the worker skips it when it arrives.
        build.status = "cancelled"
        build.finished_at = utcnow()
        add_event(db, build.id, "cancelled", "cancelled before a worker started it")
        add_event(db, build.id, "finished", "cancelled", {"status": "cancelled", "verdict": "none", "exit_code": None})
    else:
        add_event(db, build.id, "cancel_requested", "stopping the worker's virtual machine")


def build_json(db: Session, build: Build, with_artifacts: bool = False) -> dict:
    data = {
        "id": build.id, "project_id": build.project_id, "mode": build.mode, "status": build.status,
        "verdict": build.verdict, "exit_code": build.exit_code, "error_message": build.error_message,
        "toolchain_version": build.toolchain_version, "snapshot_id": build.snapshot_id,
        "created_at": iso(build.created_at), "started_at": iso(build.started_at),
        "finished_at": iso(build.finished_at), "worker_id": build.worker_id, "retry_of": build.retry_of,
        "run_of": build.run_of, "cpu_seconds": build.cpu_seconds, "cpu_seconds_estimated": build.cpu_seconds_estimated,
        "wall_seconds": build.wall_seconds, "peak_memory_mb": build.peak_memory_mb,
        "log_bytes": build.log_bytes, "log_truncated": build.log_truncated, "limits": build.limits,
        "proved": build.mode == "verified" and build.verdict == "passed",
    }
    if with_artifacts:
        data["artifacts"] = [artifact_json(a) for a in db.scalars(
            select(Artifact).where(Artifact.build_id == build.id).order_by(Artifact.created_at))]
        data["events"] = [{"kind": e.kind, "message": e.message, "at": iso(e.created_at)} for e in db.scalars(
            select(BuildEvent).where(BuildEvent.build_id == build.id).order_by(BuildEvent.id))]
    return data


def artifact_json(artifact: Artifact) -> dict:
    return {"id": artifact.id, "kind": artifact.kind, "name": artifact.name, "size": artifact.size,
            "sha256": artifact.sha256, "proved": artifact.proved, "created_at": iso(artifact.created_at)}


def dumps(data) -> str:
    return json.dumps(data, separators=(",", ":"))
