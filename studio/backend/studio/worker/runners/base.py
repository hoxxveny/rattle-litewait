"""What every sandbox runner does, and the output handling they share."""

import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

StageCallback = Callable[[str], None]
LinesCallback = Callable[[list[str]], None]


@dataclass
class SandboxSpec:
    build_id: str
    job_dir: Path            # holds run.sh, project/, bin/, stdin.txt; outputs land in job_dir/out
    toolchain_dir: Path      # the toolchain's folder on this host (manifest.json, rootfs.ext4, tree)
    toolchain_tree: Path     # the unpacked toolchain on this host, for runners without a VM image
    timeout_s: int
    memory_mb: int
    vcpus: int
    disk_mb: int
    max_output_bytes: int
    stage_nonce: str
    kill_on_output_cap: bool  # runs are stopped when they print too much; builds just stop logging
    env: dict[str, str] = field(default_factory=dict)
    on_lines: LinesCallback = lambda lines: None
    on_stage: StageCallback = lambda stage: None
    should_cancel: Callable[[], bool] = lambda: False


@dataclass
class RunResult:
    exit_code: int | None
    timed_out: bool = False
    cancelled: bool = False
    output_capped: bool = False
    wall_seconds: float = 0.0
    cpu_seconds: float | None = None
    cpu_estimated: bool = False
    peak_memory_mb: float | None = None
    infrastructure_error: str = ""
    log_path: Path | None = None
    log_bytes: int = 0


class OutputSink:
    """Splits a job's output into lines, pulls out stage markers, batches lines for the live view, keeps the log.

    Stage markers carry a random per-job nonce, so text that a compiler quotes from user source can't fake them.
    """

    def __init__(self, spec: SandboxSpec, log_path: Path, exit_nonce: str | None = None):
        self.spec = spec
        self.stage_re = re.compile(rf"^::studio-{re.escape(spec.stage_nonce)}::stage ([a-z_]+)$")
        self.exit_re = re.compile(rf"^::studio-exit-{re.escape(exit_nonce)}:: (-?\d+)$") if exit_nonce else None
        self.exit_code: int | None = None
        self.log = log_path.open("wb")
        self.log_path = log_path
        self.partial = b""
        self.batch: list[str] = []
        self.last_flush = time.monotonic()
        self.logged_bytes = 0
        self.capped = False

    def feed(self, data: bytes) -> None:
        data = self.partial + data
        *lines, self.partial = data.split(b"\n")
        for raw in lines:
            self._line(raw)
        if len(self.partial) > 16384:  # A very long line without a newline: emit it in pieces.
            self._line(self.partial)
            self.partial = b""
        self.maybe_flush()

    def _line(self, raw: bytes) -> None:
        text = raw.decode("utf-8", "replace").rstrip("\r")
        if self.exit_re is not None:
            match = self.exit_re.match(text)
            if match:
                self.exit_code = int(match.group(1))
                return
        match = self.stage_re.match(text)
        if match:
            self.flush()
            self.spec.on_stage(match.group(1))
            return
        if self.capped:
            return
        size = len(text.encode()) + 1
        if self.logged_bytes + size > self.spec.max_output_bytes:
            self.capped = True
            notice = f"[Rattle Studio: output stopped after {self.spec.max_output_bytes // 1024} KiB]"
            self.batch.append(notice)
            self.log.write(notice.encode() + b"\n")
            return
        self.logged_bytes += size
        self.batch.append(text)
        self.log.write(text.encode("utf-8", "replace") + b"\n")

    def maybe_flush(self) -> None:
        if len(self.batch) >= 200 or (self.batch and time.monotonic() - self.last_flush > 0.25):
            self.flush()

    def flush(self) -> None:
        if self.batch:
            lines, self.batch = self.batch, []
            self.spec.on_lines(lines)
        self.last_flush = time.monotonic()

    def close(self) -> None:
        if self.partial:
            self._line(self.partial)
            self.partial = b""
        self.flush()
        self.log.close()


class Runner(ABC):
    name = "runner"
    # Where the toolchain and the job appear inside the sandbox.
    toolchain_inside = "/opt/rattle"
    job_inside = "/job"

    @abstractmethod
    def execute(self, spec: SandboxSpec) -> RunResult: ...

    def inside_paths(self, spec: SandboxSpec) -> tuple[str, str]:
        return self.toolchain_inside, self.job_inside

    def check_host(self) -> list[str]:
        """Problems that stop this host from running jobs."""
        return []

    def has_toolchain(self, toolchain_dir: Path) -> bool:
        return (toolchain_dir / "manifest.json").is_file()
