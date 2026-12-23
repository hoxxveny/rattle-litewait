#!/usr/bin/env bash
# test_wsl.sh BUNDLE [CHECKOUT SUITE...]: installs a bundle that has proofs, in WSL2 on Windows, and uses it as a person would: in the Linux home folder
# and on the Windows drive. CHECKOUT, a folder of this repository, adds those of its suites (see lite/tests). For .github/workflows/windows.yml. Run it as a normal user.
set -u
bundle=${1:?usage: test_wsl.sh BUNDLE [CHECKOUT SUITE...]} checkout=${2:-}
root=$(cd "$(dirname "$0")/../.." && pwd)
skill=$root/skill/rattle-litewait
passed=0 failed=0
t() {   # t WHAT COMMAND...: the command has to succeed
  local what=$1 out start=$SECONDS; shift
  if out=$("$@" 2>&1); then passed=$((passed + 1)); echo "ok   $what ($((SECONDS - start)) s)"
  else failed=$((failed + 1)); echo "FAIL $what"; printf '%s\n' "$out" | tail -30 | sed 's/^/     | /'; fi
}
has() { local text=$1; shift; "$@" 2>&1 | grep -qF -- "$text"; }
average() { printf 'pub fn average(left: u8, right: u8) -> u8\r\n    ensures { result ≡ (left + right) / 2 }\r\n{\r\n    %s\r\n}\r\n\r\n#[test]\r\nfn works() { assert_eq!(average(20, 30), 25); }\r\n' "$1" > src/lib.rt; }

echo "== $(cat /proc/version)"; echo "== $(. /etc/os-release; echo "$PRETTY_NAME"), user $(id -un), $(nproc) CPUs"; free -m | head -3
t "this is WSL2" grep -qi 'microsoft.*wsl2' /proc/version
bash "$skill/scripts/setup.sh" check
pinned=$(awk '$1 == "\"proofs\":" {on = 1} on && $1 == "\"sha256\":" {gsub(/[",]/, "", $2); print $2; exit}' "$skill/release.json")
t "installs from the Windows Downloads folder" bash "$skill/scripts/install.sh" "$bundle" --sha256 "$pinned" --add-to-path
export PATH="$HOME/.rattle-litewait/bin:$PATH"
t "a new terminal finds the command" bash -ic 'command -v rattle-litewait'
t "doctor" rattle-litewait doctor

echo "== In the Linux home folder"
cd ~ && rm -rf hello && t "new" rattle-litewait new hello && cd hello || exit 1
t "run" rattle-litewait run
t "verify" rattle-litewait verify
t "the verified program runs" ./.rattle-litewait/hello.verified
t "build --release" rattle-litewait build --release

echo "== On the Windows drive, in a folder with a space"
folder=$(dirname "$bundle")/../"My Projects"; rm -rf "$folder"; mkdir -p "$folder" && cd "$folder" || exit 1
t "new --lib" rattle-litewait new --lib winlib; cd winlib || exit 1
average '((left as u16 + right as u16) / 2) as u8'
t "check, on a source with Windows line endings" rattle-litewait check
t "test" rattle-litewait test
mkdir -p proofs; printf 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\r\n' > proofs/Lib.antt
t "verify explains a proof file with Windows line endings" has "has Windows line endings" rattle-litewait verify
find . -name '*.antt' -exec sed -i 's/\r$//' {} + 2>/dev/null
t "verify, once that is fixed" rattle-litewait verify
t "doubt" rattle-litewait doubt
t "report" rattle-litewait report
average '(left + right) / 2'
t "it still finds the bug, with the input" has "fails at: args.left = 255, args.right = 1" rattle-litewait diagnose verify
cd ..; t "new" rattle-litewait new winapp; cd winapp || exit 1
t "run-native" rattle-litewait run-native

if [ $# -gt 2 ]; then
  echo "== This repository's suites"
  cp -R "$checkout" ~/suites && cd ~/suites/lite/tests || exit 1
  for name in "${@:3}"; do
    home=$HOME/.rattle-litewait; [ "$name" != wrapper ] || home=""
    start=$SECONDS
    if bash "test_$name.sh" ${home:+"$home"} > ~/"$name.log" 2>&1; then passed=$((passed + 1)); echo "ok   test_$name.sh: $(tail -1 ~/"$name.log") ($((SECONDS - start)) s)"
    else failed=$((failed + 1)); echo "FAIL test_$name.sh"; grep -A12 '^FAIL' ~/"$name.log" | head -60 | sed 's/^/     | /'; tail -3 ~/"$name.log"; fi
  done
fi
free -m | head -3
echo "$passed passed, $failed failed"
[ $failed = 0 ]
