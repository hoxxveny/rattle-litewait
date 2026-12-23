#!/usr/bin/env bash
# test_report.sh BUNDLE: runs `rattle-litewait report` for real, against a bundle that has proofs. It takes about two minutes on
# 2 cores, and writes only in a temporary folder.
set -uo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
[ $# -ge 1 ] || { echo "usage: test_report.sh BUNDLE" >&2; exit 2; }
RATTLE_LITEWAIT_HOME=$(cd "$1" && pwd) || exit 2
export RATTLE_LITEWAIT_HOME NO_COLOR=1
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
err_has() { grep -qF -- "$1" "$T/err"; }
not() { ! "$@"; }
# page EXPRESSION: whether it holds of the page at $PAGE. `text` is what a reader sees, `word` the large one, `tags` the
# names of its tags, `links` the addresses in it, `ids` its ids, and `raw` the file.
PAGE=.rattle-litewait/report.html
page() {
  python3 -I - "$PAGE" "$1" <<'PY'
import html.parser, re, sys
raw = open(sys.argv[1], encoding="utf-8").read()
tags, links, ids, parts, events, skip = [], [], [], [], [], [0]
class Reader(html.parser.HTMLParser):
    def handle_starttag(self, tag, attributes):
        tags.append(tag)
        skip[0] += tag == "style"
        if tag in ("p", "li", "td", "th", "tr", "pre", "h1", "h2", "h3", "h4", "div"): parts.append(" ")
        for name, value in attributes:
            if name in ("href", "src", "srcset", "action", "data"): links.append(value)
            if name == "id": ids.append(value)
            if name.startswith("on"): events.append(name)
    def handle_endtag(self, tag): skip[0] -= tag == "style"
    def handle_data(self, data):
        if not skip[0]: parts.append(data)
Reader().feed(raw)
text = re.sub(r"\s+", " ", "".join(parts))
word = re.search(r'<p class="word">(.*?)</p>', raw).group(1)
sys.exit(0 if eval(sys.argv[2]) else 1)
PY
}
is_safe='"script" not in tags and not events and all(l.startswith("#") for l in links) and len(ids) == len(set(ids)) and set(l[1:] for l in links) <= set(ids) and "url(" not in raw and "@import" not in raw'

cp -R "$LITE"/examples/doubt-* "$T/"
check "report --help answers" rl 0 report --help
cd "$T" && check "outside a project it fails" rl 1 report

# ---- A program that verifies ----
cd "$T/doubt-calendar/strong" || exit 1
check "a program that verifies" rl 0 report
check "  says VERIFIED" page 'word == "VERIFIED"'
check "  has its contract as written" page '"ensures { result ≡ specs.february year }" in text'
check "  and in English" page '"The result equals specs.february of year." in text'
check "  and the definition that it uses" page '"is_leap year = eqb (year % 4) 0" in text'
check "  the hashes of its sources" page "'$(sha256sum src/main.rt | cut -d' ' -f1)' in text"
check "  of the compiler" page "'$(sha256sum "$RATTLE_LITEWAIT_HOME/bin/rattle" | cut -d' ' -f1)' in text"
check "  that doubt hasn't run" page '"t measured that here" in text'
check "  no script, and nothing from the network" page "$is_safe"
all=$(find rattle-litewait.conf src specs proofs -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d' ' -f1)
check "  one hash for all, which sha256sum gives too" page "'$all' in text"

# ---- With doubt's results, and then with changed sources ----
cd "$T/doubt-thermostat/weak" || exit 1
rl 0 doubt; check "with doubt's results" rl 0 report --out "$T/with doubt.html" --json
PAGE="$T/with doubt.html"
check "  a library says PROVED" page 'word == "PROVED"'
check "  and that only a program settles it" page '"rely on them only through a program that verifies" in text'
check "  it shows what slipped through" page '"The contract would still hold if target did nothing but return coldest unchanged. For wanted = 1, coldest = 0, warmest = 1, the code gives 1, and the changed code gives 0." in text'
check "  a requires is the caller's duty" page '"Callers have to make sure of this: coldest is at most warmest." in text'
check "  the JSON agrees" python3 -I -c 'import json,sys; r=json.load(open(sys.argv[1])); assert r["status"]=="PROVED" and r["functions"][0]["clauses"][1]["english"]' "$T/out"
check "--recorded uses that run while nothing has changed" rl 0 report --recorded --out "$PAGE"
check "  and says when it was" page 'word == "PROVED" and "The last run that passed was on" in text'
echo '// one more comment' >> src/lib.rt
check "after any change it is refused" rl 1 report --recorded --out "$PAGE"
check "  the page says STALE" page 'word == "STALE"'
check "  and what changed" page '"src/lib.rt (changed)" in text'
check "  and calls nothing proved" page '"Also proved" not in text and "without proof" in text'
check "  doubt's old results are left out" page '"slipped through" not in text and "about other sources" in text'
sed -i 's/return warmest;/return wanted;/' src/lib.rt
check "a proof that fails" rl 1 report --out "$PAGE"
check "  the page says NOT VERIFIED" page 'word == "NOT VERIFIED" and "Nothing on this page is proved" in text'
check "  with the open goal" page '"returns-then-wanted-warmest" in text and "1 open goal" in text'
check "  and calls nothing proved" page '"Also proved" not in text'
check "  a failed run leaves no record" rl 1 report --recorded --out "$PAGE"
check "  so there is nothing to go by" page 'word == "NOT VERIFIED" and "no record here" in text'

# ---- What a page has to survive, and to admit ----
PAGE=.rattle-litewait/report.html
mkdir -p "$T/odd/src" "$T/odd/proofs"; cd "$T/odd" || exit 1
echo 'pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic' > proofs/Lib.antt
printf 'name odd\nunproved later\n' > rattle-litewait.conf
cat > src/lib.rt <<'RT'
/// </p><script>alert(1)</script> "&amp;" <img src=x onerror=alert(1)>
pub fn first(a: u8, b: u8) -> bool
    ensures {
        cond true (a ≡ a) ⊥ -- </pre><script>alert(2)</script>
    }
{
    a < b
}

pub mod dialect {
    #![dialect(Rust)]
    pub fn sum(a: u8, b: u8) -> u8 { a + b }
}

pub mod later {
    pub fn unsaid(x: u8) -> u8 ensures { result ≡ x } { x }
}

#[test]
fn tries() { assert!(first(1, 2)); }
RT
check "odd text in a source" rl 0 report
check "  can't add a tag, an event or a link" page "$is_safe"
check "  is shown as it is" page '"<script>alert(1)</script>" in text and "</pre><script>alert(2)</script>" in text'
check "  a clause outside the rules is shown, and that is said" page '"Not put in English. Read it as written." in text'
check "  a library with a module left out is only PARTLY PROVED" page 'word == "PARTLY PROVED"'
check "  the module is named" page '"NOT PROVED: this project leaves its module, later, out" in text'
check "  the Rust dialect may panic" page '"in the Rust dialect, where an overflow or a bad index panics" in text'
check "  no contract, no claim" page '"as they have no ensures: dialect::sum" in text'
check "  the test isn't covered" page '"Anything about its 1 test." in text'

echo "$pass passed, $fail failed"
[ $fail = 0 ]
