#!/bin/bash
# Builds the read-only root filesystem that every job's microVM boots from.
#
#   sudo ./sandbox/build-rootfs.sh /opt/rattle /opt/rattle-studio/toolchains/VERSION/rootfs.ext4
#
# The image holds a minimal Ubuntu 24.04, gcc (upstream lists gcc as a requirement), the toolchain tree at
# /opt/rattle, an unprivileged user (uid 1000) and /sbin/studio-init. It holds no secrets and no network setup.
set -euo pipefail
TREE=${1:?toolchain tree, e.g. /opt/rattle}
IMAGE=${2:?output image path}
HERE=$(cd "$(dirname "$0")" && pwd)
SUITE=${SUITE:-noble}
MIRROR=${MIRROR:-http://archive.ubuntu.com/ubuntu}

[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
ROOT=$(mktemp -d /var/tmp/rattle-rootfs.XXXXXX)
trap 'umount -R "$ROOT/proc" 2>/dev/null || true; rm -rf "$ROOT"' EXIT

debootstrap --variant=minbase --include=bash,coreutils,util-linux,procps,gcc,libc6-dev,ca-certificates \
  "$SUITE" "$ROOT" "$MIRROR"
chroot "$ROOT" /usr/sbin/useradd --uid 1000 --create-home --shell /bin/bash builder
install -m 0755 "$HERE/guest/studio-init" "$ROOT/sbin/studio-init"
mkdir -p "$ROOT/job" "$ROOT/opt"
cp -a "$TREE" "$ROOT/opt/rattle"
# Smaller image: Bazel outputs inside the source tree aren't needed (the caches are kept separately).
rm -rf "$ROOT/opt/rattle/src/.git" "$ROOT"/opt/rattle/src/rattle/bazel-* "$ROOT/var/cache/apt/archives"/*.deb
# The caches stay readable by the job user, who sees them through a writable overlay.
chmod -R a+rX "$ROOT/opt/rattle"

size_mb=$(( $(du -sm "$ROOT" | cut -f1) * 12 / 10 + 512 ))
rm -f "$IMAGE"
truncate -s "${size_mb}M" "$IMAGE"
mkfs.ext4 -q -F -L rattle-root -d "$ROOT" "$IMAGE"
echo "Built $IMAGE (${size_mb} MiB)"
