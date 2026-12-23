# Rattle Studio: Milestone 1 architecture report

> This was the first milestone. The product built from it is described in the README, and its current state is
> tracked in [STATUS.md](../STATUS.md). Two decisions changed: registration is configurable (`open`, `invite`
> or `closed`), and the default is open, as the owner asked (see SECURITY.md).

Date: 21 December 2026
Upstream: [anthropics/rattle](https://github.com/anthropics/rattle), pinned to commit `3237c1496bb7566637d2bacf51c67d8c984d4e56` ("Initial release", 17 December 2026). It is the only commit on `main`. The repository has no tags and no prebuilt releases.

Everything below comes from reading that commit. Nothing in this report was compiled, verified or run, because this workspace can't run the Rattle toolchain (see section 1).

---

## 1. Summary: what is real and what blocks us

Rattle is real. It is a research preview, licensed under Apache 2.0, and its README says it is "not maintained and not accepting contributions". The IDE described in the brief can be built. Three facts change the plan, though.

**1. Upstream warns against exactly this use case.** The top-level README says Rattle "is not security audited, so it should not be used for deployment or verification of untrusted or malicious code". The threat model adds that it does not defend against "hostile source code, dependencies or build files, or against an attacker on the build machine". It also says a hostile Bazel module "can make any claim pass". A public sign-up website compiles code from strangers, so it is the case upstream warns about.
- What this report does about it:
  - Every build runs in a throwaway microVM.
  - Users can't edit build files.
  - Writable caches are never shared between jobs.
  - Access is invite-only until an outside security review is done.

**2. There is no prebuilt compiler, and the hardware bar is high.**
- You have to bootstrap the compiler from source. Upstream says that takes 4 to 6 hours on 12 cores with 32 GiB of memory.
- Using the compiler afterwards needs x86-64 Linux with AVX2, 16 GiB of memory, about 10 GB of disk, gcc and Bazelisk.
- This workspace has 2 cores and 7.8 GiB of memory, with no swap. So I could not build or run the real compiler here, and no compiler feature has been tested yet.

**3. The toolchain does not report "passed proof obligations".** The guide says a passing build "prints nothing about its proofs except for any axioms", and a failing build prints the goals that are still open. So the IDE can honestly show:
- whether the verdict passed or failed;
- the exit status;
- the axioms the program relies on (from `NAME.verdict.axioms`);
- the open goals as the compiler printed them;
- the raw log.

A count of passed obligations would be invented, so the IDE will not show one.

---

## 2. What upstream contains

| Folder | Size | Contents |
|---|---|---|
| `rattle/` | 322 MB | The compiler (written in Rattle), the program logic, the standard library, docs, tests and examples |
| `antt/` | 514 MB | AnTT, the proof assistant in which contracts and proofs are written, plus its libraries (including a Mathlib port) |
| `x86-model/` | 15 MB | Formal models of x86 and Linux, in Lean and AnTT |
| `skills/` | 80 KB | Two agent skills for writing Rattle and AnTT |

### The language (from `rattle/docs/GUIDE.md`)

- **What it looks like:** Rust-like syntax and ownership, with structs, enums, traits, generics, closures and `async`.
- **Contracts:** each function has `requires { … }` and `ensures { … }` clauses. The text inside the braces is an AnTT proposition, and it never runs. Attributes add more: `#[total]`, `#[never_panics]`, `#[unconfined]`, `#[partial]`.
- **Ghost code:** fields, models and invariants that exist only for proofs. `prove! { … }` states a fact inside a function body.
- **Crate layout:** `src/` holds the code (`.rt`, or `.rs` for code without contracts), `specs/` and `proofs/` hold AnTT files, and `lemmas/` holds proofs other crates can import. Each crate has a `BUILD.bazel` with a `rattle_binary` or `rattle_library` rule. The crate's root is `src/main.rt` or `src/lib.rt`.
- **Easiest start:** the Rust dialect (`#![dialect(Rust)]`, or a `.rs` file). In this dialect the compiler proves memory safety without any contracts.
- **Differences from Rust:**
  - Types are linear unless they implement `Drop`.
  - Panics abort the process; there is no unwinding.
  - Operators create proof obligations: no overflow, no division by zero, indexes in bounds.
- **Limits:** x86-64 Linux only. There is no `static mut`, `union`, `asm!`, procedural macros, build scripts or package manager. The standard library is incomplete. Executables have function names but no line or unwind tables.

### The toolchain

- **Bootstrap (`rattle/bootstrap.sh`):** Cargo builds AnTT. AnTT then builds a first compiler, which compiles the real compiler, and the compiler rebuilds itself. The last two O3 builds must match byte for byte. The result is `rattle/build/rattle`. A later rebuild from an existing compiler takes about 45 minutes.
- **Build system:** Bazel 9.3.1 through Bazelisk. Projects use `rattle_binary`, `rattle_library` and `rattle_test` from `@rattle//bazel:rules.bzl`. `rattle/tests/outside` shows how a separate Bazel module uses Rattle with `local_path_override`.
- **External Bazel dependencies:** `rules_cc` 0.2.18, `rules_rust` 0.74.0, `bazel_skylib` 1.9.0, `platforms` 1.1.0 and `rules_shell` 0.8.0. These download from the internet on the first build, so they must be stored inside the toolchain image for workers that have no network.
- **First build:** it checks the logic and the standard library, which takes "about 5 minutes on 12 cores". We do this once per toolchain version, when we build the image, and never per user.
- **A verified build** is a chain of `rattle` steps that Bazel runs: `logic` → `contracts` → `theorem` → `typing` → `verdict` → `link`. Upstream measured memory per step for a 3,000-line crate whose proofs pass (`rattle/bazel/proofs.bzl`):

  | Step | Memory |
  |---|---|
  | contracts | 1.9 GB |
  | theorem | 4.4 GB |
  | typing | 1.1 GB |
  | verdict | 5.0 GB |

  Failing proofs take more memory. Proving steps default to 12 threads.
- **An unproved build:** `rattle build --unproved` skips all proofs and works without Bazel. It does need the standard library's `.rti` files, which come from one Bazel build. It also supports `--incremental` (rebuild after each line on standard input, printing `ok` or `failed`) and `--watch`. Upstream: "Rattle makes no guarantees for these builds, and even safe code can corrupt memory."
- **Other useful steps:**
  - `interpret` runs `main` in the MIR interpreter, with step and memory limits.
  - `--trial` reports what is unproved.
  - `--only PREFIX` proves just some functions.
  - `mir` and `expand` show the intermediate representation and expanded macros.
  - `test-list` lists a crate's tests.
- **Outputs:** the executable (`o3 = True` gives an optimized build) and `NAME.verdict.axioms`, which lists every axiom the program relies on.

### Editor support

- **AnTT has some:** a TextMate grammar (`antt/editors/antt.tmLanguage.json`), a tree-sitter grammar (`antt/editors/tree-sitter`) and a language server crate (`antt/crates/antt-lsp`).
- **Rattle `.rt` files have none:** no grammar and no language server.

### Docs and examples we can use

- **Docs:** in `rattle/docs`, `GUIDE.md`, `REFERENCE.md`, `BY_HAND.md`, `MACROS.md`, `THREAT_MODEL.md` and `THREAT_MODEL_DETAILS.md`. Also `antt/docs/primer.md`, and `skills/rattle/references/errors.md`, a table of common messages and open goals with their fixes.
- **Beginner examples:** 26 programs in `rattle/tests/first_programs`, each with its expected output. They are ordinary programs in the Rust dialect. Upstream notes that six of them end in a panic on purpose.
- **More examples:** 65 entries in `rattle/tests/programs` (such as `hello`, `cat`, `counter`, `vec`), plus three large demos in `rattle/examples` (`exprc`, `zlib`, `ray_tracer`).

### Licensing

- **Rattle's own code:** Apache 2.0, plus `NOTICE` files. Ported code keeps its own license, in the `third_party` folders.
- **What we can do:** run the toolchain on our servers, and show upstream docs and examples with attribution.
- **If we ever let users download the toolchain itself:** ship every `NOTICE` file with it.
- This is my reading of the license files, not legal advice.

---

## 3. Design decisions

| # | Decision | Reason from upstream |
|---|---|---|
| D1 | **Users never edit `BUILD.bazel` or `MODULE.bazel`.** Studio generates them from a small settings form: binary or library, standard-library deps, `o3`, `const_eval`, and opted-in axioms such as `Prim.Axiom.lem`. Users edit only `src/`, `specs/`, `proofs/` and `lemmas/`. | A hostile build file or Bazel module "can make any claim pass". |
| D2 | **Every job runs in a fresh microVM** (Firecracker on a KVM host). It boots from a read-only toolchain image, has no network, and is destroyed afterwards. Docker alone is not enough. gVisor is only a fallback for hosts without KVM. | The compiler isn't audited, Bazel runs actions, and user programs are arbitrary code. |
| D3 | **Writable AnTT or Bazel caches are never shared between jobs.** The operator checks the logic and standard library once and bakes the result read-only into the image. Each job gets an empty writable layer, which is thrown away. | "Do not share AnTT's or Bazel's cache with people or jobs that you do not trust." |
| D4 | **Toolchains are versioned artifacts.** Each one is named by its upstream commit and build date, with a SHA-256 hash, the bootstrap log and the checked standard library. Every project pins one version. | Reproducible results. Upstream also warns that stale caches have let AnTT accept false statements. |
| D5 | **Verified is the default build.** Unproved is an explicit opt-in with a red warning. Its artifacts carry `UNPROVED` in their file names and metadata, and they are never labelled verified. | Upstream gives no guarantees for unproved builds. |
| D6 | **We show only what the toolchain produced:** exit status, raw logs, the verdict, the axioms, and open goals parsed from the log, with the raw text always one click away. | There is no per-obligation pass list to show (section 1). |
| D7 | **Run happens in a separate microVM** with no network and limits on CPU, memory and time. A second "interpreted run" option uses the `interpret` step. The guest kernel should track Linux 6.18. | The threat model assumes a kernel that "behaves as Linux 6.18 intends". |
| D8 | **Invite-only access until an outside security review.** | Upstream's own warning (section 1). |

---

## 4. Architecture

```
 Browser (Next.js + Monaco)
     |  HTTPS: REST + Server-Sent Events
     v
 API (FastAPI)  — auth, projects, snapshots, builds, admin. Never runs user code.
   |        |            |
 Postgres  Redis        Object storage (S3-compatible: MinIO / R2)
 metadata  queue +      file blobs, snapshots, logs, artifacts
           events
             |
             v
 Worker hosts (KVM, x86-64 AVX2)
   worker agent: claims a job, boots a Firecracker microVM from the
   toolchain image, streams events and logs, enforces limits, uploads
   results, destroys the VM
             ^
             |  versioned, hash-pinned toolchain images
 Toolchain builder (one-off large VM: 12+ cores, 32+ GiB)
   bootstrap.sh → build/rattle → check logic + std library → image
```

### What each part does

- **Web:** Next.js, React, TypeScript, Tailwind and Monaco. It can be hosted on Vercel or on the same VM as the API. It holds no secrets; it only calls our API.
- **API:** FastAPI with PostgreSQL. It handles sessions, ownership checks on every request, rate limits and audit logs. Build events stream to the browser over SSE (`GET /api/builds/{id}/events`). SSE is enough because events only flow from server to browser.
- **Queue:** Redis Streams with consumer groups. A job stays claimed until the worker acknowledges it, and the claim times out if a worker dies. Cancelling a build is a Redis message that tells the agent to kill the microVM.
- **Storage:** file contents are stored by content hash. A snapshot is an immutable list of (path, hash) pairs. Logs and artifacts are stored by build ID.
- **Worker agent:** a small service on each KVM host. Every event it sends carries a timestamp from the backend, so the progress shown is real.

### Build lifecycle

These events are the only progress the UI shows:

`submitted` → `queued` → `worker_assigned` → `vm_started` → `toolchain_ready` → `compiling` → `verifying` (verified builds only) → `linking` → one of `succeeded`, `failed`, `cancelled` or `timed_out`, each with the exit status.

Before a build starts:
1. The editor saves.
2. The API creates an immutable snapshot.
3. The API writes the generated build files (D1) next to the user's files.
4. The job is queued with its toolchain version pinned.

### Data model

| Table | Contents |
|---|---|
| `users` | email, password hash, verified flag, role, invite |
| `sessions` | session token hash, expiry |
| `projects` | owner, name, toolchain version, settings |
| `files` | project, path, blob hash, updated time |
| `snapshots` | immutable file lists |
| `builds` | snapshot, mode (verified / unproved / run / interpret), status, exit code, timings, resource use, estimated cost |
| `build_events` | build, event type, time |
| `artifacts` | build, kind (executable, axioms, log), object key, size, SHA-256 |
| `toolchains` | version, upstream commit, image hash, status |
| `audit_log` | actor, action, target, IP, time |

### API

These are the endpoints from the brief. They are our own, not upstream APIs.

- **Auth:** `POST /api/auth/register`, `/login`, `/logout`, `/verify-email`, `/password-reset`
- **Projects:** `POST/GET /api/projects`, `GET/PUT/DELETE /api/projects/{id}`, plus file and folder operations, import and export
- **Builds:** `POST /api/projects/{id}/build` (mode `verified` by default, or `unproved`), `POST /api/projects/{id}/verify`, `POST /api/builds/{id}/cancel`, `GET /api/builds/{id}`, `/logs`, `/artifacts`, `/events` (SSE)
- **Other:** `GET /api/toolchains`, `GET /api/health`, and admin endpoints under `/api/admin/*` (admin role only)

### Editor

- **`.antt` highlighting:** from upstream's TextMate grammar, loaded into Monaco.
- **`.rt` highlighting:** Monaco's Rust tokenizer, plus Rattle's extra keywords (`requires`, `ensures`, `ghost`, `prove!`, the contract attributes). It is labelled "approximate", because upstream has no grammar for `.rt` files.
- **Autocomplete:**
  - In `.rt` files, only snippets taken from the guide (crate layout, contract clauses, proof boilerplate) and words already in the file. There is no Rattle language server to do more.
  - In `.antt` files, the upstream AnTT language server could do more, but it would have to run inside a worker microVM per session. That is planned for later, after its memory use is measured.
- **Diagnostics:** compiler messages are matched to file and line wherever the log gives a location. Otherwise they stay in the log.

---

## 5. Capacity and cost

- **Builder:** 12 or more cores, 32 GiB or more of memory and about 100 GB of disk. It is needed for 4 to 6 hours per new upstream version, and about 45 minutes for a rebuild from an existing compiler. It can be a VM rented by the hour and shut down afterwards.
- **One verify job:** plan for 8 GiB of memory and 4 vCPUs. That covers the measured 5 GB verdict peak with room for proofs that fail.
- **One host:** a 64 GiB, 16-core KVM host runs about 6 verify jobs at once. Unproved builds and runs need far less.
- **Unknown until Milestone 3:** how long a small program takes to verify. Upstream only publishes times for the whole library (about 5 minutes on 12 cores). The admin dashboard will record real per-build CPU, memory and time, and estimate cost from the host's hourly price.
- **Settings, from day one:** maximum build time, memory per job, project size, concurrent builds per user and in total, storage per user, and daily builds per user.

---

## 6. Things the brief asks for that upstream can't do

| Asked for | Reality |
|---|---|
| Show passed proof obligations | Not printed by the toolchain. We show the verdict, axioms, open goals and the raw log. |
| Autocomplete for Rattle code | No Rattle language server or grammar exists. We offer snippets, words from the file, and approximate highlighting. |
| Debugging with source lines | Executables have no line or unwind tables, so a debugger shows functions only. |
| Run on any platform | Rattle supports x86-64 Linux only. That suits our workers, but artifacts run only there. |
| Run untrusted public code safely | Upstream says not to. We use microVMs and invite-only access, and a security review is needed before any public launch. |

---

## 7. Milestones and status

| Milestone | Status | What it needs |
|---|---|---|
| 1. Inspect upstream, architecture report | **Done** (this document) | — |
| 2. Website, auth, dashboard, Monaco, projects | Not started | Can be built and tested in this workspace |
| 3. Remote compiler infrastructure with the real toolchain | **Blocked** | A builder machine (32 GiB) and a KVM worker host |
| 4. Verified and unproved builds with real results | **Blocked** | Milestone 3 |
| 5. Running programs, artifacts | **Blocked** for real runs; artifact storage can be built | Milestone 3. Debugging is limited (section 6). |
| 6. Security tests, limits, deployment, docs | Partly possible | MicroVM tests need a KVM host; the outside review needs a reviewer |

Tested so far: nothing in the product. The only checks done were on this workspace's hardware:
- 2 cores
- 7.8 GiB of memory
- AVX2 present
- No `/dev/kvm`, so microVM isolation can't be tested here either

---

## 8. Decisions needed from the owner

1. **Who may use it.** Private (you plus invited people) or public sign-up? This report recommends private until a security review, because of upstream's warning.
2. **Where the compiler runs.** Pick a provider and budget for one large builder VM for a few hours, and at least one KVM-capable worker host. KVM usually means bare metal, or a provider that allows nested virtualization.
3. **Where the website runs.** For example, Vercel for the web app, and one VM for the API, Postgres, Redis and storage.
