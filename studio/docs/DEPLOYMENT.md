# Putting Rattle Studio online

There are three machines, and you set them up in this order:

| Machine | What runs there | Size |
|---|---|---|
| Control plane | The website, API, Postgres, Redis, object storage, HTTPS | 2–4 vCPU, 4–8 GB of memory, always on |
| Toolchain builder | Builds the Rattle compiler, once per upstream version | 12+ cores, 32 GB of memory, ~120 GB of disk; for a few hours, then delete it |
| Worker host | Runs users' builds, each in a microVM | x86-64 with AVX2 **and KVM**, 32–64 GB of memory, always on |

KVM means bare metal, or a cloud VM type that offers nested virtualization. Check with `ls /dev/kvm`.

---

## Step 1: the control plane

1. Point a domain (for example `studio.example.com`) at the server's IP address.
2. Install Docker and Docker Compose.
3. Copy the repository to the server.
4. Fill in the settings:
   ```sh
   cp deploy/.env.example deploy/.env
   nano deploy/.env      # domain, secrets (openssl rand -hex 24), SMTP for emails
   ```
5. Start everything:
   ```sh
   docker compose -f deploy/docker-compose.yml --env-file deploy/.env up -d --build
   ```
6. Create your admin account:
   ```sh
   docker compose -f deploy/docker-compose.yml exec api studio create-admin you@example.com
   ```
7. Open `https://studio.example.com`. People can sign up and write code now. Builds say no toolchain is
   installed until you finish steps 2–4.

## Step 2: build the Rattle toolchain (once)

1. Rent a big x86-64 Linux VM: 12+ cores, 32 GB of memory, ~120 GB of disk, Ubuntu 24.04.
2. Install what the script needs:
   ```sh
   apt-get install -y git gcc curl debootstrap e2fsprogs python3
   curl https://sh.rustup.rs -sSf | sh -s -- -y && . ~/.cargo/env
   ```
3. Copy this repository onto it, and run:
   ```sh
   sudo ./toolchain/build-toolchain.sh
   ```
   This takes most of a day. Upstream says the bootstrap alone is "four to six hours on 12 cores with
   32 GiB of memory". The script:
   - checks out the pinned upstream commit;
   - bootstraps the compiler and builds the standard library's interfaces;
   - verifies upstream's `hello` once, to fill the read-only cache that every job reuses;
   - stores the Bazel dependencies, so jobs run without network;
   - writes the microVM image.
4. The result is `/opt/rattle-studio/toolchains/rattle-<commit>-<date>/`, containing `manifest.json` and
   `rootfs.ext4`. Copy that folder somewhere safe, then delete the VM.

**No 32 GB machine?** If someone already built the compiler for the same commit (for example the `bin/rattle` of
a Rattle Litewait bundle), skip the bootstrap with `sudo RATTLE_BINARY=/path/to/rattle ./toolchain/build-toolchain.sh`.
The rest of the script then fits a 16 GB machine, or 8 GB with swap (slow). Set `PACK_CHECKED=0` to skip
checking the library's proofs once; low-memory workers then re-prove the library on their first build.

## Low-memory workers (8-16 GB PCs)

Set these in the worker's environment:

```sh
STUDIO_LOW_MEMORY=true          # one Bazel action at a time, Bazel JVM capped at 1 GB
STUDIO_LOW_MEMORY_PROOF_THREADS=1   # threads for proofs of the user's crate (upstream forces 12)
STUDIO_COMPILER_THREADS=1       # threads for unproved builds
STUDIO_VERIFIED_MEMORY_MB=6144  # memory each verified job's microVM gets
```

When the toolchain's manifest records `checked_sha256`, builds use the library's prechecked proofs
(`--define checked=take`), so a worker proves only the user's crate. Upstream measured that at 4.4 GB (theorem)
and 5.0 GB (verdict) for a 3,000-line crate at 12 threads. Give the host swap (Rattle Litewait's
`setup/add-swap.sh`). Not yet run with a real compiler.

## Step 3: a worker host

1. Build a guest kernel (once; any Linux machine will do):
   ```sh
   ./sandbox/build-kernel.sh 6.18.1 /opt/rattle-studio/kernel/vmlinux
   ```
2. On the worker host, install the worker. Pick the current release tag from
   https://github.com/firecracker-microvm/firecracker/releases:
   ```sh
   sudo FIRECRACKER_VERSION=v1.x.y ./deploy/worker/install-worker.sh
   ```
3. Copy in the toolchain folder from step 2 and the kernel:
   ```sh
   /opt/rattle-studio/toolchains/rattle-…/   (manifest.json, rootfs.ext4)
   /opt/rattle-studio/kernel/vmlinux
   ```
   Keep `/opt/rattle-studio/toolchains` and `/srv/jailer` on the same filesystem. Otherwise the jailer copies
   the image for every job instead of linking it.
4. Connect the worker to the control plane:
   - In `deploy/.env` on the control plane, set `PRIVATE_BIND` to an address that only your servers can reach
     (a private network or a WireGuard/Tailscale IP), and restart the stack.
   - Fill in `/etc/rattle-studio/worker.env` with that address and the same secrets.
5. Start it:
   ```sh
   systemctl enable --now rattle-studio-worker
   journalctl -fu rattle-studio-worker
   ```
   The admin panel lists the worker within about 10 seconds, with any host problems such as a missing
   `/dev/kvm`.

## Step 4: register the toolchain and check it

1. On the control plane:
   ```sh
   docker compose -f deploy/docker-compose.yml cp /path/to/manifest.json api:/tmp/manifest.json
   docker compose -f deploy/docker-compose.yml exec api studio register-toolchain /tmp/manifest.json --default
   ```
2. Build every upstream template on the real worker, and record which ones work:
   ```sh
   docker compose -f deploy/docker-compose.yml exec api studio smoke-test-templates
   ```
   After this, the new-project dialog shows "builds" or "fails" for each template, instead of "untested".
3. Open the Studio, create a project from "Hello", and press **Build**.

## Running costs

- Each verify job reserves 8 GiB of memory and 4 vCPUs by default (`STUDIO_VERIFIED_MEMORY_MB`,
  `STUDIO_VERIFIED_VCPUS`). Upstream measured about 5 GB at the verdict step for a 3,000-line crate.
- A 64 GB host runs about 6 jobs at once. Set `STUDIO_MAX_PARALLEL_JOBS` to match.
- The admin panel estimates cost from measured CPU time and `COST_PER_VCPU_HOUR`.
- Per-user limits are in `deploy/.env`: builds per day, concurrent builds.

## Updating to a new upstream Rattle version

1. Change `UPSTREAM_COMMIT` in `backend/studio/common/config.py`, and `COMMIT` in
   `toolchain/build-toolchain.sh` and `scripts/import_upstream.py`.
2. Re-run `scripts/import_upstream.py`, then step 2, step 3.3 and step 4 above.
3. Projects that pin the old toolchain keep using it until you disable it in the admin panel.
