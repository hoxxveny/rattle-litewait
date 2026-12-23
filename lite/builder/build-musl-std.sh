#!/usr/bin/env bash
# build-musl-std.sh KIT
#
# Makes KIT, a private Rust 1.97.0 toolchain that can also build for x86_64-unknown-linux-musl, for machines that
# cannot reach static.rust-lang.org (where upstream's pinned nightly and its musl target come from).
# If you can reach it, you don't need this: lowmem-bootstrap.sh then uses upstream's own toolchain.
#
# Sources, all official: rust-lang/rust and rust-lang/llvm-project on GitHub, crates.io, and your distribution's
# musl-dev package (downloaded and unpacked in KIT, not installed). It needs rustup's Rust 1.97.0, clang, git and,
# for musl-dev, a Debian or Ubuntu apt. With another distribution set MUSL_ROOT to a folder that has
# usr/lib/x86_64-linux-musl/libc.a and usr/include/x86_64-linux-musl.
#
# It takes about a minute and 1.1 GB. The result is NOT upstream's toolchain: another rustc and another musl,
# so the compiler that it links is not byte-identical to upstream's (docs/BUILDING.md).
set -euo pipefail
KIT=${1:?usage: build-musl-std.sh KIT}
VERSION=1.97.0
RUST_COMMIT=2d8144b7880597b6e6d3dfd63a9a9efae3f533d3
LLVM_COMMIT=08c84e69a84d95936296dfcab0e38b34100725d5     # rust 1.97.0's src/llvm-project
T=x86_64-unknown-linux-musl
die() { printf 'build-musl-std: %s\n' "$*" >&2; exit 1; }

# ---------------------------------------------------------------- the installed toolchain
for tool in clang clang++ git ar; do command -v $tool >/dev/null || die "needs $tool (sudo apt install clang git binutils)"; done
SRC=
for dir in "${RUSTUP_HOME:-$HOME/.rustup}"/toolchains/*; do
  if [ -x "$dir/bin/rustc" ] && grep -qx "commit-hash: $RUST_COMMIT" <<< "$("$dir/bin/rustc" -vV)"; then SRC=$dir; break; fi
done
[ -n "$SRC" ] || die "needs Rust $VERSION from rustup (rustup toolchain install $VERSION)"
mkdir -p "$KIT"; KIT=$(cd "$KIT" && pwd)
case $KIT in *[[:space:]]*) die "KIT may not have spaces in its path" ;; esac

# ---------------------------------------------------------------- sources
# fetch URL COMMIT FOLDER PATH...: a sparse, shallow checkout
fetch() {
  local url=$1 commit=$2 dir=$3; shift 3
  [ "$(git -C "$dir" rev-parse HEAD 2>/dev/null)" != "$commit" ] || return 0
  rm -rf "$dir"; git init -q "$dir"
  git -C "$dir" remote add origin "$url"
  git -C "$dir" sparse-checkout set --skip-checks "$@"
  git -C "$dir" fetch -q --depth 1 --filter=blob:none origin "$commit"
  git -C "$dir" -c advice.detachedHead=false checkout -q FETCH_HEAD
}
echo "1/4 sources"
fetch https://github.com/rust-lang/rust "$RUST_COMMIT" "$KIT/rust" library
git -C "$KIT/rust" submodule --quiet update --init --depth 1 library/backtrace library/stdarch
fetch https://github.com/rust-lang/llvm-project "$LLVM_COMMIT" "$KIT/llvm" libunwind compiler-rt/lib/builtins
if [ -n "${MUSL_ROOT:-}" ]; then
  LIBC=$MUSL_ROOT/usr; echo "MUSL_ROOT=$MUSL_ROOT" > "$KIT/musl-version"
elif [ ! -f "$KIT/musl-root/usr/lib/x86_64-linux-musl/libc.a" ]; then
  command -v apt-get >/dev/null || die "no apt-get here; set MUSL_ROOT to an unpacked musl development package"
  rm -rf "$KIT/debs"; mkdir -p "$KIT/debs" "$KIT/musl-root"
  # apt drops to the user _apt, who may not be able to write here; that is only a warning.
  (cd "$KIT/debs" && apt-get download -q musl-dev)
  for deb in "$KIT"/debs/musl-dev_*.deb; do dpkg-deb -x "$deb" "$KIT/musl-root"; dpkg-deb -W "$deb" > "$KIT/musl-version"; done
fi
LIBC=${LIBC:-$KIT/musl-root/usr}
[ -f "$LIBC/lib/x86_64-linux-musl/libc.a" ] || die "no libc.a in $LIBC/lib/x86_64-linux-musl"

# ---------------------------------------------------------------- the private toolchain: the installed one plus a target
echo "2/4 toolchain (start files and unwinder)"
TC=$KIT/toolchain
# Hard links where possible: files are only added or removed here, never changed.
[ -d "$TC" ] || { cp -al "$SRC" "$TC.new" 2>/dev/null || { rm -rf "$TC.new"; cp -a "$SRC" "$TC.new"; }; mv "$TC.new" "$TC"; }
L=$TC/lib/rustlib/$T/lib S=$TC/lib/rustlib/$T/lib/self-contained W=$KIT/work
rm -rf "$TC/lib/rustlib/$T" "$W"; mkdir -p "$S" "$TC/lib/rustlib/$T/bin" "$W/c"
cp "$LIBC"/lib/x86_64-linux-musl/{libc.a,crt1.o,Scrt1.o,rcrt1.o,crti.o,crtn.o} "$S"

# crtbegin and crtend from compiler-rt, then LLVM's libunwind: the sources and flags of rustc's own bootstrap.
C=("--target=$T" -O3 -fPIC -nostdinc -isystem "$LIBC/include/x86_64-linux-musl" -isystem "$(clang -print-resource-dir)/include"
   "-ffile-prefix-map=$KIT/llvm=llvm")
for x in crtbegin crtend; do
  clang "${C[@]}" -std=c11 -DCRT_HAS_INITFINI_ARRAY -DEH_USE_FRAME_REGISTRY -c "$KIT/llvm/compiler-rt/lib/builtins/$x.c" -o "$S/$x.o"
  clang "${C[@]}" -std=c11 -DCRT_HAS_INITFINI_ARRAY -DEH_USE_FRAME_REGISTRY -DCRT_SHARED -c "$KIT/llvm/compiler-rt/lib/builtins/$x.c" -o "$S/${x}S.o"
done
U=$KIT/llvm/libunwind
C+=("-I$U/include" "-I$U/src" -fstrict-aliasing -funwind-tables -fvisibility=hidden
    -D_LIBUNWIND_DISABLE_VISIBILITY_ANNOTATIONS -D_LIBUNWIND_IS_NATIVE_ONLY=1)
for f in Unwind-sjlj.c UnwindLevel1-gcc-ext.c UnwindLevel1.c UnwindRegistersRestore.S UnwindRegistersSave.S; do
  clang "${C[@]}" -c "$U/src/$f" -o "$W/c/$f.o"
done
for f in Unwind-EHABI.cpp Unwind-seh.cpp libunwind.cpp; do
  clang++ "${C[@]}" -nostdinc++ -fno-exceptions -fno-rtti -std=c++17 -c "$U/src/$f" -o "$W/c/$f.o"
done
ar crsD "$S/libunwind.a" "$W"/c/*.o

# ---------------------------------------------------------------- env.sh, which lowmem-bootstrap.sh sources
mkdir -p "$KIT/bin" "$KIT/cargo-home"
printf '[build]\njobs = 1\n' > "$KIT/cargo-home/config.toml"
cat > "$KIT/bin/cargo" <<END
#!/bin/bash
# build_image runs cargo under \`env -i\`, so what stable needs to act as the pinned nightly is set here.
export RUSTC_BOOTSTRAP=1
exec "$TC/bin/cargo" "\$@"
END
chmod +x "$KIT/bin/cargo"
cat > "$KIT/env.sh" <<END
# Source this before rattle/bootstrap/steps.sh. cargo and rustc are then not rustup's, so antt's rust-toolchain.toml
# (the pinned nightly) is not used.
export MUSL_KIT="$KIT"
export PATH="$KIT/bin:$TC/bin:\$PATH"
export CARGO_HOME="$KIT/cargo-home"
export CARGO_BUILD_JOBS=1
END

# ---------------------------------------------------------------- std
echo "3/4 std (about a minute)"
export RUSTC_BOOTSTRAP=1 RUSTC=$TC/bin/rustc CARGO_HOME=$KIT/cargo-home CARGO_TARGET_DIR=$W/std __CARGO_DEFAULT_LIB_METADATA=stage2std
export CFG_RELEASE=$VERSION CFG_RELEASE_CHANNEL=stable CFG_COMPILER_HOST_TRIPLE=$T
CFG_VERSION=$("$TC/bin/rustc" -V | cut -d' ' -f2-); export CFG_VERSION
unset CARGO_ENCODED_RUSTFLAGS RUSTFLAGS RUSTC_WRAPPER
"$TC/bin/cargo" fetch --quiet --locked --manifest-path "$KIT/rust/library/sysroot/Cargo.toml"
crates=("$KIT"/cargo-home/registry/src/*)
[ ${#crates[@]} = 1 ] || die "expected one registry in $KIT/cargo-home/registry/src"
# The remapped paths keep your folders' names out of the compiler, and are those of an official std.
export RUSTFLAGS="-Zforce-unstable-if-unmarked -Cforce-unwind-tables=yes --remap-path-prefix=$KIT/rust=/rustc/$RUST_COMMIT --remap-path-prefix=${crates[0]}=/rust/deps"
(cd "$KIT/rust/library" && "$TC/bin/cargo" build -j 1 --locked --profile dist --target $T --manifest-path sysroot/Cargo.toml \
  --features "panic-unwind backtrace") || die "std did not build"
rm -f "$W/std/$T"/dist/deps/libsysroot-*
cp "$W/std/$T"/dist/deps/*.rlib "$L"
rm -rf "$W"

echo "4/4 check"
printf 'fn main() { println!("%s") }\n' "musl std works" > "$KIT/hello.rs"
"$TC/bin/rustc" --target $T -Clinker=rust-lld -o "$KIT/hello" "$KIT/hello.rs"
[ "$("$KIT/hello")" = "musl std works" ] || die "a program made with the new std doesn't run"
rm -f "$KIT/hello" "$KIT/hello.rs"
"$TC/bin/rustc" -V > "$KIT/ready"
echo "Ready: $KIT ($(cat "$KIT/ready"), $(tr '\t' ' ' < "$KIT/musl-version"))"
