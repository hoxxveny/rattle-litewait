"""A language server for Rattle over stdio. It shows what the real compiler and proof checker say about the files on disk.

It checks types when a file is opened or saved, and proofs on command, or on save if that is turned on. It keeps no model of
the language of its own, so it has no completion and no go-to-definition. Upstream's `antt lsp` is a server for AnTT projects;
it isn't in the bundle, and it can't check a crate's proofs/, which need what Rattle's compiler generates.

Beside the protocol (https://microsoft.github.io/language-server-protocol/) it has the notification `rattle/status`, whose
`state` is one of: unknown, checking, verifying, verified, changed, failed, stale. An editor may show VERIFIED only for
`verified`. As soon as a file changes, the state is `stale`.
"""

import argparse
import json
import os
import re
import signal
import sys
import threading
import traceback
from urllib.parse import quote, unquote, urlparse

import rattle_diag
from rattle_project import CONF, OUT, PathError, Snapshot, find_project, fingerprint
from rattle_run import Cancel

COMMANDS = ["rattle.check", "rattle.verify", "rattle.cancel", "rattle.acceptContracts"]
MAX_MESSAGE = 64_000_000


def to_path(uri):
    parts = urlparse(uri)
    return os.path.realpath(unquote(parts.path)) if parts.scheme == "file" and parts.netloc in ("", "localhost") else None


def to_uri(path):
    return "file://" + quote(path)


def utf16(text):
    """How long a text is in the protocol's units."""
    return len(text.encode("utf-16-le")) // 2


class Project:
    """What is known about one project."""

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()     # one run at a time
        self.cancels = {}                # "check" or "verify" to what cancels the latest run of it
        self.found = {"check": {}, "verify": {}}   # each command's diagnostics by file
        self.goals = {}                  # a file to [(line, goal, function's error)]
        self.state, self.detail = "unknown", ""
        self.verified_as = None          # the sources' fingerprint when the proof was accepted
        self.last = None                 # the whole result of the last `verify` that ended


class Server:
    def __init__(self):
        self.out, self.lock = sys.stdout.buffer, threading.Lock()
        self.projects, self.documents = {}, {}   # documents: a path to [text, whether it differs from the disk]
        self.verify_on_save = False
        self.progress = self.has_create = False
        self.watches = False
        self.count = 0
        self.tokens = {}                 # a progress token to what cancels its run
        self.down = False

    # ---- Messages ----

    def send(self, message):
        data = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode("utf-8", "replace")
        with self.lock:
            try:
                self.out.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
                self.out.flush()
            except (BrokenPipeError, ValueError):
                self.stop(1)

    def notify(self, method, params):
        self.send({"method": method, "params": params})

    def ask(self, method, params):
        """A request to the editor. Its answer isn't used."""
        with self.lock:
            self.count += 1
            name = "rattle-%d" % self.count
        self.send({"id": name, "method": method, "params": params})

    def stop(self, code):
        for project in list(self.projects.values()):
            for cancel in list(project.cancels.values()):
                cancel.set()
        Snapshot.remove_all()
        os._exit(code)

    def read(self):
        """The next message, or None at the end. It passes over a header or a body that it can't read."""
        size = None
        while True:
            line = sys.stdin.buffer.readline(10_000)
            if not line:
                return None
            name, _, value = line.decode("ascii", "replace").strip().partition(":")
            if name.lower() == "content-length" and value.strip().isdigit():
                size = int(value)
            elif not name and size is not None:
                break
        if size > MAX_MESSAGE:
            print("rattle-litewait lsp: a message of %d bytes is too large" % size, file=sys.stderr)
            self.stop(1)
        data = sys.stdin.buffer.read(size)
        return data if len(data) == size else None

    def serve(self):
        while True:
            data = self.read()
            if data is None:
                self.stop(0 if self.down else 1)
            try:
                message = json.loads(data)
            except (ValueError, RecursionError):
                self.send({"id": None, "error": {"code": -32700, "message": "that isn't JSON"}})
                continue
            if not isinstance(message, dict):
                self.send({"id": None, "error": {"code": -32600, "message": "that isn't a request"}})
                continue
            method, name = message.get("method"), message.get("id")
            if method is None:
                continue   # an answer from the editor
            try:
                handler = getattr(self, "on_" + str(method).replace("/", "_").replace("$", "x"), None)
                if handler is None:
                    if name is not None:
                        self.send({"id": name, "error": {"code": -32601, "message": "there is no method %s" % method}})
                    continue
                if self.down and method != "exit":
                    raise ValueError("the server was shut down")
                result = handler(message.get("params") or {})
                if name is not None:
                    self.send({"id": name, "result": result})
            except Exception as error:   # one bad message mustn't end the server
                if not isinstance(error, (ValueError, KeyError, TypeError, AttributeError, PathError)):
                    traceback.print_exc()
                if name is not None:
                    self.send({"id": name, "error": {"code": -32602, "message": "%s: %s" % (type(error).__name__, error)}})

    # ---- The start and the end ----

    def on_initialize(self, params):
        capabilities = params.get("capabilities") or {}
        self.has_create = bool((capabilities.get("window") or {}).get("workDoneProgress"))
        workspace = capabilities.get("workspace") or {}
        self.watches = bool((workspace.get("didChangeWatchedFiles") or {}).get("dynamicRegistration"))
        self.settings(params.get("initializationOptions"))
        return {
            "capabilities": {
                "positionEncoding": "utf-16",
                "textDocumentSync": {"openClose": True, "change": 1, "save": True},
                "hoverProvider": True,
                "codeActionProvider": {"codeActionKinds": ["quickfix"]},
                "executeCommandProvider": {"commands": COMMANDS},
            },
            "serverInfo": {"name": "rattle-litewait"},
        }

    def on_initialized(self, _):
        if self.watches:
            self.ask("client/registerCapability", {"registrations": [{
                "id": "files", "method": "workspace/didChangeWatchedFiles",
                "registerOptions": {"watchers": [{"globPattern": "**/*.{rt,rs,antt}"}, {"globPattern": "**/" + CONF}]}}]})

    def on_shutdown(self, _):
        self.down = True

    def on_exit(self, _):
        self.stop(0 if self.down else 1)

    def settings(self, value):
        if isinstance(value, dict):
            value = value.get("rattle", value)
            if isinstance(value, dict) and isinstance(value.get("verifyOnSave"), bool):
                self.verify_on_save = value["verifyOnSave"]

    def on_workspace_didChangeConfiguration(self, params):
        self.settings(params.get("settings"))

    def on_x_setTrace(self, _):
        pass

    def on_x_cancelRequest(self, _):
        pass   # each request is answered at once: runs aren't requests

    # ---- Files ----

    def project_of(self, path):
        folder = find_project(path) if path and OUT not in path.split(os.sep) else None
        if folder is None:
            return None
        return self.projects.setdefault(folder, Project(folder))

    def on_textDocument_didOpen(self, params):
        document = params["textDocument"]
        path = to_path(document["uri"])
        if path is None:
            return
        self.documents[path] = [document["text"], self.differs(path, document["text"])]
        project = self.project_of(path)
        if project and self.documents[path][1]:
            self.make_stale(project)
        if project:
            self.tell(project)
            if not project.found["check"] and "check" not in project.cancels:
                self.start(project, "check")

    @staticmethod
    def differs(path, text):
        try:
            with open(path, encoding="utf-8", newline="") as file:
                return file.read() != text
        except (OSError, ValueError):
            return True

    def on_textDocument_didChange(self, params):
        path = to_path(params["textDocument"]["uri"])
        if path is None or not params["contentChanges"]:
            return
        # An editor also says so after it loaded another program's change, and then the text is the disk's.
        text = params["contentChanges"][-1]["text"]
        self.documents[path] = [text, self.differs(path, text)]
        project = self.project_of(path)
        if project:
            self.compare(project)

    def on_textDocument_didSave(self, params):
        path = to_path(params["textDocument"]["uri"])
        if path in self.documents:
            self.documents[path][1] = self.differs(path, self.documents[path][0])
        self.disk_changed(path, True)

    def on_textDocument_didClose(self, params):
        path = to_path(params["textDocument"]["uri"])
        if self.documents.pop(path, [None, False])[1]:
            project = self.project_of(path)   # what wasn't saved is gone, so the disk counts again
            if project:
                self.compare(project)

    def on_workspace_didChangeWatchedFiles(self, params):
        for path in {to_path(it["uri"]) for it in params.get("changes", [])}:
            if path is None:
                continue
            if path in self.documents:
                self.documents[path][1] = self.differs(path, self.documents[path][0])
            self.disk_changed(path, False)

    def disk_changed(self, path, saved):
        project = self.project_of(path)
        if not project:
            return
        self.compare(project)
        if path.endswith(".antt"):
            pass   # `check` doesn't read these
        elif saved or project.found["check"]:
            self.start(project, "check")
        if saved and self.verify_on_save and project.state not in ("verified", "changed"):
            self.start(project, "verify")

    def is_dirty(self, project):
        return any(it[1] and self.project_of(path) is project for path, it in list(self.documents.items()))

    def make_stale(self, project):
        """An answer about older text is no answer about this one."""
        if project.state in ("verified", "changed", "failed", "verifying"):
            old = project.state
            if "verify" in project.cancels:
                project.cancels["verify"].set()
            project.state = "stale"
            project.detail = {"verified": "It was verified, and then a file changed."}.get(old, "A file changed since the last proof run.")
            self.tell(project)

    def compare(self, project):
        """The state goes by the files' contents, so undoing a change brings a proof back."""
        if project.last is None or project.state in ("verifying", "unknown"):
            if project.state == "verifying":
                self.make_stale(project)
            return
        try:
            is_same = not self.is_dirty(project) and fingerprint(project.folder) == project.last["fingerprint"]
        except (OSError, PathError):
            is_same = False
        if is_same:
            self.set_state(project, project.last)
        else:
            self.make_stale(project)

    # ---- Runs ----

    def start(self, project, command):
        """Starts a run, and ends an older one of the same command, whose answer would be out of date."""
        cancel = Cancel()
        old = project.cancels.get(command)
        project.cancels[command] = cancel
        if old:
            old.set()
        threading.Thread(target=self.run, args=(project, command, cancel), daemon=True).start()

    def run(self, project, command, cancel):
        name = os.path.basename(project.folder)
        with project.lock:
            if cancel.is_set:
                return
            token = self.begin("Rattle: %s %s" % ({"check": "checking", "verify": "proving"}[command], name), cancel)
            before = project.state, project.detail
            if command == "verify":
                project.state, project.detail = "verifying", "Rattle's proof checker is running."
                self.tell(project)
            result, problem = None, ""
            try:
                result = rattle_diag.diagnose(command, project.folder, cancel=cancel,
                                              on_line=lambda line: self.report(token, rattle_diag.step_name(line)))
            except (PathError, OSError) as error:
                problem = str(error)
            except Exception:
                traceback.print_exc()
                problem = "rattle-litewait lsp has a bug: " + traceback.format_exc().strip().split("\n")[-1]
            self.end(token)
            if project.cancels.get(command) is cancel:
                del project.cancels[command]
            if cancel.is_set:
                if command == "verify" and project.state == "verifying":
                    project.state, project.detail = before if before[0] != "verifying" else ("unknown", "The proof run was cancelled.")
                    self.tell(project)
                return
            if problem:
                if command == "verify":
                    project.state, project.detail = "failed", problem
                    self.tell(project)
                self.notify("window/showMessage", {"type": 1, "message": problem})
                return
            self.publish(project, command, result)
            if command == "verify":
                project.last = result
                self.set_state(project, result)
                # The files may have changed after the last look at them, or an editor may have unsaved text.
                self.compare(project)

    def set_state(self, project, result):
        verify = result["verify"]
        state = {"VERIFIED": "verified", "CONTRACTS_CHANGED": "changed"}.get(verify["verdict"], "failed")
        detail = verify["reason"]
        if (project.state, project.detail) != (state, detail):
            project.state, project.detail = state, detail
            self.tell(project)

    def tell(self, project):
        verify = (project.last or {}).get("verify", {})
        shown = project.state in ("verified", "changed")
        self.notify("rattle/status", {
            "project": to_uri(project.folder), "name": os.path.basename(project.folder), "state": project.state,
            "detail": project.detail, "warnings": verify.get("warnings", []) if shown else [],
            "contracts": [it["text"] for it in verify.get("contracts_proved", [])] if shown else [],
            "axioms": verify.get("axioms", []) if shown else [],
            "changes": rattle_diag.show_changes(verify.get("contract_changes", [])) if shown else ""})

    def begin(self, title, cancel):
        if not self.has_create:
            return None
        with self.lock:
            self.count += 1
            token = "rattle-progress-%d" % self.count
        self.tokens[token] = cancel
        self.ask("window/workDoneProgress/create", {"token": token})
        self.notify("$/progress", {"token": token, "value": {"kind": "begin", "title": title, "cancellable": True}})
        return token

    def report(self, token, text):
        if token and text:
            self.notify("$/progress", {"token": token, "value": {"kind": "report", "message": text}})

    def end(self, token):
        if token:
            self.tokens.pop(token, None)
            self.notify("$/progress", {"token": token, "value": {"kind": "end"}})

    def on_window_workDoneProgress_cancel(self, params):
        cancel = self.tokens.get(params.get("token"))
        if cancel:
            cancel.set()

    # ---- Diagnostics ----

    def line(self, path, number):
        """A line as the editor has it, or else as the disk has it."""
        try:
            text = self.documents[path][0] if path in self.documents else open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            return ""
        lines = text.split("\n")
        return lines[number - 1].rstrip("\r") if 0 < number <= len(lines) else ""

    def range(self, path, row, column=None, end=None):
        """A range on one line. Without a column, it is the line's text. The compiler counts characters, from 1."""
        text = self.line(path, row)
        if column is None:
            start, stop = len(text) - len(text.lstrip()), len(text)
        else:
            start, stop = column - 1, (end or column + 1) - 1
        start = utf16(text[:start]) if start <= len(text) else start
        stop = max(utf16(text[:stop]), start + 1)
        return {"start": {"line": row - 1, "character": start}, "end": {"line": row - 1, "character": stop}}

    def publish(self, project, command, result):
        root = os.path.join(project.folder, "src")
        found, goals = {}, {}

        def add(path, diagnostic):
            found.setdefault(path, []).append({"severity": 1, "source": "rattle " + command, **diagnostic})
        for error in result["diagnostics"]:
            if error["file"]:
                path = os.path.realpath(os.path.join(project.folder, error["file"]))
            else:   # an error with no place goes to the top of the crate
                path = next(it for it in (root + "/main.rt", root + "/lib.rt") if os.path.isfile(it))
            row = error["line"] or 1
            here = self.range(path, row, error["column"], error["end_column"])
            for goal in error.get("goals", []):
                line = goal["line"] or row
                message = "not proved: %s\n%s" % (goal["name"], goal["statement"])
                if goal["counterexample"]:
                    message += "\nfails at " + rattle_diag.show_values(goal["counterexample"])
                add(path, {"range": self.range(path, line), "message": message, "code": goal["name"],
                           "relatedInformation": [{"location": {"uri": to_uri(path), "range": here}, "message": error["message"]}]})
                goals.setdefault(path, []).append((line, goal, error))
            if not error.get("goals"):
                message = error["message"]
                if error.get("counterexample"):
                    message += "\nfails at " + rattle_diag.show_values(error["counterexample"])
                message += "".join("\nnote: " + it["message"] for it in error["notes"] if "file" not in it)
                related = [{"location": {"uri": to_uri(os.path.realpath(os.path.join(project.folder, it["file"]))),
                                         "range": self.range(os.path.join(project.folder, it["file"]), it["line"], it["column"],
                                                             it["end_column"])}, "message": it["message"]}
                           for it in error["notes"] if "file" in it]
                add(path, {"range": here, "message": message, **({"relatedInformation": related} if related else {})})
        if not result["ok"] and not result["diagnostics"]:
            path = next(it for it in (root + "/main.rt", root + "/lib.rt") if os.path.isfile(it))
            add(path, {"range": self.range(path, 1), "message": result["stopped"] or result["summary"]
                       or "%s failed; see .rattle-litewait" % command})
        if command == "verify":
            project.goals = goals
            for change in result["verify"]["contract_changes"]:
                path = next(it for it in (root + "/main.rt", root + "/lib.rt") if os.path.isfile(it))
                row = 1
                for it in result["verify"]["contracts_proved"]:
                    if it["function"] == change["where"]:
                        path, row = os.path.realpath(os.path.join(project.folder, it["file"])), it["line"]
                text = "contract changed since the last verified run: %s: %s" % (change["where"], change["what"])
                add(path, {"range": self.range(path, row), "severity": 2,
                           "message": text + "".join("\n%s: %s" % (it, change[it]) for it in ("before", "after") if change[it])})
        paths = set(project.found[command]) | set(found)
        project.found[command] = found
        # A proof run finds the errors of `check` too, so an old answer of one mustn't stay beside the other's.
        if command == "verify" and not any("goals" not in it for it in result["diagnostics"]):
            paths |= set(project.found["check"])
            project.found["check"] = {}
        for path in sorted(paths):
            both, seen = [], set()
            for name in ("check", "verify"):
                for it in project.found[name].get(path, []):
                    key = json.dumps([it["range"], it["message"]])
                    if key not in seen:
                        seen.add(key)
                        both.append(it)
            self.notify("textDocument/publishDiagnostics", {"uri": to_uri(path), "diagnostics": both})

    # ---- Requests ----

    def on_textDocument_hover(self, params):
        path, row = to_path(params["textDocument"]["uri"]), params["position"]["line"] + 1
        project = self.project_of(path)
        found = [it for it in project.goals.get(path, []) if it[0] == row] if project else []
        if not found:
            return None
        parts = []
        if project.state == "stale":
            parts.append("*From before the last change:*")
        for _, goal, error in found[:5]:
            text = "**Not proved: `%s`** in `%s`\n```antt\n%s\n```" % (goal["name"], error.get("function", ""), goal["statement"])
            if goal["counterexample"]:
                values = rattle_diag.input_values(goal["counterexample"])
                text += "\nFails at " + ", ".join("`%s` = `%s`" % it for it in values.items()) + \
                    ". If these values can't happen, the checker lacks a fact: a `requires`, a callee's `ensures` or a loop's invariant."
            facts = [it for it in goal["known"] if not re.match(r"(this-call|target|target-width|lock_limit) : ", it)]
            if facts:
                text += "\n\nKnown there:\n```antt\n%s\n```" % "\n".join(facts[:30])
            parts.append(text)
        return {"contents": {"kind": "markdown", "value": "\n\n---\n\n".join(parts)}, "range": self.range(path, row)}

    def on_textDocument_codeAction(self, params):
        path = to_path(params["textDocument"]["uri"])
        project = self.project_of(path)
        if not project:
            return []
        first, last = params["range"]["start"]["line"] + 1, params["range"]["end"]["line"] + 1
        actions, seen = [], set()

        def offer(title, change, diagnostic=None):
            if title not in seen:
                seen.add(title)
                actions.append({"title": title, "kind": "quickfix", "edit": {"documentChanges": change},
                                **({"diagnostics": [diagnostic]} if diagnostic else {})})
        errors = [error for line, _, error in project.goals.get(path, []) if first <= line <= last or first <= error["line"] <= last]
        for error in errors:
            crate = os.path.dirname(path)   # the crate's folder is the one that has src/
            while os.path.basename(crate) != "src" and crate != project.folder and len(crate) > 1:
                crate = os.path.dirname(crate)
            crate = os.path.dirname(crate) if os.path.basename(crate) == "src" else project.folder
            if rattle_diag.DEFAULT_TACTIC in error["hint"]:
                offer("Have Rattle's automatic tactic try every goal (proofs/Lib.antt)",
                      self.add_line(os.path.join(crate, "proofs/Lib.antt"), rattle_diag.DEFAULT_TACTIC + "\n"))
            outline = re.search(r"give those in proofs/Invariants\.antt, like this:\n((?:  .*\n?)+)", error["hint"])
            target = os.path.join(crate, "proofs/Invariants.antt")
            if outline and not os.path.exists(target):
                text = "\n".join(it[2:] for it in outline.group(1).rstrip("\n").split("\n")) + "\n"
                offer("Create proofs/Invariants.antt from Rattle's outline (you fill in each ..)", self.add_line(target, text))
        for command in ("check", "verify"):
            for it in project.found[command].get(path, []):
                if not first <= it["range"]["start"]["line"] + 1 <= last:
                    continue
                names = re.findall(r"note: you may mean (`[^\n]+`)", it["message"]) + re.findall(r"did you mean (`[^`]+`)\?", it["message"])
                for name in [part for text in names for part in re.findall(r"`([^`]+)`", text)][:5]:
                    offer("Write `%s`" % name, [{"textDocument": {"uri": to_uri(path), "version": None},
                                                 "edits": [{"range": it["range"], "newText": name}]}], it)
        return actions

    def add_line(self, path, text):
        """The changes that put a text in a new file, or at the end of one that is there."""
        uri, changes = to_uri(path), []
        place = {"line": 0, "character": 0}
        if os.path.exists(path):
            old = self.documents[path][0] if path in self.documents else open(path, encoding="utf-8", errors="replace").read()
            lines = old.split("\n")
            place = {"line": len(lines) - 1, "character": utf16(lines[-1])}
            text = ("" if not old or old.endswith("\n") else "\n") + text
        else:
            changes.append({"kind": "create", "uri": uri, "options": {"ignoreIfExists": True}})
        return changes + [{"textDocument": {"uri": uri, "version": None}, "edits": [{"range": {"start": place, "end": place},
                                                                                    "newText": text}]}]

    def on_workspace_executeCommand(self, params):
        command, given = params["command"], params.get("arguments") or []
        if command not in COMMANDS:
            raise ValueError("there is no command %s" % command)
        path = to_path(given[0]) if given and isinstance(given[0], str) else None
        project = self.project_of(os.path.join(path, "x") if path and os.path.isdir(path) else path) if path else None
        if project is None and not given and len(self.projects) == 1:
            project = next(iter(self.projects.values()))
        if project is None:
            raise ValueError("that file is in no Rattle project: no folder above it has a src/main.rt or src/lib.rt")
        if command == "rattle.cancel":
            for cancel in list(project.cancels.values()):
                cancel.set()
        elif command == "rattle.acceptContracts":
            # Only the editor's own command leads here, after it asked the person.
            if project.last is None:
                raise ValueError("prove the program first")
            rattle_diag.accept(project.folder, project.last["fingerprint"])
            self.start(project, "verify")
        else:
            if command == "rattle.verify" and self.is_dirty(project):
                raise ValueError("save the files first: the proof checker reads them from the disk")
            self.start(project, command[len("rattle."):])


def main():
    parser = argparse.ArgumentParser(
        prog="rattle-litewait lsp", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="A language server for Rattle over stdio. Your editor starts it. docs/EDITOR.md says how.",
        epilog="""It shows type errors when a file is opened or saved. Proofs run on the command rattle.verify, or on each save if the
editor's setting verifyOnSave is true. Initialization options: {"verifyOnSave": false}""")
    parser.add_argument("--stdio", action="store_true", help="the only way it talks, so this changes nothing")
    parser.parse_args()
    server = Server()
    sys.stdout = sys.stderr   # nothing but messages may go to standard output
    for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(number, lambda *_: server.stop(0))
    server.serve()


if __name__ == "__main__":
    main()
