#!/usr/bin/env bash
# install.sh BUNDLE [--sha256 HASH] [--add-to-path] [--dir DIR]
# install.sh --path-only [--dir DIR]      (only adds an existing install to PATH)
#
# Installs a Rattle Litewait bundle (.tar.gz or .tar.xz) from a file or an https URL.
#   1. Checks the download against HASH, or else BUNDLE.sha256, when there is one beside it.
#   2. Checks every file inside against the bundle's own SHA256SUMS. It refuses to install if any differ.
#   3. Unpacks to ~/.rattle-litewait (an older install is kept as ~/.rattle-litewait.old).
#   4. With --add-to-path, adds ~/.rattle-litewait/bin to PATH in ~/.bashrc (and ~/.zshrc if you have one).
#   5. Runs `rattle-litewait doctor`.
set -euo pipefail

BUNDLE="" WANT="" ADD_PATH=0 PATH_ONLY=0 DEST="$HOME/.rattle-litewait"
while [ $# -gt 0 ]; do
  case $1 in
    --add-to-path) ADD_PATH=1 ;;
    --path-only) PATH_ONLY=1 ADD_PATH=1 ;;
    --sha256) WANT=${2:?--sha256 needs a hash}; shift ;;
    --dir) DEST=${2:?--dir needs a folder}; shift ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) [ -z "$BUNDLE" ] || { echo "install.sh: one bundle at a time" >&2; exit 1; }; BUNDLE=$1 ;;
  esac
  shift
done
add_to_path() {
  local line="export PATH=\"$DEST/bin:\$PATH\"" rc
  for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
    [ "$rc" = "$HOME/.bashrc" ] || [ -f "$rc" ] || continue
    grep -qsF "$DEST/bin" "$rc" || { printf '\n# Rattle Litewait\n%s\n' "$line" >> "$rc"; echo "Added Rattle Litewait to PATH in $rc"; }
  done
  echo "Open a new terminal (or run: source ~/.bashrc) to use rattle-litewait."
}
if [ $PATH_ONLY = 1 ]; then
  [ -x "$DEST/bin/rattle-litewait" ] || { echo "install.sh: nothing installed at $DEST yet" >&2; exit 1; }
  add_to_path
  exit 0
fi
[ -n "$BUNDLE" ] || { echo "usage: install.sh BUNDLE|https://…/BUNDLE [--add-to-path] [--dir DIR]" >&2; exit 1; }
SKILL_DIR=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
die() { echo "install.sh: $*" >&2; exit 1; }

[ "$(uname -s)" = Linux ] || die "Rattle runs on Linux. On Windows use WSL2; on a Mac use an x86-64 Linux VM."
[ "$(uname -m)" = x86_64 ] || die "Rattle needs an x86-64 CPU; this one is $(uname -m)."
grep -qw avx2 /proc/cpuinfo || die "this CPU has no AVX2, which Rattle's compiler needs."

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# 1. Get the bundle and its outer checksum.
case $BUNDLE in
  https://*)
    command -v curl >/dev/null || die "needs curl to download"
    name=$(basename "${BUNDLE%%\?*}")
    echo "Downloading $name"
    curl -fL --proto '=https' -o "$WORK/$name" "$BUNDLE"
    curl -fsL --proto '=https' -o "$WORK/$name.sha256" "$BUNDLE.sha256" 2>/dev/null || rm -f "$WORK/$name.sha256"
    FILE=$WORK/$name ;;
  http://*) die "use an https:// link" ;;
  *)
    [ -f "$BUNDLE" ] || die "no file at $BUNDLE"
    FILE=$(readlink -f "$BUNDLE")
    name=$(basename "$FILE")
    [ -f "$FILE.sha256" ] && cp "$FILE.sha256" "$WORK/$name.sha256" ;;
esac
if [ -n "$WANT" ]; then   # a hash that the caller pinned counts more than one beside the download
  have=$(sha256sum "$FILE" | awk '{print $1}')
  [ "$WANT" = "$have" ] || die "$name isn't the file that was expected (SHA-256 $WANT, and it has $have). Don't use it."
  echo "$name is the expected file, by its SHA-256"
elif [ -f "$WORK/$name.sha256" ]; then
  want=$(awk '{print $1; exit}' "$WORK/$name.sha256")
  have=$(sha256sum "$FILE" | awk '{print $1}')
  [ "$want" = "$have" ] || die "$name does not match its .sha256 (expected $want, got $have). Don't use it."
  echo "Checksum of $name matches its .sha256"
else
  echo "warning: no $name.sha256 beside the bundle, so the download itself is not checked (its contents still are)"
fi

# 2. Unpack and check every file against the bundle's own SHA256SUMS.
mkdir "$WORK/unpacked"
tar -xf "$FILE" -C "$WORK/unpacked" --no-same-owner
top=$(find "$WORK/unpacked" -mindepth 1 -maxdepth 1 -type d | head -1)
[ -n "$top" ] && [ -x "$top/bin/rattle" ] || die "this is not a Rattle Litewait bundle (no bin/rattle inside)"
[ -f "$top/SHA256SUMS" ] || die "the bundle has no SHA256SUMS, so it can't be checked"
(cd "$top" && sha256sum --quiet -c SHA256SUMS) || die "files inside the bundle don't match its SHA256SUMS. Don't use it."
echo "All files inside match SHA256SUMS"
if [ ! -x "$top/bin/rattle-litewait" ]; then
  install -m 755 "$SKILL_DIR/rattle-litewait" "$top/bin/rattle-litewait"
fi

# 3. Put it in place.
if [ -e "$DEST" ]; then rm -rf "$DEST.old"; mv "$DEST" "$DEST.old"; echo "Kept the previous install as $DEST.old"; fi
mkdir -p "$(dirname "$DEST")"
mv "$top" "$DEST"
commit=$(grep -o '"upstream_commit": *"[^"]*"' "$DEST/manifest.json" 2>/dev/null | sed 's/.*"\([^"]*\)"$/\1/')
echo "Installed Rattle Litewait to $DEST${commit:+ (upstream Rattle ${commit:0:12})}"

# 4. PATH.
if [ $ADD_PATH = 1 ]; then
  add_to_path
else
  echo "To use it from any folder, add it to PATH:  bash $0 --path-only"
  echo "  (or add this line to ~/.bashrc yourself: export PATH=\"$DEST/bin:\$PATH\")"
fi

# 5. Check.
echo
"$DEST/bin/rattle-litewait" doctor
