#!/usr/bin/env bash
# test_doubt.sh BUNDLE [UPSTREAM]: runs `rattle-litewait doubt` for real, against a bundle that has proofs. It takes about eight
# minutes on 2 cores. UPSTREAM is a checkout of https://github.com/anthropics/rattle, whose sources test the reader. It
# writes only in a temporary folder.
set -uo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
[ $# -ge 1 ] || { echo "usage: test_doubt.sh BUNDLE [UPSTREAM]" >&2; exit 2; }
RATTLE_LITEWAIT_HOME=$(cd "$1" && pwd) || exit 2
export RATTLE_LITEWAIT_HOME NO_COLOR=1 PYTHONDONTWRITEBYTECODE=1 LITE
UPSTREAM=${2:+$(cd "$2" && pwd)}
RL=$LITE/bin/rattle-litewait
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

pass=0 fail=0
check() { # WHAT COMMAND...
  local what=$1; shift
  if "$@"; then pass=$((pass + 1)); echo "ok   $what"
  else fail=$((fail + 1)); echo "FAIL $what"; sed 's/^/       /' "$T/out" "$T/err" 2>/dev/null | tail -30; fi
}
rl() { # EXPECTED_STATUS ARGS...
  local expected=$1 status=0; shift
  timeout 900 "$RL" "$@" </dev/null >"$T/out" 2>"$T/err" || status=$?
  [ $status = "$expected" ] || { echo "(exit $status, not $expected)" >>"$T/err"; return 1; }
}
out_has() { grep -qF -- "$1" "$T/out"; }
err_has() { grep -qF -- "$1" "$T/err"; }
not() { ! "$@"; }
py() { python3 -I - "$@"; }
# result EXPRESSION: whether it holds, where r is doubt.json, f(NAME) a function's entry and says(NAME) what survives.
result() {
  py .rattle-litewait/doubt.json "$1" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
f = lambda name: next(e for e in r["functions"] if e["name"] == name)
says = lambda name: [m["says"] for m in f(name)["mutants"] if m["verdict"] == "survived"]
sys.exit(0 if eval(sys.argv[2]) else 1)
PY
}
sums() { find . -path ./.rattle-litewait -prune -o -type f -exec sha256sum {} + | sort -k2; }

# ---- The reader and the changes, without the compiler ----
cat > "$T/unit.py" <<'PY'
import os, sys, pathlib
sys.path.insert(0, os.environ["LITE"] + "/libexec/doubt")
import antt_clause as a, mutate, rattle_source as r
TEXT = '''
ghost { from native.List use get_elem? as at };
/// Not code: a < b.
#[total]
pub fn pick(a: u8, b: u8) -> u8 // { a < b
    requires { a < 9 } /* } < */
    ensures odd { "}" ≡ "}" → b'}' ≡ 125 -- } a < b
      }
{
    prove! { a < 256 };
    let s = "a < b"; let c = '{'; let _ = (s, c);
    let v: Vec<u8> = Vec::<u8>::new(); let _ = v;
    println!("{} < {}", a, 3);
    if a < b { return b - 1; }
    let _ = r#"a < b"#; a
}
'''
source = r.read_file("x.rt", TEXT)
[f] = source.functions
assert [c.title for c in f.clauses] == ["requires", "ensures odd"], f.clauses
assert source.ghost_imports == {"at": "native.List.get_elem?"}
made = mutate.mutants_of(source, f, {}, {})
body = TEXT.index("{\n    prove!")
for m in made:
    assert m.start >= body, m                                            # never above the body
    if m.kind != "body":
        line = TEXT.split("\n")[m.line - 1]
        assert "if a < b { return b - 1; }" in line, m                   # nor in text, a type, a prove! or a comment
kinds = {m.kind for m in made}
assert {"body", "comparison", "condition", "statement", "constant", "operator"} <= kinds, kinds
S = a.Scope({"x": "u8", "xs": "&[u8]", "m": "&mut u8", "length": "u8", "result": "u8"}, {"max": "Other.max"})
E = lambda t: a.english(t, S)
assert E("result ≡ x + 1 × x < 3") == ["the result equals (`x` + 1)", "`x` is less than 3"]
assert E("(i : ℕ) → i < x → m.new ≡ m.old") == ["for every natural number `i`: (if `i` is less than `x`, then `m` after the call equals `m` before the call)"]
assert "`max` of" in E("result ≡ max x 1")[0]                            # an import of that name isn't the prelude's
for odd in ("length xs.now ≡ 1", "λ x. x", "elim x [ _ ↦ ⊤ ]", "x ≡ y ≡ x", "m ≡ 1", "«data» ≡ 1", "x∷xs ≡ 1", "{x : ℕ} → x ≡ x"):
    try: said = E(odd)
    except a.NotCovered: continue
    raise SystemExit(f"{odd} was read as {said}")
values = {"x": 5, "xs": [1, 2], "result": 5}
S2 = a.Scope({"x": "u8", "xs": "&[u8]", "result": "u8"}, {})
for text, holds in (("x - 7 ≡ 0", True), ("length xs.now ≡ 2 × x < 5", False), ("x ≡ 1 ⊎ x ≡ 5", True), ("¬ x ≡ 5", False), ("2 ^ 3 + 1 ≡ 9", True)):
    assert a.evaluate(a.parse(text), values, S2) == holds, text
if len(sys.argv) > 1:
    files = made = 0
    for p in pathlib.Path(sys.argv[1], "rattle").rglob("*.rt"):
        if "/errors/" in str(p): continue                               # these are wrong on purpose
        s = r.read_file(str(p), p.read_text()); files += 1
        for f in s.functions:
            if not f.body or f.is_test: continue
            low, high = s.tokens[f.body[0]].start, s.tokens[f.body[1]].end
            hidden = [(t.start, t.end) for t in s.tokens[f.body[0]:f.body[1]] if t.kind == "antt"]
            for m in mutate.mutants_of(s, f, {}, {}):
                made += 1
                assert low <= m.start <= m.end <= high, (p, m)
                assert m.kind in ("body", "statement", "arguments", "condition") or not any(a <= m.start < b for a, b in hidden), (p, m)
                if made % 40 == 0:                                       # reading the file again takes a while
                    r.match_brackets(r.lex(m.apply(s.text)))
    print(f"     read {files} of upstream's files, and made {made} changes, each inside its function's body. Of every 40, one was read again")
PY
check "it reads tricky source, and changes only code" python3 -I "$T/unit.py" ${UPSTREAM:+"$UPSTREAM"}
check "doubt --help answers" rl 0 doubt --help
cd "$T" && check "outside a project it fails" rl 1 doubt

# ---- The examples: a weak contract, and a stronger one for the same code ----
cp -R "$LITE"/examples/doubt-* "$T/"
for folder in "$T"/doubt-*/; do
  name=$(basename "$folder")
  cd "$folder/weak" || exit 1
  before=$(sums)
  check "$name/weak: doubt runs" rl 0 doubt
  check "  something slips through" out_has "slipped through. For each"
  check "  with an input that shows it" out_has "and the changed code gives"
  check "  and leaves the sources alone" [ "$before" = "$(sums)" ]
  cp .rattle-litewait/doubt.json "$T/$name.json"
  cd "$folder/strong" || exit 1
  check "$name/strong: doubt runs" rl 0 doubt
  check "  and nothing slips through" out_has "No change slipped through"
done
cd "$T/doubt-loudest/weak" || exit 1
check "louder may return the largest number" result '"`louder` did nothing but return the largest `u32`" in says("louder")'
check "< for <= isn't counted there" result 'f("louder")["counts"]["survived_no_difference"] == 1'
cd "$T/doubt-sort/weak" || exit 1
check "sort may return nothing" result '"`sort` did nothing but return `Vec::new()`" in says("sort")'
check "insert, whose contract is exact, has no survivor" result 'f("insert")["score"] == 100 and not says("insert")'
cd "$T/doubt-calendar/weak" || exit 1
check "february may take 5 for 4" result '"line 8 said `5` instead of `4`" in says("february")'

# ---- Is it true? The whole `rattle-litewait verify` has to accept what slipped through ----
for name in loudest thermostat dna calendar; do
  rm -rf "$T/true"; cp -R "$T/doubt-$name/weak" "$T/true"; cd "$T/true" || exit 1
  py "$T/doubt-$name.json" <<'PY'
import json, sys, pathlib
for e in json.load(open(sys.argv[1]))["functions"]:
    m = next((m for m in e["mutants"] if m["verdict"] == "survived" and "without_own_answers" not in m), None)
    if m: break
p, k = pathlib.Path(e["file"]), m["edit"]
t = p.read_bytes().decode()
p.write_bytes((t[:k["offset"]] + k["text"] + t[k["offset"] + k["length"]:]).encode())
print("     " + m["says"])
PY
  check "verify itself accepts that change of doubt-$name/weak" rl 0 verify
done

# ---- Options, and what can go wrong ----
cd "$T/doubt-calendar/weak" || exit 1
check "--function and --max limit the run" rl 0 doubt --function main --max 2 --json
check "  the JSON on stdout is the file" cmp -s "$T/out" .rattle-litewait/doubt.json
check "  two were tried" result 'len(r["functions"]) == 1 and len(f("main")["mutants"]) == 2 and f("main")["not_tried"] == 2'
check "an unknown function fails, and names those there are" rl 1 doubt --function nope
check "  " err_has "There are: february, main"
"$RL" doubt </dev/null >"$T/out" 2>"$T/err" & job=$!
for _ in $(seq 600); do ! grep -q "SURVIVES" "$T/err" || break; sleep 0.2; done
kill -TERM "$job"; wait "$job"; status=$?
check "stopped, it exits with 130" [ $status = 130 ]
check "  and gives what it has" out_has "PARTIAL RESULTS"
check "  as JSON too" result 'not r["complete"] and says("february")'
sed -i 's/29 } else { 28/29 } else { 27/' src/main.rt
check "a project that doesn't verify is refused" rl 1 doubt
check "  with the reason" err_has "there is no proof to doubt yet"

mkdir -p "$T/silent/src"; cd "$T/silent" || exit 1
printf '#![dialect(Rust)]\npub fn third(x: u8) -> u8 { x / 3 }\nfn main() { println!("{}", third(9)); }\n' > src/main.rt
check "with no contracts there is nothing to test" rl 0 doubt
check "  and it says that nothing is claimed" out_has "nothing is claimed but safety"

# `doubt` once re-proved a step that didn't have the project's code, so every change seemed to survive. It has to notice that.
cp -R "$LITE" "$T/broken" && cp -R "$LITE/examples/doubt-sort/weak" "$T/alarm" && cd "$T/alarm" || exit 1
sed -i 's/ and w\[w.index("--crate-name") + 1\] != "rattle_litewait_whole"\]/]/' "$T/broken/libexec/doubt/prove.py"
check "the test can break doubt" not cmp -s "$T/broken/libexec/doubt/prove.py" "$LITE/libexec/doubt/prove.py"
fixed=$RL; RL=$T/broken/bin/rattle-litewait
check "if trials don't look at the project's code, doubt stops" rl 1 doubt
check "  and says why" err_has "planted a false claim to test itself"
check "  and gives no scores" not out_has "score"
RL=$fixed

echo "$pass passed, $fail failed"
[ $fail = 0 ]
