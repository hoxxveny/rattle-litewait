"""Administration commands.

    studio init-db
    studio create-admin EMAIL
    studio register-toolchain /opt/rattle-studio/toolchains/VERSION/manifest.json [--default]
    studio smoke-test-templates [--timeout 3600]
    studio worker
"""

import argparse
import getpass
import json
import sys
import time

from sqlalchemy import select


def init_db_command(_args) -> None:
    from .common.db import init_db

    init_db()
    print("Database tables are ready.")


def create_admin(args) -> None:
    from .api.security import check_password_rules, hash_password
    from .common.db import init_db, session_scope
    from .common.models import User
    from .api.services import utcnow

    init_db()
    password = getpass.getpass("Password for the admin account: ")
    check_password_rules(password)
    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == args.email.lower()))
        if user is None:
            user = User(email=args.email.lower(), password_hash=hash_password(password),
                        display_name=args.email.split("@")[0])
            db.add(user)
        else:
            user.password_hash = hash_password(password)
        user.role = "admin"
        user.email_verified_at = user.email_verified_at or utcnow()
    print(f"{args.email} is an administrator.")


def register_toolchain_command(args) -> None:
    from .api.routers.admin import register_toolchain
    from .common.db import init_db, session_scope

    init_db()
    with open(args.manifest) as handle:
        manifest = json.load(handle)
    with session_scope() as db:
        toolchain = register_toolchain(db, manifest, args.default)
        print(f"Registered toolchain {toolchain.version} (upstream {toolchain.upstream_commit[:12]})"
              + (" as the default." if args.default else "."))


def smoke_test_templates(args) -> None:
    """Builds every template with the default toolchain on the real workers, and records which ones work.

    For binaries with an expected-output.txt, it also runs the program and compares the output.
    """
    from .api import services, templates
    from .common.db import init_db, session_scope
    from .common.models import Build, Project, TemplateCheck, User
    from .common.storage import get_store

    init_db()
    with session_scope() as db:
        toolchain = services.default_toolchain(db)
        if toolchain is None:
            sys.exit("No toolchain is registered. Run `studio register-toolchain` first.")
        smoke = db.scalar(select(User).where(User.email == "smoke-test@rattle-studio.invalid"))
        if smoke is None:
            from .api.security import hash_password, new_token

            smoke = User(email="smoke-test@rattle-studio.invalid", password_hash=hash_password(new_token()),
                         display_name="Template smoke test", email_verified_at=services.utcnow())
            db.add(smoke)
            db.flush()
        smoke_id, version = smoke.id, toolchain.version

    def wait(build_id: str) -> Build:
        deadline = time.monotonic() + args.timeout
        while time.monotonic() < deadline:
            with session_scope() as db:
                build = db.get(Build, build_id)
                if build.status in services.FINAL_STATUSES:
                    db.expunge(build)
                    return build
            time.sleep(5)
        raise TimeoutError(build_id)

    results = {}
    for template in templates.manifest():
        with session_scope() as db:
            user = db.get(User, smoke_id)
            project = services.create_project(db, user, f"smoke {template['id']}", template["kind"], template["id"])
            build = services.submit_build(db, user, project, "verified", "127.0.0.1")
            project_id, build_id = project.id, build.id
        built = wait(build_id)
        status = "works" if built.status == "succeeded" else "fails"
        detail = built.status
        expected = templates.files_of(template["id"]).get("expected-output.txt")
        if status == "works" and template["kind"] == "binary" and expected is not None:
            with session_scope() as db:
                user, project = db.get(User, smoke_id), db.get(Project, project_id)
                run = services.submit_run(db, user, project, build_id, "", "127.0.0.1")
                run_id = run.id
            ran = wait(run_id)
            output = get_store().get_bytes(ran.log_key).decode() if ran.log_key else ""
            if ran.status != "succeeded" and ran.exit_code not in (132,):
                status, detail = "fails", f"run {ran.status} ({ran.exit_code})"
            elif output != expected:
                status, detail = "fails", "output differs from upstream's expected output"
        with session_scope() as db:
            check = db.scalar(select(TemplateCheck).where(TemplateCheck.toolchain_version == version,
                                                          TemplateCheck.template_id == template["id"]))
            check = check or TemplateCheck(toolchain_version=version, template_id=template["id"])
            check.status, check.build_id, check.checked_at = status, build_id, services.utcnow()
            db.add(check)
            db.delete(db.get(Project, project_id))
        results[template["id"]] = (status, detail)
        print(f"{template['id']:40} {status:6} {detail}", flush=True)
    failed = [t for t, (s, _) in results.items() if s != "works"]
    print(f"\n{len(results) - len(failed)} of {len(results)} templates work with {version}.")
    if failed:
        print("The IDE marks the others as failing with this toolchain.")


def worker_command(_args) -> None:
    from .worker.agent import main

    main()


def main() -> None:
    parser = argparse.ArgumentParser(prog="studio", description="Rattle Studio administration")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db").set_defaults(func=init_db_command)
    admin = commands.add_parser("create-admin")
    admin.add_argument("email")
    admin.set_defaults(func=create_admin)
    toolchain = commands.add_parser("register-toolchain")
    toolchain.add_argument("manifest")
    toolchain.add_argument("--default", action="store_true")
    toolchain.set_defaults(func=register_toolchain_command)
    smoke = commands.add_parser("smoke-test-templates")
    smoke.add_argument("--timeout", type=int, default=3600)
    smoke.set_defaults(func=smoke_test_templates)
    commands.add_parser("worker").set_defaults(func=worker_command)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
