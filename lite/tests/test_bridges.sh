#!/usr/bin/env bash
# test_bridges.sh BUNDLE: calls real Python and Java from Rattle programs, with the bridges of `rattle-litewait add`.
# It needs gcc, python3 with its shared library, and a JDK.
set -uo pipefail
BUNDLE=$(cd "$1" && pwd)
LITE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export PATH="$BUNDLE/bin:$PATH" RL_MEMORY_MAX=off
unset JAVA_TOOL_OPTIONS _JAVA_OPTIONS   # Java prints a line about these
pass=0 fail=0
check() { if eval "$2"; then pass=$((pass + 1)); echo "ok   $1"; else fail=$((fail + 1)); echo "FAIL $1"; fi; }
readme_output() { sed -n '/^```text$/,/^```$/p' README.md | sed '/^```/d'; }
native() { timeout 120 rattle-litewait run-native 2>&1 | grep -v '(UNPROVED:'; }

cp -R "$LITE/examples/calls-python" "$LITE/examples/calls-java" "$T/"
cd "$T/calls-python" || exit 1
if python3 -c 'import numpy' 2>/dev/null; then
  check "the Python example prints what its README says" '[ "$(native)" = "$(readme_output)" ]'
else
  check "the Python example prints what its README says, but for NumPy" '[ "$(native | head -3)" = "$(readme_output | head -3)" ]'
fi
cd "$T/calls-java" || exit 1
javac -d java java/com/example/Text.java
check "the Java example prints what its README says" '[ "$(native)" = "$(readme_output)" ]'
for name in python java; do
  check "the example has the current $name bridge" 'cmp -s "$LITE/libexec/bridges/$name/$name.rt" "$LITE/examples/calls-$name/src/$name.rt" &&
    cmp -s "$LITE/libexec/bridges/$name/${name}_bridge.c" "$LITE/examples/calls-$name/c/${name}_bridge.c" &&
    cmp -s "$LITE/libexec/bridges/bridge_worker.h" "$LITE/examples/calls-$name/c/bridge_worker.h"'
done

{ cd "$T" && rattle-litewait new both > /dev/null && cd both; } || exit 1
check "add python" 'rattle-litewait add python > /dev/null'
check "add java, in the same project" 'rattle-litewait add java > /dev/null'
check "add refuses to replace a file" '! rattle-litewait add java > /dev/null 2>&1'
check "add refuses another language" '! rattle-litewait add cobol > /dev/null 2>&1'
cp -R "$T/calls-java/java" .
mkdir python
printf 'import sys\ndef deep(n): return 0 if n == 0 else 1 + deep(n - 1)\ndef test():\n    sys.setrecursionlimit(20000)\n    return deep(15000)\n' > python/recursion.py
cat > src/main.rt <<'RT'
#![dialect(Rust)]

mod java;
mod python;

fn main() {
    match java::start("java") { Ok(()) => {} Err(error) => println!("{}", error) }
    match java::start("java") { Ok(()) => println!("started twice"), Err(error) => println!("{}", error) }
    let mut threads = Vec::new();
    for id in 0..4u32 {
        threads.push(std::thread::spawn(move || {
            let mut right = 0u32;
            for i in 0..500u32 {
                let n = id * 1000 + i;
                match python::call("operator", "add", &format!("[{}, 1]", n)) {
                    Ok(sum) => if sum == format!("{}", n + 1) { right += 1; },
                    Err(error) => println!("{}", error),
                }
                match java::call("com.example.Text", "shout", &format!("t{}", n)) {
                    Ok(text) => if text == format!("T{}!", n) { right += 1; },
                    Err(error) => println!("{}", error),
                }
            }
            right
        }));
    }
    let mut total = 0;
    for thread in threads {
        match thread.join() { Ok(right) => total += right, Err(_) => println!("a thread panicked") }
    }
    println!("{} of 4000 right", total);

    match python::call("operator", "mul", "[\"é\", 3000000]") {
        Ok(text) => println!("{} bytes", text.len()),
        Err(error) => println!("{}", error),
    }
    match python::call("sys", "exit", "[3]") { Ok(_) => println!("?"), Err(error) => println!("{}", error) }
    match python::add_folder("python") { Ok(()) => {} Err(error) => println!("{}", error) }
    match python::call("recursion", "test", "[]") { Ok(text) => println!("deep recursion: {}", text), Err(error) => println!("{}", error) }
    match python::call("json", "loads", "not json") { Ok(_) => println!("?"), Err(error) => println!("{}", error) }
    match python::call("builtins", "object", "[]") { Ok(_) => println!("?"), Err(error) => println!("{}", error) }
    match java::call("com.example.Text", "nothing", "") { Ok(_) => println!("?"), Err(error) => println!("{}", error) }
}
RT
# shellcheck disable=SC2034
out=$(native)
check "Java starts only once" 'grep -q "already started" <<< "$out"'
check "four threads make 4,000 calls to both, all right" 'grep -qx "4000 of 4000 right" <<< "$out"'
check "a 6 MB answer arrives whole" 'grep -qx "6000002 bytes" <<< "$out"'
check "sys.exit is an error, and doesn't end the program" 'grep -qx "SystemExit: 3" <<< "$out"'
check "Python can recurse 15,000 deep" 'grep -qx "deep recursion: 15000" <<< "$out"'
check "bad JSON is an error" 'grep -q "^JSONDecodeError" <<< "$out"'
check "a result that JSON can't hold is an error" 'grep -q "^TypeError: the result has a object" <<< "$out"'
check "a missing method is an error" 'grep -q "NoSuchMethodError" <<< "$out"'
[ $fail = 0 ] || printf '%s\n' "$out" | cut -c1-200
check "verify refuses the program" '! rattle-litewait verify > /dev/null 2>&1 && [ ! -e .rattle-litewait/both.verified ]'

mkdir "$T/empty"
for tool in readlink dirname basename sh cat; do ln -s "$(command -v $tool)" "$T/empty/"; done
# shellcheck disable=SC2034
bare=$(env -u JAVA_HOME PATH="$T/empty" ./.rattle-litewait/both 2>&1)
check "with no python3 or java, it says so" 'grep -q "there is no java on PATH" <<< "$bare" && grep -q "there is no python3 on PATH" <<< "$bare"'

if python3 -m venv "$T/venv" > /dev/null 2>&1; then
  site=$("$T/venv/bin/python3" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
  echo 'def where(): return "the venv"' > "$site/only_in_venv.py"
  cd "$T" && rattle-litewait new venv_app > /dev/null && cd venv_app && rattle-litewait add python > /dev/null
  printf '#![dialect(Rust)]\nmod python;\nfn main() {\n    match python::call("only_in_venv", "where", "[]") { Ok(t) => println!("{}", t), Err(e) => println!("{}", e) }\n}\n' > src/main.rt
  rattle-litewait build > /dev/null 2>&1
  check "it sees a virtual environment's packages" '[ "$(PATH="$T/venv/bin:$PATH" ./.rattle-litewait/venv_app)" = "\"the venv\"" ]'
else
  echo "skip virtual environment: python3 -m venv doesn't work here"
fi
echo "$pass passed, $fail failed"
[ $fail = 0 ]
