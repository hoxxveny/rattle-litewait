"""Runs jobs as ordinary processes on the worker host. FOR DEVELOPMENT ONLY.

This runner gives no isolation: a job can read the host's files and use its network. It exists so the queue,
streaming, cancellation and limits can be developed and tested without KVM. It refuses to start unless
STUDIO_ALLOW_INSECURE_RUNNER=true, and never in production.
"""

import os
import resource
import signal
import subprocess
import threading
import time
from pathlib import Path

from ...common.config import Settings
from .base import OutputSink, RunResult, Runner, SandboxSpec


class InsecureLocalRunner(Runner):
    name = "insecure-local"

    def __init__(self, settings: Settings):
        if settings.is_production or not settings.allow_insecure_runner:
            raise RuntimeError("the insecure-local runner is for development only; set STUDIO_RUNNER=firecracker")
        self.settings = settings

    def inside_paths(self, spec: SandboxSpec) -> tuple[str, str]:
        return str(spec.toolchain_tree), str(spec.job_dir)

    def has_toolchain(self, toolchain_dir: Path) -> bool:
        return (toolchain_dir / "manifest.json").is_file()

    def execute(self, spec: SandboxSpec) -> RunResult:
        toolchain, job = self.inside_paths(spec)
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": f"{job}/home",
            "LANG": "C.UTF-8",
            "TOOLCHAIN": toolchain,
            "JOB": job,
            "STAGE_NONCE": spec.stage_nonce,
            **spec.env,
        }
        memory_bytes = spec.memory_mb * 1024 * 1024
        limit_memory = spec.kill_on_output_cap  # Only for runs: Bazel's JVM reserves far more address space than it uses.

        def apply_limits():
            os.setsid()
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            resource.setrlimit(resource.RLIMIT_NOFILE, (4096, 4096))
            disk = spec.disk_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_FSIZE, (disk, disk))
            cpu = spec.timeout_s * max(1, spec.vcpus) + 5
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
            if limit_memory:
                resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))

        sink = OutputSink(spec, spec.job_dir / "output.log")
        started = time.monotonic()
        process = subprocess.Popen(["/bin/bash", str(spec.job_dir / "run.sh")], cwd=str(spec.job_dir), env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   preexec_fn=apply_limits, close_fds=True)
        assert process.stdout is not None
        fd = process.stdout.fileno()

        def pump():
            while True:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                sink.feed(chunk)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        timed_out = cancelled = False
        # wait4 (rather than Popen.poll) reaps the job itself, which gives the CPU time and peak memory of the
        # job and of the processes it waited for.
        status = usage = None
        while True:
            pid, raw_status, raw_usage = os.wait4(process.pid, os.WNOHANG)
            if pid:
                status, usage = raw_status, raw_usage
                break
            if time.monotonic() - started > spec.timeout_s:
                timed_out = True
            elif spec.should_cancel():
                cancelled = True
            elif spec.kill_on_output_cap and sink.capped:
                pass
            else:
                time.sleep(0.1)
                continue
            _kill_group(process.pid)
            _, status, usage = os.wait4(process.pid, 0)
            break
        process.returncode = code = os.waitstatus_to_exitcode(status)
        _kill_group(process.pid)  # Anything the job left behind.
        reader.join(timeout=5)
        sink.close()
        if code is not None and code < 0:
            code = 128 - code  # Like a shell: 128 + the signal's number.
        return RunResult(
            exit_code=code, timed_out=timed_out, cancelled=cancelled, output_capped=sink.capped,
            wall_seconds=time.monotonic() - started,
            cpu_seconds=(usage.ru_utime + usage.ru_stime) if usage else None,
            peak_memory_mb=(usage.ru_maxrss / 1024) if usage else None,
            log_path=sink.log_path, log_bytes=sink.logged_bytes,
        )


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
