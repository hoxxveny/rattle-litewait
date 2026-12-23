// run.js FOLDER: runs the extension's own code against a stand-in for VS Code's API, and the real `rattle-litewait lsp`.
// The stand-in keeps what the extension shows. VS Code itself isn't run, so this says nothing about how it looks there.
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const Module = require("node:module");
const { pathToFileURL, fileURLToPath } = require("node:url");

const T = fs.realpathSync(process.argv[2]);
let passed = 0, failed = 0;
function check(what, truth, about) {
  if (truth) { passed += 1; console.log(`ok   ${what}`); }
  else { failed += 1; console.log(`FAIL ${what}\n       ${JSON.stringify(about)?.slice(0, 2000)}`); }
}
async function until(truth, seconds = 120) {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await new Promise((it) => setTimeout(it, 25))) if (truth()) return true;
  return false;
}

// ---- The stand-in ----
const shown = { bar: [], errors: [], tasks: [], asked: [], output: [], progress: [] };
const commands = new Map(), diagnostics = new Map(), events = {}, providers = {}, watchers = [];
const event = (name) => (action) => { (events[name] ??= []).push(action); return { dispose() {} }; };
const fire = (name, value) => { for (const it of events[name] || []) it(value); };
class Uri {
  constructor(fsPath, scheme = "file") { this.fsPath = fsPath; this.scheme = scheme; }
  // VS Code writes a `:` and some other characters as %XX, which Node doesn't.
  toString() { return pathToFileURL(this.fsPath).href.replace(/[!'()*+,=@]/g, (it) => `%${it.charCodeAt(0).toString(16).toUpperCase()}`); }
  static parse(text) { return new Uri(fileURLToPath(text)); }
  static file(name) { return new Uri(name); }
}
class Range { constructor(a, b, c, d) { this.start = { line: a, character: b }; this.end = { line: c, character: d }; } }
class WorkspaceEdit {
  constructor() { this.steps = []; }
  createFile(uri) { this.steps.push(["create", uri.fsPath]); }
  replace(uri, range, text) { this.steps.push(["replace", uri.fsPath, range, text]); }
}
const settings = { path: process.env.RATTLE_LITEWAIT_BIN, home: process.env.RATTLE_LITEWAIT_HOME, verifyOnSave: false };
let answer;
const vscode = {
  Uri, Range, WorkspaceEdit,
  Diagnostic: class { constructor(range, message, severity) { Object.assign(this, { range, message, severity }); } },
  DiagnosticRelatedInformation: class { constructor(location, message) { Object.assign(this, { location, message }); } },
  Location: class { constructor(uri, range) { Object.assign(this, { uri, range }); } },
  Hover: class { constructor(contents, range) { Object.assign(this, { contents, range }); } },
  MarkdownString: class { constructor(value) { this.value = value; } },
  CodeAction: class { constructor(title, kind) { Object.assign(this, { title, kind }); } },
  ThemeColor: class { constructor(id) { this.id = id; } },
  Task: class { constructor(kind, scope, name, source, execution) { Object.assign(this, { kind, scope, name, source, execution }); } },
  ProcessExecution: class { constructor(program, args, options) { Object.assign(this, { program, args, options }); } },
  CodeActionKind: { QuickFix: "quickfix" }, DiagnosticSeverity: { Error: 0, Warning: 1 }, StatusBarAlignment: { Left: 1 },
  ProgressLocation: { Window: 10, Notification: 15 }, TaskScope: { Workspace: 2 }, TaskRevealKind: { Always: 1 },
  commands: { registerCommand: (name, action) => { commands.set(name, action); return { dispose() {} }; } },
  languages: {
    createDiagnosticCollection: () => ({ set: (uri, list) => diagnostics.set(uri.fsPath, list), clear: () => diagnostics.clear(), dispose() {} }),
    registerHoverProvider: (_, it) => { providers.hover = it; return { dispose() {} }; },
    registerCodeActionsProvider: (_, it) => { providers.actions = it; return { dispose() {} }; },
  },
  tasks: { executeTask: async (it) => shown.tasks.push(it) },
  window: {
    activeTextEditor: undefined,
    createOutputChannel: () => ({ appendLine: (it) => shown.output.push(it), show() {}, dispose() {} }),
    createStatusBarItem: () => ({
      set text(it) { this.value = it; shown.bar.push(it); }, get text() { return this.value; },
      show() { this.visible = true; }, hide() { this.visible = false; }, dispose() {},
    }),
    showErrorMessage: async (it) => { shown.errors.push(it); },
    showWarningMessage: async (it, options) => { shown.asked.push([it, options]); return answer; },
    withProgress: (options, work) => {
      const one = { ...options, cancel: () => {} };
      shown.progress.push(one);
      return work({ report() {} }, { onCancellationRequested: (it) => { one.cancel = it; } }).then(() => { one.isDone = true; });
    },
    onDidChangeActiveTextEditor: event("editor"),
  },
  workspace: {
    isTrusted: false, textDocuments: [],
    getConfiguration: () => ({ get: (name) => settings[name] }),
    saveAll: async () => { for (const it of vscode.workspace.textDocuments) if (it.isDirty) save(it); return true; },
    createFileSystemWatcher: (glob) => {
      const it = { glob, onDidCreate: (f) => { it.create = f; }, onDidChange: (f) => { it.change = f; }, onDidDelete: (f) => { it.remove = f; }, dispose() {} };
      watchers.push(it);
      return it;
    },
    onDidGrantWorkspaceTrust: event("trust"), onDidOpenTextDocument: event("open"), onDidChangeTextDocument: event("change"),
    onDidSaveTextDocument: event("save"), onDidCloseTextDocument: event("close"), onDidChangeConfiguration: event("settings"),
  },
};
const load = Module._load;
Module._load = (name, ...rest) => (name === "vscode" ? vscode : load(name, ...rest));

function open(name, text) {
  const file = path.join(T, name);
  if (text !== undefined) { fs.mkdirSync(path.dirname(file), { recursive: true }); fs.writeFileSync(file, text); }
  const document = { uri: Uri.file(file), version: 1, text: fs.readFileSync(file, "utf8"), isDirty: false, languageId: file.endsWith(".antt") ? "antt" : "rattle", getText() { return this.text; } };
  vscode.workspace.textDocuments.push(document);
  vscode.window.activeTextEditor = { document };
  fire("open", document);
  fire("editor");
  return document;
}
function edit(document, text) {
  Object.assign(document, { text, isDirty: true, version: document.version + 1 });
  fire("change", { document, contentChanges: [{ text }] });
}
function save(document) {
  fs.writeFileSync(document.uri.fsPath, document.text);
  document.isDirty = false;
  fire("save", document);
}

async function main() {
  const extension = require("../extension.js");
  const context = { subscriptions: [] };
  const bar = () => shown.bar[shown.bar.length - 1];
  extension.activate(context);
  check("nothing starts in a folder that isn't trusted", shown.errors.length === 0 && watchers.length === 0);
  const names = require("../package.json").contributes.commands.map((it) => it.command).sort();
  check("every command in package.json is there, and no other", JSON.stringify([...commands.keys()].sort()) === JSON.stringify(names), [...commands.keys()]);

  const GOOD = "#[total]\npub fn half(x: u8) -> u8\n    ensures { result ≤ x }\n{\n    x / 2\n}\nfn main() -> u8 {\n    half(4)\n}\n";
  vscode.workspace.isTrusted = true;
  const document = open("a, b/src/main.rt", GOOD.replace("x / 2", "x + 1"));
  fire("trust");
  check("trusting the folder starts the server, which watches the files", await until(() => watchers.length === 2, 20), shown);
  check("the status bar first says that nothing is verified", await until(() => bar().includes("not verified yet"), 20), shown.bar);

  await commands.get("rattle.verify")();
  check("proving shows progress that can be cancelled", await until(() => shown.progress.some((it) => it.title.includes("proving") && it.cancellable), 20), shown.progress);
  check("  and ends as not verified", await until(() => bar().includes("$(error) Rattle: not verified")), shown.bar);
  const file = document.uri.fsPath;
  check("the goals are problems", diagnostics.get(file)?.length === 2 && diagnostics.get(file)[0].message.startsWith("not proved: "), diagnostics.get(file));
  check("  with the function as related information", diagnostics.get(file)?.[0].relatedInformation?.[0].location.range.start.line === 1, diagnostics.get(file));
  const hover = await providers.hover.provideHover(document, { line: 4, character: 5 });
  check("hover shows a goal", hover?.contents.value.includes("Not proved"), hover);
  const actions = await providers.actions.provideCodeActions(document, new Range(4, 0, 4, 1));
  check("a quick fix makes proofs/Lib.antt", actions.length === 1 && actions[0].edit.steps[0][1] === path.join(T, "a, b/proofs/Lib.antt"), actions);
  const [, made, , text] = actions[0].edit.steps[1];
  fs.mkdirSync(path.dirname(made));
  fs.writeFileSync(made, text);
  watchers[0].create(Uri.file(made));
  check("a new file on the disk makes it stale", await until(() => bar().includes("stale"), 20), shown.bar);
  await commands.get("rattle.verify")();
  check("with the tactic, the problem has the values", await until(() => diagnostics.get(file)?.some((it) => it.message.includes("args.x = 255"))), diagnostics.get(file));

  edit(document, GOOD);
  await commands.get("rattle.verify")();   // it saves first
  check("the fixed program is VERIFIED", await until(() => bar() === "$(verified-filled) VERIFIED"), [shown.bar, shown.errors]);
  check("  with no problems", diagnostics.get(file).length === 0, diagnostics.get(file));
  await commands.get("rattle.showStatus")();
  check("the output says what was proved", shown.output.at(-1).includes("ensures { result ≤ x }") && shown.output.at(-1).includes("Axioms: none"), shown.output.at(-1));
  const before = shown.bar.length;
  edit(document, `${GOOD} `);
  check("one more character makes it stale", await until(() => bar().includes("stale"), 5) && !shown.bar.slice(before).some((it) => it.includes("VERIFIED")), shown.bar.slice(before));

  edit(document, GOOD.replace("    ensures { result ≤ x }\n", ""));
  await commands.get("rattle.verify")();
  check("a removed contract isn't VERIFIED", await until(() => bar().includes("contract changed, not verified")), shown.bar);
  check("  but a warning", diagnostics.get(file).some((it) => it.severity === 1), diagnostics.get(file));
  answer = undefined;
  await commands.get("rattle.acceptContracts")();
  check("accepting asks first, and shows the change", shown.asked[0][1].modal && shown.asked[0][1].detail.includes("ensures { result ≤ x }") && bar().includes("changed"), shown.asked);
  answer = "Accept These Contracts";
  await commands.get("rattle.acceptContracts")();
  check("after a yes it is verified", await until(() => bar().includes("VERIFIED")), shown.bar);

  await commands.get("rattle.test")();
  const task = shown.tasks[0]?.execution;
  check("tests run as a task, with no shell", task.program === settings.path && task.args[0] === "test" && task.options.cwd === path.join(T, "a, b"), task);
  const other = { uri: new Uri("/x.txt"), languageId: "plaintext" };
  vscode.window.activeTextEditor = { document: other };
  await commands.get("rattle.check")();
  check("a command in another file says what to do", shown.errors.at(-1) === "Rattle: open a file of a Rattle project first", shown.errors);
  vscode.window.activeTextEditor = { document };

  // ---- A server that ends, or isn't there ----
  const { execFileSync } = require("node:child_process");
  const servers = () => execFileSync("ps", ["-eo", "pid,ppid,args"], { encoding: "utf8" }).split("\n").filter((it) => it.includes("rattle_lsp") && it.trim().split(/\s+/)[1] === String(process.pid));
  const [server] = servers();
  process.kill(Number(server.trim().split(/\s+/)[0]), "SIGKILL");
  check("if the server dies, VERIFIED goes away", await until(() => bar() === "$(circle-outline) Rattle", 10), shown.bar.at(-1));
  check("  and it starts again", await until(() => bar().includes("not verified yet"), 30), shown.bar.at(-1));
  settings.path = "/no/such/rattle-litewait";
  fire("settings", { affectsConfiguration: () => true });
  check("a missing rattle-litewait is explained", await until(() => shown.errors.at(-1)?.includes("Install Rattle Litewait"), 20), shown.errors);
  await extension.deactivate();
  check("the end leaves no server", await until(() => servers().length === 0, 10), servers());

  const verified = ["unknown", "verifying", "stale", "changed", "failed", "anything"].filter((state) => /VERIFIED/.test(extension.statusText({ state, detail: "", warnings: [] }).text));
  check("only the state `verified` can say VERIFIED", verified.length === 0, verified);
  check("without a contract it says `safety only`", extension.statusText({ state: "verified", detail: "", warnings: ["NO CONTRACT: x"] }).text.includes("safety only"));
  console.log(`${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}
main().catch((error) => { console.error(error); process.exit(1); });
