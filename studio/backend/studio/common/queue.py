"""The job queue and live build events, on Redis.

Jobs: one Redis stream (`studio:jobs`) read by a consumer group of workers, so a job stays claimed until a
worker acknowledges it, and a dead worker's jobs can be reclaimed.

Events: each build has a stream (`studio:build:<id>`) of events and log lines. The API's SSE endpoint reads
it, so what the browser shows is what the worker reported.
"""

import json
import time
from typing import Any

import redis

from .config import get_settings

JOBS_STREAM = "studio:jobs"
JOBS_GROUP = "workers"
WORKERS_HASH = "studio:workers"
EVENT_TTL_SECONDS = 2 * 24 * 3600
EVENT_MAXLEN = 60000

_client: redis.Redis | None = None


def client() -> redis.Redis:
    global _client
    if _client is None:
        # Blocking reads wait up to 10 s, so the socket timeout must be longer than that.
        _client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True, socket_timeout=30,
                                       socket_connect_timeout=5, health_check_interval=30, retry_on_timeout=True)
    return _client


def reset_client() -> None:
    global _client
    _client = None


def events_key(build_id: str) -> str:
    return f"studio:build:{build_id}"


def cancel_key(build_id: str) -> str:
    return f"studio:cancel:{build_id}"


def ensure_group(r: redis.Redis | None = None) -> None:
    r = r or client()
    try:
        r.xgroup_create(JOBS_STREAM, JOBS_GROUP, id="0", mkstream=True)
    except redis.ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


def enqueue(build_id: str) -> str:
    r = client()
    ensure_group(r)
    return r.xadd(JOBS_STREAM, {"build_id": build_id})


def request_cancel(build_id: str) -> None:
    r = client()
    r.set(cancel_key(build_id), "1", ex=EVENT_TTL_SECONDS)
    r.publish("studio:cancel", build_id)


def is_cancel_requested(build_id: str) -> bool:
    return client().exists(cancel_key(build_id)) == 1


def publish(build_id: str, kind: str, data: dict[str, Any] | None = None) -> str:
    """Adds one event to a build's stream. `kind` is an event type, or `log` for a line of output."""
    r = client()
    key = events_key(build_id)
    pipe = r.pipeline()
    pipe.xadd(key, {"type": kind, "data": json.dumps(data or {}), "ts": f"{time.time():.3f}"},
              maxlen=EVENT_MAXLEN, approximate=True)
    pipe.expire(key, EVENT_TTL_SECONDS)
    result = pipe.execute()
    return result[0]


def publish_logs(build_id: str, lines: list[str]) -> None:
    if not lines:
        return
    r = client()
    key = events_key(build_id)
    pipe = r.pipeline()
    for line in lines:
        pipe.xadd(key, {"type": "log", "data": json.dumps({"line": line}), "ts": f"{time.time():.3f}"},
                  maxlen=EVENT_MAXLEN, approximate=True)
    pipe.expire(key, EVENT_TTL_SECONDS)
    pipe.execute()


def heartbeat(worker_id: str, info: dict[str, Any]) -> None:
    client().hset(WORKERS_HASH, worker_id, json.dumps({**info, "seen": time.time()}))


def live_workers(max_age_seconds: float = 45) -> list[dict[str, Any]]:
    r = client()
    workers = []
    for worker_id, raw in r.hgetall(WORKERS_HASH).items():
        try:
            info = json.loads(raw)
        except ValueError:
            continue
        if time.time() - info.get("seen", 0) <= max_age_seconds:
            workers.append({"id": worker_id, **info})
        elif time.time() - info.get("seen", 0) > 7 * 24 * 3600:
            r.hdel(WORKERS_HASH, worker_id)
    return workers


def pending_jobs() -> int:
    """Jobs that a worker has claimed but not yet acknowledged."""
    r = client()
    try:
        ensure_group(r)
        return int(r.xpending(JOBS_STREAM, JOBS_GROUP)["pending"])
    except redis.RedisError:
        return 0
