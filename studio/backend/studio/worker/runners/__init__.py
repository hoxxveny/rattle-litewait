from ...common.config import Settings
from .base import RunResult, Runner, SandboxSpec


def make_runner(settings: Settings) -> Runner:
    if settings.runner == "firecracker":
        from .firecracker import FirecrackerRunner

        return FirecrackerRunner(settings)
    from .insecure_local import InsecureLocalRunner

    return InsecureLocalRunner(settings)


__all__ = ["RunResult", "Runner", "SandboxSpec", "make_runner"]
