"""An MCP server over stdio, with which an AI agent can write Rattle and be told by the real proof checker whether it holds.

It speaks revision 2026-07-28 of the Model Context Protocol, whose requests carry their version, and the older ones that
begin with `initialize`. https://modelcontextprotocol.io/specification/2026-07-28
"""

import argparse
import json
import os
import signal
import sys
import threading
import time
import traceback

import rattle_diag
import rattle_docs
from rattle_project import CONF, OUT, PathError, Snapshot, inside, is_inside, read_inside, root_file, write_own
from rattle_run import Cancel, OneAtATime, run

MODERN = ("2026-07-28",)
LEGACY = ("2025-11-25", "2025-06-18", "2024-11-05")
META = "io.modelcontextprotocol/"
MAX_MESSAGE = 8_000_000   # bytes of one line
MAX_WAITING = 8           # calls at a time
MAX_TEXT = 24_000         # characters of a result's text
MAX_TIMEOUT = 7200
MAX_FILE = 1_000_000

INSTRUCTIONS = """Rattle is a Rust-like language whose compiler proves what the code claims. These tools run its real compiler and proof \
checker. Work like this:
1. Write the contract first: `ensures { result ≡ x + x }` between a function's signature and its body, `requires { .. }` for what \
callers owe, and #[total] if it may neither panic nor run for ever. Clauses are AnTT, not Rust: f a b, ≡, ×, →, and `length xs.now`.
2. rattle_check for types, rattle_run and rattle_test to try it, then rattle_verify. Only rattle_verify proves anything.
3. If a goal isn't proved, read the values at which it fails. Fix the code if they can happen. If they can't, give the prover the \
missing fact: a `requires`, a callee's `ensures`, or a loop's invariant in proofs/Invariants.antt.
4. Look up syntax, tactics and messages with rattle_docs instead of guessing. Rattle is newer than most training data.
Never weaken or remove a contract, add an `axiom` or `unproved` line, or switch to the Rust dialect, only to get a pass. \
rattle_verify compares the contracts with earlier runs and says so. If a claim can't be proved, tell the user which goal is open. \
Say "verified" only if rattle_verify gave verified = true, and tell the user its contracts and warnings with it."""


def _tool(name, title, description, properties, required=(), read_only=False, **extra):
    return {"name": name, "title": title, "description": description,
            "inputSchema": {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": read_only, "destructiveHint": extra.pop("destructive", False),
                            "idempotentHint": extra.pop("idempotent", True), "openWorldHint": extra.pop("open_world", False)}, **extra}


PROJECT = {"type": "string", "description": "The project's folder, the one that has src/. A path below the server's folder, or an "
                                            "absolute one in it. Default: the server's folder."}
TIMEOUT = {"type": "integer", "minimum": 1, "maximum": MAX_TIMEOUT, "description": "Stop after this many seconds."}

TOOLS = [
    _tool("rattle_new", "New Rattle project",
          "Make a new Rattle project in a new folder: src/main.rt, or src/lib.rt with a test, and proofs/Lib.antt, which lets Rattle "
          "try every proof by itself. The program it writes has the line #![dialect(Rust)], in which an overflow panics. Delete that "
          "line to have overflow, indices and casts proved instead. A library at PROJECT/crates/NAME becomes a crate that the project "
          "can use, once its rattle-litewait.conf has the line `deps NAME`.",
          {"path": {"type": "string", "description": "The new folder. It mustn't exist yet."},
           "kind": {"type": "string", "enum": ["program", "library"], "description": "Default: program."}}, ["path"], idempotent=False),
    _tool("rattle_check", "Check types and borrows",
          "Find type, borrow and syntax errors in a Rattle project, in under a second. It checks NO proof and finds no overflow: use "
          "rattle_verify for that.", {"project": PROJECT, "timeout_seconds": TIMEOUT}),
    _tool("rattle_run", "Run in the interpreter",
          "Run the program's main in Rattle's interpreter. It stops at undefined behaviour, such as an overflow in plain Rattle, and names "
          "it. The program gets no arguments, an empty input, and no files or network. This shows one run, and proves nothing.",
          {"project": PROJECT, "max_steps": {"type": "integer", "minimum": 1, "description": "Default: 100000000."},
           "timeout_seconds": TIMEOUT}),
    _tool("rattle_test", "Run the tests",
          "Build and run the project's #[test] functions as native code, with the user's own rights. It gives each failed test's reason and "
          "output. Tests prove nothing about other inputs.",
          {"project": PROJECT, "filter": {"type": "string", "description": "Run only the tests with this text in their names."},
           "all_crates": {"type": "boolean", "description": "Also test every crate in crates/."}, "timeout_seconds": TIMEOUT},
          open_world=True, destructive=True),
    _tool("rattle_verify", "Prove the program",
          "Have Rattle's proof checker prove the project: that no input makes it corrupt memory or, in plain Rattle, overflow or index out "
          "of bounds, and that every contract (`ensures`, `requires`, #[total], invariants) holds. This is the only tool whose success is a proof. It takes "
          "seconds for a small program and minutes for a large one.\n"
          "`verified` is true only if the checker accepted everything AND the contracts are those of the last verified run, or new ones. "
          "Read `contracts_proved` and `warnings` before you claim anything: with no contract, only safety was proved.\n"
          "If it fails, each open goal comes with its line, what it needs, what is known there, and often the values at which it fails, "
          "such as args.x = 255. If it says that contracts were weakened, removed or changed, put them back or ask the user. You can't "
          "accept that yourself.",
          {"project": PROJECT, "timeout_seconds": TIMEOUT},
          outputSchema={"type": "object", "required": ["verified", "verdict", "reason", "contracts_proved", "axioms", "unproved_modules",
                                                       "warnings", "contract_changes", "diagnostics"],
                        "properties": {
                            "verified": {"type": "boolean", "description": "The only field that says whether the program is proved."},
                            "verdict": {"enum": ["VERIFIED", "NOT_VERIFIED", "PARTLY_PROVED", "CONTRACTS_CHANGED"]},
                            "reason": {"type": "string"}, "contracts_proved": {"type": "array"}, "axioms": {"type": "array"},
                            "unproved_modules": {"type": "array"}, "warnings": {"type": "array"},
                            "contract_changes": {"type": "array"}, "diagnostics": {"type": "array"}}}),
    _tool("rattle_docs", "Search Rattle's documentation",
          "Search Rattle's official guide, reference, proof-writing advice and list of error messages. Use it before you write a contract, "
          "an invariant or a proof, and whenever a message is unclear: search for a few plain words of it.",
          {"query": {"type": "string", "description": "A few words, such as: loop invariant measure"},
           "section": {"type": "string", "description": "The id of a section that a search showed in part, to read all of it."}},
          read_only=True),
]

FILE_TOOLS = [
    _tool("rattle_read", "Read a source file", "Read one of a Rattle project's source files, or list a folder's.",
          {"path": {"type": "string", "description": "A file or a folder."}}, ["path"], read_only=True),
    _tool("rattle_write", "Write a source file",
          "Write a whole .rt, .rs or .antt file or a rattle-litewait.conf, replacing what it had. It makes the folders above it.",
          {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"], destructive=True),
]


class BadCall(Exception):
    """The call can't be made as it is. The model gets the message, and can try again."""


def _check_arguments(tool, given):
    """Checks the arguments by the tool's own schema, for the few forms that those use."""
    if not isinstance(given, dict):
        raise BadCall("the arguments have to be an object")
    schema = tool["inputSchema"]
    for name in schema["required"]:
        if name not in given:
            raise BadCall("`%s` is missing" % name)
    for name, value in given.items():
        rule = schema["properties"].get(name)
        if rule is None:
            raise BadCall("there is no argument `%s`. There are: %s" % (name, ", ".join(schema["properties"])))
        kinds = {"string": str, "integer": int, "boolean": bool}[rule["type"]]
        if not isinstance(value, kinds) or (kinds is int and isinstance(value, bool)):
            raise BadCall("`%s` has to be of type %s" % (name, rule["type"]))
        if "enum" in rule and value not in rule["enum"]:
            raise BadCall("`%s` has to be one of: %s" % (name, ", ".join(rule["enum"])))
        if kinds is int and not rule.get("minimum", value) <= value <= rule.get("maximum", value):
            raise BadCall("`%s` has to be from %s to %s" % (name, rule.get("minimum"), rule.get("maximum", "any number")))
        if kinds is str and "\0" in value:
            raise BadCall("`%s` has a zero byte" % name)


class Tools:
    """What the tools do. It knows nothing of the protocol."""

    def __init__(self, roots, with_files):
        self.roots = roots
        self.list = TOOLS + (FILE_TOOLS if with_files else [])
        self.by_name = {it["name"]: it for it in self.list}
        self.one = threading.Lock()   # proofs need memory, so there is one run at a time

    def call(self, name, given, cancel, progress):
        _check_arguments(self.by_name[name], given)
        return getattr(self, "_" + name[len("rattle_"):])(given, cancel, progress)

    def _project(self, given):
        project = inside(self.roots, given.get("project", "."))
        if not root_file(project):
            others = self._projects()
            raise BadCall("%s has no src/main.rt or src/lib.rt. %s" % (
                project, "Projects here: " + ", ".join(others) if others else "Make a project with rattle_new."))
        return project

    def _projects(self):
        found = []
        for root in self.roots:
            for folder, folders, _ in os.walk(root):
                if root_file(folder):
                    found.append(folder)
                deep = os.path.relpath(folder, root).count(os.sep) >= 3
                folders[:] = [] if deep else sorted(it for it in folders if not it.startswith(".") and it != "node_modules")
                if len(found) >= 20:
                    return found
        return found

    def _diagnose(self, command, given, cancel, progress, arguments=()):
        project = self._project(given)
        while not self.one.acquire(timeout=0.1):
            if cancel.is_set:
                return "", {}
        try:
            result = rattle_diag.diagnose(command, project, arguments, given.get("timeout_seconds"), cancel,
                                          lambda line: progress(rattle_diag.step_name(line)) if rattle_diag.step_name(line) else None,
                                          self.roots)
        finally:
            self.one.release()
        return self._report(project, result)

    def _report(self, project, result):
        text = rattle_diag.show(result)
        raw = result.pop("raw")
        kept = "last-%s.txt" % result["command"]
        write_own(project, kept, raw["stdout"] + "\n---- standard error ----\n" + raw["stderr"])
        data = dict(result)
        data.update(data.pop("verify", {}))
        data["raw_output_file"] = os.path.join(OUT, kept)
        if not result["ok"]:
            data["raw_output"] = rattle_diag.clip(raw["stderr"], 6000)
            if not result["diagnostics"] and result["command"] != "run":
                text += "\nRaw output:\n" + data["raw_output"]
        for name in ("output", "program_stderr"):
            if name in data:
                data[name] = rattle_diag.clip(data[name], 8000)
        return rattle_diag.clip(text, MAX_TEXT), _smaller(data)

    def _check(self, given, cancel, progress):
        return self._diagnose("check", given, cancel, progress)

    def _run(self, given, cancel, progress):
        return self._diagnose("run", given, cancel, progress,
                              ["--max-steps", str(given["max_steps"])] if "max_steps" in given else [])

    def _test(self, given, cancel, progress):
        return self._diagnose("test", given, cancel, progress,
                              (["--all"] if given.get("all_crates") else []) + (["--", given["filter"]] if given.get("filter") else []))

    def _verify(self, given, cancel, progress):
        return self._diagnose("verify", given, cancel, progress)

    def _new(self, given, cancel, _):
        path = inside(self.roots, given["path"])
        if os.path.lexists(path):
            raise BadCall("%s already exists" % path)
        name, parent = os.path.basename(path), os.path.dirname(path)
        if not all(it.isalnum() or it in "_-" for it in name) or name.startswith("-") or not name.isascii():
            raise BadCall("the folder's name can have only letters, digits, - and _")
        os.makedirs(parent, exist_ok=True)
        done = run(["new", *(["--lib"] if given.get("kind") == "library" else []), name], parent, 30, cancel)
        if done.code != 0:
            raise BadCall(done.err.strip() or "rattle-litewait new failed")
        proofs = os.path.join(path, "proofs")
        os.makedirs(proofs, exist_ok=True)
        with open(os.path.join(proofs, "Lib.antt"), "w", encoding="utf-8") as file:
            file.write(rattle_diag.DEFAULT_TACTIC + "\n")
        source = os.path.join(path, root_file(path))
        with open(source, encoding="utf-8") as file:
            text = file.read()
        return ("Made %s and %s/Lib.antt, which has Rattle try each proof by itself.\nThe source:\n%s" % (source, proofs, text),
                {"project": path, "files": [source, os.path.join(proofs, "Lib.antt")]})

    def _docs(self, given, *_):
        if given.get("section"):
            found = [it for it in rattle_docs.sections() if it["id"] == given["section"]]
            if not found:
                raise BadCall("there is no section `%s`. Search with `query`." % given["section"])
            return rattle_docs.show(found, whole=True), None
        if not given.get("query", "").strip():
            raise BadCall("give a `query`")
        found = rattle_docs.search(given["query"])
        return (rattle_docs.show(found) if found else "Nothing found. Try other words."), None

    # ---- Only with --files ----

    def _source(self, given):
        path = inside(self.roots, given["path"])
        if OUT in path.split(os.sep):
            raise BadCall("%s is rattle-litewait's own folder" % OUT)
        return path

    def _read(self, given, *_):
        path = self._source(given)
        if os.path.isdir(path):
            found = []
            for folder, folders, files in os.walk(path):
                folders[:] = sorted(it for it in folders if not it.startswith(".") and it != "node_modules")
                found += [os.path.relpath(os.path.join(folder, it), path) for it in sorted(files) if _is_source(it)]
            return "\n".join(found[:500]) or "No Rattle source is there.", None
        if not _is_source(path):
            raise BadCall("this reads only .rt, .rs and .antt files, and rattle-litewait.conf")
        read = read_inside(path, self.roots, MAX_FILE)
        if read is None:
            raise BadCall("that isn't a regular file")
        return rattle_diag.clip(read[0].decode("utf-8", "replace"), 100_000), None

    def _write(self, given, *_):
        path = self._source(given)
        if not _is_source(path) or os.path.isdir(path):
            raise BadCall("this writes only .rt, .rs and .antt files, and rattle-litewait.conf")
        data = given["content"].encode("utf-8", "replace")
        if len(data) > MAX_FILE:
            raise BadCall("a file can have at most %d bytes" % MAX_FILE)
        folder = os.path.dirname(path)
        while any(is_inside(folder, root) for root in self.roots):
            if OneAtATime.is_busy(os.path.join(folder, OUT, "run.lock")):
                raise BadCall("a run of %s is using the project's files. Nothing was written. Wait for its result first" % folder)
            folder = os.path.dirname(folder)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644), "wb") as file:
            file.write(data)
        return "Wrote %d bytes to %s" % (len(data), path), None


def _is_source(path):
    return path.endswith((".rt", ".rs", ".antt")) or os.path.basename(path) == CONF


def _smaller(value, depth=0):
    """Cuts long lists and texts, and says so, so that no project can flood a model's context."""
    if isinstance(value, str):
        return rattle_diag.clip(value, 9000 if depth <= 1 else 3000)
    if isinstance(value, list):
        most = 40
        kept = [_smaller(it, depth + 1) for it in value[:most]]
        return kept + ["%d more left out" % (len(value) - most)] if len(value) > most else kept
    if isinstance(value, dict):
        most = 60
        kept = {name: _smaller(it, depth + 1) for name, it in list(value.items())[:most]}
        if len(value) > most:
            kept["left_out"] = "%d more" % (len(value) - most)
        return kept
    return value


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


class Server:
    """The protocol: one JSON message on each line."""

    def __init__(self, tools, version):
        self.tools, self.version = tools, version
        self.out, self.lock = sys.stdout.buffer, threading.Lock()
        self.running = {}        # a request's id to what cancels it
        self.legacy = None       # the version that `initialize` agreed on

    def send(self, message):
        data = json.dumps(message, ensure_ascii=False).encode("utf-8", "replace") + b"\n"
        with self.lock:
            try:
                self.out.write(data)
                self.out.flush()
                return
            except (BrokenPipeError, ValueError):
                pass
        self.stop()

    def stop(self):
        """Ends the calls first, since one that still copies a project would write in a folder that was just removed."""
        for cancel in list(self.running.values()):
            cancel.set()
        Snapshot.close()
        until, me = time.monotonic() + 5, threading.get_ident()
        while time.monotonic() < until and any(it.thread != me for it in list(self.running.values())):
            time.sleep(0.01)
        Snapshot.remove_all()
        os._exit(0)

    def serve(self):
        while True:
            line = sys.stdin.buffer.readline(MAX_MESSAGE + 1)
            if not line:
                self.stop()
            if len(line) > MAX_MESSAGE and not line.endswith(b"\n"):
                while line and not line.endswith(b"\n"):
                    line = sys.stdin.buffer.readline(MAX_MESSAGE)
                self.fail(None, RpcError(-32600, "a message can have at most %d bytes" % MAX_MESSAGE))
                continue
            if line.strip():
                self.take(line)

    def fail(self, name, error):
        message = {"jsonrpc": "2.0", "error": {"code": error.code, "message": error.message}}
        if name is not None:
            message["id"] = name
        if error.data is not None:
            message["error"]["data"] = error.data
        self.send(message)

    def take(self, line):
        try:
            message = json.loads(line)
        except (ValueError, RecursionError):
            return self.fail(None, RpcError(-32700, "that isn't JSON"))
        name = message.get("id") if isinstance(message, dict) else None
        if isinstance(name, bool) or not isinstance(name, (str, int)):
            name = None
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            if isinstance(message, dict) and ("result" in message or "error" in message) and "method" not in message:
                return None   # an answer to a request that this never sent
            return self.fail(name, RpcError(-32600, "that isn't a JSON-RPC 2.0 request"))
        params = message.get("params", {})
        if "id" not in message:
            return self.notification(message["method"], params)
        if name is None:
            return self.fail(None, RpcError(-32600, "a request's id is a string or an integer"))
        try:
            if not isinstance(params, dict):
                raise RpcError(-32602, "`params` has to be an object")
            result = self.request(name, message["method"], params)
            if result is not None:
                self.send({"jsonrpc": "2.0", "id": name, "result": result})
        except RpcError as error:
            self.fail(name, error)
        return None

    def notification(self, method, params):
        if method == "notifications/cancelled" and isinstance(params, dict):
            name = params.get("requestId")
            cancel = self.running.get(name) if isinstance(name, (str, int)) else None
            if cancel:
                threading.Thread(target=cancel.set, daemon=True).start()

    def is_modern(self, method, params):
        """Whether a request carries its version, as revision 2026-07-28 has it."""
        meta = params.get("_meta", {})
        if not isinstance(meta, dict):
            raise RpcError(-32602, "`_meta` has to be an object")
        version = meta.get(META + "protocolVersion")
        if version is None:
            if method == "server/discover" or self.legacy is None:
                raise RpcError(-32602, "`_meta` needs `%sprotocolVersion` and `%sclientCapabilities`, unless the client began with "
                                       "`initialize`" % (META, META))
            return False
        if version not in MODERN:
            raise RpcError(-32022, "Unsupported protocol version", {"supported": list(MODERN), "requested": version})
        if not isinstance(meta.get(META + "clientCapabilities"), dict):
            raise RpcError(-32602, "`_meta` needs `%sclientCapabilities`" % META)
        return True

    def info(self):
        return {"name": "rattle-litewait", "title": "Rattle Litewait", "version": self.version}

    def request(self, name, method, params):
        if method == "initialize":
            asked = params.get("protocolVersion")
            self.legacy = asked if asked in LEGACY else LEGACY[0]
            return {"protocolVersion": self.legacy, "capabilities": {"tools": {}}, "serverInfo": self.info(),
                    "instructions": INSTRUCTIONS}
        if method == "ping":
            return {}
        modern = self.is_modern(method, params)

        def complete(result, cached=False):
            if modern:
                result = {"resultType": "complete", **result, "_meta": {META + "serverInfo": self.info()}}
                if cached:
                    result.update(ttlMs=3_600_000, cacheScope="public")
            return result
        if method == "server/discover":
            return complete({"supportedVersions": list(MODERN), "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS}, True)
        if method == "tools/list":
            return complete({"tools": self.tools.list}, True)
        if method != "tools/call":
            raise RpcError(-32601, "there is no method `%s`" % method)

        tool = params.get("name")
        if not isinstance(tool, str) or tool not in self.tools.by_name:
            raise RpcError(-32602, "Unknown tool: %s" % tool)
        if name in self.running:
            raise RpcError(-32600, "a request with this id is still running")
        if len(self.running) >= MAX_WAITING:
            raise RpcError(-32603, "%d calls are already waiting" % MAX_WAITING)
        cancel = self.running[name] = Cancel()
        token = params.get("_meta", {}).get("progressToken")
        threading.Thread(target=self.call, args=(name, tool, params.get("arguments", {}), cancel, token, complete),
                         daemon=True).start()
        return None

    def call(self, name, tool, given, cancel, token, complete):
        steps, cancel.thread = [0], threading.get_ident()

        def progress(text):
            if token is not None and not cancel.is_set:
                steps[0] += 1
                self.send({"jsonrpc": "2.0", "method": "notifications/progress",
                           "params": {"progressToken": token, "progress": steps[0], "message": text}})
        try:
            text, data = self.tools.call(tool, given, cancel, progress)
            result = {"content": [{"type": "text", "text": text}], "isError": False}
            if data is not None:
                result["structuredContent"] = data
        except (BadCall, PathError) as error:
            result = {"content": [{"type": "text", "text": str(error)}], "isError": True}
        except OSError as error:
            result = {"content": [{"type": "text", "text": "a file couldn't be used: %s" % error}], "isError": True}
        except Exception:
            traceback.print_exc()
            result = {"content": [{"type": "text", "text": "rattle-litewait mcp has a bug: %s"
                                                            % traceback.format_exc().strip().split("\n")[-1]}], "isError": True}
        self.running.pop(name, None)
        if not cancel.is_set:
            self.send({"jsonrpc": "2.0", "id": name, "result": complete(result)})


def main():
    parser = argparse.ArgumentParser(
        prog="rattle-litewait mcp", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="An MCP server over stdio, so that an AI agent can check, run, test and prove Rattle code.",
        epilog="""It isn't started by hand: your AI program starts it. docs/AI.md has what to write in Claude Code's, Claude Desktop's,
Cursor's and VS Code's settings. It works only in the folders given, and below them.

`rattle_test` runs the project's tests as native code with your rights, as `rattle-litewait test` does. The other tools run only
Rattle's compiler, interpreter and proof checker.""")
    parser.add_argument("--files", action="store_true",
                        help="also offer rattle_read and rattle_write, for a program that can't edit files itself, such as Claude Desktop")
    parser.add_argument("folders", nargs="*", metavar="FOLDER", help="where projects are (default: the current folder)")
    options = parser.parse_args()
    roots = []
    for folder in options.folders or ["."]:
        path = os.path.realpath(os.path.expanduser(folder))
        if not os.path.isdir(path):
            parser.error("there is no folder %s" % folder)
        if path == "/":
            parser.error("the folder / is too much to give an agent. Name the folder that has your projects: rattle-litewait mcp FOLDER")
        if not any(is_inside(path, it) for it in roots):
            roots.append(path)
    server = Server(Tools(roots, options.files), _version())
    sys.stdout = sys.stderr   # nothing but messages may go to standard output
    _stop_on_signals(server)
    server.serve()


def _stop_on_signals(server):
    """Python runs its handlers only between its own steps, so a signal just before the wait for a message would go unseen.

    So the signal writes a byte at once, and a thread that waits for it stops the server.
    """
    waiting, told = os.pipe()
    os.set_blocking(told, False)
    signal.set_wakeup_fd(told, warn_on_full_buffer=False)
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda *_: None)

    def wait():
        os.read(waiting, 1)
        try:
            server.stop()
        finally:
            os._exit(1)   # not reached, unless `stop` failed
    threading.Thread(target=wait, daemon=True).start()


def _version():
    done = run(["--version"], "/", 20)
    return done.out.split("\n")[0].replace("rattle-litewait ", "") or "unknown"


if __name__ == "__main__":
    main()
