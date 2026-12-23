#!/usr/bin/env bash
# test_real.sh BUNDLE [UPSTREAM]: runs this checkout's rattle-litewait against a real bundle, one with Rattle's compiler.
# UPSTREAM is a checkout of https://github.com/anthropics/rattle. With it, this also runs some of its own tests.
# It takes a few minutes on 2 cores. It writes only in a temporary folder.
set -uo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
[ $# -ge 1 ] || { echo "usage: test_real.sh BUNDLE [UPSTREAM]" >&2; exit 2; }
RATTLE_LITEWAIT_HOME=$(cd "$1" && pwd) || exit 2
export RATTLE_LITEWAIT_HOME NO_COLOR=1
UPSTREAM=${2:+$(cd "$2" && pwd)}
EXAMPLES=$LITE/../studio/backend/studio/templates
RL=$LITE/bin/rattle-litewait
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

pass=0 fail=0
# check WHAT COMMAND...: the command has to succeed.
check() {
  local what=$1; shift
  if "$@"; then pass=$((pass + 1)); echo "ok   $what"
  else fail=$((fail + 1)); echo "FAIL $what"; sed 's/^/       /' "$T/out" "$T/err" 2>/dev/null | tail -30; fi
}
# rl EXPECTED_STATUS ARGS...: runs rattle-litewait, and leaves what it prints in $T/out and $T/err.
rl() {
  local expected=$1 status=0; shift
  timeout 600 "$RL" "$@" </dev/null >"$T/out" 2>"$T/err" || status=$?
  [ $status = "$expected" ] || { echo "(exit $status, not $expected)" >>"$T/err"; return 1; }
}
out_has() { grep -qF -- "$1" "$T/out"; }
err_has() { grep -qF -- "$1" "$T/err"; }
not() { ! "$@"; }
project() { mkdir -p "$T/$1/src"; cd "$T/$1" || exit 1; }
seconds() { awk -v a="$1" -v b="$2" 'BEGIN { printf "%.1f s", b - a }'; }

cd "$T" || exit 1
check "doctor accepts the bundle" rl 0 doctor

# ---- Upstream's example programs ----
# These six end with a panic on purpose, as their upstream BUILD.bazel files say (status = PANICKED).
PANICKING=" first-bowling-night first-dungeon-crawl first-grocery-receipt first-matrix-product first-meter-ring-buffer first-weekly-timesheet "
all_ok=1 count=0
for folder in "$EXAMPLES"/*/; do
  [ -f "$folder/expected-output.txt" ] || continue
  name=$(basename "$folder")
  cp -R "$folder" "$T/$name"; cd "$T/$name" || exit 1
  count=$((count + 1))
  expected=0; [[ $PANICKING != *" $name "* ]] || expected=132
  if rl $expected run && cmp -s "$T/out" expected-output.txt; then :; else echo "FAIL $name in the interpreter"; tail -5 "$T/err"; all_ok=0; fi
  if rl $expected run-native && cmp -s "$T/out" expected-output.txt; then :; else echo "FAIL $name, native"; tail -5 "$T/err"; all_ok=0; fi
  start=$EPOCHREALTIME
  if rl $expected run-native --release && cmp -s "$T/out" expected-output.txt; then :; else echo "FAIL $name with --release"; tail -5 "$T/err"; all_ok=0; fi
  echo "     $name: --release took $(seconds "$start" "$EPOCHREALTIME")"
done
check "all $count examples print what upstream expects, and end as it expects: interpreted, native and with --release" [ "$all_ok" = 1 ]
check "there are 27 such examples" [ $count = 27 ]
for name in contracts-max io-cat save; do
  cp -R "$EXAMPLES/$name" "$T/$name"; cd "$T/$name" || exit 1
  check "check accepts the example $name" rl 0 check
done
cd "$T/io-cat" && check "io-cat builds" rl 0 build
check "io-cat copies its input" [ "$(echo hello | ./.rattle-litewait/io_cat)" = hello ]

# ---- How a program can end ----
project "ends well, or not"   # a folder with spaces and a comma
cat > src/main.rt <<'RT'
#![dialect(Rust)]
fn main() -> u8 {
    let mut arguments = std::env::args();
    let _ = arguments.next();
    match arguments.next() {
        Some(_) => { let empty: Vec<u8> = Vec::new(); empty[3] }
        None => 7,
    }
}
RT
check "run gives the program's status" rl 7 run
check "run-native gives the program's status" rl 7 run-native
check "a panic exits with 132" rl 132 run-native x
check "run-native says that it panicked" err_has "panicked (SIGILL, exit 132)"
check "run-native --release takes arguments after --" rl 132 run-native --release -- --release
check "build says UNPROVED" rl 0 build
check "  on the line that names the executable" err_has "(UNPROVED: no proof was checked"

project panics
printf '#![dialect(Rust)]\nfn main() -> u8 { let none: Vec<u8> = Vec::new(); none[0] }\n' > src/main.rt
check "run reports a panic, with 132" rl 132 run
project overflow   # plain Rattle, where an overflow is undefined behaviour that a proof has to rule out
printf 'fn add(a: u8, b: u8) -> u8 { a + b }\nfn main() -> u8 { add(200, 100) }\n' > src/main.rt
check "run finds undefined behaviour, with 70" rl 70 run
check "run names it plainly" err_has "UNDEFINED BEHAVIOUR: Overflow"
project spins
printf '#![dialect(Rust)]\nfn main() -> u8 { let mut n = 0u64; while n < 1000000 { n += 1; } 0 }\n' > src/main.rt
check "run with too few steps gives 71" rl 71 run --max-steps 1000
check "run says that it didn't finish" err_has "couldn't finish"
project broken
printf '#![dialect(Rust)]\nfn main() -> u8 { let x: u8 = "text"; x }\n' > src/main.rt
mkdir -p .rattle-litewait; printf '#!/bin/sh\necho stale\n' > .rattle-litewait/broken; chmod +x .rattle-litewait/broken
check "check fails on a type error" rl 1 check
check "build fails on a type error" rl 1 build
check "  and leaves no old executable" [ ! -e .rattle-litewait/broken ]
check "run-native fails too, and runs nothing" rl 1 run-native
check "test fails on a type error, and doesn't call it 'no tests'" rl 1 test
check "  with the reason" err_has "didn't run"

# ---- Projects with several crates ----
project "shop, ltd"
"$RL" new --lib crates/prices >/dev/null; "$RL" new --lib crates/totals >/dev/null
cat > crates/prices/src/lib.rt <<'RT'
#![dialect(Rust)]
#[derive(Clone, Copy)]
pub struct Price { pub cents: u32 }
impl Price { pub fn of(cents: u32) -> Price { Price { cents } } }
#[test]
fn keeps_its_cents() { assert_eq!(Price::of(5).cents, 5); }
RT
cat > crates/totals/src/lib.rt <<'RT'
#![dialect(Rust)]
use prices::Price;
pub fn total(prices: &[Price]) -> u32 {
    let mut sum = 0;
    for price in prices { sum += price.cents; }
    sum
}
pub fn largest<T: Copy, F: Fn(T) -> u32>(all: &[T], size: F) -> u32 {
    let mut most = 0;
    for it in all { let next = size(*it); if next > most { most = next; } }
    most
}
#[cfg(test)]
mod tests {
    use super::total;
    use prices::Price;
    #[test]
    fn adds_them_up() { assert_eq!(total(&[Price::of(1), Price::of(2)]), 3); }
}
RT
echo 'deps prices' > crates/totals/rattle-litewait.conf
printf '# the shop\nname shop\ndeps totals\ndeps prices\n' > rattle-litewait.conf
cat > src/main.rt <<'RT'
#![dialect(Rust)]
use prices::Price;
fn main() -> u8 {
    let all = [Price::of(10), Price::of(30), Price::of(2)];
    println!("total {}, largest {}", totals::total(&all), totals::largest(&all, |it: Price| it.cents));
    0
}
#[test]
fn has_totals() { assert_eq!(totals::total(&[Price::of(4)]), 4); }
RT
line="total 42, largest 30"
check "check of three crates" rl 0 check
check "  names them" out_has "(prices totals)"
check "run of three crates" rl 0 run
check "  prints the total" out_has "$line"
check "run-native of three crates" rl 0 run-native
check "  prints the total" out_has "$line"
check "run-native --release of three crates" rl 0 run-native --release
check "  prints the total" out_has "$line"
check "expand works" rl 0 expand
check "test --all tests every crate" rl 0 test --all
check "  the library's" out_has "ok      prices::keeps_its_cents"
check "  the one above it" out_has "ok      totals::tests::adds_them_up"
check "  the program's" out_has "ok      shop::has_totals"
check "test --crate tests one" rl 0 test --crate totals
check "  and only it" not out_has prices::
cd crates/totals && check "a crate in crates/ finds the one beside it" rl 0 test
cd ../..
sed -i 's/sum += price.cents/sum += "x"/' crates/totals/src/lib.rt
check "an error in a crate below fails the check" rl 1 check
check "  and the message has its file" err_has "crates/totals/src/lib.rt"
check "  and fails the build" rl 1 build

# ---- Tests ----
cd "$T" && "$RL" new --lib plain_lib >/dev/null && cd plain_lib || exit 1
check "check of a library" rl 0 check
check "the test that new --lib writes passes" rl 0 test
check "a library has nothing to build" rl 1 build
check "a library has nothing to run" rl 1 run
project suite
rm -rf src; mkdir src
cat > src/lib.rt <<'RT'
#![dialect(Rust)]
#[test]
fn returns() { println!("quiet when it passes"); }
#[test]
fn fails() { println!("a clue"); assert_eq!(1 + 1, 3, "arithmetic"); }
#[test]
fn gives_an_error() -> Result<(), u8> { Err(1) }
#[test]
#[should_panic(expected = "too big")]
fn panics_as_expected() { panic!("it is too big"); }
#[test]
#[should_panic(expected = "too big")]
fn panics_otherwise() { panic!("it is small"); }
#[test]
#[should_panic]
fn should_have_panicked() {}
#[test]
#[ignore]
fn slow() {}
#[test]
fn never_ends() { loop {} }
#[test]
#[allow(unconditional_recursion)]
fn recurses() { fn down(n: u64) -> u64 { down(n + 1) + 1 } let _ = down(0); }
RT
check "a failing suite exits with 1" rl 1 test --timeout 2
check "  a passing test" out_has "ok      suite::returns"
check "  shows no output for it" not out_has "quiet when it passes"
check "  a failed assertion" out_has "FAILED  suite::fails: panicked"
check "  shows what it printed" out_has "| a clue"
check "  shows its message" out_has "arithmetic"
check "  an Err" out_has "FAILED  suite::gives_an_error: returned an error"
check "  an expected panic" out_has "ok      suite::panics_as_expected"
check "  another panic than expected" out_has "FAILED  suite::panics_otherwise: panicked without the expected message"
check "  a panic that didn't come" out_has "FAILED  suite::should_have_panicked: didn't panic"
check "  an ignored test is reported" out_has "ignored suite::slow"
check "  a timeout" out_has "FAILED  suite::never_ends: timed out"
check "  a stack overflow" out_has "FAILED  suite::recurses: ran out of stack or memory"
check "  the totals" out_has "2 passed, 6 failed, 1 ignored"
check "  UNPROVED" err_has "UNPROVED"
check "a filter runs only what it names" rl 0 test returns
check "  and says how many it left out" out_has "1 passed, 0 failed, 8 filtered out"
check "a filter that matches nothing fails" rl 1 test nothing_like_this
check "only ignored tests is no pass" rl 1 test slow
check "test --list lists them" rl 0 test --list
check "  with what they expect" out_has "suite::slow  (ignored)"
cd "$T/spins" && check "a crate with no tests fails, and says so" rl 1 test
check "  plainly" out_has "has no #[test] functions"

# ---- C code ----
if [ -f "$LITE/libexec/foreign.sh" ] && command -v gcc >/dev/null; then
  project calls_c
  mkdir c
  printf 'int twice(int n) { return 2 * n; }\n' > c/twice.c
  cat > src/main.rt <<'RT'
#![dialect(Rust)]
unsafe extern "C" { safe fn twice(n: i32) -> i32; }
fn main() -> u8 { println!("twice 21 is {}", twice(21)); 0 }
#[test]
fn doubles() { assert_eq!(twice(4), 8); }
RT
  check "a program that calls C" rl 0 run-native
  check "  gets the right answer" out_has "twice 21 is 42"
  check "a program that calls C, with --release" rl 0 run-native --release
  check "  gets the right answer" out_has "twice 21 is 42"
  check "a test that calls C" rl 0 test
  check "the interpreter says that it can't run C" rl 1 run
  rm -r c
  check "without c/ the build fails" rl 1 build
  check "  with a hint" err_has "put the C code in c/"
else
  echo "skip C code: no libexec/foreign.sh, or no gcc"
fi

# ---- Upstream's own tests ----
if [ -n "$UPSTREAM" ]; then
  R=$UPSTREAM/rattle
  [ -d "$R/tests/runner" ] || { echo "no rattle/tests/runner in $UPSTREAM" >&2; exit 2; }
  mkdir "$T/up" && cd "$T/up" || exit 1
  for name in stack headers halves members exit_level beside_main checked endings; do
    mkdir $name; cp -R "$R/tests/runner/$name/src" $name/
  done
  echo 'deps os access' > exit_level/rattle-litewait.conf
  mkdir checked/crates; cp -R halves checked/crates/; echo 'test-deps halves' > checked/rattle-litewait.conf
  for name in halves members exit_level beside_main checked; do
    cd "$T/up/$name" && check "upstream's tests/runner/$name" rl 0 test
  done
  cd "$T/up/stack" && check "upstream's tests/runner/stack" rl 0 test
  check "  with upstream's exact report" cmp -s "$T/out" "$R/tests/runner/stack/report.txt"
  cd "$T/up/headers" && check "upstream's tests/runner/headers, with io clauses" rl 0 test
  check "  says that nothing checked those" err_has "none was checked here"
  cd "$T/up/endings" && check "upstream's tests/runner/endings, which fails" rl 1 test --timeout 2
  check "  with upstream's report" cmp -s <(sed 's/ran out of stack or memory/ran out of room/; s/timed out after .*/timed out/' "$T/out") \
    "$R/tests/runner/endings/report.txt"

  mkdir -p "$T/up/separate/crates" && cd "$T/up/separate" || exit 1
  cp -R "$R/tests/programs/separate/c/src" .
  for name in a b; do mkdir crates/$name; cp -R "$R/tests/programs/separate/$name/src" crates/$name/; done
  echo 'no-std' > crates/a/rattle-litewait.conf
  printf 'no-std\ndeps a\n' > crates/b/rattle-litewait.conf
  printf 'name c\ndeps b\n' > rattle-litewait.conf
  check "upstream's three crates in tests/programs/separate return 42 in the interpreter" rl 42 run
  check "  and natively" rl 42 run-native
  check "  and with --release" rl 42 run-native --release
else
  echo "skip upstream's tests: give its folder as the second argument"
fi

# ---- Proofs ----
if [ -d "$RATTLE_LITEWAIT_HOME/proofs" ]; then
  # Its proofs call the crate `a`, and need only core's.
  cd "$T/contracts-max" || exit 1
  printf 'name a\nno-std\n' > rattle-litewait.conf
  check "verify proves the library contracts-max" rl 0 verify
  check "  and says PROVED" out_has "PROVED library a"
  sed -i 's/if x < y { y } else { x }/if x < y { x } else { y }/' src/lib.rt
  check "verify refuses it once max returns the smaller number" rl 1 verify
  check "  with Rattle's reason" err_has "the goal does not follow"
  check "  and says NOT VERIFIED" err_has "NOT VERIFIED"
  check "  and never PROVED" not out_has "PROVED"

  cd "$T" && rl 0 new --lib allocates && cd allocates || exit 1
  printf '\nuse std::alloc::Heap;\n#[global_allocator]\nstatic HEAP: Heap = Heap;\n' >> src/lib.rt
  check "verify takes a library that brings its own allocator" rl 0 verify
  check "  and says PROVED" out_has "PROVED library allocates"

  # A proof file saved by a Windows editor. Rattle's proof checker refuses CRLF.
  project windows; mkdir proofs
  printf 'pub fn average(left: u8, right: u8) -> u8\r\n    ensures { result ≡ (left + right) / 2 }\r\n{\r\n    ((left as u16 + right as u16) / 2) as u8\r\n}\r\n' > src/lib.rt
  printf 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\r\n' > proofs/Lib.antt
  check "verify refuses a proof file with Windows line endings" rl 1 verify
  check "  and says how to fix it" err_has "has Windows line endings"
  eval "$(grep '^  find ' "$T/err")"
  check "  and its command does fix it" rl 0 verify

  # An `extern` block's claims about C are taken on trust, so a library that has one must not count as proved.
  for how in plain macro; do
    cd "$T" && rl 0 new --lib "liar_$how" && cd "liar_$how" || exit 1
    if [ $how = plain ]; then
      printf 'unsafe extern "C" {\n    safe fn geteuid() -> u32\n        ensures { result ≡ 5 };\n}\n' > src/lib.rt
    else
      printf 'macro_rules! declare { ($word:tt) => { unsafe $word "C" { safe fn geteuid() -> u32 ensures { result ≡ 5 }; } }; }\ndeclare!(extern);\n' > src/lib.rt
    fi
    printf '\npub fn five() -> u32\n    ensures { result ≡ 5 }\n{\n    geteuid()\n}\n' >> src/lib.rt
    mkdir -p proofs; echo 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic' > proofs/Lib.antt
    check "verify refuses a library with a false claim about C ($how)" rl 1 verify
    check "  because a whole program with it gets no verdict" err_has "not a whole program that has it"
    check "  and never says PROVED" not out_has "PROVED"
  done

  project five
  mkdir proofs
  echo no-std > rattle-litewait.conf
  printf '#![total]\nfn main() -> u8\n    ensures { result ≡ 5 }\n{ 5 }\n' > src/main.rt
  echo 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic' > proofs/Lib.antt
  check "verify gives a verdict on a program without std" rl 0 verify
  check "  and says VERIFIED" out_has "VERIFIED .rattle-litewait/five.verified"
  check "  with no axioms" out_has "Axioms: none"
  ./.rattle-litewait/five.verified; check "  whose executable returns 5" [ $? = 5 ]
  sed -i 's/{ 5 }/{ 6 }/' src/main.rt
  check "verify refuses the program if it returns 6" rl 1 verify
  check "  and leaves no executable" [ ! -e .rattle-litewait/five.verified ]

  cd "$T/hello" && check "verify gives hello a verdict" rl 0 verify
  check "  and says VERIFIED" out_has "VERIFIED .rattle-litewait/hello.verified"
  check "  whose executable prints hello" cmp -s <(./.rattle-litewait/hello.verified) expected-output.txt
  if [ -n "$UPSTREAM" ]; then
    cd "$T/up/separate" || exit 1
    cp -R "$R"/tests/programs/separate/c/{specs,proofs} .
    for name in a b; do cp -R "$R/tests/programs/separate/$name/"{specs,proofs} crates/$name/; done
    check "verify gives upstream's three crates a verdict" rl 0 verify
    ./.rattle-litewait/c.verified; check "  whose executable returns 42" [ $? = 42 ]
  fi
else
  cd "$T/hello" && check "verify fails without proofs in the bundle" rl 1 verify
  check "  and says why" err_has "this bundle has no proofs"
fi

echo "$pass passed, $fail failed"
[ $fail = 0 ]
