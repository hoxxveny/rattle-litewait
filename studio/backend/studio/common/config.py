"""Settings, read from environment variables that start with STUDIO_."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# The upstream commit this Studio release was written against.
UPSTREAM_REPO = "https://github.com/anthropics/rattle"
UPSTREAM_COMMIT = "3237c1496bb7566637d2bacf51c67d8c984d4e56"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="STUDIO_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"

    # Data stores
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5432/studio"
    redis_url: str = "redis://127.0.0.1:6379/0"
    storage_backend: Literal["s3", "local"] = "local"
    storage_local_dir: str = "/var/lib/rattle-studio/storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str = "rattle-studio"
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "us-east-1"

    # Web
    public_base_url: str = "http://localhost:3000"
    cookie_secure: bool = True
    session_days: int = 14
    registration_mode: Literal["open", "invite", "closed"] = "open"
    require_verified_email_for_builds: bool = True
    trust_proxy_headers: bool = False

    # Email (if no SMTP host is set, emails are written to the API log instead of being sent)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "Rattle Studio <no-reply@localhost>"
    smtp_starttls: bool = True

    # Project limits
    max_file_bytes: int = 512 * 1024
    max_project_bytes: int = 8 * 1024 * 1024
    max_files_per_project: int = 400
    max_projects_per_user: int = 50
    max_import_bytes: int = 4 * 1024 * 1024

    # Build limits
    max_concurrent_builds_per_user: int = 2
    max_builds_per_user_per_day: int = 200
    max_queued_builds_total: int = 500
    verified_timeout_seconds: int = 1800
    unproved_timeout_seconds: int = 600
    run_timeout_seconds: int = 20
    verified_memory_mb: int = 8192
    unproved_memory_mb: int = 4096
    run_memory_mb: int = 1024
    verified_vcpus: int = 4
    unproved_vcpus: int = 2
    run_vcpus: int = 1
    job_disk_mb: int = 16384
    # Low-memory mode, for a worker on an ordinary PC (8-16 GB, plus swap). Verified builds then run one Bazel
    # action at a time, cap Bazel's own JVM, prove the user's crate with few threads, and take the library's
    # proofs prechecked by the toolchain builder (upstream's --define checked=take), when the toolchain has them.
    low_memory: bool = False
    compiler_threads: int = 2
    low_memory_proof_threads: int = 1
    max_log_bytes: int = 4 * 1024 * 1024
    max_run_output_bytes: int = 1024 * 1024
    max_stdin_bytes: int = 64 * 1024
    artifact_retention_days: int = 30

    # Cost estimates shown in the admin panel: price per vCPU-hour of your worker hosts
    cost_per_vcpu_hour: float = 0.04
    cost_currency: str = "USD"

    # Worker
    worker_id: str | None = None
    runner: Literal["firecracker", "insecure-local"] = "firecracker"
    allow_insecure_runner: bool = False
    toolchain_root: str = "/opt/rattle-studio/toolchains"
    jobs_dir: str = "/var/lib/rattle-studio/jobs"
    max_parallel_jobs: int = 2
    firecracker_binary: str = "/usr/local/bin/firecracker"
    jailer_binary: str | None = "/usr/local/bin/jailer"
    jailer_uid: int = 10000
    jailer_gid: int = 10000
    jailer_chroot_base: str = "/srv/jailer"
    guest_kernel: str = "/opt/rattle-studio/kernel/vmlinux"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
