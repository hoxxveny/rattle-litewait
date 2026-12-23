#!/usr/bin/env bash
# test_ci.sh BUNDLE_FILE: runs the GitHub Action's script with a real bundle that has proofs.
set -uo pipefail
bundle=$(realpath "$1") lite=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
pass=0 fail=0
check() { if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else fail=$((fail + 1)); echo "FAIL $1"; fi; }
sum=$(sha256sum "$bundle" | cut -d' ' -f1)
cp -R "$lite/examples/prove-it" "$T/good"
cp -R "$lite/examples/prove-it" "$T/bad"
rm -rf "$T"/*/.rattle-litewait
sed -i 's/x + x }/x + x + 1 }/' "$T/bad/src/main.rt"
cd "$T" || exit 1
run() { : > summary; env HOME="$T/home" GITHUB_STEP_SUMMARY="$T/summary" RL_BUNDLE="$bundle" RL_SHA256="$sum" RL_PROJECTS="$1" RL_COMMANDS="$2" bash "$lite/ci/verify.sh" > out 2>&1; }
mkdir home
check "a project that is proved passes" 'run good "check verify"'
check "  and its summary says so" 'grep -q "✅ \`good\`: verify" summary'
check "a false claim fails the job" '! run $'"'"'good\nbad'"'"' verify'
check "  marks the line" 'grep -q "^::error file=bad/src/main.rt,line=4,col=1::.double. has goals" out'
check "  shows the goal in the summary" 'grep -q "goal returns" summary'
check "  and still proves the other project" 'grep -q "✅ \`good\`: verify" summary'
check "a folder without src/ fails" '! run nothing verify'
check "an unknown command fails" '! run good "verify; id"'
sum=${sum/[0-9]/a}
check "a wrong SHA-256 fails" '! run good verify && grep -q "and not the one given" out'
sum=""
check "a missing SHA-256 fails" '! run good verify'
echo "$pass passed, $fail failed"; [ $fail = 0 ]
