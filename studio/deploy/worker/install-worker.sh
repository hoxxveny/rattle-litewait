#!/bin/bash
# Sets up a compile worker on a Linux host with KVM.
#
#   sudo FIRECRACKER_VERSION=v1.x.y ./deploy/worker/install-worker.sh
#
# Before running it:
#   - the host must be x86-64 with AVX2 and /dev/kvm (bare metal, or a cloud VM with nested virtualization);
#   - build a toolchain with toolchain/build-toolchain.sh and copy its folder to /opt/rattle-studio/toolchains/;
#   - build or download a guest kernel to /opt/rattle-studio/kernel/vmlinux (sandbox/build-kernel.sh);
#   - pick the current Firecracker release from https://github.com/firecracker-microvm/firecracker/releases.
# Afterwards, fill in /etc/rattle-studio/worker.env and start the service.
set -euo pipefail
FIRECRACKER_VERSION=${FIRECRACKER_VERSION:?set FIRECRACKER_VERSION to a release tag, such as the latest v1.x}
HERE=$(cd "$(dirname "$0")/../.." && pwd)

[ "$(id -u)" = 0 ] || { echo "run as root" >&2; exit 1; }
[ "$(uname -m)" = x86_64 ] || { echo "Rattle needs x86-64" >&2; exit 1; }
grep -qw avx2 /proc/cpuinfo || { echo "this CPU has no AVX2, which Rattle requires" >&2; exit 1; }
[ -e /dev/kvm ] || { echo "/dev/kvm is missing: enable virtualization (or nested virtualization) first" >&2; exit 1; }

apt-get update -qq
apt-get install -y -qq python3 python3-venv e2fsprogs curl ca-certificates >/dev/null

# Firecracker and its jailer.
if [ ! -x /usr/local/bin/firecracker ]; then
  tmp=$(mktemp -d)
  url=https://github.com/firecracker-microvm/firecracker/releases/download/$FIRECRACKER_VERSION
  curl -fsSL -o "$tmp/fc.tgz" "$url/firecracker-$FIRECRACKER_VERSION-x86_64.tgz"
  tar -xzf "$tmp/fc.tgz" -C "$tmp"
  install -m 0755 "$tmp"/release-*/firecracker-"$FIRECRACKER_VERSION"-x86_64 /usr/local/bin/firecracker
  install -m 0755 "$tmp"/release-*/jailer-"$FIRECRACKER_VERSION"-x86_64 /usr/local/bin/jailer
  rm -rf "$tmp"
fi

# The unprivileged identity that each jailed Firecracker process runs as.
id studio-vm >/dev/null 2>&1 || useradd --system --uid 10000 --no-create-home --shell /usr/sbin/nologin studio-vm
mkdir -p /opt/rattle-studio/{toolchains,kernel,app} /var/lib/rattle-studio/jobs /srv/jailer /etc/rattle-studio

# The worker code and its Python environment.
rm -rf /opt/rattle-studio/app/backend
cp -a "$HERE/backend" /opt/rattle-studio/app/backend
python3 -m venv /opt/rattle-studio/venv
/opt/rattle-studio/venv/bin/pip install -q /opt/rattle-studio/app/backend

if [ ! -f /etc/rattle-studio/worker.env ]; then
  cat > /etc/rattle-studio/worker.env <<'EOF'
STUDIO_ENVIRONMENT=production
# The control plane's private address (see deploy/.env PRIVATE_BIND) and secrets.
STUDIO_DATABASE_URL=postgresql+psycopg://studio:PASSWORD@CONTROL_PLANE_IP:5432/studio
STUDIO_REDIS_URL=redis://:PASSWORD@CONTROL_PLANE_IP:6379/0
STUDIO_STORAGE_BACKEND=s3
STUDIO_S3_ENDPOINT_URL=http://CONTROL_PLANE_IP:9000
STUDIO_S3_BUCKET=rattle-studio
STUDIO_S3_ACCESS_KEY=studio
STUDIO_S3_SECRET_KEY=SECRET
STUDIO_RUNNER=firecracker
STUDIO_TOOLCHAIN_ROOT=/opt/rattle-studio/toolchains
STUDIO_JOBS_DIR=/srv/jailer/jobs
STUDIO_GUEST_KERNEL=/opt/rattle-studio/kernel/vmlinux
STUDIO_FIRECRACKER_BINARY=/usr/local/bin/firecracker
STUDIO_JAILER_BINARY=/usr/local/bin/jailer
STUDIO_JAILER_UID=10000
STUDIO_JAILER_GID=10000
STUDIO_JAILER_CHROOT_BASE=/srv/jailer
# One verify job takes up to 8 GiB and 4 vCPUs by default; leave room for the host.
STUDIO_MAX_PARALLEL_JOBS=2
STUDIO_COST_PER_VCPU_HOUR=0.04
EOF
  chmod 600 /etc/rattle-studio/worker.env
fi
# Jobs, chroots and toolchain images on one filesystem, so the jailer can hard-link instead of copying.
mkdir -p /srv/jailer/jobs

install -m 0644 "$HERE/deploy/worker/rattle-studio-worker.service" /etc/systemd/system/
systemctl daemon-reload
echo
echo "Installed. Next:"
echo "  1. Edit /etc/rattle-studio/worker.env (addresses and secrets)."
echo "  2. Check: ls /opt/rattle-studio/toolchains/*/rootfs.ext4 /opt/rattle-studio/kernel/vmlinux"
echo "  3. systemctl enable --now rattle-studio-worker && journalctl -fu rattle-studio-worker"
