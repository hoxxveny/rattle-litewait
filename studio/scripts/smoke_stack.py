#!/usr/bin/env python3
"""Checks a running Studio end to end, through the web server, the way a browser uses it.

    python3 scripts/smoke_stack.py http://localhost:3000 [--email-log /path/to/api.log]

It signs up, verifies the email (reading the link from the API's development log), creates a project from an
upstream template, edits a file, takes a snapshot, starts a verified build and follows its live events to the
end. With no toolchain installed it checks that the build is refused honestly.
"""

import os
import argparse
import json
import re
import secrets
import sys
import time

import httpx


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("--email-log", default=os.path.expanduser("~/.rattle-studio-dev/run/api.log"))
    args = parser.parse_args()
    client = httpx.Client(base_url=args.base, timeout=30)
    email = f"smoke-{secrets.token_hex(4)}@example.com"

    def call(method, path, **kwargs):
        headers = kwargs.pop("headers", {})
        if method != "GET":
            headers["X-CSRF-Token"] = client.cookies.get("rs_csrf", "")
        response = client.request(method, path, headers=headers, **kwargs)
        return response

    def check(label, condition, detail=""):
        print(("ok   " if condition else "FAIL ") + label + (f"  ({detail})" if detail and not condition else ""))
        if not condition:
            sys.exit(1)

    health = call("GET", "/api/health").json()
    check("health through the web server", health["checks"]["database"] == "ok", health)
    page = client.get("/")
    check("landing page renders", page.status_code == 200 and "Rattle Studio" in page.text)

    response = call("POST", "/api/auth/register", json={"email": email, "password": "smoke test password"})
    check("register", response.status_code == 201, response.text)
    check("CSRF is enforced", client.post("/api/projects", json={"name": "x"}).status_code == 403)

    time.sleep(0.5)
    log = open(args.email_log).read()
    tokens = re.findall(r"verify-email\?token=([\w-]+)", log)
    check("verification email written to the dev log", bool(tokens))
    check("verify email", call("POST", "/api/auth/verify-email", json={"token": tokens[-1]}).status_code == 200)
    check("me shows verified", call("GET", "/api/auth/me").json()["user"]["email_verified"] is True)

    project = call("POST", "/api/projects", json={"name": "Smoke bank", "template_id": "first-bank"}).json()
    check("create project from upstream template", project.get("crate_name") == "smoke_bank", project)
    main_rt = call("GET", f"/api/projects/{project['id']}/files/src/main.rt").json()
    check("template file is upstream's", "Anthropic PBC" in main_rt["content"])
    saved = call("PUT", f"/api/projects/{project['id']}/files/src/main.rt",
                 json={"content": main_rt["content"] + "\n// edited\n", "base_sha256": main_rt["sha256"]})
    check("autosave-style write with conflict check", saved.status_code == 200, saved.text)
    check("generated build file is read-only", call("PUT", f"/api/projects/{project['id']}/files/BUILD.bazel",
                                                    json={"content": "x"}).status_code == 400)

    toolchains = call("GET", "/api/toolchains").json()
    build = call("POST", f"/api/projects/{project['id']}/build", json={"mode": "verified"})
    if not toolchains["default"]:
        check("no toolchain: build refused honestly (503)", build.status_code == 503 and "No Rattle toolchain" in build.text)
        print("\nNo toolchain is registered, so the build path stops here, as it should.")
        return
    check("build accepted", build.status_code == 202, build.text)
    build_id = build.json()["id"]
    kinds = []
    with client.stream("GET", f"/api/builds/{build_id}/events") as stream:
        for line in stream.iter_lines():
            if line.startswith("event: "):
                kinds.append(line[7:])
                if kinds[-1] == "end":
                    break
    print("     events:", " → ".join(k for k in kinds if k != "log"))
    check("live events stream through the web server", kinds[0] == "build" and kinds[-1] == "end")
    detail = call("GET", f"/api/builds/{build_id}").json()
    print("     result:", detail["status"], "|", detail["error_message"] or detail["events"][-1]["message"])
    check("build finished with a recorded status", detail["status"] in ("succeeded", "failed", "error", "timed_out"))


if __name__ == "__main__":
    main()
