#!/bin/bash
# Builds a guest kernel for the job microVMs.
#
#   ./sandbox/build-kernel.sh 6.18.N /opt/rattle-studio/kernel/vmlinux
#
# Rattle's threat model assumes "a kernel that behaves as Linux 6.18 intends", so use a 6.18 release.
# It starts from Firecracker's published guest config and turns on what studio-init needs: ext4, overlayfs,
# virtio block devices, devtmpfs and a serial console. Needs build-essential, flex, bison, libelf-dev, bc.
set -euo pipefail
VERSION=${1:?kernel version, e.g. 6.18.1}
OUT=${2:?output path for vmlinux}
CONFIG_URL=${CONFIG_URL:-https://raw.githubusercontent.com/firecracker-microvm/firecracker/main/resources/guest_configs/microvm-kernel-ci-x86_64-6.1.config}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

curl -fsSL "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-$VERSION.tar.xz" | tar -xJ -C "$WORK"
cd "$WORK/linux-$VERSION"
curl -fsSL -o .config "$CONFIG_URL"
for option in EXT4_FS OVERLAY_FS VIRTIO_BLK DEVTMPFS DEVTMPFS_MOUNT SERIAL_8250_CONSOLE TMPFS; do
  ./scripts/config --enable "$option"
done
./scripts/config --disable MODULES   # Everything built in: the rootfs has no modules.
make olddefconfig
make -j"$(nproc)" vmlinux
install -D -m 0644 vmlinux "$OUT"
echo "Built $OUT from Linux $VERSION"
