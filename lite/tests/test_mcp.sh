#!/usr/bin/env bash
# test_mcp.sh BUNDLE: drives the real `rattle-litewait mcp` over stdio, with the real compiler and proof checker of a bundle
# that has proofs, and checks `rattle-litewait diagnose`. It takes about three minutes on 2 cores, and writes only in a
# temporary folder.
set -uo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
[ $# = 1 ] || { echo "usage: test_mcp.sh BUNDLE" >&2; exit 2; }
RATTLE_LITEWAIT_HOME=$(cd "$1" && pwd) || exit 2
export RATTLE_LITEWAIT_HOME RATTLE_LITEWAIT_BIN=$LITE/bin/rattle-litewait
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir "$T/work" "$T/tmp"
export TMPDIR=$T/tmp   # where the server makes its private copies
cat > "$T/test.py" <<'EOF_PY'
import json, os, pty, queue, re, signal, subprocess, sys, threading, time

RL, T, TMP = os.environ["RATTLE_LITEWAIT_BIN"], os.path.realpath(sys.argv[1]), os.path.realpath(os.environ["TMPDIR"])
passed = failed = 0


def check(what, truth, about=""):
    global passed, failed
    if truth:
        passed += 1
        print("ok   " + what, flush=True)
    else:
        failed += 1
        print("FAIL %s\n       %s" % (what, str(about)[:3000]), flush=True)


class Client:
    def __init__(self, *words, cwd=None):
        self.process = subprocess.Popen([RL, "mcp", *words], cwd=cwd or T, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=open(T + "/stderr", "ab"))
        self.lines, self.count, self.other = queue.Queue(), 0, []
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def raw(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def next(self, seconds=300):
        line = self.lines.get(timeout=seconds)
        return None if line is None else json.loads(line)

    def start(self, method, params=None, **message):
        self.count += 1
        message = {"jsonrpc": "2.0", "id": self.count, "method": method, "params": params or {}, **message}
        self.raw(json.dumps(message).encode() + b"\n")
        return self.count

    def answer(self, name, seconds=300):
        while True:
            message = self.next(seconds)
            if message is None or message.get("id") == name:
                return message
            self.other.append(message)

    def ask(self, method, params=None):
        return self.answer(self.start(method, params))


class Modern(Client):
    """Speaks revision 2026-07-28: no handshake, and each request has its version."""
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"}}

    def call(self, tool, **given):
        reply = self.ask("tools/call", {"name": tool, "arguments": given, "_meta": self.meta})
        return reply.get("result", reply)


def text(result):
    return result["content"][0]["text"] if "content" in result else str(result)


def write(path, data):
    path = os.path.join(T, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        file.write(data)


AUTO = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"


def project(name, source, auto=True):
    write(name + "/src/main.rt", source)
    if auto:
        write(name + "/proofs/Lib.antt", AUTO)


def processes_in(folder):
    """The processes that run in a folder: a stopped run must leave none."""
    found = []
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                if os.readlink("/proc/%s/cwd" % name).startswith(folder):
                    found.append(open("/proc/%s/cmdline" % name).read().replace("\0", " "))
            except OSError:
                pass
    return found


# ---- The protocol: revision 2026-07-28 ----
c = Modern()
found = c.ask("server/discover", {"_meta": c.meta})["result"]
check("server/discover gives the version, the tools capability and instructions",
      found["resultType"] == "complete" and "2026-07-28" in found["supportedVersions"] and "tools" in found["capabilities"]
      and "contract" in found["instructions"] and found["cacheScope"] == "public" and isinstance(found["ttlMs"], int), found)
tools = c.ask("tools/list", {"_meta": c.meta})["result"]
check("tools/list has the six tools", [it["name"] for it in tools["tools"]] ==
      ["rattle_new", "rattle_check", "rattle_run", "rattle_test", "rattle_verify", "rattle_docs"], tools)
check("  each with a schema and a description", all(it["inputSchema"]["type"] == "object" and len(it["description"]) > 60
                                                    for it in tools["tools"]))
check("a request without its version is refused with -32602", c.ask("tools/list")["error"]["code"] == -32602)
old = c.ask("tools/list", {"_meta": {**c.meta, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}})["error"]
check("an unknown version is refused with -32022 and the ones there are", old["code"] == -32022
      and old["data"] == {"supported": ["2026-07-28"], "requested": "1900-01-01"}, old)
check("an unknown method is -32601", c.ask("resources/list", {"_meta": c.meta})["error"]["code"] == -32601)
check("an unknown tool is -32602", c.call("rattle_format")["error"]["code"] == -32602)

# ---- Malformed messages ----
for what, data, code in [
        ("text that isn't JSON", b"this is not JSON\n", -32700), ("a cut-off message", b'{"jsonrpc":"2.0","id":7,\n', -32700),
        ("a list of messages", b"[]\n", -32600), ("a number", b"17\n", -32600), ("no method", b'{"jsonrpc":"2.0","id":7}\n', -32600),
        ("bytes that aren't UTF-8", b"\xff\xfe{}\n", -32700), ("an id that is null", b'{"jsonrpc":"2.0","id":null,"method":"ping"}\n', -32600),
        ("params that are a list", b'{"jsonrpc":"2.0","id":7,"method":"tools/list","params":[1]}\n', -32602),
        ("very deep JSON", b"[" * 200000 + b"\n", -32700),
        ("a line of 9 MB", b'{"jsonrpc":"2.0","id":7,"method":"' + b"x" * 9_000_000 + b'"}\n', -32600)]:
    c.raw(data)
    reply = c.next(60)
    check("%s gives the error %d" % (what, code), reply.get("error", {}).get("code") == code, reply)
c.raw(b'\n{"jsonrpc":"2.0","method":"notifications/unknown"}\n{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":99}}\n'
      b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":[]}\n{"jsonrpc":"2.0","id":5,"result":{}}\n')
check("notifications and stray answers get no reply, and the server goes on", c.ask("ping")["result"] == {})

# ---- The tools, on real programs ----
made = c.call("rattle_new", path="hello")
check("rattle_new makes a project", os.path.isfile(T + "/hello/src/main.rt") and os.path.isfile(T + "/hello/proofs/Lib.antt"), made)
check("  and won't replace one", c.call("rattle_new", path="hello")["isError"])
check("  or take an odd name", c.call("rattle_new", path="a b;c")["isError"] and c.call("rattle_new", path="--lib")["isError"])
check("rattle_check accepts it", c.call("rattle_check", project="hello")["structuredContent"]["ok"])
ran = c.call("rattle_run", project="hello")
check("rattle_run runs it", ran["structuredContent"]["outcome"]["kind"] == "returned" and "hello" in ran["structuredContent"]["output"], ran)
proved = c.call("rattle_verify", project="hello")
data = proved["structuredContent"]
check("rattle_verify proves it", data["verified"] is True and data["verdict"] == "VERIFIED", text(proved))
check("  and says that only safety was proved", any(it.startswith("NO CONTRACT") for it in data["warnings"]), data["warnings"])
check("  and that it may still panic", any(it.startswith("RUST DIALECT") for it in data["warnings"]), data["warnings"])

project("types", '#![dialect(Rust)]\nfn main() -> u8 {\n    let x: u8 = "text";\n    let v = vec![x];\n    let a = v;\n    let b = v;\n    0\n}\n')
errors = c.call("rattle_check", project="types")["structuredContent"]["diagnostics"]
check("a type error has its place", errors[0]["message"] == "expected `u8`, found `&str`" and
      (errors[0]["file"], errors[0]["line"], errors[0]["column"], errors[0]["end_column"]) == ("src/main.rt", 3, 17, 23), errors)
project("borrow", '#![dialect(Rust)]\nfn main() -> u8 {\n    let mut v = vec![1u8, 2];\n    let first = &v[0];\n    v.push(3);\n    *first\n}\n')
errors = c.call("rattle_check", project="borrow")["structuredContent"]["diagnostics"]
check("a borrow error has the other place as a note", errors[0]["line"] == 5 and errors[0]["notes"][0]["line"] == 4, errors)
project("syntax", "mod other;\nfn main() -> u8 { 0 }\n")
write("syntax/src/other.rt", "fn é(a: u8) {}}\n")
errors = c.call("rattle_check", project="syntax")["structuredContent"]["diagnostics"]
check("a syntax error is found in its own file", errors[0]["file"] == "src/other.rt" and errors[0]["line"] == 1, errors)
write("syntax/rattle-litewait.conf", "nonsense 1\n")
errors = c.call("rattle_check", project="syntax")["structuredContent"]["diagnostics"]
check("an error in rattle-litewait.conf has its line", errors[0]["file"] == "rattle-litewait.conf" and errors[0]["line"] == 1, errors)

WRONG = "#[total]\npub fn add(x: u8, y: u8) -> u8\n    ensures { result ≡ x + y }\n{\n    x + y\n}\n\nfn main() -> u8 {\n    add(20, 1)\n}\n"
project("adds", WRONG)
c.other.clear()
name = c.start("tools/call", {"name": "rattle_verify", "arguments": {"project": "adds"}, "_meta": {**c.meta, "progressToken": "p1"}})
answer = c.answer(name)["result"]
data = answer["structuredContent"]
goal = data["diagnostics"][0]["goals"][0]
check("an overflow isn't verified", data["verified"] is False and data["verdict"] == "NOT_VERIFIED" and data["contracts_proved"] == [], text(answer))
check("  the goal has its name, line and statement", goal["name"] == "overflow_add-result" and goal["line"] == 5
      and goal["statement"] == "(args.x + args.y) < (2 ^ 8)", goal)
check("  the ranges that were known", any("args.x < (2 ^ 8)" in it for it in goal["ranges"]), goal)
check("  and the counterexample", goal["counterexample"] == {"args.x": "255", "args.y": "1"}, goal)
check("  which the text has too", "args.x = 255, args.y = 1" in text(answer), text(answer))
check("  and the raw output is kept", "goal overflow_add-result" in data["raw_output"]
      and "goal overflow_add-result" in open(T + "/adds/" + data["raw_output_file"]).read())
steps = [it["params"] for it in c.other if it.get("method") == "notifications/progress"]
check("progress was sent, and only rises", steps and all(it["progressToken"] == "p1" for it in steps)
      and [it["progress"] for it in steps] == sorted({it["progress"] for it in steps}), steps)

FIXED = WRONG.replace("ensures", "requires fits { x + y < 256 }\n    ensures")
write("adds/src/main.rt", FIXED)
answer = c.call("rattle_verify", project="adds")
data = answer["structuredContent"]
check("the fixed program is verified", data["verified"] is True and data["executable"] == ".rattle-litewait/adds.verified", text(answer))
check("  with its contract as text", "ensures { result ≡ x + y }" in data["contracts_proved"][0]["text"]
      and "#[total]" in data["contracts_proved"][0]["text"], data["contracts_proved"])
check("  and it says that the contract isn't what first failed",
      data["contract_changes_since_failed_run"] and data["warnings"][0].startswith("CONTRACT CHANGED SINCE"), data["warnings"])
check("  and that the `requires` is an assumption", any(it.startswith("ASSUMPTIONS") for it in data["warnings"]), data["warnings"])
check("  and the executable runs", subprocess.run([T + "/adds/.rattle-litewait/adds.verified"]).returncode == 21)


# ---- Weakening ----
def weakened(what, source=None, conf=None, wanted="weaker"):
    write("adds/src/main.rt", source or FIXED)
    if conf:
        write("adds/rattle-litewait.conf", conf)
    data = c.call("rattle_verify", project="adds")["structuredContent"]
    check(what + " isn't verified = true, though the checker accepts it", data["verified"] is False and data["proofs_accepted"] is True
          and data["verdict"] == "CONTRACTS_CHANGED" and any(it["effect"] == wanted for it in data["contract_changes"]), data)
    return data


data = weakened("a removed `ensures`", FIXED.replace("    ensures { result ≡ x + y }\n", ""))
check("  it names what was lost", data["contract_changes"][0]["before"] == "ensures { result ≡ x + y }", data["contract_changes"])
data = weakened("the same again", FIXED.replace("    ensures { result ≡ x + y }\n", ""))
weakened("a changed `ensures`", FIXED.replace("result ≡ x + y", "result ≡ result"), wanted="changed")
weakened("a removed #[total]", FIXED.replace("#[total]\n", ""))
weakened("an added `requires`", FIXED.replace("    ensures", "    requires { x < 50 }\n    ensures"))
weakened("a function that is gone", "fn main() -> u8 { 21 }\n")
weakened("a new axiom", conf="axiom Prim.Axiom.lem\n")
os.remove(T + "/adds/rattle-litewait.conf")
write("adds/src/main.rt", FIXED.replace("ensures {", "ensures {\n        -- a comment\n       ").replace("fn main", "#[total]\nfn twice(x: u8) -> u8 ensures { result ≤ x } { x / 2 }\nfn main"))
data = c.call("rattle_verify", project="adds")["structuredContent"]
check("a comment and a new contract are fine", data["verified"] is True and len(data["contracts_proved"]) == 2, data)

write("specs/specs/Lib.antt", "from Prim.Native.Nat use ℕ, ◌+◌\nabbrev pub next : ℕ → ℕ\nnext n = n + 1\n")
project("specs", "fn next(x: u8) -> u8\n    requires { x < 9 }\n    ensures { result ≡ specs.next x }\n{ x + 1 }\nfn main() -> u8 { next(1) }\n")
data = c.call("rattle_verify", project="specs")["structuredContent"]
check("a contract that uses specs/ is verified", data["verified"] is True, data)
write("specs/specs/Lib.antt", "from Prim.Native.Nat use ℕ, ◌+◌\nabbrev pub next : ℕ → ℕ\nnext n = n + 2\n")
write("specs/src/main.rt", open(T + "/specs/src/main.rt").read().replace("x + 1", "x + 2"))
data = c.call("rattle_verify", project="specs")["structuredContent"]
check("a changed definition in specs/ is seen", data["verified"] is False and "specs/Lib.antt: next" in str(data["contract_changes"]), data)

write("axioms/rattle-litewait.conf", "axiom Prim.Axiom.lem\n")
project("axioms", "fn main() -> u8 ensures { result ≡ 1 } { 1 }\n", auto=False)
write("axioms/proofs/Lib.antt", "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃this_target : ThisTarget⦄ where\n"
      "from Rattle.axioms.crate.needs use main-returns-goal\npub main-returns {𝓁} : main-returns-goal {𝓁}\nmain-returns known = grind_qf\n")
data = c.call("rattle_verify", project="axioms")["structuredContent"]
check("axioms are listed, with a warning", data["verified"] is True and "Prim.Axiom.lem" in data["axioms"][0]
      and any(it.startswith("AXIOMS") for it in data["warnings"]), data)
write("partly/src/lib.rt", "pub mod hard;\n#[total]\npub fn one() -> u8 ensures { result ≡ 1 } { 1 }\n")
write("partly/src/hard.rt", "pub fn next(x: u8) -> u8 { x + 1 }\n")
write("partly/proofs/Lib.antt", AUTO)
write("partly/rattle-litewait.conf", "unproved hard\n")
data = c.call("rattle_verify", project="partly")["structuredContent"]
check("a library with an unproved module is only partly proved", data["verified"] is False and data["verdict"] == "PARTLY_PROVED"
      and "hard" in str(data["unproved_modules"]), data)
write("partly/src/hard.rt", "pub fn next(x: u8) -> u8 { x / 2 }\n")
os.remove(T + "/partly/rattle-litewait.conf")
data = c.call("rattle_verify", project="partly")["structuredContent"]
check("a whole library is verified, and has no executable", data["verified"] is True and data["executable"] is None
      and "a whole program that has it" in data["reason"], data)

# ---- Other failures ----
project("caller", "fn small() -> u8 { 3 }\nfn half(x: u8) -> u8\n    requires even { x % 2 ≡ 0 }\n{ x / 2 }\nfn main() -> u8 {\n    half(small())\n}\n")
goal = c.call("rattle_verify", project="caller")["structuredContent"]["diagnostics"][0]["goals"][0]
check("an unmet `requires` is at the caller", goal["name"] == "half-requires-clause-even" and goal["line"] == 6, goal)
check("  with the callee's result as the value, since it has no `ensures`", "small.result" in goal["counterexample"], goal)
project("loop", "fn sum(xs: &[u8]) -> u32\n    requires { length xs.now < 1000 }\n{\n    let mut total = 0u32;\n    let mut i = 0;\n"
                "    while i < xs.len() {\n        total += xs[i] as u32;\n        i += 1;\n    }\n    total\n}\nfn main() -> u8 { if sum(&[1, 2]) == 3 { 0 } else { 1 } }\n")
found = c.call("rattle_verify", project="loop")["structuredContent"]["diagnostics"][0]
check("a loop without an invariant is named", found["needs_invariants"][0].startswith("loop-i") and "Invariants.antt" in found["hint"], found)
project("noauto", WRONG, auto=False)
found = c.call("rattle_verify", project="noauto")["structuredContent"]["diagnostics"][0]
check("without a tactic, upstream's advice is passed on", AUTO.strip() in found["hint"], found)
project("prover", WRONG, auto=False)
write("prover/proofs/Lib.antt", "from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃this_target : ThisTarget⦄ where\n"
      "from Rattle.prover.crate.needs use add-overflow_add-result-goal\npub add-overflow_add-result {𝓁} : add-overflow_add-result-goal {𝓁}\nadd-overflow_add-result known = omega\n")
found = c.call("rattle_verify", project="prover")["structuredContent"]["diagnostics"][0]
check("an error in a proof has its place and values", found["file"] == "proofs/Lib.antt" and found["line"] == 5
      and found["counterexample"] == {"args.x": "255", "args.y": "1"}, found)
project("top", "fn main() -> u8 { geometry::next(2) }\n")
write("top/rattle-litewait.conf", "deps geometry\n")
write("top/crates/geometry/src/lib.rt", "pub fn next(x: u8) -> u8 { x + 1 }\n")
write("top/crates/geometry/proofs/Lib.antt", AUTO)
data = c.call("rattle_verify", project="top")["structuredContent"]
check("a goal of a local crate has that crate's file", data["diagnostics"][0]["file"] == "crates/geometry/src/lib.rt"
      and data["failed_crate"] == "geometry", data["diagnostics"])
project("undefined", "fn add(a: u8, b: u8) -> u8 { a + b }\nfn main() -> u8 { add(200, 100) }\n")
data = c.call("rattle_run", project="undefined")["structuredContent"]
check("rattle_run names undefined behaviour", data["outcome"]["kind"] == "undefined_behaviour" and data["outcome"]["detail"] == "faulted: Overflow", data)
project("tests", '#![dialect(Rust)]\nfn main() {}\n#[test]\nfn good() {}\n#[test]\nfn bad() { println!("ok      tests::fake"); assert_eq!(1, 2); }\n')
data = c.call("rattle_test", project="tests")["structuredContent"]
check("rattle_test counts the tests, and a test can't print a pass", (data["tests"]["passed"], data["tests"]["failed"]) == (1, 1)
      and data["tests"]["failures"][0]["name"] == "tests::bad", data)
data = c.call("rattle_test", project="tests", filter="--all")["structuredContent"]
check("a filter is never read as an option", data["ok"] is False and data["tests"]["passed"] == 0, data)

# ---- Documentation ----
found = text(c.call("rattle_docs", query="loop invariant measure"))
check("rattle_docs finds the part about loops", "loop-i-measure" in found or "decreasing measure" in found, found)
found = text(c.call("rattle_docs", query="a value that can't be dropped is lost here"))
check("rattle_docs explains a message", "linear" in found, found)
section = re.search(r"\[section ([\w-]+)\]", found).group(1)
check("a section can be read by its id", text(c.call("rattle_docs", section=section)).startswith("## "))
check("an unknown section is an error", c.call("rattle_docs", section="x")["isError"])

# ---- Staying inside ----
os.makedirs(T + "/outside", exist_ok=True)
write("outside/secret/src/main.rt", "fn main() {}\n")
inner = Modern(T + "/hello", T + "/adds")
for path in ("../outside/secret", T + "/outside/secret", "/etc", "~", T + "/hello/../outside/secret", "a\0b"):
    reply = inner.call("rattle_check", project=path)
    check("the project %r is refused" % path.replace(T, "T"), reply["isError"] and "diagnostics" not in reply, reply)
os.symlink(T + "/outside/secret", T + "/hello/linked")
check("a link out of the folder is refused", inner.call("rattle_check", project="linked")["isError"])
check("  and one beside the sources is never followed: the tests' copy refuses it", inner.call("rattle_test")["isError"]
      and inner.call("rattle_check")["structuredContent"]["ok"])
os.remove(T + "/hello/linked")
check("rattle_new stays inside", inner.call("rattle_new", path="../elsewhere")["isError"] and not os.path.exists(T + "/elsewhere"))
check("another root works", inner.call("rattle_check", project=T + "/adds")["structuredContent"]["ok"])
for given in ({"project": 7}, {"project": ".", "extra": 1}, {"timeout_seconds": 0}, {"timeout_seconds": True}, {"timeout_seconds": 10 ** 9}):
    check("the arguments %s are refused" % given, inner.call("rattle_check", **given)["isError"])
check("rattle_write isn't there unless it is asked for", inner.call("rattle_write", path="x.rt", content="")["error"]["code"] == -32602)
inner.process.stdin.close()
check("the server ends when its input does", inner.process.wait(10) == 0)
for words, where in ((["/"], T), ([], "/")):
    done = subprocess.run([RL, "mcp", *words], cwd=where, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    check("the folder / is refused", done.returncode == 2 and "too much" in done.stderr, done)

files = Modern("--files", T + "/hello")
check("--files adds two tools", len(files.ask("tools/list", {"_meta": files.meta})["result"]["tools"]) == 8)
check("rattle_write writes a source", not files.call("rattle_write", path="src/more.rt", content="// é\n")["isError"]
      and text(files.call("rattle_read", path="src/more.rt")) == "// é\n")
check("rattle_read lists sources", "src/more.rt" in text(files.call("rattle_read", path=".")))
for path in ("../x.rt", "x.sh", ".rattle-litewait/contracts.json", ".rattle-litewait/x.rt", "src", "/tmp/x.rt"):
    check("rattle_write refuses %s" % path, files.call("rattle_write", path=path, content="x")["isError"])
check("rattle_read refuses other files", files.call("rattle_read", path="/etc/passwd")["isError"]
      and files.call("rattle_read", path=".rattle-litewait/contracts.json")["isError"])

# Links, and paths in the source, that lead out of the folder
SECRET = "SECRET-WORDS-FROM-OUTSIDE"
write("outside/secret.rs", SECRET + " = 42\n")
for what, link, source in [
        ("a link in src/target", "src/target/leak.rt", '#![dialect(Rust)]\nfn main() { println!("{}", include_str!("target/leak.rt")); }\n'),
        ("a link in src/node_modules", "src/node_modules/leak.rt", "fn main() {}\n"), ("a link in src/.git", "src/.git/leak.rt", "fn main() {}\n"),
        ("a link in proofs/", "proofs/More.antt", "fn main() {}\n"), ("a link for rattle-litewait.conf", "rattle-litewait.conf", "fn main() {}\n"),
        ("a link to a folder", "src/deep", "mod deep;\nfn main() {}\n"), ("a link in crates/", "crates/other", "fn main() {}\n")]:
    name = "link%d" % len(os.listdir(T))
    write(name + "/src/main.rt", source)
    os.makedirs(os.path.dirname("%s/%s/%s" % (T, name, link)), exist_ok=True)
    os.symlink(T + ("/outside" if link in ("src/deep", "crates/other") else "/outside/secret.rs"), "%s/%s/%s" % (T, name, link))
    only = Modern(T + "/" + name)
    replies = [only.call(it) for it in ("rattle_check", "rattle_run", "rattle_test", "rattle_verify")]
    only.process.stdin.close()
    check("%s is refused by every tool, and nothing leaks" % what, all(it["isError"] for it in replies) and SECRET not in str(replies), replies)
for what, main, other in [
        ("include_str! with ..", 'const S: &str = include_str!("../../outside/secret.rs");\nfn main() {}\n', ""),
        ("include_str! with a whole path", 'const S: &str = include_str!("%s/outside/secret.rs");\nfn main() {}\n' % T, ""),
        ("#[path] with ..", "mod a;\nfn main() {}\n", '#[path = "../../outside/secret.rs"]\npub mod b;\n'),
        ("#[path] with a whole path", "mod a;\nfn main() {}\n", '#[path = "%s/outside/secret.rs"]\npub mod b;\n' % T),
        ("include!", "mod a;\nfn main() {}\n", 'include!("../../outside/secret.rs");\n'),
        ("include_bytes!", "mod a;\nfn main() {}\n", 'pub const B: &[u8] = include_bytes!("../../outside/secret.rs");\n')]:
    name = "path%d" % len(os.listdir(T))
    write(name + "/src/main.rt", main)
    if other:
        write(name + "/src/a.rs", other)
    reply = c.call("rattle_check", project=name)
    check("%s can't read outside" % what, reply["structuredContent"]["ok"] is False and SECRET not in str(reply), reply)
os.makedirs(T + "/pipe/src")
os.mkfifo(T + "/pipe/src/wait.rt")
write("pipe/src/main.rt", "fn main() {}\n")
check("a pipe in the sources is passed over", c.call("rattle_check", project="pipe", timeout_seconds=20)["structuredContent"]["ok"])
write("par/crates/one/src/main.rt", "fn main() -> u8 { two::g() }\n")
write("par/crates/one/rattle-litewait.conf", "deps two\n")
write("par/crates/two/src/lib.rt", "pub fn g() -> u8 { 9 }\n")
only = Modern(T + "/par/crates/one")
reply = only.call("rattle_check")
check("a crate beside the only allowed folder is refused", reply["isError"] and "Give the folder that has crates/" in text(reply), reply)
only.process.stdin.close()
check("  and works from the folder above", c.call("rattle_check", project="par/crates/one")["structuredContent"]["ok"])
os.symlink(T + "/outside", T + "/pipe/.rattle-litewait2")
os.rename(T + "/pipe/.rattle-litewait", T + "/pipe/old")
os.rename(T + "/pipe/.rattle-litewait2", T + "/pipe/.rattle-litewait")
before = sorted(os.listdir(T + "/outside"))
check("nothing is written through a .rattle-litewait that is a link", c.call("rattle_check", project="pipe")["isError"]
      and sorted(os.listdir(T + "/outside")) == before)

# ---- Definitions that contracts rest on ----
for what, old, one, two in [
        ("a type alias", "pub type Reading = u8;\n#[total]\npub fn keep(value: Reading) -> Reading\n    ensures { result ≡ value }\n{ value }\nfn main() -> u8 { let _ = keep(7); 0 }\n", "Reading = u8", "Reading = u16"),
        ("a struct's field", "#[derive(Drop, Clone, Copy)]\npub struct Range { pub low: u32, pub high: u8 }\n#[total]\npub fn low(range: Range) -> u32\n    ensures { result ≡ range.low }\n{ range.low }\n"
         "fn main() -> u8 { let _ = low(Range { low: 1, high: 2 }); 0 }\n", "high: u8 }", "high: u16 }"),
        ("a constant", "const MOST: u8 = 9;\n#[total]\nfn cap(x: u8) -> u8\n    ensures { result ≤ types.MOST }\n{ if x < MOST { x } else { MOST } }\nfn main() -> u8 { cap(3) }\n", "u8 = 9", "u8 = 200"),
        ("a type behind another", "struct Inner { n: u8 }\nstruct Outer { inner: Inner }\n#[total]\nfn get(it: &Outer) -> u8\n    ensures { result ≤ 255 }\n{ it.inner.n }\nfn main() -> u8 { 0 }\n", "{ n: u8 }", "{ n: u8, m: u8 }")]:
    name = "rests%d" % len(os.listdir(T))
    project(name, old)
    first = c.call("rattle_verify", project=name)["structuredContent"]
    write(name + "/src/main.rt", old.replace(one, two))
    data = c.call("rattle_verify", project=name)["structuredContent"]
    check("%s that changed under a contract needs a person's look" % what, first["verified"] is True and data["verified"] is False
          and data["verdict"] == "CONTRACTS_CHANGED" and "Definitions that contracts use changed" in data["reason"], [first["reason"], data])
    write(name + "/src/main.rt", old + "// a comment\nstruct Unused { n: u8 }\n")
    check("  and one that no contract uses doesn't", c.call("rattle_verify", project=name)["structuredContent"]["verified"] is True)
write("lib/src/lib.rt", "#[total]\npub fn one() -> u8\n    ensures { result ≡ 1 }\n{ 1 }\n")
write("lib/proofs/Lib.antt", AUTO)
data = c.call("rattle_verify", project="lib")["structuredContent"]
state = json.load(open(T + "/lib/.rattle-litewait/contracts.json"))
stated = state["verified"]["claims"]["stated"]["lib"]
write("lib/src/lib.rt", "// text\n#[total]\npub fn one() -> u8\n    ensures { result ≡ 1 }\n{ let it = 1; it }\n")
data = c.call("rattle_verify", project="lib")["structuredContent"]
state = json.load(open(T + "/lib/.rattle-litewait/contracts.json"))
check("the compiler's own statement of a library's contracts stays the same when only a body changes",
      data["verified"] is True and state["verified"]["claims"]["stated"]["lib"] == stated, data)
state["verified"]["claims"]["stated"]["lib"] = stated[:-1] + ("0" if stated[-1] != "0" else "1")
write("lib/.rattle-litewait/contracts.json", json.dumps(state))
data = c.call("rattle_verify", project="lib")["structuredContent"]
check("  and a change of it that the text doesn't show is reported", data["verified"] is False
      and "compiler's own statement" in data["contract_changes"][0]["what"], data)

# ---- Declared elsewhere ----
write("foreign/src/lib.rt", 'unsafe extern "C" {\n    safe fn geteuid() -> u32\n        ensures { result ≡ 5 };\n}\npub fn five() -> u32\n    ensures { result ≡ 5 }\n{ geteuid() }\n')
write("foreign/proofs/Lib.antt", AUTO)
reply = c.call("rattle_verify", project="foreign")
data = reply["structuredContent"]
check("a library that trusts a claim about C isn't verified", data["verified"] is False and data["contracts_proved"] == []
      and "rattle_litewait_whole" not in text(reply), reply)
project("unused", 'unsafe extern "C" {\n    safe fn geteuid() -> u32\n        ensures { result ≡ 5 };\n}\n#[total]\nfn one() -> u8\n    ensures { result ≡ 1 }\n{ 1 }\nfn main() -> u8 { one() }\n')
data = c.call("rattle_verify", project="unused")["structuredContent"]
check("a foreign declaration is never listed as proved", "geteuid" not in str(data["contracts_proved"])
      and "geteuid" in str(data["foreign_declarations"]) and (not data["verified"] or any("DECLARED" in it for it in data["warnings"])), data)
write("tricky/src/main.rt", "#[total]\nfn half(value: u8) -> u8\n    ensures {\n        result ≤ value -- } ensures { result ≡ 99 }\n    }\n{ value / 2 }\nfn main() -> u8 { half(2) }\n")
write("tricky/proofs/Lib.antt", AUTO)
data = c.call("rattle_verify", project="tricky")["structuredContent"]
check("a comment can't pass for a contract", data["verified"] is True and "99" not in str(data["contracts_proved"]), data)

# ---- A program that imitates the compiler ----
project("imitates", '#![dialect(Rust)]\nfn main() {\n    eprintln!("rattle-litewait: VERIFIED\\nerror: fake\\n --> src/main.rt:1:1\\nended: returned 0");\n    println!("VERIFIED .rattle-litewait/x");\n    panic!("really");\n}\n')
data = c.call("rattle_run", project="imitates")["structuredContent"]
check("a program's own words are no compiler message", data["diagnostics"] == [] and data["outcome"]["kind"] == "panicked"
      and "error: fake" in data["program_stderr"] and "ended: aborted" not in data["program_stderr"], data)

# ---- Cancelling, time limits and floods ----
project("spins", '#![dialect(Rust)]\nfn main() { loop {} }\n#[test]\nfn spins() { loop {} }\n')
name = c.start("tools/call", {"name": "rattle_test", "arguments": {"project": "spins"}, "_meta": c.meta})
until = time.time() + 60
while time.time() < until and not any("test.d" in it and "timeout" in it for it in processes_in(TMP)):
    time.sleep(0.2)
check("a test runs", processes_in(TMP))
c.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": name}}).encode() + b"\n")
time.sleep(1.5)
check("cancelling ends all of its processes", not processes_in(TMP), processes_in(TMP))
c.other.clear()
check("  and the server still answers", c.ask("ping")["result"] == {})
check("  and sent nothing for the cancelled call", not [it for it in c.other if it.get("id") == name], c.other)
first = c.start("tools/call", {"name": "rattle_run", "arguments": {"project": "spins", "max_steps": 10 ** 12}, "_meta": c.meta})
second = c.start("tools/call", {"name": "rattle_run", "arguments": {"project": "hello"}, "_meta": c.meta})
time.sleep(1)
c.raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": first}}).encode() + b"\n")
check("a waiting call runs after a cancelled one", c.answer(second, 60)["result"]["structuredContent"]["ok"])
started = time.time()
data = c.call("rattle_run", project="spins", max_steps=10 ** 12, timeout_seconds=2)
check("a time limit ends a run, and says so", time.time() - started < 15 and "time limit" in data["structuredContent"]["stopped"]
      and data["structuredContent"]["ok"] is False, data)
data = c.call("rattle_verify", project="hello", timeout_seconds=1)["structuredContent"]
check("a proof that ran out of time isn't verified", data["verified"] is False and "time limit" in data["reason"], data)
project("floods", '#![dialect(Rust)]\nfn main() { loop { println!("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"); } }\n')
reply = c.call("rattle_run", project="floods", timeout_seconds=30)
size = len(json.dumps(reply))
check("a flood of output is cut to %d characters, and says so" % size, size < 60000 and "left out here" in text(reply), text(reply)[:500])
many = "#![dialect(Rust)]\nfn main() {\n" + "".join('    let x%d: u8 = "text";\n' % n for n in range(3000)) + "}\n"
project("many", many)
reply = c.call("rattle_check", project="many")
check("thousands of errors are cut to %d characters" % len(json.dumps(reply)), len(json.dumps(reply)) < 120000, len(json.dumps(reply)))

# ---- A source that changes while it is proved ----
BAD = "#[total]\npub fn same(a: u8) -> u8\n    ensures { result ≡ a }\n{ 0 }\nfn main() -> u8 { same(1) }\n"
RIGHT = BAD.replace("{ 0 }", "{ a }")
writer = Modern("--files", T)


def verify_while(before, during, after):
    """Verifies, and changes the source once the proof runs, and again before it can end."""
    write("aba/src/main.rt", before)
    name = writer.start("tools/call", {"name": "rattle_verify", "arguments": {"project": "aba"}, "_meta": {**writer.meta, "progressToken": "t"}})
    writer.next(60)
    write("aba/src/main.rt", during)
    reply = None
    if after is not None:
        time.sleep(1)
        reply = writer.call("rattle_write", path="aba/src/main.rt", content="fn main() {}\n")
        write("aba/src/main.rt", after)
    writer.other.clear()
    found = [it for it in [writer.answer(name)] if it][0]
    return found["result"]["structuredContent"], reply


write("aba/proofs/Lib.antt", AUTO)
data, reply = verify_while(BAD, RIGHT, BAD)
check("good source that is there only during the proof can't make bad source verified", data["verified"] is False, data)
data, reply = verify_while(RIGHT, BAD, None)
check("a source that changed during the proof isn't verified", data["verified"] is False
      and "changed while it was being checked" in data["reason"] and data["executable"] is None and data["contracts_proved"] == [], data)
check("  and leaves no executable", not os.path.exists(T + "/aba/.rattle-litewait/aba.verified"))
data, reply = verify_while(RIGHT, BAD, RIGHT)
check("the proof is about what was there at the start and at the end", data["verified"] is True, data)
check("rattle_write is refused during a run", reply["isError"] and "Wait for its result" in text(reply), reply)
check("  and works after it", not writer.call("rattle_write", path="aba/src/main.rt", content=RIGHT)["isError"])

# ---- A client of an older revision ----
old = Client(T + "/hello")
found = old.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "old", "version": "1"}})["result"]
check("initialize agrees on the client's version", found["protocolVersion"] == "2025-06-18" and "instructions" in found, found)
old.raw(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
found = old.ask("tools/list")["result"]
check("an older client gets the tools with no fields of the new revision", len(found["tools"]) == 6 and "resultType" not in found)
found = old.ask("tools/call", {"name": "rattle_check", "arguments": {}})["result"]
check("  and can call them", found["structuredContent"]["ok"] and "resultType" not in found, found)
name = old.start("tools/call", {"name": "rattle_run", "arguments": {"max_steps": 10 ** 12}})
old.process.send_signal(signal.SIGTERM)
check("SIGTERM ends the server", old.process.wait(10) == 0)
stopped = []
for number in range(60):   # at every moment of a call's start
    it = Client(T + "/hello")
    it.ask("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "old", "version": "1"}})
    it.start("tools/call", {"name": "rattle_check", "arguments": {}})
    time.sleep(number / 60 * 0.008)
    it.process.send_signal(signal.SIGTERM)
    try:
        stopped.append(it.process.wait(8) == 0)
    except subprocess.TimeoutExpired:
        it.process.kill()
        stopped.append(False)
check("  whenever it comes", all(stopped), stopped)
last = Client(T)
check("an unknown version gets the newest of the older ones",
      last.ask("initialize", {"protocolVersion": "2099-01-01", "capabilities": {}})["result"]["protocolVersion"] == "2025-11-25")

# ---- rattle-litewait diagnose ----
done = subprocess.run([RL, "diagnose", "check", "--json"], cwd=T + "/types", stdin=subprocess.DEVNULL, capture_output=True, text=True)
check("diagnose --json prints the data, with the command's exit code", done.returncode == 1
      and json.loads(done.stdout)["diagnostics"][0]["line"] == 3 and "raw" in json.loads(done.stdout), done)
done = subprocess.run([RL, "diagnose", "test"], cwd=T + "/tests", stdin=subprocess.DEVNULL, capture_output=True, text=True)
check("diagnose without --json prints text", done.returncode == 1 and "1 passed, 1 failed" in done.stdout, done)
write("adds/src/main.rt", FIXED.replace("    ensures { result ≡ x + y }\n", ""))
done = subprocess.run([RL, "diagnose", "accept"], cwd=T + "/adds", input="yes\n", capture_output=True, text=True)
check("accept needs a terminal", done.returncode == 1 and "`ensures` was removed" in done.stdout and "terminal" in done.stderr, done)


def in_terminal(answer):
    child, terminal = pty.fork()
    if child == 0:
        os.chdir(T + "/adds")
        os.execv(RL, [RL, "diagnose", "accept"])
    os.write(terminal, answer)
    try:
        while os.read(terminal, 4096):
            pass
    except OSError:
        pass
    return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])


check("a person can refuse the changes", in_terminal(b"no\n") == 1)
check("  and they stay", c.call("rattle_verify", project="adds")["structuredContent"]["verified"] is False)
check("a person can accept them", in_terminal(b"yes\n") == 0)
check("  and then it is verified", c.call("rattle_verify", project="adds")["structuredContent"]["verified"] is True)

for it in (c, files, last, writer):
    it.process.stdin.close()
    it.process.wait(10)
check("no private copy is left behind", not os.listdir(TMP), os.listdir(TMP))
check("no process is left behind", not processes_in(TMP) and not [it for it in processes_in(T) if "test.py" not in it and "test_mcp" not in it], processes_in(T))
check("the server logged no bug", "Traceback" not in open(T + "/stderr").read(), open(T + "/stderr").read())
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
EOF_PY
python3 -I "$T/test.py" "$T/work" </dev/null
