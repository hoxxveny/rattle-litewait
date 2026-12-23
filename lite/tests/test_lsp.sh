#!/usr/bin/env bash
# test_lsp.sh BUNDLE: drives the real `rattle-litewait lsp` over stdio, with the real compiler and proof checker of a bundle
# that has proofs. Then it checks the VS Code extension's files, and runs its code against a stand-in for VS Code's API, if
# there is a `node`. VS Code itself isn't run. It takes about a minute, and writes only in a temporary folder.
set -uo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
[ $# = 1 ] || { echo "usage: test_lsp.sh BUNDLE" >&2; exit 2; }
RATTLE_LITEWAIT_HOME=$(cd "$1" && pwd) || exit 2
export RATTLE_LITEWAIT_HOME RATTLE_LITEWAIT_BIN=$LITE/bin/rattle-litewait
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir "$T/work" "$T/tmp"
export TMPDIR=$T/tmp   # where the server makes its private copies
status=0
cat > "$T/test.py" <<'EOF_PY'
import json, os, queue, subprocess, sys, threading, time
from urllib.parse import quote

RL, T = os.environ["RATTLE_LITEWAIT_BIN"], os.path.realpath(sys.argv[1])
passed = failed = 0


def check(what, truth, about=""):
    global passed, failed
    if truth:
        passed += 1
        print("ok   " + what, flush=True)
    else:
        failed += 1
        print("FAIL %s\n       %s" % (what, str(about)[:3000]), flush=True)


def write(path, data):
    path = os.path.join(T, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        file.write(data)


def uri(path):
    return "file://" + quote(os.path.join(T, path))


class Editor:
    def __init__(self, options=None, progress=True):
        self.process = subprocess.Popen([RL, "lsp"], cwd=T, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(T + "/stderr", "ab"))
        self.messages, self.count, self.log = queue.Queue(), 0, []
        self.diagnostics, self.status, self.versions = {}, {}, {}
        threading.Thread(target=self.read, daemon=True).start()
        self.answer = self.ask("initialize", {"processId": None, "rootUri": uri(""), "initializationOptions": options,
                                              "capabilities": {"window": {"workDoneProgress": progress},
                                                               "workspace": {"didChangeWatchedFiles": {"dynamicRegistration": True}}}})
        self.tell("initialized", {})

    def read(self):
        while True:
            size = 0
            while True:
                line = self.process.stdout.readline()
                if not line:
                    return self.messages.put(None)
                if line == b"\r\n":
                    break
                if line.lower().startswith(b"content-length:"):
                    size = int(line.split(b":")[1])
            self.messages.put(json.loads(self.process.stdout.read(size)))

    def raw(self, data):
        self.process.stdin.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        self.process.stdin.flush()

    def tell(self, method, params):
        self.raw(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}).encode())

    def next(self, seconds):
        message = self.messages.get(timeout=seconds)
        self.log.append(message)
        if message and message.get("method") == "textDocument/publishDiagnostics":
            self.diagnostics[message["params"]["uri"]] = message["params"]["diagnostics"]
        elif message and message.get("method") == "rattle/status":
            self.status[message["params"]["project"]] = message["params"]
        elif message and "method" in message and "id" in message:
            self.raw(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": None}).encode())
        return message

    def ask(self, method, params):
        self.count += 1
        self.raw(json.dumps({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params}).encode())
        while True:
            message = self.next(60)
            if message.get("id") == self.count and "method" not in message:
                return message

    def until(self, truth, seconds=120):
        end = time.time() + seconds
        while not truth():
            try:
                self.next(max(0.1, end - time.time()))
            except queue.Empty:
                return False
            if time.time() > end:
                return False
        return True

    def open(self, path):
        with open(os.path.join(T, path), encoding="utf-8") as file:
            self.tell("textDocument/didOpen", {"textDocument": {"uri": uri(path), "languageId": "rattle", "version": 1, "text": file.read()}})

    def change(self, path, text):
        self.tell("textDocument/didChange", {"textDocument": {"uri": uri(path), "version": 2}, "contentChanges": [{"text": text}]})

    def save(self, path, text):
        self.change(path, text)
        write(path, text)
        self.tell("textDocument/didSave", {"textDocument": {"uri": uri(path)}})

    def verify(self, path):
        return self.ask("workspace/executeCommand", {"command": "rattle.verify", "arguments": [uri(path)]})

    def state(self, name):
        return self.status.get(uri(name), {}).get("state")


AUTO = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"
GOOD = "#[total]\npub fn half(x: u8) -> u8\n    ensures { result ≤ x }\n{\n    x / 2\n}\nfn main() -> u8 {\n    half(4)\n}\n"
WRONG = GOOD.replace("x / 2", "x + 1")

e = Editor()
capabilities = e.answer["result"]["capabilities"]
check("initialize gives the capabilities", capabilities["hoverProvider"] and "rattle.verify" in capabilities["executeCommandProvider"]["commands"])

# ---- Checking ----
write("a b/src/main.rt", '#![dialect(Rust)]\nfn main() -> u8 {\n    let s = "é𝔽"; let x: u8 = "text"; let m: HashMap<u8, u8> = 1;\n    0\n}\n')
main = "a b/src/main.rt"
e.open(main)
check("opening a file shows its type errors", e.until(lambda: len(e.diagnostics.get(uri(main), [])) >= 2), e.diagnostics)
first = e.diagnostics[uri(main)][0]
check("  at the right place, in UTF-16", first["range"] == {"start": {"line": 2, "character": 31}, "end": {"line": 2, "character": 37}}, first)
other = e.diagnostics[uri(main)][1]
actions = e.ask("textDocument/codeAction", {"textDocument": {"uri": uri(main)}, "range": other["range"], "context": {"diagnostics": []}})["result"]
check("a name that upstream suggests is a quick fix", any("std::collections::HashMap" in it["title"] for it in actions), actions)
e.save(main, '#![dialect(Rust)]\nfn main() -> u8 {\n    0\n}\n')
check("saving a fix clears them", e.until(lambda: e.diagnostics.get(uri(main)) == []), e.diagnostics)

# ---- Proving ----
write("p/src/main.rt", WRONG)
main = "p/src/main.rt"
e.open(main)
check("a file that was opened isn't called verified", e.until(lambda: e.state("p")) and e.state("p") == "unknown", e.status)
e.verify(main)
check("the state is verifying", e.until(lambda: e.state("p") == "verifying"))
check("  and then failed", e.until(lambda: e.state("p") == "failed"), e.status)
found = e.diagnostics.get(uri(main), [])
check("each goal is a problem on its own line", {it["code"]: it["range"]["start"] for it in found} ==
      {"overflow_add-result": {"line": 4, "character": 4}, "returns": {"line": 4, "character": 4}}, found)
hover = e.ask("textDocument/hover", {"textDocument": {"uri": uri(main)}, "position": {"line": 4, "character": 6}})["result"]
check("hover shows the goal", "Not proved" in hover["contents"]["value"] and "args" in hover["contents"]["value"], hover)
check("hover elsewhere shows nothing", e.ask("textDocument/hover", {"textDocument": {"uri": uri(main)}, "position": {"line": 0, "character": 0}})["result"] is None)
actions = e.ask("textDocument/codeAction", {"textDocument": {"uri": uri(main)}, "range": found[0]["range"], "context": {"diagnostics": []}})["result"]
changes = actions[0]["edit"]["documentChanges"] if actions else []
check("with no tactic, a quick fix makes proofs/Lib.antt", changes and changes[0] == {"kind": "create", "uri": uri("p/proofs/Lib.antt"), "options": {"ignoreIfExists": True}}
      and changes[1]["edits"][0]["newText"] == AUTO, actions)
write("p/proofs/Lib.antt", changes[1]["edits"][0]["newText"] if changes else "")
e.tell("workspace/didChangeWatchedFiles", {"changes": [{"uri": uri("p/proofs/Lib.antt"), "type": 1}]})
check("a new file on the disk makes the state stale", e.until(lambda: e.state("p") == "stale"), e.status)
e.verify(main)
check("the tactic then gives the values at which it fails", e.until(lambda: "= 255" in str(e.diagnostics.get(uri(main)))), e.diagnostics)
e.until(lambda: e.state("p") == "failed")
hover = e.ask("textDocument/hover", {"textDocument": {"uri": uri(main)}, "position": {"line": 4, "character": 6}})["result"]["contents"]["value"]
check("  and hover shows them", "`args.x` = `255`" in hover, hover)

e.save(main, GOOD)
e.verify(main)
check("the fixed program is verified", e.until(lambda: e.state("p") == "verified"), e.status)
check("  with its contract", "ensures { result ≤ x }" in str(e.status[uri("p")]["contracts"]), e.status)
check("  and no problems are left", e.diagnostics.get(uri(main)) == [], e.diagnostics)
steps = [it["params"]["value"]["kind"] for it in e.log if it and it.get("method") == "$/progress"]
check("progress begins and ends for every run", steps.count("begin") == steps.count("end") > 3 and "report" in steps, steps)

# ---- Stale ----
e.change(main, GOOD + " ")
started = time.time()
check("typing one character makes it stale at once", e.until(lambda: e.state("p") == "stale", 5) and time.time() - started < 1, e.status)
check("unsaved text can't be verified", "save the files first" in e.verify(main).get("error", {}).get("message", ""))
e.save(main, GOOD)
check("saving the very text that was verified brings it back", e.until(lambda: e.state("p") == "verified", 20), e.status)
write("p/src/main.rt", GOOD + "// changed by another program\n")
e.tell("workspace/didChangeWatchedFiles", {"changes": [{"uri": uri("p/src/main.rt"), "type": 2}]})
check("another program's change makes it stale", e.until(lambda: e.state("p") == "stale", 20), e.status)
e.change(main, GOOD + "// changed by another program\n")   # the editor loads it, and it has nothing to save
check("  and it can be verified without saving", "error" not in e.verify(main) and e.until(lambda: e.state("p") == "verified"), e.status)

# ---- Cancelling ----
e.save(main, GOOD + "// 2\n")
e.verify(main)
e.until(lambda: e.state("p") == "verifying")
e.change(main, GOOD + "// 3\n")
check("a change ends a proof run about older text", e.until(lambda: e.state("p") == "stale", 10), e.status)
time.sleep(1)
left = [it for it in os.listdir("/proc") if it.isdigit() and os.path.exists("/proc/%s/cwd" % it)
        and os.readlink("/proc/%s/cwd" % it).startswith(os.environ["TMPDIR"])]
check("  and leaves no process", not left, left)
e.log.clear()
for number in range(5):
    e.save(main, GOOD + "// save %d\n" % number)
e.verify(main)
check("after many saves, the last text is the one that is proved", e.until(lambda: e.state("p") == "verified"), e.status)
e.verify(main)
e.until(lambda: e.state("p") == "verifying")
token = [it["params"]["token"] for it in e.log if it and it.get("method") == "$/progress" and it["params"]["value"]["kind"] == "begin"
         and "proving" in it["params"]["value"]["title"]][-1]
e.tell("window/workDoneProgress/cancel", {"token": token})
check("the editor's cancel button ends a run, and the old answer still holds", e.until(lambda: e.state("p") == "verified", 10), e.status)

# ---- Contracts ----
e.save(main, GOOD.replace("    ensures { result ≤ x }\n", ""))
e.verify(main)
check("a removed contract isn't shown as verified", e.until(lambda: e.state("p") == "changed"), e.status)
check("  but as a warning at the function", any(it["severity"] == 2 and "ensures" in it["message"] and it["range"]["start"]["line"] == 1
                                                for it in e.diagnostics[uri(main)]), e.diagnostics)
e.ask("workspace/executeCommand", {"command": "rattle.acceptContracts", "arguments": [uri(main)]})
check("the person can accept it", e.until(lambda: e.state("p") == "verified"), e.status)

# ---- Local crates, and proving on save ----
e.ask("shutdown", None)
e.tell("exit", None)
check("shutdown and exit end the server with 0", e.process.wait(10) == 0)
write("top/src/main.rt", "fn main() -> u8 { geometry::next(2) }\n")
write("top/rattle-litewait.conf", "deps geometry\n")
inner = "top/crates/geometry/src/lib.rt"
write(inner, "pub fn next(x: u8) -> u8 { x }\n")
write("top/crates/geometry/proofs/Lib.antt", AUTO)
e = Editor({"verifyOnSave": True}, progress=False)
e.open(inner)
e.save(inner, "pub fn next(x: u8) -> u8 { x + 1 }\n")
check("saving proves, if that is on, and a crate's goals are in its own file",
      e.until(lambda: "overflow_add-result" in str(e.diagnostics.get(uri(inner)))), e.diagnostics)
check("  under the program that uses it", e.until(lambda: e.state("top") == "failed"), e.status)
check("no progress for an editor that can't show it", not [it for it in e.log if it and it.get("method") == "$/progress"])

# ---- Malformed messages ----
e.raw(b"this is not JSON")
check("text that isn't JSON gives -32700", e.until(lambda: any(it and it.get("error", {}).get("code") == -32700 for it in e.log), 10))
e.raw(b"[1, 2]")
e.process.stdin.write(b"Nonsense: x\r\n\r\nContent-Length: abc\r\n\r\n")
e.tell("textDocument/didChange", {"wrong": 1})
e.tell("textDocument/didOpen", {"textDocument": {"uri": "untitled:x", "text": "", "languageId": "rattle", "version": 1}})
e.tell("textDocument/didOpen", {"textDocument": {"uri": "file:///no/such/file.rt", "text": "", "languageId": "rattle", "version": 1}})
check("an unknown request is -32601", e.ask("textDocument/definition", {})["error"]["code"] == -32601)
check("a request with wrong parameters is -32602", e.ask("textDocument/hover", {})["error"]["code"] == -32602)
check("an unknown command is refused", "error" in e.ask("workspace/executeCommand", {"command": "rm", "arguments": []}))
e.process.stdin.close()
check("the server ends when its input does", e.process.wait(10) in (0, 1))
check("no private copy is left behind", not os.listdir(os.environ["TMPDIR"]), os.listdir(os.environ["TMPDIR"]))
check("the server logged no bug", "Traceback" not in open(T + "/stderr").read(), open(T + "/stderr").read())
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
EOF_PY
python3 -I "$T/test.py" "$T/work" </dev/null || status=1
if command -v node >/dev/null 2>&1; then
  bash "$LITE/../editors/vscode/test/test.sh" </dev/null || status=1
else
  echo "skipped: no node, so the VS Code extension wasn't tested"
fi
exit $status
