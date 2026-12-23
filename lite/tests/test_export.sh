#!/usr/bin/env bash
# test_export.sh BUNDLE [CHECK_NAME]: exports the three export-* examples with a real bundle, and calls them from Python,
# Node.js, Java, Rust, Go, C and C++. It checks that a failed proof, a precondition or a mistake blocks an export.
# It takes a few minutes, writes only in a temporary folder, and needs no network. A language that isn't installed is skipped.
set -uo pipefail
[ $# -ge 1 ] && [ -x "$1/bin/rattle" ] && [ -d "$1/proofs" ] || { echo "usage: test_export.sh BUNDLE (one with proofs)" >&2; exit 2; }
LITE=$(cd "$(dirname "$0")/.." && pwd)
RATTLE_LITEWAIT_HOME=$(cd "$1" && pwd)
export RATTLE_LITEWAIT_HOME NO_COLOR=1 CARGO_NET_OFFLINE=true GOFLAGS=-mod=mod GOPROXY=off GOTOOLCHAIN=local
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS RL_CRATE
RL=$LITE/bin/rattle-litewait
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export CARGO_TARGET_DIR=$T/cargo

pass=0 fail=0 skipped=0
# check WHAT COMMAND...: the command has to succeed. What it prints is in $T/log.
check() {
  local what=$1; shift
  if "$@" >"$T/log" 2>&1 </dev/null; then
    pass=$((pass + 1)); echo "ok   $what"; grep -E '^[a-z]+ ok, ' "$T/log" | sed 's/^/       /'
  else fail=$((fail + 1)); echo "FAIL $what"; tail -n 30 "$T/log" "$T/out" 2>/dev/null | cut -c1-600 | sed 's/^/       /'; fi
}
skip() { skipped=$((skipped + 1)); echo "skip $1"; }
have() { command -v "$1" >/dev/null 2>&1; }
slow() { nice -n 5 timeout 580 "$@"; }
# exporting STATUS ARGS...: runs export, and leaves what it says in $T/out.
exporting() {
  local expected=$1 status=0; shift
  slow "$RL" export "$@" </dev/null >"$T/out" 2>&1 || status=$?
  [ $status = "$expected" ] || { echo "(exit $status, not $expected)" >>"$T/out"; return 1; }
}
says() { grep -qF -- "$1" "$T/out"; }
refuses() { exporting 1 "${@:2}" && says "$1" && [ ! -e export ]; }
project() { # NAME: a library with the automatic proofs, whose source is on standard input
  mkdir -p "$T/$1/src" "$T/$1/proofs"; cd "$T/$1" || exit 1
  cp "$LITE/examples/export-frame/proofs/Lib.antt" proofs/
  cat > src/lib.rt
}
field() { python3 -I -c 'import json, sys; it = json.load(open(sys.argv[1])); print(eval(sys.argv[2]))' "$1" "$2"; }

# ---- Each language ----
# in_LANGUAGE CRATE PACKAGE MAIN ARGS...: runs use/LANGUAGE/MAIN against ./export
in_python() { PYTHONPATH=export/python slow python3 "use/python/$3.py" "${@:4}"; }
in_node() {
  mkdir -p use/node/node_modules && ln -sfn "$PWD/export/node" "use/node/node_modules/$2" && slow node --expose-gc "use/node/$3.js" "${@:4}"
}
in_java() {
  local main=${3^}
  javac -Xlint:all -Werror -cp "export/java/$1.jar" -d use/classes "use/java/$main.java" \
    && slow java -Xcheck:jni -Xms64m -Xmx64m -XX:+AlwaysPreTouch -cp "export/java/$1.jar:use/classes" "$main" "${@:4}" >use/java.log 2>&1
  local status=$?
  cat use/java.log
  [ $status = 0 ] && ! grep -q 'WARNING\|FATAL' use/java.log
}
in_rust() { (cd use/rust && RUSTFLAGS=-Dwarnings slow cargo run -q -- "${@:4}"); }
in_go() { (cd use/go && go vet . && go build -o main . && slow ./main "${@:4}"); }
in_c() { "${CC:-gcc}" -Wall -Wextra -Werror "use/c/$3.c" -I export/c -L export/c -l"$1" -Wl,-rpath,"$PWD/export/c" -pthread -o use/c/main && slow use/c/main "${@:4}"; }
in_cpp() { CC="g++ -x c++" cpp "$@"; }
cpp() { g++ -x c++ -Wall -Wextra -Werror "use/c/$3.c" -I export/c -L export/c -l"$1" -Wl,-rpath,"$PWD/export/c" -pthread -o use/c/main && slow use/c/main "${@:4}"; }
declare -A TOOL=([python]=python3 [node]=node [java]=javac [rust]=cargo [go]=go [c]=gcc [cpp]=g++)
prints_the_same() { "in_$1" "${@:2}" >"$T/app" 2>"$T/app.err" && diff "$T/app" "$T/app.expected" || { cat "$T/app.err"; false; }; }

for example in frame:sensor_frame arm:arm_limits; do
  folder=${example%%:*} crate=${example##*:}
  cp -R "$LITE/examples/export-$folder" "$T/$folder"; cd "$T/$folder" || exit 1
  check "export-$folder: it is proved, and exports for every language" exporting 0
  check "export-$folder: it says that the source is PROVED, and that the library isn't covered" says "its source is PROVED, and the compiled library isn't covered"
  check "export-$folder: every wrapper's proof covers the contract too" test \
    "$(field export/manifest.json '[f["name"] for f in it["functions"] if f["contract"] and f["wrapper_proof"] != "safety and this contract"]')" = "[]"
  for language in python node java rust go c; do
    if ! have "${TOOL[$language]}"; then skip "export-$folder from $language"; continue; fi
    if [ $folder = frame ]; then
      cp use/expected-output.txt "$T/app.expected"
      check "export-$folder from $language: the app prints what the others print" prints_the_same $language $crate "${crate//_/-}" app
    else
      stops() { "$@" >"$T/app" && cat "$T/app" && grep -Eq '500,? 650,? 800,? 900\]?$' "$T/app"; }
      check "export-$folder from $language: the arm stops at its limit" stops "in_$language" $crate "${crate//_/-}" app
    fi
  done
done

cp -R "$LITE/examples/export-all-types" "$T/all"; cd "$T/all" || exit 1
check "export-all-types: it is proved, and exports" exporting 0
check "it warns of the one function that may panic" says 'warning: `must_not_be_zero` may panic'
for language in python node java rust go c cpp; do
  if ! have "${TOOL[$language]}"; then skip "all types from $language"; continue; fi
  check "all types from $language: boundaries, bad inputs, 100,000 loops, threads" "in_$language" all_types all-types check PROVED
done
if have valgrind; then
  sed 's/work(100000)/work(200)/; s/round < 100/round < 2/; s/CHECK(grown.*;/(void)grown;/; s/CHECK(after.*;/(void)after;/; s/CHECK(signals.*;//' use/c/check.c > use/c/less.c
  # Rattle's calls return values in the red zone, which valgrind takes for undefined, also in upstream's own programs.
  # So this looks for bad addresses and leaks only.
  vg() { gcc -g use/c/less.c -I export/c -L export/c -lall_types -Wl,-rpath,"$PWD/export/c" -pthread -o use/c/less \
         && slow valgrind --quiet --undef-value-errors=no --error-exitcode=9 --leak-check=full --errors-for-leak-kinds=definite use/c/less PROVED; }
  check "valgrind finds no bad access and no leak in the C calls" vg
fi
panics() { PYTHONPATH=export/python python3 -c 'import all_types; all_types.must_not_be_zero(0)'; [ $? = 132 ]; }
check "a panic ends the process with SIGILL, as the docs say" panics
hashes_match() { python3 -I -c 'import hashlib, json, sys
for path, digest in json.load(open("export/manifest.json"))["files_sha256"].items():
    assert hashlib.sha256(open("export/" + path, "rb").read()).hexdigest() == digest, path'; }
check "the manifest's hashes match the files" hashes_match
upstream() { [ "$(field export/manifest.json 'it["upstream"]["commit"]')" = "$(field "$RATTLE_LITEWAIT_HOME/manifest.json" 'it["upstream_commit"]')" ]; }
check "the manifest has the upstream commit" upstream

check "--release exports it too" exporting 0 --release --lang c,python
check "all types from python, with --release" in_python all_types all-types check PROVED
check "--lang writes only those packages" test "$(ls export)" = "$(printf 'README.md\nc\nmanifest.json\npython\nwrapper')"

# Two libraries in one process: each has its own heap, and is loaded from memory at its own path.
if have cargo; then
  mkdir -p "$T/two/src"; cd "$T/two" || exit 1
  printf '[package]\nname = "two"\nversion = "0.1.0"\nedition = "2021"\n[dependencies]\nsensor_frame = { path = "%s" }\narm_limits = { path = "%s" }\n[workspace]\n' \
    "$T/frame/export/rust" "$T/arm/export/rust" > Cargo.toml
  cat > src/main.rs <<'RS'
fn main() {
    let limits = arm_limits::Limits { low: 1, high: 9, max_step: 3 };
    assert_eq!(sensor_frame::build(sensor_frame::Kind::Alarm, &[1]).unwrap().len(), 6);
    assert_eq!(arm_limits::next_position(limits, 1, 9), Some(4));
    assert_eq!(sensor_frame::parse(&[]).unwrap_err(), sensor_frame::Problem::TooShort);
}
RS
  check "one Rust program uses two Rattle libraries" cargo run -q
fi

# ---- What blocks an export ----
cp -R "$LITE/examples/export-arm" "$T/broken"; cd "$T/broken" || exit 1
sed -i 's/limits.low <= now \&\& now <= limits.high {/now <= limits.high {/' src/lib.rt
check "a check that is too weak for the precondition blocks the export" refuses "BLOCKED: 'arm_limits' isn't proved, so nothing was exported"
cp "$LITE/examples/export-arm/src/lib.rt" src/lib.rt
sed -i 's/{ now + limits.max_step }/{ now + limits.max_step + 1 }/' src/lib.rt
check "a contract that doesn't hold blocks the export" refuses "BLOCKED"
check "--unproved still exports it" exporting 0 --unproved --lang python,c
check "  and says UNPROVED" says "UNPROVED, so no proof was checked"
unproved_everywhere() {
  [ "$(field export/manifest.json 'it["proof"], it["proved"], {f["proved"] for f in it["functions"]}, {f["never_panics"] for f in it["functions"]}')" \
    = "('UNPROVED', False, {False}, {False})" ] \
    && grep -q '^# arm_limits: UNPROVED' export/README.md && grep -q UNPROVED export/c/arm_limits.h && grep -q UNPROVED export/python/arm_limits/__init__.py \
    && ! grep -rq 'PROVED of the source' export && [ "$(PYTHONPATH=export/python python3 -c 'import arm_limits; print(arm_limits.PROVED)')" = False ]
}
check "  in the manifest, the README, the bindings, and at run time" unproved_everywhere
check "  and the wrapper was still checked to ask nothing of its callers" says "checking that the exports of arm_limits ask nothing"
before=$(sha256sum export/manifest.json)
stays() { exporting 1 && says "still has the export from before" && [ "$(sha256sum export/manifest.json)" = "$before" ]; }
check "a failed export leaves the one before as it was, and says so" stays

project asks <<'RT'
//@ export
#[total]
pub fn divide(a: u32, b: u32) -> u32
    requires nonzero { 0 < b }
{
    a / b
}
RT
check "a function with a precondition is refused" refuses 'can'"'"'t be exported, because it has a precondition'
check "  with the wrapper to write" says "pub fn divide_checked(a: u32, b: u32) -> Option<u32>"
check "  and also with --unproved" refuses "because it has a precondition" --unproved

# rejects WHAT MESSAGE, with the source on standard input
number=0
rejects() { number=$((number + 1)); project "no$number"; check "refused: $1" refuses "$2" --unproved; }
rejects "a function that isn't pub" "it isn't \`pub\`" <<< $'//@ export\nfn f() {}'
rejects "an unsafe function" "it is \`unsafe\`" <<< $'//@ export\npub unsafe fn f() {}'
rejects "an async function" "it is \`async\`" <<< $'//@ export\npub async fn f() {}'
rejects "a generic function" "it is generic" <<< $'//@ export\npub fn f<T: Copy>(a: T) {}'
rejects "a spec, which a wrapper can't repeat" "its C wrapper can't repeat" <<< $'//@ export\npub fn f(a: u8)\n    spec { λ run. partial (λ _ _. any_effects) (λ _ a. 0 < a) run (λ _ _ _. ⊤) }\n{}'
rejects "a ghost parameter" "ghost parameter" <<< $'//@ export\npub fn f(a: u8)\n    ghost limit: { ℕ }\n{}'
rejects "a &mut" "is a \`&mut\`" <<< $'//@ export\npub fn f(a: &mut [u8]) {}'
rejects "a type that can't cross" "the type \`u128\`, which can't cross" <<< $'//@ export\npub fn f(a: u128) {}'
rejects "a char" "the type \`char\`" <<< $'//@ export\npub fn f() -> char { \'a\' }'
rejects "a struct with a private field" "its field \`b\` is private" <<< $'#[derive(Drop)]\npub struct A { pub a: u8, b: u8 }\n//@ export\npub fn f(a: A) {}'
rejects "a struct with an invariant" "ghost field" <<< $'#[derive(Drop)]\npub struct Even { pub n: u8, ghost even: { n % 2 ≡ 0 } }\n//@ export\npub fn f(a: Even) {}'
rejects "an enum that holds values" "plain variants" <<< $'#[derive(Drop)]\npub enum A { B(u8), C }\n//@ export\npub fn f(a: A) {}'
rejects "a function with a cfg" "the attribute \`cfg(test)\`" <<< $'//@ export\n#[cfg(test)]\npub fn at(xs: &[u32], i: usize) -> u32 { 0 }\npub fn at(xs: &[u32], i: usize) -> u32\n    requires { i < length xs.now }\n{ xs[i] }'
rejects "a function with a cfg_attr" "the attribute \`cfg_attr(" <<< $'//@ export\n#[cfg_attr(test, inline)]\npub fn f() {}'
rejects "a function in a module with a cfg" "its module has the attribute \`cfg(test)\`" <<< $'#[cfg(test)]\npub mod inner {\n    //@ export\n    pub fn f() {}\n}'
rejects "a function in a file with a cfg" "its module has the attribute \`cfg(not(test))\`" <<< $'#![cfg(not(test))]\n//@ export\npub fn f() {}'
rejects "a name that two functions have" "there is more than one function \`f\`" <<< $'//@ export\npub fn f() {}\n#[cfg(test)]\npub fn f() {}'
rejects "a name that a glob brings" "can be hidden by another function" <<< $'mod inner {\n    //@ export\n    pub fn f() {}\n}\npub use inner::*;\npub fn f() {}'
rejects "a re-export beside a function of its name" "there is more than one function \`f\`" <<< $'mod inner {\n    //@ export\n    pub fn f() {}\n}\npub use inner::f;\n#[cfg(test)]\npub fn f() {}'
rejects "a re-export with a cfg" "another crate can't reach it" <<< $'mod inner {\n    //@ export\n    pub fn f() {}\n}\n#[cfg(test)]\npub use inner::f;\npub fn g() {}'
rejects "a #[path]" "can't do a crate with a \`#[path]\`" <<< $'#[path = "other.txt"]\nmod other;\n//@ export\npub fn f() {}'
rejects "an include!" "what \`include!\` brings" <<< $'include!("other.txt");\n//@ export\npub fn f() {}'
rejects "a mark in a macro" "is inside a macro" <<< $'macro_rules! make {\n    () => {\n        //@ export\n        pub fn f() {}\n    };\n}\nmake!();\n//@ export\npub fn g() {}'
rejects "a contract with a comment" "has a comment or an odd bracket" <<< $'//@ export\npub fn f(a: u8) -> u8\n    ensures { result ≤ a -- } ensures { result ≡ 99 } ensures {\n    }\n{ a / 2 }'
rejects "a function in a private module" "another crate can't reach it" <<< $'mod inner {\n    //@ export\n    pub fn f() {}\n}'
rejects "a method" "a method can't be exported" <<< $'pub struct A { pub a: u8 }\nimpl A {\n    //@ export\n    pub fn f() {}\n}'
rejects "a mark on nothing" "goes above a \`pub fn\`" <<< $'//@ export\npub const A: u8 = 1;'
rejects "a mark that is almost right" "write the mark as exactly" <<< $'// @export\npub fn f() {}'
rejects "a crate with no mark" "nothing is marked for export" <<< $'pub fn f() {}'
rejects "a crate with an export of its own" "\`no_mangle\` puts a function in the library" <<< $'#[unsafe(no_mangle)]\npub extern "C" fn g() {}\n//@ export\npub fn f() {}'
rejects "a crate that calls C" "calls foreign code" <<< $'unsafe extern "C" { safe fn getpid() -> i32; }\n//@ export\npub fn f() -> i32 { getpid() }'
rejects "two names that a language can't tell apart" "would both be" <<< $'//@ export\npub fn a_b() {}\n//@ export\npub fn a__b() {}'
rejects "source with errors" "has errors" <<< $'//@ export\npub fn f() -> u8 { true }'

# named CRATE LANGUAGE MESSAGE, with the source on standard input: a name that a package can't have
named() { number=$((number + 1)); project "no$number"; echo "name $1" > rattle-litewait.conf; check "refused in $2: $3" refuses "$3" --unproved --lang "$2"; }
for language in python java rust go node; do
  # export looks for the JDK before it looks at names
  if [ $language = java ] && ! have javac; then skip "refused in java"; continue; fi
  named names $language "the type \`Rejected\` would be called \`Rejected\`" <<< $'#[derive(Drop, Clone, Copy)]\npub struct Rejected { pub code: u8 }\n//@ export\npub fn f(a: u8) -> Result<u8, Rejected> { Err(Rejected { code: a }) }'
done
! have javac || named names java "the tuple that \`f\` gives and the type \`FResult\` would both be" <<< $'#[derive(Drop, Clone, Copy)]\npub struct FResult { pub code: u8 }\n//@ export\npub fn f(a: FResult) -> (u8, u8) { (a.code, 1) }'
named names go "would both be called \`KindA\`" <<< $'#[derive(Drop, Clone, Copy)]\npub enum Kind { A }\n//@ export\npub fn kind_a(a: Kind) {}'
named names c "would both be called \`names_f_result\`" <<< $'//@ export\npub fn f() -> Option<u8> { None }\n//@ export\npub fn f_result() {}'
named json python "is also a module of Python's own" <<< $'//@ export\npub fn f() {}'
named string c "is also one of C's own headers" <<< $'//@ export\npub fn f() {}'
named os c "is one of the standard library's crates" <<< $'//@ export\npub fn f() {}'

# The checks above come from export's own reading of the source, which could be wrong. So here that reading has no doubts,
# and the proofs alone have to notice that the marked function isn't the one that the library has.
trusting() { # STATUS ARGS...
  local expected=$1 status=0; shift
  RATTLE_LITEWAIT=$RL slow python3 -B -c 'import sys
sys.path.insert(0, sys.argv.pop(1))
import source
source.Crate.doubts_about = lambda *_: None
source.Crate.path_of = lambda self, item: item.name
source.foreign_words = lambda _: False
import export
sys.exit(export.main())' "$LITE/libexec/export" "$@" </dev/null >"$T/out" 2>&1 || status=$?
  [ $status = "$expected" ] || { echo "(exit $status, not $expected)" >>"$T/out"; return 1; }
}
blocks() { trusting 1 "${@:2}" && says "$1" && [ ! -e export ]; }
project hidden <<< $'//@ export\n#[cfg(test)]\npub fn at(xs: &[u32], i: usize) -> u32 { 0 }\n\npub fn at(xs: &[u32], i: usize) -> u32\n    requires { i < length xs.now }\n{ xs[i] }'
check "a hidden precondition: Rattle finds it with --unproved" blocks "at has a precondition" --unproved --lang python
check "  and without" blocks "at has a precondition" --lang python
project twin <<< $'//@ export\n#[total]\n#[cfg(test)]\npub fn next(value: u8) -> u8\n    ensures { result ≡ value }\n{ value }\n\n#[total]\npub fn next(value: u8) -> u8 { 7 }'
check "a contract of another function: Rattle finds that" blocks "couldn't prove that the C function for next meets the contract" --lang python
check "  and with --unproved" blocks "couldn't prove that the C function for next meets the contract" --unproved --lang python
check "  and --safety-only exports it" trusting 0 --safety-only --lang python,c
shows_none() { ! grep -rq 'result ≡ value' export && [ "$(field export/manifest.json 'it["functions"][0]["contract"], it["functions"][0]["wrapper_proof"]')" = "([], 'safety')" ] \
  && grep -q 'Its contract is left out' export/c/twin.h && grep -q 'left out, as its C wrapper' export/README.md; }
check "  and shows that contract nowhere" shows_none
project scales <<< $'mod scale;\npub use scale::*;\n\n#[total]\npub fn convert(value: u8) -> u8 { 7 }'
printf '//@ export\n#[total]\npub fn convert(value: u8) -> u8\n    ensures { result ≡ value }\n{ value }\n' > src/scale.rt
check "a function that hides a glob's: Rattle finds that" blocks "couldn't prove that the C function for convert meets the contract" --lang python
project declares <<< $'macro_rules! declare {\n    ($word:tt $abi:literal) => {\n        unsafe $word $abi {\n            safe fn geteuid() -> u32\n                ensures { result ≡ 5 };\n        }\n    };\n}\ndeclare!(extern "C");\n//@ export\npub fn five() -> u32\n    ensures { result ≡ 5 }\n{ geteuid() }'
check "a foreign function that a macro declares blocks the export" refuses "NOT VERIFIED: each part"
project reaches <<< $'mod low;\n//@ export\npub fn user() -> u32 { low::call::user() }'
printf '#[path = "call.txt"]\npub mod call;\n' > src/low.rs
printf 'unsafe extern "C" {\n    safe fn geteuid() -> u32;\n}\npub fn user() -> u32 { geteuid() }\n' > src/call.txt
check "a foreign function behind a #[path] is refused" refuses "can't do a crate with a \`#[path]\`"

project partly <<< $'pub mod trusted;\n//@ export\n#[total]\npub fn f() -> u8 { 1 }'
printf 'pub fn g(a: u8) -> u8 { a + 1 }\n' > src/trusted.rt
echo 'unproved trusted' > rattle-litewait.conf
check "a crate that is only partly proved is refused" refuses "only partly proved"

mkdir -p "$T/full/export"; cd "$T/full" || exit 1
cp -R "$LITE/examples/export-arm/." .; echo mine > export/keep.txt
keeps() { exporting 1 && says "isn't empty" && [ "$(cat export/keep.txt)" = mine ]; }
check "a folder that export didn't make is left alone" keeps

# ---- Two at once ----
cp -R "$LITE/examples/export-arm" "$T/twice"; cd "$T/twice" || exit 1
one_at_a_time() {
  local first
  slow "$RL" export --lang python,c >"$T/first" 2>&1 & first=$!
  until grep -q 'theorem arm_limits$' "$T/first" || ! kill -0 $first 2>/dev/null; do sleep 0.1; done
  exporting 1 --unproved --out other && says "another export is running" && [ ! -e other ] && wait $first && [ "$(ls export | wc -l)" = 5 ] && hashes_match
}
check "a second export in a project is refused, and the first is whole" one_at_a_time
no_scraps() { [ -z "$(find . -maxdepth 1 -name '.export*')" ]; }
check "  and leaves nothing behind" no_scraps

# ---- Other shapes of a crate ----
cd "$T" && "$RL" new --lib start >/dev/null && cd start || exit 1
sed -i 's|^/// The larger|//@ export\n&|' src/lib.rt
check "the library of \`rattle-litewait new --lib\`, in the Rust dialect, exports with one added line" exporting 0 --lang python
check "  and works" env PYTHONPATH=export/python python3 -c 'import start; assert start.PROVED and start.larger(2, 5) == 5'

project shadows <<< $'//@ export\n#[total]\npub fn abs(a: f32) -> f32 { a }\n//@ export\n#[total]\npub fn next(type_: u8, len: u8) -> u8 { len }\n//@ export\n#[total]\npub fn int(it: &[u16]) -> usize { it.len() }'
check "functions called like Python's builtins" exporting 0 --lang python
check "  don't break the package" env PYTHONPATH=export/python python3 -c 'import shadows as s; assert (s.abs_(-2.5), s.next(1, 2), s.int_([1, 2])) == (-2.5, 2, 2)'

project uses_specs <<'RT'
#![total]

ghost { from Rattle.uses_specs.specs use twice };

/// The most that `twice_or_most` gives.
pub const MOST: u16 = 1000;

//@ export
pub fn twice_or_most(a: u16) -> u16
    ensures small { a < 500 → result ≡ twice a }
    ensures bound { result ≤ types.MOST }
    ensures same { a < 500 → result ≡ specs.twice a }
{
    if a < 500 { a + a } else { MOST }
}

//@ export
pub fn helped(a: u8) -> u8
    ensures { result ≡ a }
{
    helper::same(a)
}
RT
mkdir specs; printf 'from Prim.Native.Nat use ℕ, ◌+◌\n\nabbrev pub twice : ℕ → ℕ\ntwice a = a + a\n' > specs/Lib.antt
mkdir -p crates/helper/src crates/helper/proofs; cp proofs/Lib.antt crates/helper/proofs/
printf '#[total]\npub fn same(a: u8) -> u8\n    ensures { result ≡ a }\n{\n    a\n}\n' > crates/helper/src/lib.rt
echo 'deps helper' > rattle-litewait.conf
check "a crate with specs/, a local crate and #![total]" exporting 0 --lang python
check "  whose contracts the wrapper's proof covers" test "$(field export/manifest.json '{f["wrapper_proof"] for f in it["functions"]}')" = "{'safety and this contract'}"
check "  and works" env PYTHONPATH=export/python python3 -c 'import uses_specs as u; assert [u.twice_or_most(a) for a in (3, 499, 65535)] == [6, 998, 1000] and u.helped(7) == 7'

check "--help works" exporting 0 --help
check "an unknown language is an error" exporting 2 --lang cobol

echo "$pass passed, $fail failed, $skipped skipped"
[ $fail = 0 ]
