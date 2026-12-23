import json

from studio.api.routers.admin import register_toolchain
from studio.common import queue
from studio.common.db import session_scope
from studio.common.models import User

MANIFEST = {
    "version": "rattle-3237c149-test",
    "upstream_commit": "3237c1496bb7566637d2bacf51c67d8c984d4e56",
    "rattle_sha256": "a" * 64,
    "image_sha256": "b" * 64,
    "bazel_version": "9.3.1",
}


def add_toolchain():
    with session_scope() as db:
        register_toolchain(db, MANIFEST, make_default=True)


def project_for(browser, **body):
    return browser.post("/api/projects", json={"name": "Builder", **body}).json()["id"]


def test_build_without_toolchain_is_refused_honestly(browser):
    browser.register()
    pid = project_for(browser)
    response = browser.post(f"/api/projects/{pid}/build", json={"mode": "verified"})
    assert response.status_code == 503
    assert "No Rattle toolchain" in response.json()["error"]


def test_unverified_email_cannot_build(browser):
    add_toolchain()
    browser.register(verify=False)
    pid = project_for(browser)
    assert browser.post(f"/api/projects/{pid}/build", json={}).status_code == 403


def test_build_is_snapshotted_queued_and_cancellable(browser):
    add_toolchain()
    browser.register()
    pid = project_for(browser)
    response = browser.post(f"/api/projects/{pid}/build", json={})
    assert response.status_code == 202, response.text
    build = response.json()
    assert build["mode"] == "verified" and build["status"] == "queued" and build["proved"] is False
    assert build["toolchain_version"] == MANIFEST["version"] and build["snapshot_id"]
    jobs = queue.client().xrange(queue.JOBS_STREAM)
    assert [fields["build_id"] for _, fields in jobs] == [build["id"]]

    cancelled = browser.post(f"/api/builds/{build['id']}/cancel").json()
    assert cancelled["status"] == "cancelled"
    detail = browser.get(f"/api/builds/{build['id']}").json()
    assert [e["kind"] for e in detail["events"]] == ["submitted", "queued", "cancelled", "finished"]
    assert browser.post(f"/api/builds/{build['id']}/cancel").status_code == 409


def test_events_stream_replays_real_events(browser):
    add_toolchain()
    browser.register()
    pid = project_for(browser)
    build = browser.post(f"/api/projects/{pid}/build", json={}).json()
    queue.publish_logs(build["id"], ["INFO: Analyzed target //:builder", "error: something real"])
    browser.post(f"/api/builds/{build['id']}/cancel")
    with browser.client.stream("GET", f"/api/builds/{build['id']}/events") as stream:
        body = "".join(stream.iter_text())
    kinds = [line.split(": ", 1)[1] for line in body.splitlines() if line.startswith("event: ")]
    assert kinds[0] == "build" and kinds[-1] == "end"
    assert ["submitted", "queued", "log", "log", "cancelled", "finished"] == [k for k in kinds if k not in ("build", "end")]
    assert "error: something real" in body
    logs = browser.get(f"/api/builds/{build['id']}/logs").text
    assert "error: something real" in logs


def test_unproved_needs_a_binary_and_runs_need_an_executable(browser):
    add_toolchain()
    browser.register()
    library = project_for(browser, template_id="contracts-max")
    response = browser.post(f"/api/projects/{library}/build", json={"mode": "unproved"})
    assert response.status_code == 400 and "binary" in response.json()["error"]
    binary = project_for(browser)
    response = browser.post(f"/api/projects/{binary}/run", json={"stdin": ""})
    assert response.status_code == 404


def test_concurrency_limit_and_isolation(browser, make_browser):
    add_toolchain()
    browser.register()
    pid = project_for(browser)
    assert browser.post(f"/api/projects/{pid}/build", json={}).status_code == 202
    assert browser.post(f"/api/projects/{pid}/build", json={"mode": "unproved"}).status_code == 202
    third = browser.post(f"/api/projects/{pid}/build", json={})
    assert third.status_code == 429
    build_id = browser.get(f"/api/projects/{pid}/builds").json()["builds"][0]["id"]
    eve = make_browser()
    eve.register(email="eve@example.com")
    assert eve.get(f"/api/builds/{build_id}").status_code == 404
    assert eve.post(f"/api/builds/{build_id}/cancel").status_code == 404
    assert eve.get(f"/api/builds/{build_id}/logs").status_code == 404
    with eve.client.stream("GET", f"/api/builds/{build_id}/events") as stream:
        assert stream.status_code == 404


def test_admin_overview_and_health(browser):
    add_toolchain()
    user = browser.register()
    with session_scope() as db:
        db.get(User, user["id"]).role = "admin"
    overview = browser.get("/api/admin/overview")
    assert overview.status_code == 200, overview.text
    data = overview.json()
    assert data["users"] == 1 and "costs" in data and data["workers"] == []
    health = browser.get("/api/health").json()
    assert health["checks"] == {"database": "ok", "redis": "ok", "storage": "ok"}
    assert health["default_toolchain"] == MANIFEST["version"] and health["builds_available"] is False
    toolchains = browser.get("/api/toolchains").json()
    assert toolchains["default"] == MANIFEST["version"] and toolchains["toolchains"][0]["workers_online"] == 0
    assert json.dumps(toolchains)  # serializable
