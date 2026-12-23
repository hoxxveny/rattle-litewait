#!/bin/bash
# Builds a Rattle Studio toolchain: the genuine Rattle compiler at the pinned upstream commit, plus everything a
# worker needs to build projects with no network access.
#
# Run it ONCE per upstream version, as root, on a big x86-64 Linux machine. Upstream says bootstrapping takes
# "four to six hours on 12 cores with 32 GiB of memory". A cloud VM rented for the day is fine.
#
#   sudo ./toolchain/build-toolchain.sh
#
# Needs: x86-64 with AVX2, 32 GiB of memory, ~120 GB of free disk, network access, git, gcc, curl, rustup,
# debootstrap and e2fsprogs. Run it on a fresh machine: it writes to /opt/rattle and /job.
#
# It produces /opt/rattle-studio/toolchains/<version>/ with manifest.json and rootfs.ext4. Copy that folder
# to every worker host, then run `studio register-toolchain .../manifest.json --default` on the API server.
set -euo pipefail

UPSTREAM=https://github.com/anthropics/rattle
COMMIT=3237c1496bb7566637d2bacf51c67d8c984d4e56
BAZEL_VERSION=9.3.1
TREE=/opt/rattle                       # The same path the microVM image uses, so Bazel's cache keys match.
WARMUP=/job/project                    # The same path jobs use inside the microVM.
HERE=$(cd "$(dirname "$0")/.." && pwd)
STDLIB="core os access heap global alloc std"

log() { echo "[$(date -u +%H:%M:%S)] $*"; }
die() { echo "error: $*" >&2; exit 1; }

# ------------------------------------------------------------------ checks
[ "$(id -u)" = 0 ] || die "run as root (it writes /opt/rattle and builds a disk image)"
[ "$(uname -m)" = x86_64 ] || die "Rattle only supports x86-64 Linux"
grep -qw avx2 /proc/cpuinfo || die "this processor has no AVX2, which Rattle requires"
mem_gib=$(awk '/MemTotal/ {print int($2/1048576)}' /proc/meminfo)
[ "$mem_gib" -ge 30 ] || die "bootstrapping needs 32 GiB of memory; this machine has ${mem_gib} GiB"
for tool in git gcc curl rustup debootstrap mkfs.ext4 sha256sum; do
  command -v "$tool" >/dev/null || die "$tool is not installed"
done
log "Machine: $(nproc) cores, ${mem_gib} GiB, $(df -h / | awk 'NR==2 {print $4}') free"

# ------------------------------------------------------------------ 1. upstream source at the pinned commit
mkdir -p "$TREE"
if [ ! -d "$TREE/src/.git" ]; then
  log "Cloning $UPSTREAM"
  git init -q "$TREE/src"
  git -C "$TREE/src" remote add origin "$UPSTREAM"
fi
GIT_LFS_SKIP_SMUDGE=1 git -C "$TREE/src" fetch -q --depth 1 origin "$COMMIT"
git -C "$TREE/src" checkout -q --detach "$COMMIT"
[ "$(git -C "$TREE/src" rev-parse HEAD)" = "$COMMIT" ] || die "checkout is not at $COMMIT"

# ------------------------------------------------------------------ 2. Bazel, pinned
mkdir -p "$TREE/bin"
if [ ! -x "$TREE/bin/bazel" ]; then
  log "Downloading Bazel $BAZEL_VERSION"
  base=https://github.com/bazelbuild/bazel/releases/download/$BAZEL_VERSION
  curl -fsSL -o "$TREE/bin/bazel" "$base/bazel-$BAZEL_VERSION-linux-x86_64"
  curl -fsSL -o /tmp/bazel.sha256 "$base/bazel-$BAZEL_VERSION-linux-x86_64.sha256"
  (cd "$TREE/bin" && sed "s|bazel-$BAZEL_VERSION-linux-x86_64|bazel|" /tmp/bazel.sha256 | sha256sum -c -)
  chmod 755 "$TREE/bin/bazel"
fi
export PATH="$TREE/bin:$PATH"   # Upstream's scripts call `bazel`.

# ------------------------------------------------------------------ 3. bootstrap the compiler (hours)
# A compiler someone already built (for example the bin/rattle of a Rattle Litewait bundle for this same commit) skips
# the bootstrap and its 32 GB. Upstream's BUILD.bazel: "Download build/rattle first, or run ./bootstrap.sh".
if [ -n "${RATTLE_BINARY:-}" ] && [ ! -x "$TREE/src/rattle/build/rattle" ]; then
  log "Using the prebuilt compiler $RATTLE_BINARY (trusted: no theorem covers a compiler)"
  install -D -m 755 "$RATTLE_BINARY" "$TREE/src/rattle/build/rattle"
fi
if [ ! -x "$TREE/src/rattle/build/rattle" ]; then
  log "Bootstrapping the compiler. Upstream: 4-6 hours on 12 cores; it can be silent for an hour."
  (cd "$TREE/src/antt" && rustup target add x86_64-unknown-linux-musl)
  (cd "$TREE/src/rattle" && ./bootstrap.sh) 2>&1 | tee /var/log/rattle-bootstrap.log
fi
[ -x "$TREE/src/rattle/build/rattle" ] || die "bootstrap did not produce rattle/build/rattle"
log "Compiler: $(sha256sum "$TREE/src/rattle/build/rattle" | cut -c1-16)…"

# ------------------------------------------------------------------ 4. the library's interfaces, for unproved builds
log "Building the standard library's interfaces (upstream's README, 'Building without proofs')"
targets=$(for c in $STDLIB; do printf '//library/%s ' "$c"; done)
(cd "$TREE/src/rattle" && bazel build --output_groups=code $targets)
mkdir -p "$TREE/lib"
# `rattle build` opens each crate's .rti and, beside it, .rtc, .rts and .rtg (and .rtb for -O3, .rto for
# --baseline). Bazel's .rts is a symlink to the optimized object, so copy with -L.
for c in $STDLIB; do
  for x in rti rtc rts rtg rtb rto; do
    if [ -e "$TREE/src/rattle/bazel-bin/library/$c/$c.$x" ]; then
      cp -L "$TREE/src/rattle/bazel-bin/library/$c/$c.$x" "$TREE/lib/$c.$x"
    else
      case $x in rti|rtc|rts|rtg) die "missing library/$c/$c.$x";; esac
    fi
  done
done

# Fewer proof threads for user crates in low-memory mode (rattle-litewait's edit; a no-op unless
# --define proof_threads is given, and the library keeps its 12 so prechecked keys still match).
python3 "$HERE/toolchain/apply-thread-edit.py" "$TREE/src"

# The library's proofs, checked once here, so low-memory workers prove only the user's crate
# (upstream's bootstrap/pack-checked.sh and --define checked=take). Long; set PACK_CHECKED=0 to skip.
if [ "${PACK_CHECKED:-1}" = 1 ]; then
  log "Checking the library's proofs once, for --define checked=take (upstream's pack-checked.sh)"
  (cd "$TREE/src/rattle" && ./bootstrap/pack-checked.sh)
  rm -rf "$TREE/src/rattle/build/checked"
  tar -xzf "$TREE/src/rattle/build/checked.tar.gz" -C "$TREE/src/rattle/build"
fi

# ------------------------------------------------------------------ 5. warm the caches with a verified program
# Jobs are separate Bazel modules at /job/project that use rattle through local_path_override, exactly like
# upstream's tests/outside. Building upstream's hello the same way checks the logic and standard library once
# ("about 5 minutes on 12 cores"), and leaves the results in a disk cache that jobs read through an overlay.
log "Warming the caches with upstream's hello program at $WARMUP"
rm -rf /job
mkdir -p "$WARMUP/src" "$TREE/cache/bazel-disk" "$TREE/bazel-repo-cache"
cp "$TREE/src/rattle/tests/programs/hello/src/main.rt" "$WARMUP/src/main.rt"
PYTHONPATH="$HERE/backend" python3 - "$WARMUP" "$TREE" <<'PY'
import sys
from studio.common.buildfiles import ProjectConfig, bazelrc, generated_files
project, tree = sys.argv[1], sys.argv[2]
for name, text in generated_files(ProjectConfig(crate_name="warmup"), f"{tree}/src/rattle").items():
    open(f"{project}/{name}", "w").write(text)
rc = bazelrc(f"{tree}/bazel-repo-cache", f"{tree}/vendor", f"{tree}/cache/bazel-disk")
# While warming up, Bazel may download dependencies; jobs later run with the vendored copies only.
open(f"{project}/.bazelrc", "w").write("\n".join(l for l in rc.splitlines() if "vendor_dir" not in l) + "\n")
PY
(cd "$WARMUP" && bazel --output_user_root=/job/bazel-root build //:warmup)
(cd "$WARMUP" && bazel --output_user_root=/job/bazel-root vendor --vendor_dir="$TREE/vendor" //:warmup)
(cd "$WARMUP" && bazel --output_user_root=/job/bazel-root shutdown) || true
rm -rf /job

# ------------------------------------------------------------------ 6. manifest
VERSION="rattle-${COMMIT:0:12}-$(date -u +%Y%m%d)"
OUT=/opt/rattle-studio/toolchains/$VERSION
mkdir -p "$OUT"
log "Writing $OUT/manifest.json"
python3 - "$TREE" "$OUT/manifest.json" "$VERSION" "$COMMIT" "$BAZEL_VERSION" <<'PY'
import hashlib, json, os, platform, sys, datetime
tree, out, version, commit, bazel = sys.argv[1:]
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
libs = {c: digest(f"{tree}/lib/{c}.rti") for c in "core os access heap global alloc std".split()}
library_files = {n: digest(f"{tree}/lib/{n}") for n in sorted(os.listdir(f"{tree}/lib"))}
checked = f"{tree}/src/rattle/build/checked.tar.gz"
json.dump({
    "version": version, "upstream_repository": "https://github.com/anthropics/rattle", "upstream_commit": commit,
    "rattle_sha256": digest(f"{tree}/src/rattle/build/rattle"), "bazel_version": bazel,
    "stdlib_rti_sha256": libs, "library_files_sha256": library_files,
    "checked_sha256": digest(checked) if os.path.exists(checked) else "",
    "tree_path": tree, "image_sha256": "",
    "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "builder": {"cpus": os.cpu_count(), "kernel": platform.release()},
}, open(out, "w"), indent=2)
PY

# ------------------------------------------------------------------ 7. the microVM image
log "Building the microVM image"
"$HERE/sandbox/build-rootfs.sh" "$TREE" "$OUT/rootfs.ext4"
IMAGE_SHA=$(sha256sum "$OUT/rootfs.ext4" | cut -d' ' -f1)
python3 - "$OUT/manifest.json" "$IMAGE_SHA" <<'PY'
import json, sys
path, sha = sys.argv[1:]
manifest = json.load(open(path)); manifest["image_sha256"] = sha
json.dump(manifest, open(path, "w"), indent=2)
PY

log "Done: $OUT"
echo
echo "Next:"
echo "  1. Copy $OUT to /opt/rattle-studio/toolchains/ on every worker host (same path)."
echo "  2. On the API server: studio register-toolchain $OUT/manifest.json --default"
echo "  3. With a worker running: studio smoke-test-templates"
