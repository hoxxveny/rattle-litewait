"""Tests for the worker's sandbox plumbing and job pipeline.

The real Rattle toolchain can't run in CI (it needs 16-32 GiB of memory), so no test here compiles or verifies
Rattle code, and nothing pretends to. These tests check the parts around it: streaming, stage markers, limits,
cancellation, the generated scripts, and the run pipeline using a small C program as the executable.
"""

import os
import json
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from studio.common import queue
from studio.common.buildfiles import ProjectConfig
from studio.common.config import get_settings
from studio.common.db import session_scope
from studio.common.models import Artifact, Build, BuildEvent
from studio.common.storage import LocalStore, get_store, sha256_bytes
from studio.worker import pipeline
from studio.worker.agent import Worker
from studio.worker.runners.base import SandboxSpec
from studio.worker.runners.firecracker import FirecrackerRunner
from studio.worker.runners.insecure_local import InsecureLocalRunner

from .test_builds import MANIFEST, add_toolchain, project_for


def make_spec(tmp_path: Path, script: str, **overrides) -> tuple[SandboxSpec, dict]:
    job = tmp_path / "job"
    job.mkdir()
    (job / "run.sh").write_text("#!/bin/bash\nstage() { echo \"::studio-${STAGE_NONCE}::stage $1\"; }\n" + script)
    seen = {"lines": [], "stages": []}
    values = dict(build_id="b1", job_dir=job, toolchain_dir=tmp_path, toolchain_tree=tmp_path, timeout_s=10,
                  memory_mb=512, vcpus=1, disk_mb=64, max_output_bytes=1 << 20, stage_nonce="n0nce",
                  kill_on_output_cap=False, on_lines=seen["lines"].extend, on_stage=seen["stages"].append)
    values.update(overrides)
    return SandboxSpec(**values), seen


@pytest.fixture
def runner():
    return InsecureLocalRunner(get_settings())


def test_streams_lines_stages_and_exit_status(tmp_path, runner):
    spec, seen = make_spec(tmp_path, 'echo one\nstage verifying\necho "::studio-wrong::stage fake"\necho two >&2\nexit 3\n')
    result = runner.execute(spec)
    assert result.exit_code == 3 and not result.timed_out
    assert seen["stages"] == ["verifying"]
    assert seen["lines"] == ["one", "::studio-wrong::stage fake", "two"]
    assert result.log_path.read_text() == "one\n::studio-wrong::stage fake\ntwo\n"
    assert result.cpu_seconds is not None


def test_timeout_kills_the_whole_process_group(tmp_path, runner):
    spec, _ = make_spec(tmp_path, "sleep 60 &\nsleep 60\n", timeout_s=1)
    started = time.monotonic()
    result = runner.execute(spec)
    assert result.timed_out and time.monotonic() - started < 10
    assert subprocess.run(["pgrep", "-f", "sleep 60"], capture_output=True).returncode != 0


def test_cancel(tmp_path, runner):
    flag = threading.Event()
    threading.Timer(0.5, flag.set).start()
    spec, _ = make_spec(tmp_path, "sleep 60\n", should_cancel=flag.is_set)
    result = runner.execute(spec)
    assert result.cancelled and not result.timed_out


def test_runs_are_stopped_when_they_print_too_much(tmp_path, runner):
    spec, seen = make_spec(tmp_path, "yes\n", max_output_bytes=10_000, kill_on_output_cap=True)
    result = runner.execute(spec)
    assert result.output_capped and result.exit_code != 0
    assert seen["lines"][-1].startswith("[Rattle Studio: output stopped")


def test_memory_limit_applies_to_runs(tmp_path, runner):
    source = tmp_path / "hog.c"
    source.write_text("#include <stdlib.h>\n#include <string.h>\nint main(){char*p=malloc(1u<<30);"
                      "if(!p)return 42;memset(p,1,1u<<30);return 0;}\n")
    subprocess.run(["gcc", "-O0", "-o", str(tmp_path / "hog"), str(source)], check=True)
    spec, _ = make_spec(tmp_path, f"exec {tmp_path / 'hog'}\n", memory_mb=128, kill_on_output_cap=True)
    assert runner.execute(spec).exit_code == 42


def test_generated_scripts_use_upstream_commands(tmp_path):
    store = LocalStore(str(tmp_path / "store"))
    data = b"#![dialect(Rust)]\nfn main() {}\n"
    store.put_bytes(f"blobs/{sha256_bytes(data)[:2]}/{sha256_bytes(data)}", data)
    manifest = [{"path": "src", "kind": "dir"}, {"path": "src/main.rt", "kind": "file", "sha256": sha256_bytes(data)}]
    config = {"crate_name": "bank", "kind": "binary", "settings": {"deps": ["std"]}}
    verified = pipeline.prepare_build(store, tmp_path / "v", "b1", "verified", manifest, config, "/opt/rattle", "/job")
    script = (tmp_path / "v" / "run.sh").read_text()
    assert '--output_user_root="$JOB/bazel-root" build //:bank' in script
    project = tmp_path / "v" / "project"
    assert (project / "src/main.rt").read_bytes() == data
    assert 'path = "/opt/rattle/src/rattle",' in (project / "MODULE.bazel").read_text()
    assert "rattle_binary(" in (project / "BUILD.bazel").read_text()
    rc = (project / ".bazelrc").read_text()
    assert "--repository_cache=/opt/rattle/bazel-repo-cache" in rc and "--disk_cache=/opt/rattle/cache/bazel-disk" in rc
    assert [o[0] for o in verified.outputs] == ["bank", "bank.verdict.axioms"]

    pipeline.prepare_build(store, tmp_path / "u", "b2", "unproved", manifest, config, "/opt/rattle", "/job")
    script = (tmp_path / "u" / "run.sh").read_text()
    assert '"$TOOLCHAIN/src/rattle/build/rattle" "build" "--unproved" "--threads" "2" "--crate-name" "bank"' in script
    assert '"bank=src/main.rt,core,std"' in script and '"std=$TOOLCHAIN/lib/std.rti"' in script


def test_worker_reports_a_missing_toolchain_honestly(browser):
    add_toolchain()
    browser.register()
    pid = project_for(browser)
    build = browser.post(f"/api/projects/{pid}/build", json={}).json()
    Worker().run_once(build["id"])
    detail = browser.get(f"/api/builds/{build['id']}").json()
    assert detail["status"] == "error" and detail["verdict"] == "none"
    assert f"toolchain {MANIFEST['version']} is not installed on worker test-worker" in detail["error_message"]
    assert [e["kind"] for e in detail["events"]][-2:] == ["worker_assigned", "finished"]


def install_test_toolchain_dir() -> Path:
    """A toolchain folder with only a manifest. Runs don't use the compiler, so it is enough for testing runs."""
    folder = Path(get_settings().toolchain_root) / MANIFEST["version"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps({**MANIFEST, "note": "test fixture: no compiler inside",
                                                      "tree_path": str(folder)}))
    return folder


def fake_succeeded_build_with(browser, pid: str, binary: bytes) -> str:
    """Records a build whose executable is the given (C test) binary, to exercise the run pipeline."""
    with session_scope() as db:
        user_id = browser.get("/api/auth/me").json()["user"]["id"]
        build = Build(project_id=pid, user_id=user_id, mode="unproved", status="succeeded",
                      toolchain_version=MANIFEST["version"], limits={})
        db.add(build)
        db.flush()
        key = f"artifacts/{build.id}/program-UNPROVED"
        get_store().put_bytes(key, binary)
        db.add(Artifact(build_id=build.id, kind="executable", name="program-UNPROVED", storage_key=key,
                        size=len(binary), sha256=sha256_bytes(binary)))
        from datetime import datetime, timezone
        build.finished_at = datetime.now(timezone.utc)
        return build.id


def compile_c(tmp_path: Path, source: str) -> bytes:
    (tmp_path / "t.c").write_text(source)
    subprocess.run(["gcc", "-O1", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")], check=True)
    return (tmp_path / "t").read_bytes()


def test_run_pipeline_end_to_end_with_a_c_test_binary(browser, tmp_path):
    add_toolchain()
    install_test_toolchain_dir()
    browser.register()
    pid = project_for(browser)
    echo = compile_c(tmp_path, '#include <stdio.h>\nint main(){char b[64];if(!fgets(b,64,stdin))return 1;'
                               'printf("got: %s",b);return 0;}\n')
    source_build = fake_succeeded_build_with(browser, pid, echo)
    run = browser.post(f"/api/projects/{pid}/run", json={"build_id": source_build, "stdin": "hello\n"}).json()
    assert run["mode"] == "run" and run["status"] == "queued"
    Worker().run_once(run["id"])
    detail = browser.get(f"/api/builds/{run['id']}").json()
    assert detail["status"] == "succeeded" and detail["exit_code"] == 0 and detail["verdict"] == "none"
    assert browser.get(f"/api/builds/{run['id']}/logs").text == "got: hello\n"
    kinds = [e["kind"] for e in detail["events"]]
    assert kinds[:3] == ["submitted", "queued", "worker_assigned"] and "running" in kinds and kinds[-1] == "finished"

    trap = compile_c(tmp_path, "int main(){__builtin_trap();}\n")
    source_build = fake_succeeded_build_with(browser, pid, trap)
    run = browser.post(f"/api/projects/{pid}/run", json={"build_id": source_build}).json()
    Worker().run_once(run["id"])
    detail = browser.get(f"/api/builds/{run['id']}").json()
    assert detail["status"] == "failed" and detail["exit_code"] == 132
    assert "SIGILL" in detail["events"][-1]["message"]


def test_cancelled_while_queued_is_never_run(browser):
    add_toolchain()
    install_test_toolchain_dir()
    browser.register()
    pid = project_for(browser)
    build = browser.post(f"/api/projects/{pid}/build", json={}).json()
    browser.post(f"/api/builds/{build['id']}/cancel")
    Worker().run_once(build["id"])
    with session_scope() as db:
        assert db.get(Build, build["id"]).worker_id is None
        kinds = [e.kind for e in db.query(BuildEvent).filter_by(build_id=build["id"]).order_by(BuildEvent.id)]
    assert "worker_assigned" not in kinds


@pytest.mark.skipif(shutil.which("mkfs.ext4") is None or shutil.which("debugfs") is None, reason="needs e2fsprogs")
def test_firecracker_job_disk_round_trip(tmp_path):
    """The parts of the microVM runner that work without KVM: building the job disk and reading /out back."""
    job = tmp_path / "job"
    (job / "out").mkdir(parents=True)
    (job / "run.sh").write_text("echo hi\n")
    (job / "out" / "program").write_bytes(b"\x7fELF fake bytes")
    runner = FirecrackerRunner(get_settings())
    (tmp_path / "s").mkdir()
    spec, _ = make_spec(tmp_path / "s", "", disk_mb=32)
    spec.job_dir = job
    image = runner._job_disk(spec, tmp_path, "secret-nonce")
    assert not (job / ".exit-nonce").exists()
    dump = tmp_path / "dump"
    dump.mkdir()
    subprocess.run(["debugfs", "-R", f"rdump /out {dump}", str(image)], check=True, capture_output=True)
    assert (dump / "out" / "program").read_bytes() == b"\x7fELF fake bytes"
    listing = subprocess.run(["debugfs", "-R", "cat /.exit-nonce", str(image)], capture_output=True, text=True)
    assert listing.stdout.strip() == "secret-nonce"
    problems = runner.check_host()
    # Some hosts, GitHub's among them, have /dev/kvm. The check has to name it exactly when it's missing.
    assert any("/dev/kvm" in p for p in problems) == (not os.path.exists("/dev/kvm"))


def test_queue_heartbeat_and_live_workers():
    queue.heartbeat("w1", {"toolchains": ["x"]})
    assert [w["id"] for w in queue.live_workers()] == ["w1"]


def test_low_memory_build_options(tmp_path):
    store = LocalStore(str(tmp_path / "store"))
    data = b"#![dialect(Rust)]\nfn main() {}\n"
    store.put_bytes(f"blobs/{sha256_bytes(data)[:2]}/{sha256_bytes(data)}", data)
    manifest = [{"path": "src", "kind": "dir"}, {"path": "src/main.rt", "kind": "file", "sha256": sha256_bytes(data)}]
    config = {"crate_name": "bank", "kind": "binary", "settings": {"deps": ["std"]}}
    options = pipeline.BuildOptions(low_memory=True, memory_mb=6000, proof_threads=1, compiler_threads=1,
                                    take_checked=True)
    pipeline.prepare_build(store, tmp_path / "v", "b1", "verified", manifest, config, "/opt/rattle", "/job", options)
    rc = (tmp_path / "v" / "project" / ".bazelrc").read_text().splitlines()
    for line in ["startup --host_jvm_args=-Xmx1g", "build --jobs=1", "build --define proof_threads=1",
                 "build --local_resources=memory=6000", "build --define checked=take"]:
        assert line in rc
    pipeline.prepare_build(store, tmp_path / "u", "b2", "unproved", manifest, config, "/opt/rattle", "/job", options)
    assert '"--threads" "1"' in (tmp_path / "u" / "run.sh").read_text()
    # Upstream's defaults stay untouched when the options are off.
    pipeline.prepare_build(store, tmp_path / "d", "b3", "verified", manifest, config, "/opt/rattle", "/job")
    plain = (tmp_path / "d" / "project" / ".bazelrc").read_text()
    assert "proof_threads" not in plain and "checked=take" not in plain and "--jobs" not in plain
