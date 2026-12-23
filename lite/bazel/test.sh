#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
#
# test.sh BUNDLE: tests these rules with a real Bazel and a real bundle (a folder with bin/rattle and lib/).
# It works on a copy, and stops its Bazel server at the end. Nothing that it builds is proved.
#
#   BAZEL           the command (default: bazel)
#   BAZEL_STARTUP   words before `build`, such as --host_jvm_args=-Xmx700m
#   BAZEL_FLAGS     words after it, such as --jobs=1
# shellcheck disable=SC2016,SC2034  # check's eval expands its words, and reads `log` and `failed`
set -euo pipefail
[ $# = 1 ] && [ -x "$1/bin/rattle" ] || { echo "usage: test.sh BUNDLE" >&2; exit 2; }
HERE=$(cd "$(dirname "$0")" && pwd)
BUNDLE=$(cd "$1" && pwd)
T=$(mktemp -d)
read -ra STARTUP <<< "${BAZEL_STARTUP:-}"
read -ra FLAGS <<< "${BAZEL_FLAGS:-}"
bz() { "${BAZEL:-bazel}" --output_base="$T/out" "${STARTUP[@]}" "$1" "${FLAGS[@]}" "${@:2}"; }
finish() {
  cd "$T/rules/example" && "${BAZEL:-bazel}" --output_base="$T/out" "${STARTUP[@]}" shutdown >/dev/null 2>&1 || true
  chmod -R u+w "$T"; rm -rf "$T"
}
trap finish EXIT

pass=0
check() {
  if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else echo "FAIL $1"; printf '%s\n' "$log"; exit 1; fi
}
build() { log=$(timeout 900 "${BAZEL:-bazel}" --output_base="$T/out" "${STARTUP[@]}" build "${FLAGS[@]}" "$@" 2>&1) && failed=0 || failed=1; }

# A copy of the bundle, as one test changes it.
mkdir -p "$T/bundle" "$T/rules"
cp -RL "$BUNDLE/bin" "$BUNDLE/lib" "$T/bundle/"
cp -R "$HERE/." "$T/rules/"
rm -f "$T"/rules/example/{bazel-*,MODULE.bazel.lock}
cd "$T/rules/example"
export RATTLE_LITEWAIT_HOME=$T/bundle

expected='add_scaled(2, 3, -10) = -50
fill_squares gave [0, 1, 4, 9, 16], total 30
adler32("Wikipedia") = 300286872
getpid() is positive: true'
build :calls_c
check "the example builds" '[ $failed = 0 ]'
log=$(timeout 20 bazel-bin/calls_c.unproved 2>&1) || true
check "it runs its own C, a crate's C, and libc" '[ "$log" = "$expected" ]'
check "nothing is called proved" '[ ! -e bazel-bin/calls_c ]'
log=$(bz run :calls_c 2>/dev/null) || true
check "bazel run works" '[ "$log" = "$expected" ]'
build :calls_c
check "a second build runs nothing" '[ $failed = 0 ] && [[ $log == *": 1 process: 1 internal"* ]]'

first=$(sha256sum < bazel-bin/calls_c.unproved)
bz clean >/dev/null 2>&1
build :calls_c
check "a clean build gives the same bytes" '[ $failed = 0 ] && [ "$(sha256sum < bazel-bin/calls_c.unproved)" = "$first" ]'

sed -i 's/scale;$/scale + 1;/' c/helpers.c
build :calls_c
check "an edit of a .c file is built" '[ $failed = 0 ] && [[ $(timeout 20 bazel-bin/calls_c.unproved) == "add_scaled(2, 3, -10) = -49"* ]]'
sed -i 's/adler32_of(text/1 + adler32_of(text/' checksum/src/lib.rt
build :calls_c
check "so is an edit of a crate below" '[ $failed = 0 ] && [[ $(timeout 20 bazel-bin/calls_c.unproved) == *" = 300286873"* ]]'

mkdir -p more
cat > more/BUILD.bazel <<'B'
load("@rattle_litewait//:defs.bzl", "rattle_litewait_binary", "rattle_litewait_library")

rattle_litewait_binary(name = "plain", srcs = ["plain.rt"], root = "plain.rt")
rattle_litewait_binary(name = "libc", srcs = ["libc.rt"], root = "libc.rt", calls_c = True, foreign_stack = 262144)
rattle_litewait_binary(name = "forgot", srcs = ["libc.rt"], root = "libc.rt")
rattle_litewait_binary(name = "archive", srcs = ["three.rt"], root = "three.rt", c_deps = [":libthree.a"])
rattle_litewait_binary(name = "missing", srcs = ["three.rt"], root = "three.rt", calls_c = True)
rattle_litewait_binary(name = "header", srcs = ["three.rt"], root = "three.rt", c_srcs = ["hidden.c"])
rattle_litewait_binary(name = "words", srcs = ["three.rt"], root = "three.rt", linkopts = ["-Wl,-z,execstack"])
rattle_litewait_binary(name = "clash", srcs = ["plain.rt"], root = "plain.rt", deps = [":other", "//checksum"])
rattle_litewait_library(name = "other", srcs = ["lib.rt"], root = "lib.rt", crate_name = "checksum")

genrule(name = "three", srcs = ["three.c"], outs = ["libthree.a"], cmd = "gcc -c $< -o $(@D)/t.o && ar rcsD $@ $(@D)/t.o")
B
printf '#![dialect(Rust)]\n\nfn main() {\n    println!("no C");\n}\n' > more/plain.rt
printf '#![dialect(Rust)]\n\npub fn one() -> u32 {\n    1\n}\n' > more/lib.rt
printf '#![dialect(Rust)]\n\nunsafe extern "C" {\n    safe fn abs(value: i32) -> i32;\n}\n\nfn main() {\n    println!("{}", abs(-5));\n}\n' > more/libc.rt
printf '#![dialect(Rust)]\n\nunsafe extern "C" {\n    safe fn thrice(value: i32) -> i32;\n}\n\nfn main() {\n    println!("{}", thrice(7));\n}\n' > more/three.rt
echo 'int thrice(int value) { return 3 * value; }' > more/three.c
echo 'int thrice(int value);' > more/hidden.h
printf '#include "hidden.h"\nint thrice(int value) { return 3 * value; }\n' > more/hidden.c

build //more:plain
check "a program without C builds" '[ $failed = 0 ] && [ "$(timeout 20 bazel-bin/more/plain.unproved)" = "no C" ]'
build //more:libc
check "calls_c is enough for libc, and foreign_stack is taken" '[ $failed = 0 ] && [ "$(timeout 20 bazel-bin/more/libc.unproved)" = 5 ]'
build //more:archive
check "c_deps takes a target that makes an .a" '[ $failed = 0 ] && [ "$(timeout 20 bazel-bin/more/archive.unproved)" = 21 ]'
build //more:forgot
check "a program that calls C and doesn't say so fails" '[ $failed = 1 ]'
build //more:missing
check "a C function that nothing defines is named" '[ $failed = 1 ] && [[ $log == *"undefined reference to"*thrice* ]]'
build //more:header
check "a header that c_srcs leaves out isn't found" '[ $failed = 1 ] && [[ $log == *"hidden.h: No such file"* ]]'
build //more:words
check "linkopts takes only -l words" '[ $failed = 1 ] && [[ $log == *"can have only words like -lz"* ]]'
build //more:clash
check "two crates with one name are refused" '[ $failed = 1 ] && [[ $log == *"are both crates named"* ]]'

printf 'int broken\n' >> c/helpers.c
build :calls_c
check "a C error is shown, and names the file" '[ $failed = 1 ] && [[ $log == *"c/helpers.c:"*error* ]]'
cp "$HERE/example/c/helpers.c" c/

echo damaged > "$T/bundle/lib/core.rts"
build :calls_c
check "a changed bundle is noticed" '[ $failed = 1 ]'
rm "$T/bundle/lib/core.rts"
build :calls_c
check "a bundle without a file is explained" '[ $failed = 1 ] && [[ $log == *"it has no lib/core.rts"* ]]'
cp -L "$BUNDLE/lib/core.rts" "$T/bundle/lib/"

tar -C "$T" -czf "$T/bundle.tar.gz" bundle
use='rattle_litewait = use_extension("@rattle_litewait//:extensions.bzl", "rattle_litewait")'
cp MODULE.bazel "$T/MODULE.bazel"
printf '%s\nrattle_litewait.bundle(url = "file://%s", strip_prefix = "bundle")\n' "$use" "$T/bundle.tar.gz" >> MODULE.bazel
build //more:plain
check "a url needs a sha256" '[ $failed = 1 ] && [[ $log == *"needs \`sha256\`"* ]]'
{ cat "$T/MODULE.bazel"; printf '%s\nrattle_litewait.bundle(url = "file://%s", sha256 = "%s", strip_prefix = "bundle")\n' "$use" "$T/bundle.tar.gz" "$(sha256sum < "$T/bundle.tar.gz" | cut -d' ' -f1)"; } > MODULE.bazel
export RATTLE_LITEWAIT_HOME=/nowhere
build //more:plain
check "a packed bundle works, with no unpacked one" '[ $failed = 0 ] && [ "$(timeout 20 bazel-bin/more/plain.unproved)" = "no C" ]'

echo "$pass checks passed (all of it unproved)"
