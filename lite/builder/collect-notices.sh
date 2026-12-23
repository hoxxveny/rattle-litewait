#!/usr/bin/env bash
# collect-notices.sh RATTLE_REPO OUT [--kit KIT] [--compiler FILE]
#
# Collects the licences and notices of everything that is linked into a Rattle compiler, in the new folder OUT.
# A bundle has to carry them (make-bundle.sh --notices OUT). It needs the network (crates.io).
#
#   without --kit   the compiler was linked with upstream's pinned toolchain: runs upstream's bootstrap/notices.sh
#   --kit KIT       it was linked with the toolchain that build-musl-std.sh made in KIT. The same texts then come
#                   from where that toolchain's parts came from: rust-lang/rust and llvm-project at the commits that
#                   were compiled, the musl-dev package, crates.io (Cargo checks each crate against the lock
#                   files), and the installed Rust toolchain's own documentation.
#   --compiler FILE also check that every outside crate that FILE names in its text has a row here
set -euo pipefail
shopt -s inherit_errexit nullglob
export LC_ALL=C
die() { printf 'collect-notices: %s\n' "$*" >&2; exit 1; }

REPO='' OUT='' KIT='' COMPILER=''
while [ $# -gt 0 ]; do
  case $1 in
    --kit) KIT=${2:?--kit needs a folder}; shift ;;
    --compiler) COMPILER=${2:?--compiler needs a file}; shift ;;
    -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0 ;;
    -*) die "unknown option $1" ;;
    *) if [ -z "$REPO" ]; then REPO=$1; elif [ -z "$OUT" ]; then OUT=$1; else die "too many arguments"; fi ;;
  esac
  shift
done
[ -n "$OUT" ] || die "usage: collect-notices.sh RATTLE_REPO OUT [--kit KIT] [--compiler FILE]"
REPO=$(cd "$REPO" && pwd); R=$REPO/rattle
[ ! -e "$OUT" ] || [ -z "$(ls -A "$OUT")" ] || die "$OUT is not empty"
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
[ -z "$COMPILER" ] || COMPILER=$(realpath "$COMPILER")
musl=x86_64-unknown-linux-musl

if [ -z "$KIT" ]; then
  "$R/bootstrap/notices.sh"
  cp -R "$R/build/notices/." "$OUT/"
  (cd "$REPO/antt" && rustc --version) > "$OUT/toolchain/RUST-VERSION"
else
  KIT=$(cd "$KIT" && pwd)
  for path in toolchain/bin/rustc rust/library/Cargo.lock llvm/LICENSE.TXT "toolchain/lib/rustlib/$musl/lib"; do
    [ -e "$KIT/$path" ] || die "$KIT has no $path; was it made by build-musl-std.sh?"
  done
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  # Its own Cargo home, so that it changes nothing in the kit or in yours.
  export CARGO_HOME=$work/cargo-home RUSTC_BOOTSTRAP=1 PATH=$KIT/toolchain/bin:$PATH
  unset CARGO_BUILD_TARGET RUSTC_WRAPPER RUSTFLAGS CARGO_ENCODED_RUSTFLAGS

  # notices_in FOLDER: the paths of its licences and notices (upstream's pattern, and LLVM's CREDITS)
  notices_in() {
    (cd "$1" && find . \( -path ./build -o -name .git \) -prune -o \
      -type f -regex '.*/\(\(UN\)?LICEN[CS]E\|NOTICE\|COPYING\|COPYRIGHT\|AUTHORS\|CREDITS\)[^/]*' -printf '%P\n' | sort)
  }
  # copy FROM TO FILE...: keeps each file's path below FROM
  copy() {
    [ $# -gt 2 ] || die "found no notices in $1"
    mkdir -p "$OUT/$2"; (cd "$1" && cp -L --parents "${@:3}" "$OUT/$2")
  }
  copy_all() { local files; mapfile -t files < <(notices_in "$1"); copy "$1" "$2" "${files[@]}"; }

  # 1. Upstream's own notices: the same files as its bootstrap/notices.sh copies.
  copy_all "$R" rattle
  copy "$REPO/antt" antt LICENSE NOTICE.md
  copy_all "$REPO/antt/third_party" antt/third_party
  copy_all "$REPO/x86-model" x86-model

  # 2. Rust's standard library, from the source that was compiled, and the toolchain's own documentation of it.
  copy "$KIT/rust" toolchain/rust COPYRIGHT LICENSE-APACHE LICENSE-MIT
  copy_all "$KIT/rust/library" toolchain/rust/library
  doc=$KIT/toolchain/share/doc/rust
  if [ -f "$doc/COPYRIGHT-library.html" ]; then
    copy "$doc" toolchain COPYRIGHT-library.html licenses/{Apache-2.0,BSD-2-Clause,LLVM-exception,MIT,NCSA,Unicode-3.0}.txt
  else die "the toolchain has no share/doc/rust/COPYRIGHT-library.html"; fi

  # 3. musl, and LLVM's unwinder and start files.
  musl_notice=$KIT/musl-root/usr/share/doc/musl-dev/copyright
  if [ -f "$musl_notice" ]; then
    mkdir -p "$OUT/musl"; cp -L "$musl_notice" "$OUT/musl/copyright"
  else die "no $musl_notice. If you used MUSL_ROOT, add that package's copyright file there"; fi
  if [ -f "$KIT/musl-version" ]; then musl_version=$(tr '\t' ' ' < "$KIT/musl-version")
  else musl_version=$(for deb in "$KIT"/debs/musl-dev_*.deb; do basename "$deb" .deb | tr _ ' '; done); fi
  copy "$KIT/llvm" llvm LICENSE.TXT libunwind/LICENSE.TXT compiler-rt/LICENSE.TXT compiler-rt/CREDITS.TXT

  # 4. The outside crates: antt's, as upstream lists them, and the standard library's.
  mkdir -p "$work/fetch"
  { printf '[package]\nname = "fetch"\nedition = "2024"\n[lib]\npath = "none.rs"\n[workspace]\n[dependencies]\n'
    sed -En '1,/^\[dependencies\]/d; /^\[/q; s|"[^"]*antt/crates|"'"$REPO"'/antt/crates|; p' "$R/bootstrap/image/Cargo.toml"
  } > "$work/fetch/Cargo.toml"
  touch "$work/fetch/none.rs"; cp "$REPO/antt/Cargo.lock" "$work/fetch/"
  tree() { cargo tree --quiet --target $musl --edges normal,no-proc-macro --no-dedupe --prefix none --manifest-path "$@" |
    sed -En 's/^(\S+) v(\S+)$/\1 \2/p' | sort -u; }
  tree "$work/fetch/Cargo.toml" > "$work/image.crates"
  # Only tests and macros link getopts and rustc-literal-escaper (upstream leaves them out too).
  tree "$KIT/rust/library/sysroot/Cargo.toml" --locked --features "panic-unwind backtrace" |
    { grep -vE '^(getopts|rustc-literal-escaper) ' || true; } > "$work/std.crates"
  [ -s "$work/image.crates" ] && [ -s "$work/std.crates" ] || die "Cargo listed no crates"

  copy_crate() {
    local dirs license files
    dirs=("$CARGO_HOME"/registry/src/*/"$1-$2")
    [ ${#dirs[@]} = 1 ] || die "Cargo did not unpack $1 $2"
    license=$(sed -En 's/^license = "(.*)"/\1/p' "${dirs[0]}/Cargo.toml")
    [[ $license =~ ^(MIT|Apache-2\.0|LLVM-exception|Unlicense|0BSD|Zlib|OR|AND|WITH|[ ()/])+$ ]] ||
      die "someone has to read the license of $1 $2: $license"
    mapfile -t files < <(cd "${dirs[0]}" && find . -type f -printf '%P\n' | grep -E '(^|/)((UN)?LICEN[CS]E|NOTICE|COPY|AUTHORS)[^/]*$' | sort)
    [ ${#files[@]} != 0 ] || die "$1 $2 has no license file"
    copy "${dirs[0]}" "crates/$1-$2" "${files[@]}"
    echo "| $1 | $2 | $license |"
  }
  {
    cat <<END
# Notices for the \`rattle\` executable in this bundle

\`rattle\` is under the Apache License 2.0. It is linked statically, and holds the work below. Each file is an
unchanged copy. Rattle Litewait's \`lite/builder/collect-notices.sh\` collected them.

This executable was not linked with upstream's pinned toolchain. It has $(rustc --version)'s standard library,
built from source for $musl, and musl from Ubuntu's or Debian's package. So upstream's own
\`bootstrap/notices.sh\` doesn't describe it exactly, and this list replaces it.

| Part | Where its source came from | Files |
|---|---|---|
| The compiler, and the work that it adapts | https://github.com/anthropics/rattle | \`rattle/\` |
| AnTT, and the work that it adapts. These also cover AnTT's libraries, whose source is in \`proofs/logic-src\` if the bundle has proofs | the same | \`antt/\` |
| The model of x86, for the table of system calls in the logic | the same | \`x86-model/\` |
| Rust's standard library, with \`compiler_builtins\` and \`libm\` | https://github.com/rust-lang/rust at $(git -C "$KIT/rust" rev-parse HEAD) | \`toolchain/\` |
| musl, package $musl_version | the distribution's package archive | \`musl/copyright\`, and the text of a later version, from upstream, in \`rattle/bootstrap/LICENSE-MUSL\` |
| LLVM's libunwind, and compiler-rt's start files | https://github.com/rust-lang/llvm-project at $(git -C "$KIT/llvm" rev-parse HEAD) | \`llvm/\` |

## Crates

Each has a folder in \`crates/\`, from crates.io.

| Crate | Version | License |
|---|---|---|
END
    sort -u "$work/image.crates" "$work/std.crates" | while read -r name version; do copy_crate "$name" "$version"; done
  } > "$work/README.md"
  mv "$work/README.md" "$OUT/README.md"
  rustc --version > "$OUT/toolchain/RUST-VERSION"   # make-bundle.sh puts this in the manifest
fi

if [ -n "$COMPILER" ]; then
  # The panic messages of a crate name its files. This can show that a row is missing, not that none is.
  missing=0
  named=$(grep -aoE '(registry/src/[^/]+|/rust/deps)/[a-z0-9_-]+-[0-9][^/]*/' "$COMPILER" | sed -E 's|.*/([^/]+)/$|\1|' | sort -u || true)
  for crate in $named; do
    [ -d "$OUT/crates/$crate" ] || { echo "no notice for $crate, which the compiler names" >&2; missing=1; }
  done
  [ $missing = 0 ] || die "$OUT is incomplete"
  echo "The compiler names $(wc -w <<< "$named") outside crates, and all have notices."
fi
echo "$(find "$OUT" -type f | wc -l) notices in $OUT"
