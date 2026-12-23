#!/usr/bin/env bash
# test_foreign.sh BUNDLE: tests libexec/foreign.sh and examples/calls-c with a real bundle (bin/rattle and lib/).
# It builds and runs programs that call C, and checks that mistakes give clear errors. Nothing here is proved.
# shellcheck disable=SC2034  # check's eval reads `expected`, `failed` and `log`
set -euo pipefail
[ $# = 1 ] && [ -x "$1/bin/rattle" ] || { echo "usage: test_foreign.sh BUNDLE (a folder with bin/rattle and lib/)" >&2; exit 2; }
LITE=$(cd "$(dirname "$0")/.." && pwd)
BUNDLE=$(cd "$1" && pwd)
export BUNDLE
L=$BUNDLE/lib
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0
log=
check() {
  if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else echo "FAIL $1"; printf '%s\n' "$log"; exit 1; fi
}

# Every compiler run and every built program has low priority and a time limit.
RATTLE=$T/rattle
printf '#!/bin/sh\nexec timeout 300 nice -n 10 "%s/bin/rattle" "$@"\n' "$BUNDLE" > "$RATTLE"
chmod +x "$RATTLE"
export RATTLE
# shellcheck source=../libexec/foreign.sh
source "$LITE/libexec/foreign.sh"

ALL=(--threads 1 --library-crates "core,os,access,heap,global,alloc,std")
FACES=()
for c in core std; do FACES+=(--interface "$L/$c.rti" --codegen-interface "$L/$c.rtc"); done
LIB_EXPORTS=("$L"/{core,os,access,heap,global,alloc,std}.rtg)
LIB_OBJECTS=("$L"/{core,os,access,heap,global,alloc,std}.rts)

# build_app [CRATE]...: the steps at the top of foreign.sh, for src/main.rt and the local crates NAME/src/lib.rt.
build_app() {
  local crate faces=("${FACES[@]}") exports=("${LIB_EXPORTS[@]}") objects=("${LIB_OBJECTS[@]}")
  mkdir -p out
  for crate in "$@"; do
    "$RATTLE" interface "${ALL[@]}" --crate-name "$crate" "${faces[@]}" --output "out/$crate.rti" --codegen-output "out/$crate.rtc" "$crate/src/lib.rt" || return 1
    "$RATTLE" bodies "${ALL[@]}" --crate-name "$crate" "${faces[@]}" --output "out/$crate.rtb" --export-output "out/$crate.rtg" "$crate/src/lib.rt" || return 1
    "$RATTLE" object "${ALL[@]}" --crate-name "$crate" --output "out/$crate.rts" "out/$crate.rtb" "${exports[@]}" || return 1
    faces+=(--interface "out/$crate.rti" --codegen-interface "out/$crate.rtc")
    exports+=("out/$crate.rtg")
    objects+=("out/$crate.rts")
  done
  "$RATTLE" bodies "${ALL[@]}" --crate-name app "${faces[@]}" --output out/app.rtb --export-output out/app.rtg src/main.rt || return 1
  "$RATTLE" object "${ALL[@]}" --crate-name app --output out/app.rts out/app.rtb "${exports[@]}" || return 1
  objects+=(out/app.rts)
  FOREIGN_CRATE=app foreign_image out/app.image out/foreign -- "${objects[@]}" || return 1
  "$RATTLE" link --unproved "${ALL[@]}" --crate-name app --image out/app.image --output out/app "${objects[@]}"
}

# The example, with the commands in its README.
expected='add_scaled(2, 3, -10) = -50
fill_squares gave [0, 1, 4, 9, 16], total 30
strlen("banana") = 6, and it has 3 a'"'"'s
getpid() is positive: true'
mkdir -p "$T/lite/examples"
cp -R "$LITE/libexec" "$T/lite/"
cp -R "$LITE/examples/calls-c" "$T/lite/examples/"
rm -rf "$T/lite/examples/calls-c/.rattle-litewait"
cd "$T/lite/examples/calls-c"
sed -n '/^```sh$/,/^```$/p' README.md | sed '/^```/d' > "$T/readme.sh"
log=$(PATH="$BUNDLE/bin:$PATH" timeout 900 bash -euo pipefail "$T/readme.sh" 2>&1) || true
check "the example's README commands build it, and it prints what the README says" '[ "$(grep -v "(UNPROVED:" <<< "$log")" = "$expected" ]'
check "the build says that it is unproved" 'grep -q UNPROVED <<< "$log"'
check "the README shows that output" '[ "$(sed -n "/^\`\`\`text$/,/^\`\`\`$/p" README.md | sed "/^\`\`\`/d")" = "$expected" ]'

# A local library crate that calls C, a callback, an export that C calls, libm, and a library from c/link.txt.
mkdir -p "$T/crates/src" "$T/crates/util/src" "$T/crates/c" "$T/crates/more"
cd "$T/crates"
cat > util/src/lib.rt <<'RT'
#![dialect(Rust)]

use std::ffi::c_int;

unsafe extern "C" {
    safe fn from_archive(value: c_int) -> c_int;
}

pub fn thrice(value: i32) -> i32 {
    from_archive(value)
}
RT
cat > src/main.rt <<'RT'
#![dialect(Rust)]

use std::ffi::c_int;

unsafe extern "C" {
    fn qsort(all: &mut [i32], size: usize, by: extern "C" fn(&i32, &i32) -> c_int);
    safe fn ask_rattle(value: c_int) -> c_int;
    safe fn fmod(value: f64, by: f64) -> f64;
}

extern "C" fn compare(a: &i32, b: &i32) -> c_int {
    if *a < *b { -1 } else if *a > *b { 1 } else { 0 }
}

#[unsafe(no_mangle)]
pub extern "C" fn rattle_adds_one(value: c_int) -> c_int {
    value + 1
}

fn main() {
    let mut numbers = [3, 1, 2];
    // SAFETY: an i32 has 4 bytes, and `compare` is a total order.
    unsafe { qsort(&mut numbers, 4, compare) };
    println!("{:?} {} {} {}", numbers, util::thrice(7), ask_rattle(41), fmod(28.5, 5.0));
}
RT
cat > c/ask.c <<'C'
int rattle_adds_one(int value);
int ask_rattle(int value) { return rattle_adds_one(value); }
C
echo 'int from_archive(int value) { return 3 * value; }' > more/three.c
gcc -c more/three.c -o more/three.o
ar rcs more/libthree.a more/three.o
printf '# a comment\n\n-Lmore\r\n-lthree' > c/link.txt
log=$(build_app util 2>&1) || true
check "a library crate, a callback, an export, libm and -l all link" '[ -x out/app ]'
log=$(timeout 20 out/app 2>&1) || true
check "and they run" '[ "$log" = "[1, 2, 3] 21 42 3.5" ]'
echo more/libthree.a > c/link.txt
rm out/app
log=$(build_app util 2>&1) || true
check "an .a path in c/link.txt works" '[ "$(timeout 20 out/app)" = "[1, 2, 3] 21 42 3.5" ]'
rm c/link.txt
log=$(build_app util 2>&1) && failed=0 || failed=1
check "a symbol that nothing defines is named" '[ $failed = 1 ] && [[ $log == *"nothing defines the C function or variable \"from_archive\""* ]]'
check "a failed link leaves no old image" '[ ! -e out/app.image ]'

OBJECTS=("${LIB_OBJECTS[@]}" out/util.rts out/app.rts)
try() { log=$(foreign_image out/app.image out/foreign -- "${OBJECTS[@]}" 2>&1) && failed=0 || failed=1; }

for bad in -Wl,-z,execstack @words -l -L "-lm -lz" script.sh -shared; do
  printf '%s\n' "$bad" > c/link.txt
  try
  check "c/link.txt refuses \"$bad\"" '[ $failed = 1 ] && [[ $log == *"c/link.txt line 1: "* ]]'
done
echo more/none.a > c/link.txt
try
check "c/link.txt names a file that is missing" '[ $failed = 1 ] && [[ $log == *"there is no file more/none.a"* ]]'
echo more/libthree.a > c/link.txt

echo 'int broken(void) { return oops; }' > c/broken.c
try
check "a C compile error is shown" '[ $failed = 1 ] && [[ $log == *"c/broken.c:1"*"oops"*"c/broken.c doesn'"'"'t compile"* ]]'
echo 'int main(void) { return 0; }' > c/broken.c
try
check "a main in C is explained" '[ $failed = 1 ] && [[ $log == *"the C code has a main"* ]]'
rm c/broken.c

# `command -v gcc` fails here as it does with no gcc.
log=$(command() { [ "$2" != gcc ] && builtin command "$@"; }
      foreign_image out/app.image out/foreign -- "${OBJECTS[@]}" 2>&1) && failed=0 || failed=1
check "a missing gcc is explained" '[ $failed = 1 ] && [[ $log == *"gcc isn'"'"'t installed"*"apt install gcc"* ]]'
log=$(unset RATTLE; foreign_image out/app.image out/foreign -- "${OBJECTS[@]}" 2>&1) && failed=0 || failed=1
check "a missing RATTLE is explained" '[ $failed = 1 ] && [[ $log == *"set RATTLE"* ]]'
try
check "and with those fixed, the image is made again, with no output" '[ $failed = 0 ] && [ -z "$log" ] && [ -s out/app.image ]'

# libc alone needs no c/ folder.
mkdir -p "$T/libc/src"
cd "$T/libc"
cat > src/main.rt <<'RT'
#![dialect(Rust)]

unsafe extern "C" {
    safe fn abs(value: i32) -> i32;
}

fn main() {
    println!("{}", abs(-5));
}
RT
log=$(build_app 2>&1) || true
check "a program that calls only libc needs no c/ folder" '[ "$(timeout 20 out/app)" = 5 ]'

echo "$pass checks passed (all of it unproved)"
