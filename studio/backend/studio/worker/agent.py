"""The worker agent: takes jobs from the queue, runs them in a sandbox and reports back.

    python -m studio.worker

Every event it sends is something that happened on this worker, with its own timestamp.
"""

import json
import logging
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psutil
import redis
from sqlalchemy import select, update

from ..common import queue
from ..common.config import get_settings
from ..common.db import init_db, session_scope
from ..common.models import Artifact, Build, BuildEvent, Snapshot
from ..common.storage import get_store, sha256_bytes
from . import pipeline
from .runners import RunResult, SandboxSpec, make_runner

log = logging.getLogger("studio.worker")

STAGE_EVENTS = {
    "toolchain_ready": ("compiler_initialised", "the Rattle toolchain is ready in the sandbox"),
    "verifying": ("verifying", "bazel is compiling the crate and checking its proofs"),
    "compiling": ("compiling", "rattle build --unproved is compiling (no proofs)"),
    "collecting": ("collecting", "copying the outputs"),
    "running": ("running", "the program is running"),
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Worker:
    def __init__(self):
        self.settings = get_settings()
        self.worker_id = self.settings.worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.runner = make_runner(self.settings)
        self.jobs_dir = Path(self.settings.jobs_dir)
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.running: set[str] = set()
        self.lock = threading.Lock()
        self.stop = threading.Event()

    # ------------------------------------------------------------------ bookkeeping

    def toolchains(self) -> list[str]:
        root = Path(self.settings.toolchain_root)
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if p.is_dir() and self.runner.has_toolchain(p))

    def heartbeat_loop(self) -> None:
        while not self.stop.is_set():
            try:
                memory = psutil.virtual_memory()
                with self.lock:
                    running = sorted(self.running)
                queue.heartbeat(self.worker_id, {
                    "host": socket.gethostname(), "runner": self.runner.name, "toolchains": self.toolchains(),
                    "running": running, "slots": self.settings.max_parallel_jobs,
                    "cpu_percent": psutil.cpu_percent(interval=None), "cpus": psutil.cpu_count(),
                    "memory_used_mb": round((memory.total - memory.available) / 1048576),
                    "memory_total_mb": round(memory.total / 1048576),
                    "host_problems": self.runner.check_host(),
                })
            except Exception as error:
                log.warning("heartbeat failed: %s", error)
            self.stop.wait(10)

    def event(self, build_id: str, kind: str, message: str = "", data: dict | None = None) -> None:
        with session_scope() as db:
            db.add(BuildEvent(build_id=build_id, kind=kind, message=message))
        try:
            queue.publish(build_id, kind, {"message": message, **(data or {})})
        except Exception as error:
            log.warning("could not publish %s for %s: %s", kind, build_id, error)

    def reap_lost_builds(self) -> None:
        """Marks builds whose worker disappeared, so users aren't left waiting forever."""
        settings = self.settings
        longest = max(settings.verified_timeout_seconds, settings.unproved_timeout_seconds) + 600
        live = {w["id"] for w in queue.live_workers(max_age_seconds=120)}
        with session_scope() as db:
            stale = db.scalars(select(Build).where(Build.status == "running",
                                                   Build.started_at < utcnow() - timedelta(seconds=120)))
            lost = [b for b in stale if b.worker_id not in live or
                    (b.started_at and b.started_at < utcnow() - timedelta(seconds=longest))]
            ids = [b.id for b in lost]
            for build in lost:
                build.status, build.finished_at = "error", utcnow()
                build.error_message = "the worker running this build stopped responding"
        for build_id in ids:
            self.event(build_id, "error", "the worker running this build stopped responding")
            self.event(build_id, "finished", "error", {"status": "error", "verdict": "none", "exit_code": None})

    # ------------------------------------------------------------------ one job

    def claim(self, build_id: str) -> Build | None:
        with session_scope() as db:
            claimed = db.execute(
                update(Build).where(Build.id == build_id, Build.status == "queued", Build.cancel_requested.is_(False))
                .values(status="running", worker_id=self.worker_id, started_at=utcnow())
            ).rowcount
            if not claimed:
                return None
            return db.get(Build, build_id)

    def finish(self, build_id: str, *, status: str, verdict: str = "none", exit_code: int | None = None,
               message: str = "", result: RunResult | None = None, log_key: str | None = None,
               log_bytes: int = 0, log_truncated: bool = False) -> None:
        settings = self.settings
        with session_scope() as db:
            build = db.get(Build, build_id)
            build.status, build.verdict, build.exit_code = status, verdict, exit_code
            build.finished_at = utcnow()
            build.error_message = message if status in ("error", "timed_out") else ""
            build.log_key, build.log_bytes, build.log_truncated = log_key, log_bytes, log_truncated
            if result is not None:
                build.wall_seconds = round(result.wall_seconds, 3)
                build.cpu_seconds = round(result.cpu_seconds, 3) if result.cpu_seconds is not None else None
                build.cpu_seconds_estimated = result.cpu_estimated
                build.peak_memory_mb = round(result.peak_memory_mb, 1) if result.peak_memory_mb else None
                if build.cpu_seconds is not None:
                    build.estimated_cost = round(build.cpu_seconds / 3600 * settings.cost_per_vcpu_hour, 6)
        self.event(build_id, "finished", message or status,
                   {"status": status, "verdict": verdict, "exit_code": exit_code})

    def process(self, build_id: str) -> None:
        try:
            build = self.claim(build_id)
            if build is None:
                log.info("skipping %s: not queued any more", build_id)
                return
            with self.lock:
                self.running.add(build_id)
            job_dir = self.jobs_dir / build_id
            try:
                self._process(build, job_dir)
            except Exception as error:
                log.exception("build %s failed inside the worker", build_id)
                self.event(build_id, "error", f"worker error: {error}")
                self.finish(build_id, status="error", message=f"internal error on the worker: {type(error).__name__}")
            finally:
                pipeline.cleanup(job_dir)
                pipeline.cleanup(job_dir.parent / f"{build_id}.vm")
        finally:
            with self.lock:
                self.running.discard(build_id)

    def _process(self, build: Build, job_dir: Path) -> None:
        settings, store = self.settings, get_store()
        self.event(build.id, "worker_assigned", f"worker {self.worker_id} ({self.runner.name} sandbox)")
        toolchain_dir = Path(settings.toolchain_root) / build.toolchain_version
        if not self.runner.has_toolchain(toolchain_dir):
            self.finish(build.id, status="error",
                        message=f"toolchain {build.toolchain_version} is not installed on worker {self.worker_id}")
            return
        manifest = json.loads((toolchain_dir / "manifest.json").read_text())
        tree = Path(manifest.get("tree_path", "/opt/rattle"))
        limits = build.limits or {}
        if job_dir.exists():
            pipeline.cleanup(job_dir)
        job_dir.mkdir(parents=True)

        placeholder = SandboxSpec(build_id=build.id, job_dir=job_dir, toolchain_dir=toolchain_dir,
                                  toolchain_tree=tree, timeout_s=0, memory_mb=0, vcpus=0, disk_mb=0,
                                  max_output_bytes=0, stage_nonce="", kill_on_output_cap=False)
        toolchain_inside, job_inside = self.runner.inside_paths(placeholder)
        if build.mode == "run":
            with session_scope() as db:
                executable = db.scalar(select(Artifact).where(Artifact.build_id == build.run_of,
                                                              Artifact.kind == "executable"))
                key = executable.storage_key if executable else None
            if key is None:
                self.finish(build.id, status="error", message="the executable to run is no longer stored")
                return
            prepared = pipeline.prepare_run(store, job_dir, build.id, key, build.stdin)
        else:
            with session_scope() as db:
                snapshot = db.get(Snapshot, build.snapshot_id)
                manifest_files, project_config = list(snapshot.manifest), dict(snapshot.project_config)
            options = pipeline.BuildOptions(
                low_memory=settings.low_memory,
                memory_mb=int(limits.get("memory_mb") or settings.verified_memory_mb) * 85 // 100,
                proof_threads=settings.low_memory_proof_threads,
                compiler_threads=settings.compiler_threads,
                # The toolchain builder records whether it packed the library's prechecked proofs.
                take_checked=bool(manifest.get("checked_sha256")),
            )
            prepared = pipeline.prepare_build(store, job_dir, build.id, build.mode, manifest_files, project_config,
                                              toolchain_inside, job_inside, options)

        def on_lines(lines: list[str]) -> None:
            try:
                queue.publish_logs(build.id, lines)
            except Exception as error:
                log.warning("could not publish log lines: %s", error)

        def on_stage(stage: str) -> None:
            kind, message = STAGE_EVENTS.get(stage, (stage, stage))
            self.event(build.id, kind, message)

        spec = SandboxSpec(
            build_id=build.id, job_dir=job_dir, toolchain_dir=toolchain_dir, toolchain_tree=tree,
            timeout_s=int(limits.get("timeout_s", 600)), memory_mb=int(limits.get("memory_mb", 4096)),
            vcpus=int(limits.get("vcpus", 2)), disk_mb=int(limits.get("disk_mb", 8192)),
            max_output_bytes=int(limits.get("max_log_bytes", settings.max_log_bytes)),
            stage_nonce=prepared.stage_nonce, kill_on_output_cap=build.mode == "run",
            env={"CRATE": prepared.config.crate_name if prepared.config else "program"},
            on_lines=on_lines, on_stage=on_stage, should_cancel=lambda: queue.is_cancel_requested(build.id),
        )
        self.event(build.id, "vm_starting", f"starting a sandbox: {spec.vcpus} vCPU, {spec.memory_mb} MiB, "
                                            f"{spec.timeout_s}s limit, no network")
        result = self.runner.execute(spec)

        log_key, log_bytes = None, 0
        if result.log_path and result.log_path.exists():
            data = result.log_path.read_bytes()
            log_key, log_bytes = f"logs/{build.id}.log", len(data)
            store.put_bytes(log_key, data, "text/plain; charset=utf-8")
            with session_scope() as db:
                db.add(Artifact(build_id=build.id, kind="log", name=f"build-{build.id[:8]}.log", storage_key=log_key,
                                size=len(data), sha256=sha256_bytes(data), proved=False))
        common = {"result": result, "log_key": log_key, "log_bytes": log_bytes, "log_truncated": result.output_capped}

        if result.infrastructure_error:
            self.finish(build.id, status="error", message=result.infrastructure_error, **common)
            return
        if result.cancelled:
            self.finish(build.id, status="cancelled", message="cancelled by the user", **common)
            return
        if result.timed_out:
            self.finish(build.id, status="timed_out", verdict="failed" if build.mode == "verified" else "none",
                        message=f"stopped after the {spec.timeout_s}s time limit", **common)
            return
        if build.mode == "run" and result.output_capped:
            self.finish(build.id, status="failed", exit_code=result.exit_code,
                        message=f"stopped: the program printed more than {spec.max_output_bytes // 1024} KiB", **common)
            return

        code = result.exit_code
        succeeded = code == 0
        if succeeded and build.mode != "run":
            self._store_outputs(build, job_dir, prepared)
        verdict = ("passed" if succeeded else "failed") if build.mode == "verified" else "none"
        message = pipeline.describe_exit(build.mode, code)
        if build.mode == "verified":
            message = ("verified: every proof checked" if succeeded else
                       "not verified: the build or a proof failed; the log shows the compiler's messages") + f" ({message})"
        elif build.mode == "unproved":
            message = ("built WITHOUT proofs" if succeeded else "the unproved build failed") + f" ({message})"
        self.finish(build.id, status="succeeded" if succeeded else "failed", verdict=verdict, exit_code=code,
                    message=message, **common)

    def _store_outputs(self, build: Build, job_dir: Path, prepared: pipeline.PreparedJob) -> None:
        store = get_store()
        crate = prepared.config.crate_name if prepared.config else "program"
        for file_name, kind, proved in prepared.outputs:
            path = job_dir / "out" / file_name
            if not path.is_file():
                continue
            data = path.read_bytes()
            name = file_name if proved else f"{crate}-UNPROVED"
            if kind == "axioms":
                name = f"{crate}.verdict.axioms"
            key = f"artifacts/{build.id}/{name}"
            store.put_bytes(key, data, "text/plain; charset=utf-8" if kind == "axioms" else "application/octet-stream")
            with session_scope() as db:
                db.add(Artifact(build_id=build.id, kind=kind, name=name, storage_key=key, size=len(data),
                                sha256=sha256_bytes(data), proved=proved and build.mode == "verified"))
            if kind == "axioms":
                axioms = data.decode("utf-8", "replace").strip()
                self.event(build.id, "axioms", axioms or "this verdict relies on no axioms", {"axioms": axioms})
            else:
                self.event(build.id, "artifact", f"{name} ({len(data)} bytes)", {"name": name, "proved": proved})

    # ------------------------------------------------------------------ main loop

    def serve(self) -> None:
        problems = self.runner.check_host()
        for problem in problems:
            log.error("host problem: %s", problem)
        log.info("worker %s ready: runner=%s, toolchains=%s", self.worker_id, self.runner.name, self.toolchains())
        threading.Thread(target=self.heartbeat_loop, daemon=True).start()
        r = queue.client()
        queue.ensure_group(r)
        pool = ThreadPoolExecutor(max_workers=self.settings.max_parallel_jobs)
        last_reap = 0.0
        while not self.stop.is_set():
            if time.monotonic() - last_reap > 60:
                try:
                    self.reap_lost_builds()
                except Exception as error:
                    log.warning("reaping lost builds failed: %s", error)
                last_reap = time.monotonic()
            with self.lock:
                free = self.settings.max_parallel_jobs - len(self.running)
            if free <= 0 or problems:
                time.sleep(1)
                problems = self.runner.check_host() if problems else problems
                continue
            try:
                response = r.xreadgroup(queue.JOBS_GROUP, self.worker_id, {queue.JOBS_STREAM: ">"}, count=free,
                                        block=5000)
            except (redis.TimeoutError, redis.ConnectionError) as error:
                log.warning("Redis read failed (%s); retrying", error)
                time.sleep(2)
                continue
            except redis.ResponseError as error:
                if "NOGROUP" in str(error):
                    queue.ensure_group(r)
                    continue
                raise
            for _, entries in response or []:
                for message_id, fields in entries:
                    build_id = fields.get("build_id", "")

                    def run(build_id=build_id, message_id=message_id):
                        try:
                            self.process(build_id)
                        finally:
                            r.xack(queue.JOBS_STREAM, queue.JOBS_GROUP, message_id)

                    with self.lock:
                        self.running.add(build_id)  # Reserve the slot before the thread starts.
                    pool.submit(run)

    def run_once(self, build_id: str) -> None:
        """Processes one build directly, without the queue. Used by tests and the smoke-test command."""
        self.process(build_id)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    Worker().serve()
