#!/usr/bin/env bash
# Tests bin/rattle-litewait end to end against a stand-in compiler (tests/stand-in/) that records its arguments.
# It checks the commands the wrapper builds, the files it reads and writes, and that `doctor` tells a working
# compiler from a fake one. It does not test Rattle itself.
set -euo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
pass=0
check() { if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else echo "FAIL $1"; exit 1; fi; }

# A bundle with the stand-in compiler.
make_bundle() {
  local home=$1
  mkdir -p "$home/bin" "$home/lib/mir"
  cp "$LITE/bin/rattle-litewait" "$home/bin/"
  cp -R "$LITE/libexec" "$home/libexec"
  bash "$LITE/tests/stand-in/make-stand-in.sh" "$home/bin/rattle"
  for c in core os access heap global alloc std; do
    for x in rti rtc rts rtg rtb; do echo "$c" > "$home/lib/$c.$x"; done
    echo m > "$home/lib/mir/$c.rtm"
  done
  printf 'core\nos\naccess\nheap\nglobal\nalloc\nstd\n@program\n' > "$home/lib/mir/ORDER"
  (cd "$home" && find . -type f ! -name SHA256SUMS -printf '%P\n' | sort | xargs sha256sum > SHA256SUMS)
}
make_bundle "$T/home"
RL="$T/home/bin/rattle-litewait"
cd "$T" && RL_REL=./home/bin/rattle-litewait
export RL_MEMORY_MAX=off STANDIN_LOG=$T/argv.log

cd "$T"
"$RL" new My-App >/dev/null
check "new makes src/main.rt" '[ -f My-App/src/main.rt ]'
cd My-App
"$RL" check >/dev/null
check "check runs rattle mir with the library interfaces" \
  'grep -q "^mir --threads 2 --crate-name my_app --output .rattle-litewait/my_app.rtm --interface $T/home/lib/core.rti --codegen-interface $T/home/lib/core.rtc" "$T/argv.log"'
# shellcheck disable=SC2034  # read inside check's eval
run_output=$("$RL" run 2>&1)
check "run interprets library MIR in recorded order, program last" \
  'grep -q "interpret --crate-name my_app --output .rattle-litewait/my_app.outcome $T/home/lib/mir/core.rtm .* $T/home/lib/mir/std.rtm .rattle-litewait/my_app.rtm$" "$T/argv.log"'
check "run prints the output and how it ended" '[[ "$run_output" == *hello*"ended: returned 0"* ]]'
"$RL" build 2>/dev/null
check "build matches upstream's unproved command" \
  'grep -q "^build --unproved --threads 2 --crate-name my_app --output .rattle-litewait/my_app --library-crates core,os,access,heap,global,alloc,std core=$T/home/lib/core.rti .* std=$T/home/lib/std.rti my_app=src/main.rt,core,std$" "$T/argv.log"'
check "build writes the executable" '[ "$(./.rattle-litewait/my_app)" = hello ]'
RL_THREADS=1 "$RL" build 2>/dev/null
check "RL_THREADS lowers the thread count" 'tail -1 "$T/argv.log" | grep -q -- "--threads 1 "'
check "run-native runs the program" '[ "$("$RL" run-native 2>/dev/null)" = hello ]'
printf 'not rattle\n' > src/main.rt
check "check fails when the compiler rejects the source" '! "$RL" check >/dev/null 2>&1'
cd "$T"
check "check outside a project fails clearly" '! "$RL" check 2>/dev/null'
check "unknown command fails" '! "$RL" frobnicate 2>/dev/null'

# doctor: a working compiler passes; fake ones fail. Started by a relative path, as people often do.
# shellcheck disable=SC2034
doctor_good=$(cd "$T" && "$RL_REL" doctor 2>&1 || true)
check "doctor passes a compiler that follows its source" \
  '[[ "$doctor_good" == *"printed what its source says"* && "$doctor_good" == *"rejects text that isn'"'"'t Rattle"* ]]'
make_bundle "$T/script-fake"
printf '#!/bin/sh\nexit 0\n' > "$T/script-fake/bin/rattle"
# shellcheck disable=SC2034
doctor_script=$("$T/script-fake/bin/rattle-litewait" doctor 2>&1 || true)
check "doctor fails a compiler that is a script" '[[ "$doctor_script" == *"not a Linux executable"* ]]'
make_bundle "$T/echo-fake"
rm "$T/echo-fake/SHA256SUMS"   # so the checksum check doesn't stop doctor before the compiler checks
cat > "$T/echo-fake.c" <<'C'
#include <stdio.h>
#include <string.h>
/* A fake that "builds" every program into one that prints hello, whatever its source says. */
int main(int argc, char **argv) {
    for (int i = 1; i + 1 < argc; i++)
        if (!strcmp(argv[i], "--output") && !strcmp(argv[1], "build")) {
            FILE *f = fopen(argv[i + 1], "w"); fputs("#!/bin/sh\necho hello\n", f); fclose(f);
            char cmd[4096]; snprintf(cmd, sizeof cmd, "chmod +x '%s'", argv[i + 1]); return system(cmd) != 0;
        }
    return 0;
}
C
gcc -w -o "$T/echo-fake/bin/rattle" "$T/echo-fake.c" -include stdlib.h
# shellcheck disable=SC2034
doctor_fake=$(STANDIN_LOG='' "$T/echo-fake/bin/rattle-litewait" doctor 2>&1 || true)
check "doctor fails a compiler whose programs ignore their source" '[[ "$doctor_fake" == *"printed the wrong thing"* ]]'
check "doctor fails a compiler that accepts anything" '[[ "$doctor_fake" == *"accepted text that isn"* ]]'

# ---- How it is started, and the command line ----
export STANDIN_LOG=$T/argv.log
status() { local code=0; "$@" >"$T/out" 2>"$T/err" </dev/null || code=$?; echo "$code"; }
log_has() { grep -qF -- "$1" "$T/argv.log"; }
cd "$T" && ln -s home/bin/rattle-litewait link && mkdir "a folder, with spaces" && cp -R My-App "a folder, with spaces/My App"
cp -R home "a folder, with spaces/home"
cat > My-App/src/main.rt <<'RT'
fn main() { let text = "hello\n"; }
RT
cp My-App/src/main.rt "a folder, with spaces/My App/src/main.rt"
check "it starts by a symbolic link" '(cd My-App && [ "$("$T/link" run-native 2>/dev/null)" = hello ])'
check "it starts by a relative path" '(cd My-App && [ "$(../home/bin/rattle-litewait run-native 2>/dev/null)" = hello ])'
cd "a folder, with spaces/My App"
check "a bundle and a project with spaces and a comma build" '[ "$("$T/a folder, with spaces/home/bin/rattle-litewait" run-native 2>/dev/null)" = hello ]'
cp "$T/a folder, with spaces/home/bin/rattle" "$T/a folder, with spaces/home/bin/rattle.bak"
check "  and run" '[ "$("$T/a folder, with spaces/home/bin/rattle-litewait" run 2>/dev/null)" = hello ]'
check "  and no comma gets into a crate's word" '! grep "^build" "$T/argv.log" | tail -1 | grep -q "core=[^ ]*folder, "'
cd "$T"
check "--version works" '[ "$(status "$RL" --version)" = 0 ] && grep -q "^rattle-litewait [0-9]" "$T/out"'
check "help works" '[ "$(status "$RL" help)" = 0 ] && grep -q "test \[FILTER\]" "$T/out"'
for c in doctor new check run build run-native test verify watch expand; do
  check "help $c and $c --help agree" '[ "$(status "$RL" $c --help)" = 0 ] && grep -q "^usage: rattle-litewait $c" "$T/out" && "$RL" help $c | cmp -s - "$T/out"'
done
for c in config settings exit-codes; do check "help $c works" '[ "$(status "$RL" help $c)" = 0 ]'; done
check "a wrong command exits with 2" '[ "$(status "$RL" frobnicate)" = 2 ]'
cd My-App
check "a wrong option exits with 2" '[ "$(status "$RL" build --relase)" = 2 ]'
check "output that isn't a terminal has no colour" '"$RL" build >"$T/out" 2>&1; ! grep -q "$(printf "\033")" "$T/out"'
if command -v script >/dev/null; then
  check "a terminal gets colours" 'TERM=xterm script -qec "\"$RL\" build" /dev/null </dev/null | grep -q "$(printf "\033")"'
  check "NO_COLOR turns them off" '! NO_COLOR=1 TERM=xterm script -qec "\"$RL\" build" /dev/null </dev/null | grep -q "$(printf "\033")"'
fi
check "a bad RL_THREADS exits with 2" '[ "$(RL_THREADS=many status "$RL" build)" = 2 ]'

# ---- Release builds, and how a program ends ----
check "build --release passes -O3" '"$RL" build --release 2>/dev/null && tail -1 "$T/argv.log" | grep -q "^build --unproved .* -O3 my_app=src/main.rt,core,std$"'
check "every build says UNPROVED" '"$RL" build 2>&1 | grep -q "UNPROVED"'
end() { STANDIN_OUTCOME=$1 status "$RL" run; }
check "run gives the program's status" '[ "$(end "returned 3")" = 3 ] && [ "$(end "exited with status 9")" = 9 ]'
check "run gives 132 for a panic" '[ "$(end "aborted: UserAbort")" = 132 ]'
check "run gives 133 for a stack overflow" '[ "$(end "aborted: StackOverflow")" = 133 ]'
check "run gives 70 for undefined behaviour, and says so" '[ "$(end "faulted: Overflow")" = 70 ] && grep -q "UNDEFINED BEHAVIOUR: Overflow" "$T/err"'
check "run gives 71 for a run that didn't finish" '[ "$(end "ran out of steps")" = 71 ] && grep -q "couldn.t finish" "$T/err"'
check "run gives 71 for an outcome that it doesn't know" '[ "$(end "something new")" = 71 ]'
check "run passes --max-steps" '[ "$(status "$RL" run --max-steps 5)" = 0 ] && log_has "--max-interpreted-steps 5"'
check "run refuses arguments" '[ "$(status "$RL" run one)" = 2 ]'

# ---- Projects with several crates ----
cd "$T" && mkdir -p shop/src shop/crates/prices/src && cd shop
"$RL" new --lib crates/totals >/dev/null
echo 'fn main() { let text = "sold\n"; }' > src/main.rt
echo 'fn price() {}' > crates/prices/src/lib.rt
printf '# settings\r\n\n  deps   totals alloc\n' > rattle-litewait.conf
echo 'deps prices' > crates/totals/rattle-litewait.conf
check "a project with crates checks" '[ "$(status "$RL" check)" = 0 ]'
check "  each crate after those that it uses" \
  '[ "$(grep -E "^(interface|mir) " "$T/argv.log" | tail -5 | sed -E "s/ .*--crate-name ([a-z]*) .*/ \1/" | tr "\n" ,)" = "interface prices,mir prices,interface totals,mir totals,mir shop," ]'
check "  with the crates that it names" 'tail -1 "$T/argv.log" | grep -q -- "--interface .rattle-litewait/crates.d/totals.rti --codegen-interface .rattle-litewait/crates.d/totals.rtc --interface $T/home/lib/alloc.rti"'
check "  and not those below them" '! tail -1 "$T/argv.log" | grep -q "prices"'
check "a project with crates runs" '[ "$("$RL" run 2>/dev/null)" = sold ]'
check "  with their MIR before the program's" 'tail -1 "$T/argv.log" | grep -q "std.rtm .rattle-litewait/crates.d/prices.rtm .rattle-litewait/crates.d/totals.rtm .rattle-litewait/shop.rtm$"'
check "a project with crates builds" '[ "$(status "$RL" build)" = 0 ]'
check "  in upstream's form" 'tail -1 "$T/argv.log" | grep -q " prices=crates/prices/src/lib.rt,core,std totals=crates/totals/src/lib.rt,core,std,prices shop=src/main.rt,core,std,totals,alloc$"'
conf() { printf "$1" > rattle-litewait.conf; [ "$(status "$RL" check)" = "$2" ] && grep -q -- "$3" "$T/err"; }
check "conf: an unknown setting" 'conf "deps totals\nbuild rm\n" 2 "rattle-litewait.conf line 2: unknown setting"'
check "conf: nothing in it is run" 'conf "deps \$(touch\${IFS}hacked)\n" 2 "isn.t a crate name" && [ ! -e hacked ]'
check "conf: a crate that isn't there" 'conf "deps nowhere\n" 1 "there is no folder crates/nowhere"'
check "conf: a setting with no value" 'conf "deps\n" 2 "needs at least one value"'
check "conf: std and no-std" 'conf "no-std\ndeps std\n" 2 "says both"'
echo 'deps totals' > crates/prices/rattle-litewait.conf
check "crates that need each other are refused" 'conf "deps totals\n" 1 "depend on each other"'
rm crates/prices/rattle-litewait.conf
check "conf: name" 'printf "name till\ndeps totals\n" > rattle-litewait.conf && [ "$(status "$RL" build)" = 0 ] && [ -x .rattle-litewait/till ]'
check "a crate can't be called core" 'conf "name core\n" 1 "can.t be called .core."'
cd "$T"
check "new --lib refuses a bad crate name" '[ "$(status "$RL" new --lib shop/crates/my-lib)" = 2 ]'
cd shop/crates/totals
check "a library checks" '[ "$(status "$RL" check)" = 0 ]'
check "a library doesn't build" '[ "$(status "$RL" build)" = 1 ] && grep -q "this is a library" "$T/err"'

# ---- Tests ----
cd "$T" && mkdir -p suite/src && cd suite
printf '#[test]\nfn good_one() {}\n#[test]\nfn good_two() {}\n#[test]\n#[ignore]\nfn bad_ignored() {}\n#[should_panic]\n#[test]\nfn bad_expected() {}\n' > src/lib.rt
: > "$T/argv.log"
check "test passes" '[ "$(status "$RL" test)" = 0 ]'
check "  and reports each test" '[ "$(cat "$T/out")" = "ok      suite::good_one
ok      suite::good_two
ignored suite::bad_ignored
ok      suite::bad_expected
3 passed, 0 failed, 1 ignored" ]'
check "  and says UNPROVED" 'grep -q UNPROVED "$T/err"'
check "  compiles the crate with --tests" '[ "$(grep -cE "^(interface|bodies|object) .*--crate-name suite .*--tests" "$T/argv.log")" = 2 ]'
check "  gives the harness the crate" 'grep -qE "^bodies .*--crate-name suite_harness .*--interface .rattle-litewait/test.d/suite/suite.rti .*/harness/plain.rt$" "$T/argv.log"'
check "  asks whether there are io tests" 'log_has "--if-io-tests .rattle-litewait/test.d/suite/suite.rti"'
check "  links the crate before the harness" 'grep "^link" "$T/argv.log" | grep -q "std.rts .rattle-litewait/test.d/suite/suite.rts .rattle-litewait/test.d/suite/plain.harness.rts$"'
printf '#[test]\nfn bad_one() {}\n' >> src/lib.rt
check "a failing test exits with 1" '[ "$(status "$RL" test)" = 1 ] && grep -q "^FAILED  suite::bad_one: panicked$" "$T/out"'
check "  and shows its errors" 'grep -q "| panicked: a message" "$T/out"'
check "a filter leaves it out" '[ "$(status "$RL" test good)" = 0 ] && grep -q "2 passed, 0 failed, 3 filtered out" "$T/out"'
check "a filter with no match exits with 1" '[ "$(status "$RL" test zzz)" = 1 ]'
check "test --list runs nothing" '[ "$(status "$RL" test --list)" = 0 ] && [ "$(wc -l < "$T/out")" = 5 ]'
printf 'fn no_tests() {}\n' > src/lib.rt
check "a crate with no tests exits with 1" '[ "$(status "$RL" test)" = 1 ] && grep -q "has no #\[test\] functions" "$T/out"'
cd "$T/shop" && printf 'deps totals\n' > rattle-litewait.conf
printf '#[test]\nfn good_price() {}\n' > crates/prices/src/lib.rt
printf '#[test]\nfn good_total() {}\n' > crates/totals/src/lib.rt
check "test --crate tests a local crate" '[ "$(status "$RL" test --crate totals)" = 0 ] && grep -q "ok      totals::good_total" "$T/out"'
check "  and gives the harness the exports below it" 'grep "^object" "$T/argv.log" | tail -1 | grep -q "crates.d/prices.rtg .rattle-litewait/test.d/totals/totals.rtg$"'
check "test --all tests them all" '[ "$(status "$RL" test --all)" = 0 ] && grep -q prices::good_price "$T/out" && grep -q "shop has no" "$T/out"'
check "tests of the standard library are refused" '[ "$(status "$RL" test --crate alloc)" = 1 ]'

# ---- C code ----
mkdir c && echo 'int one(void) { return 1; }' > c/one.c
mv "$T/home/libexec/foreign.sh" "$T/foreign.sh" 2>/dev/null || true
check "C code without foreign.sh fails, and says why" '[ "$(status "$RL" build)" = 1 ] && grep -q "foreign.sh, which links it, is missing" "$T/err"'
cat > "$T/home/libexec/foreign.sh" <<'SH'
foreign_image() { echo "$RATTLE $FOREIGN_CRATE $*" >> "$STANDIN_LOG"; echo image > "$1"; }
SH
check "C code builds step by step" '[ "$(status "$RL" build)" = 0 ] && [ "$(./.rattle-litewait/shop)" = sold ]'
# shellcheck disable=SC2034  # read inside check's eval
objects=".rattle-litewait/crates.d/prices.rts .rattle-litewait/crates.d/totals.rts .rattle-litewait/crates.d/shop.rts"
check "  foreign_image gets the objects" 'grep -q "^$T/home/bin/rattle shop .rattle-litewait/crates.d/shop.image .rattle-litewait/foreign.d -- $T/home/lib/core.rts .* $objects$" "$T/argv.log"'
check "  the link gets them too, with the image" 'tail -1 "$T/argv.log" | grep -q "^link .*--unproved --crate-name shop .*--image .rattle-litewait/crates.d/shop.image $T/home/lib/core.rts .* $objects$"'
check "  with --release they are one object" '[ "$(status "$RL" build --release)" = 0 ] && grep "^object" "$T/argv.log" | tail -1 | grep -q -- "crates.d/shop.rtb $T/home/lib/core.rtb .*crates.d/totals.rtb -O3 --whole-program$"'
check "the interpreter refuses C code" '[ "$(status "$RL" run)" = 1 ]'
check "verify refuses C code" '[ "$(status "$RL" verify)" = 1 ]'
rm -r c

# ---- Proofs ----
check "verify without proofs fails, and says why" '[ "$(status "$RL" verify)" = 1 ] && grep -q "this bundle has no proofs" "$T/err"'
P=$T/home/proofs
mkdir -p "$P/checked_logic" "$P/checked_linux_logic" "$P/lib" "$P/logic-src/std" "$P/logic-src/Linux"
check "verify with half of the proofs fails" '[ "$(status "$RL" verify)" = 1 ] && grep -q "proofs are incomplete" "$T/err"'
echo 'std 00 Lib.antt' > "$P/logic.hashes"; cp "$P/logic.hashes" "$P/linux.hashes"
echo 'std=logic-src/std' > "$P/logic.words"
printf -- '--logic\nstd=logic-src/std\n--logic\nLinux=logic-src/Linux\n' > "$P/linux.words"   # as the build machine writes them
for c in core os access global alloc heap std; do for x in contracts contracts.below contracts.layouts contracts.records theorem; do echo x > "$P/lib/$c.$x"; done; done
printf 'fn a() {}\n' > crates/prices/src/lib.rt
mkdir -p crates/prices/{specs,proofs/Impls,lemmas} proofs specs
echo ok | tee crates/prices/specs/Lib.antt crates/prices/lemmas/Sums.antt crates/prices/proofs/{Lib,Impls,Impls/More}.antt proofs/Lib.antt specs/Lib.antt >/dev/null
echo 'no-std' > crates/prices/rattle-litewait.conf
echo 'type-depth 4' >> crates/prices/rattle-litewait.conf
: > "$T/argv.log"
check "verify gives a verdict" '[ "$(status "$RL" verify)" = 0 ]'
check "  says VERIFIED, and that there are no axioms" 'grep -q "^VERIFIED .rattle-litewait/shop.verified$" "$T/out" && grep -q "^Axioms: none$" "$T/out"'
check "  writes the executable" '[ "$(./.rattle-litewait/shop.verified)" = proved ]'
check "  runs upstream's steps in order" \
  '[ "$(grep -E "^(contracts|theorem|typing|verdict)" "$T/argv.log" | sed -E "s/ .*--crate-name ([a-z]*) .*/ \1/" | tr "\n" ,)" = "contracts prices,theorem prices,typing prices,contracts totals,theorem totals,typing totals,theorem shop,verdict shop," ]'
# shellcheck disable=SC2034  # read inside check's eval
common="--logic-hashes $P/logic.hashes --logic std=$P/logic-src/std --checked-logic $P/checked_logic"
line() { grep "^$1 .*--crate-name $2 " "$T/argv.log"; }
check "  contracts gets the specs, the lemmas and the impls' proofs" 'line contracts prices | grep -qF -- "$common --library-crates core --max-type-depth 4 --interface $T/home/lib/core.rti --codegen-interface $T/home/lib/core.rtc --contracts $P/lib/core.contracts --antt Lib.antt=crates/prices/specs/Lib.antt --antt Lemmas/Sums.antt=crates/prices/lemmas/Sums.antt --antt ../proofs/Impls.antt=crates/prices/proofs/Impls.antt --antt ../proofs/Impls/More.antt=crates/prices/proofs/Impls/More.antt --untracked crates/prices/src/lib.rt"'
check "  theorem gets its own contracts and proofs" 'line theorem prices | grep -qF -- "--contracts .rattle-litewait/proof.d/prices.contracts --antt Impls.antt=crates/prices/proofs/Impls.antt --antt Impls/More.antt=crates/prices/proofs/Impls/More.antt --antt Lib.antt=crates/prices/proofs/Lib.antt --untracked"'
check "  a crate above gets the library's contracts, and a direct crate's" 'line contracts totals | grep -qF -- "--contracts $P/lib/std.contracts --contracts .rattle-litewait/proof.d/prices.contracts --untracked"'
check "  the program gets no contracts of a crate that it doesn't name" '! line theorem shop | grep -q prices.contracts'
check "  the program's specs go as --spec" 'line theorem shop | grep -qF -- "--antt Lib.antt=./proofs/Lib.antt --spec Lib.antt=./specs/Lib.antt --untracked src/main.rt"'
check "  typing gets the contracts of every crate below" 'line typing totals | grep -qF -- "--contracts .rattle-litewait/proof.d/prices.contracts --contracts .rattle-litewait/proof.d/totals.contracts .rattle-litewait/proof.d/totals.untyped"'
check "  the verdict gets the Linux logic, and all theorems in order" 'line verdict shop | grep -qF -- "--logic-hashes $P/linux.hashes --logic std=$P/logic-src/std --logic Linux=$P/logic-src/Linux --checked-logic $P/checked_linux_logic $P/lib/core.theorem $P/lib/os.theorem $P/lib/access.theorem $P/lib/global.theorem $P/lib/alloc.theorem $P/lib/heap.theorem $P/lib/std.theorem .rattle-litewait/proof.d/prices.theorem .rattle-litewait/proof.d/totals.theorem .rattle-litewait/proof.d/shop.theorem"'
check "  no cache is left" '[ -z "$(find .rattle-litewait -name "*.cache")" ]'
check "a verdict that fails says NOT VERIFIED, and leaves no executable" \
  '[ "$(STANDIN_NO_VERDICT=1 status "$RL" verify)" = 1 ] && grep -q "NOT VERIFIED" "$T/err" && ! grep -q VERIFIED "$T/out" && [ ! -e .rattle-litewait/shop.verified ]'
echo FALSE > crates/prices/proofs/Lib.antt
check "a proof that fails shows Rattle's message" '[ "$(status "$RL" verify)" = 1 ] && grep -q "this goal isn.t proved" "$T/err" && grep -q "NOT VERIFIED: the theorem step of .prices." "$T/err"'
echo ok > crates/prices/proofs/Lib.antt; touch crates/prices/proofs/notes.txt
check "a file in proofs/ that isn't .antt is refused" '[ "$(status "$RL" verify)" = 1 ] && grep -q "only .antt files" "$T/err"'
rm crates/prices/proofs/notes.txt; echo 'axiom Prim.Axiom.lem' >> crates/prices/rattle-litewait.conf
check "an axiom has to be listed by every crate above" '[ "$(status "$RL" verify)" = 1 ] && grep -q "axiom Prim.Axiom.lem" "$T/err"'
echo 'axiom Prim.Axiom.lem' | tee -a rattle-litewait.conf >> crates/totals/rattle-litewait.conf
check "the axioms are listed" '[ "$(status "$RL" verify)" = 0 ] && grep -q "^  axiom Prim.Axiom.lem$" "$T/out"'
mv "$T/home" "$T/moved"; RL=$T/moved/bin/rattle-litewait
check "a bundle that was moved still verifies" '[ "$(status "$RL" verify)" = 0 ] && tail -1 "$T/argv.log" | grep -qF -- "--logic std=$T/moved/proofs/logic-src/std"'
cd crates/prices
check "verify of a library says PROVED, and not VERIFIED" '[ "$(status "$RL" verify)" = 0 ] && grep -q "^PROVED library prices" "$T/out" && ! grep -q VERIFIED "$T/out"'
echo 'unproved hard-part' >> rattle-litewait.conf
check "unproved modules are named" '[ "$(status "$RL" verify)" = 0 ] && grep -q "^PARTLY PROVED" "$T/out" && grep -q "hard-part" "$T/out"'

echo "$pass checks passed"
