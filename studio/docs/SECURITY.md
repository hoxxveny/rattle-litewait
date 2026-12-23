# Security

## The starting point: upstream's warning

Upstream's README: "Rattle is not security audited, so it should not be used for deployment or verification of
untrusted or malicious code."

Upstream's threat model: "We don't defend against hostile source code, dependencies or build files, or against
an attacker on the build machine."

It also warns that a hostile Bazel module "can make any claim pass", and that you should not share AnTT's or
Bazel's cache "with people or jobs that you do not trust".

A public website compiles code from strangers, so Studio treats **every build as running hostile code** and
contains it. The compiler can't be trusted with hostile input, so the job is to make sure a compromised build
can't reach anything that matters.

## What Studio does

| Risk | Defence |
|---|---|
| A build or program escapes and attacks the host | Each job runs in a fresh **Firecracker microVM** under the **jailer**: a chroot, cgroup limits (memory, CPU), seccomp, its own PID namespace, and an unprivileged uid. Inside the VM, the job runs as uid 1000 with no capabilities and `no_new_privs`. The VM is destroyed after the job. |
| A job uses the network (attacks others, leaks data, downloads tools) | The microVM has **no network interface**. Bazel's dependencies are stored inside the toolchain image. |
| A job poisons a cache that later jobs trust | The toolchain image, which holds the operator's pre-checked standard library, is **read-only**. Each job writes to its own **throwaway overlay**, deleted with the VM. |
| A user forges a verified result with a hostile build file | Users can't create `BUILD`, `MODULE.bazel`, `.bazelrc` or similar files. Studio **generates** them from a small settings form, and imports skip such files. |
| A user forges progress or exit status in the log | Stage markers carry a per-job random nonce. The exit status comes from `studio-init` with a second nonce that only root inside the VM can read. |
| Resource abuse | Time, memory, vCPU, disk and output limits per job. Per-user limits on concurrent builds, builds per day and project size. A global queue cap and rate limits on every sensitive route. |
| The API is attacked through user code | The API **never runs user code**. It stores files and queues jobs. |
| Account attacks | Argon2 password hashes and httpOnly, SameSite cookies. A CSRF token on every change. Rate limits on login and reset, which reveal nothing about which emails exist. Password reset signs out every session. Everything is in the audit log. |
| One user reads another's data | Every project, build, log and artifact lookup checks ownership, and returns 404 otherwise. There are tests for this. |
| Path tricks | Project paths are validated: no `..`, no absolute paths, a fixed set of folders and file types. Storage keys are built from hashes and IDs, never from user input. |

## What is left

1. **No one has reviewed this setup.** Before opening registration to everyone, have a security engineer
   review the worker host, the jailer settings and the guest image. The config allows `invite` or `closed`
   registration until then.
2. **A microVM escape** would reach the worker host. The worker holds database, Redis and storage
   credentials. To limit the damage:
   - give workers a database role that can only touch the `builds`, `build_events`, `artifacts` and
     `snapshots` tables;
   - run worker hosts on their own network segment;
   - rotate their secrets.
3. **The verdict means what upstream's verdict means.** Its threat model lists known holes: a misleading
   contract, front-end miscompilations, stale caches when building by hand. A green "verified" means the pinned
   toolchain accepted the proofs against the user's own contracts. It doesn't mean the program does what its
   author hoped.
4. **Downloaded executables** are untrusted programs written by users. Unproved ones carry no guarantees at
   all, and their names say so.
5. **The development runner** (`insecure-local`) gives no isolation. It refuses to start in production or
   unless explicitly allowed.
