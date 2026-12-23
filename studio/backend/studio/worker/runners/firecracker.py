"""Runs each job in its own Firecracker microVM. This is the production runner.

For every job:
1. The job folder becomes an ext4 disk image (`mkfs.ext4 -d`), with no root mount needed.
2. A microVM boots the guest kernel with two drives: the toolchain image, read-only, as its root
   filesystem, and the job disk, read-write. It has no network interface.
3. `/sbin/studio-init` (sandbox/guest/studio-init) mounts the job disk, layers a throwaway writable overlay
   over the toolchain's Bazel cache, drops to an unprivileged user and runs /job/run.sh. It prints the exit
   status with a secret nonce on the serial console, then powers off.
4. The worker reads the serial console live, kills the VM on timeout or cancel, and copies /out from the job
   disk with `debugfs` afterwards. Then everything is deleted.

With a jailer binary configured, Firecracker runs inside the jailer's chroot, cgroups and seccomp filters,
and the worker reads CPU time and peak memory from the job's cgroup.

Untested in this repository's CI: it needs a Linux host with /dev/kvm. See docs/DEPLOYMENT.md.
"""

import json
import os
import secrets
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from ...common.config import Settings
from .base import OutputSink, RunResult, Runner, SandboxSpec

BOOT_ARGS = "console=ttyS0 reboot=k panic=1 pci=off quiet loglevel=1 init=/sbin/studio-init"


class FirecrackerRunner(Runner):
    name = "firecracker"

    def __init__(self, settings: Settings):
        self.settings = settings

    def check_host(self) -> list[str]:
        problems = []
        if not os.path.exists("/dev/kvm"):
            problems.append("/dev/kvm is missing: this host can't run microVMs")
        for label, path in (("firecracker", self.settings.firecracker_binary), ("guest kernel", self.settings.guest_kernel)):
            if not os.path.isfile(path):
                problems.append(f"{label} not found at {path}")
        if self.settings.jailer_binary and not os.path.isfile(self.settings.jailer_binary):
            problems.append(f"jailer not found at {self.settings.jailer_binary}")
        for tool in ("mkfs.ext4", "debugfs", "truncate"):
            if shutil.which(tool) is None:
                problems.append(f"{tool} is not installed (package e2fsprogs / coreutils)")
        return problems

    def has_toolchain(self, toolchain_dir: Path) -> bool:
        return (toolchain_dir / "manifest.json").is_file() and (toolchain_dir / "rootfs.ext4").is_file()

    # ------------------------------------------------------------------ helpers

    def _job_disk(self, spec: SandboxSpec, vm_dir: Path, exit_nonce: str) -> Path:
        # The guest has no environment from the host, so studio-init reads these from the job disk.
        (spec.job_dir / ".stage-nonce").write_text(spec.stage_nonce)
        (spec.job_dir / ".crate").write_text(spec.env.get("CRATE", "program"))
        nonce_file = spec.job_dir / ".exit-nonce"
        nonce_file.write_text(exit_nonce)
        nonce_file.chmod(0o600)
        image = vm_dir / "job.ext4"
        subprocess.run(["truncate", "-s", f"{spec.disk_mb}M", str(image)], check=True)
        subprocess.run(["mkfs.ext4", "-q", "-F", "-L", "job", "-d", str(spec.job_dir), str(image)], check=True,
                       capture_output=True)
        nonce_file.unlink()
        return image

    def _config(self, spec: SandboxSpec, kernel: str, rootfs: str, job_disk: str) -> dict:
        return {
            "boot-source": {"kernel_image_path": kernel, "boot_args": BOOT_ARGS},
            "drives": [
                {"drive_id": "rootfs", "path_on_host": rootfs, "is_root_device": True, "is_read_only": True},
                {"drive_id": "job", "path_on_host": job_disk, "is_root_device": False, "is_read_only": False},
            ],
            "machine-config": {"vcpu_count": max(1, spec.vcpus), "mem_size_mib": spec.memory_mb, "smt": False},
            "network-interfaces": [],
        }

    def _command(self, spec: SandboxSpec, vm_dir: Path, job_disk: Path) -> tuple[list[str], Path | None]:
        rootfs = spec.toolchain_dir / "rootfs.ext4"
        kernel = Path(self.settings.guest_kernel)
        if not self.settings.jailer_binary:
            config = vm_dir / "vm.json"
            config.write_text(json.dumps(self._config(spec, str(kernel), str(rootfs), str(job_disk))))
            return [self.settings.firecracker_binary, "--no-api", "--config-file", str(config), "--level", "Error"], None
        # The jailer chroots Firecracker, so its files have to be inside the chroot. Hard links need the same
        # filesystem; the rootfs is opened read-only, so sharing its inode is safe.
        vm_id = f"rs{spec.build_id[:20]}"
        chroot = Path(self.settings.jailer_chroot_base) / "firecracker" / vm_id / "root"
        chroot.mkdir(parents=True, exist_ok=True)
        for source, name in ((kernel, "vmlinux"), (rootfs, "rootfs.ext4"), (job_disk, "job.ext4")):
            target = chroot / name
            if target.exists():
                target.unlink()
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
        os.chown(chroot / "job.ext4", self.settings.jailer_uid, self.settings.jailer_gid)
        (chroot / "vm.json").write_text(json.dumps(self._config(spec, "vmlinux", "rootfs.ext4", "job.ext4")))
        cpu_quota = max(1, spec.vcpus) * 100000
        command = [
            self.settings.jailer_binary, "--id", vm_id, "--exec-file", self.settings.firecracker_binary,
            "--uid", str(self.settings.jailer_uid), "--gid", str(self.settings.jailer_gid),
            "--chroot-base-dir", self.settings.jailer_chroot_base, "--cgroup-version", "2",
            "--cgroup", f"memory.max={(spec.memory_mb + 256) * 1024 * 1024}",
            "--cgroup", f"cpu.max={cpu_quota} 100000",
            "--new-pid-ns",
            "--", "--no-api", "--config-file", "vm.json", "--level", "Error",
        ]
        return command, chroot

    def _cgroup_usage(self, vm_id: str) -> tuple[float | None, float | None]:
        base = Path("/sys/fs/cgroup/firecracker") / vm_id
        cpu = memory = None
        try:
            for line in (base / "cpu.stat").read_text().splitlines():
                if line.startswith("usage_usec"):
                    cpu = int(line.split()[1]) / 1e6
            memory = int((base / "memory.peak").read_text().strip()) / (1024 * 1024)
        except (OSError, ValueError):
            pass
        return cpu, memory

    # ------------------------------------------------------------------ execute

    def execute(self, spec: SandboxSpec) -> RunResult:
        problems = self.check_host()
        if problems:
            return RunResult(exit_code=None, infrastructure_error="; ".join(problems))
        vm_dir = spec.job_dir.parent / f"{spec.build_id}.vm"
        vm_dir.mkdir(parents=True, exist_ok=True)
        exit_nonce = secrets.token_hex(16)
        chroot = None
        try:
            job_disk = self._job_disk(spec, vm_dir, exit_nonce)
            command, chroot = self._command(spec, vm_dir, job_disk)
            sink = OutputSink(spec, spec.job_dir / "output.log", exit_nonce=exit_nonce)
            started = time.monotonic()
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, start_new_session=True)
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
            # Booting takes a moment, so a VM gets a few seconds beyond the job's own limit.
            while process.poll() is None:
                if time.monotonic() - started > spec.timeout_s + 15:
                    timed_out = True
                elif spec.should_cancel():
                    cancelled = True
                elif spec.kill_on_output_cap and sink.capped:
                    pass
                else:
                    time.sleep(0.2)
                    continue
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                break
            process.wait()
            reader.join(timeout=5)
            sink.close()
            wall = time.monotonic() - started
            cpu = memory = None
            if chroot is not None:
                cpu, memory = self._cgroup_usage(chroot.parent.name)
                job_disk = chroot / "job.ext4"
            # Copy what the job left in /out.
            out_dir = spec.job_dir / "out"
            shutil.rmtree(out_dir, ignore_errors=True)
            subprocess.run(["debugfs", "-R", f"rdump /out {spec.job_dir}", str(job_disk)], capture_output=True)
            out_dir.mkdir(exist_ok=True)
            exit_code = sink.exit_code
            infrastructure_error = ""
            if exit_code is None and not (timed_out or cancelled):
                infrastructure_error = f"the microVM stopped without reporting an exit status (firecracker exited {process.returncode})"
            return RunResult(
                exit_code=exit_code, timed_out=timed_out, cancelled=cancelled, output_capped=sink.capped,
                wall_seconds=wall, cpu_seconds=cpu if cpu is not None else wall * max(1, spec.vcpus),
                cpu_estimated=cpu is None, peak_memory_mb=memory, infrastructure_error=infrastructure_error,
                log_path=sink.log_path, log_bytes=sink.logged_bytes,
            )
        finally:
            shutil.rmtree(vm_dir, ignore_errors=True)
            if chroot is not None:
                shutil.rmtree(chroot.parent, ignore_errors=True)
