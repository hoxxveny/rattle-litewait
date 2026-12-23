# Rattle Studio

> Part of [Rattle Litewait](../README.md). Unofficial community project; not made, endorsed or supported by Anthropic.

A browser IDE for [Rattle](https://github.com/anthropics/rattle), Anthropic's verified Rust-like language.
The Rattle compiler needs 16 GiB of memory to run and 32 GiB to build. Rattle Studio runs the genuine compiler
on remote Linux servers, so users only need a web browser.

![The IDE](docs/screenshots/studio-rattle.png)

## What it does

- **Accounts:** sign up, email verification, login, logout, password reset, profiles, invite codes.
- **Projects:**
  - Create one from any of 30 upstream example programs, copied unchanged.
  - Edit with autosave and conflict checks; folders, rename and delete.
  - History snapshots with restore; zip import and export.
- **Editor (Monaco):**
  - Tabs and line numbers.
  - AnTT highlighting that follows upstream's grammar.
  - Rattle highlighting that is approximate and labelled so, because upstream has no grammar for `.rt` files.
  - Snippets from the guide, and `\name` shortcuts for typing `≡ → λ ℕ`.
  - Errors from the build log marked in the code.
- **Builds on remote workers:**
  - **Verified** (the default): `bazel build` on a generated `rattle_binary` / `rattle_library` rule. It fails unless every proof checks.
  - **Unproved** (explicit opt-in, with a warning): `rattle build --unproved`. Its artifacts are always labelled UNPROVED.
  - **Run:** runs the built executable with standard input, time, memory and output limits, and no network.
  - Live logs and real worker events over Server-Sent Events, with cancel and retry.
  - Downloads: the executable, `NAME.verdict.axioms` and the full log.
- **Admin panel:**
  - Users, builds, verdicts, active jobs, queue length.
  - Workers with CPU and memory, storage use, cost estimates.
  - Errors and suspicious activity.
- **Security:**
  - Every job runs in its own Firecracker microVM with no network.
  - Users can't edit build files.
  - Writable caches are never shared between jobs.
  - CSRF protection, rate limits, quotas and an audit log.

Studio never shows results the toolchain didn't produce. Without an installed toolchain, it refuses to build and
says so.

## How it fits together

```
browser ── HTTPS ── Caddy ─┬─ web (Next.js + Monaco)
                           └─ api (FastAPI) ── Postgres · Redis queue · S3 storage
                                                     │
                              worker hosts (KVM) ────┘  each job → fresh Firecracker microVM
                              running the genuine `rattle` toolchain image (built once on a 32 GiB machine)
```

Read more:
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): what's upstream, and the design decisions.
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): putting it online, step by step.
- [docs/SECURITY.md](docs/SECURITY.md): the threat model and what's left.
- [STATUS.md](STATUS.md): what is implemented, tested, untested and blocked.

## Run it locally (development)

You need Python 3.11+, Node 22, PostgreSQL 16 and Redis 7.

```sh
pip install -e "backend[test]"
cd web && npm install && cd ..
scripts/dev-services.sh                      # starts Postgres and Redis if needed

# API
export STUDIO_ENVIRONMENT=development STUDIO_COOKIE_SECURE=false STUDIO_STORAGE_LOCAL_DIR=$PWD/.data/storage
(cd backend && uvicorn studio.api.main:app --port 8000) &

# Web app on http://localhost:3000
(cd web && npm run dev) &
```

Verification emails are printed in the API log while no SMTP server is set.

To try the build pipeline without KVM, you can run a worker with the development runner:

```sh
STUDIO_RUNNER=insecure-local STUDIO_ALLOW_INSECURE_RUNNER=true python -m studio.worker
```

This runner gives no isolation, so use it with your own code only. Builds still need a real toolchain (see
docs/DEPLOYMENT.md, step 2), because Studio never fakes compiler output.

## Tests

```sh
scripts/dev-services.sh
cd backend && pytest            # 37 tests against real Postgres and Redis
cd web && npx tsc --noEmit && npm run build
python3 scripts/smoke_stack.py http://localhost:3000   # end to end, against a running stack
```

## Upstream and license

Studio pins `anthropics/rattle` at commit `3237c1496bb7566637d2bacf51c67d8c984d4e56`.
`scripts/import_upstream.py` copies the example programs and docs from that commit. They keep their
Apache-2.0 headers, and the docs pages credit upstream.

Rattle Studio is released under the Apache License 2.0.
