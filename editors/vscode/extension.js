// Rattle Litewait for VS Code. All that it says about a program comes from `rattle-litewait lsp`, which runs the real compiler and
// proof checker. This file only shows it.
"use strict";

const path = require("node:path");
const fs = require("node:fs");
const vscode = require("vscode");
const { Client } = require("./client.js");

const LANGUAGES = [{ language: "rattle", scheme: "file" }, { language: "antt", scheme: "file" }];
const RESTARTS = 3;

/** What the status bar says for each state of `rattle/status`. Only `verified` may say VERIFIED. */
function statusText(status) {
  if (!status) return { text: "$(circle-outline) Rattle", tip: "Open a file of a Rattle project." };
  const safetyOnly = (status.warnings || []).some((it) => it.startsWith("NO CONTRACT"));
  switch (status.state) {
    case "verified":
      return { text: safetyOnly ? "$(verified-filled) VERIFIED (safety only)" : "$(verified-filled) VERIFIED", tip: status.detail };
    case "verifying": return { text: "$(sync~spin) Rattle: proving…", tip: status.detail };
    case "stale": return { text: "$(history) Rattle: stale", tip: `${status.detail} Prove it again to know whether it still holds.`, colour: "warning" };
    case "changed": return { text: "$(warning) Rattle: contract changed, not verified", tip: status.detail, colour: "warning" };
    case "failed": return { text: "$(error) Rattle: not verified", tip: status.detail, colour: "error" };
    default: return { text: "$(circle-outline) Rattle: not verified yet", tip: status.detail || "No proof was checked since the editor started." };
  }
}

function toRange(it) {
  return new vscode.Range(it.start.line, it.start.character, it.end.line, it.end.character);
}

/** The project of a file, from the statuses that the server sent: the deepest folder that has it. */
function statusOf(statuses, file) {
  let best;
  for (const status of statuses.values()) {
    if ((file === status.folder || file.startsWith(status.folder + path.sep)) && (!best || status.folder.length > best.folder.length)) best = status;
  }
  return best;
}

class Extension {
  constructor(context) {
    this.statuses = new Map();
    this.progress = new Map();
    this.watchers = [];
    this.failures = 0;
    this.output = vscode.window.createOutputChannel("Rattle");
    this.diagnostics = vscode.languages.createDiagnosticCollection("rattle");
    this.bar = vscode.window.createStatusBarItem("rattle.status", vscode.StatusBarAlignment.Left, 10);
    this.bar.name = "Rattle proof status";
    this.bar.command = "rattle.showStatus";
    context.subscriptions.push(this.output, this.diagnostics, this.bar);

    const command = (name, action) => context.subscriptions.push(vscode.commands.registerCommand(name, async () => {
      try {
        await action();
      } catch (error) {
        vscode.window.showErrorMessage(`Rattle: ${error.message}`);
      }
    }));
    command("rattle.verify", async () => {
      const file = this.file();
      await vscode.workspace.saveAll(false);   // the proof checker reads the disk
      await this.execute("rattle.verify", file);
    });
    command("rattle.check", async () => {
      const file = this.file();
      await vscode.workspace.saveAll(false);
      await this.execute("rattle.check", file);
    });
    command("rattle.cancel", () => this.execute("rattle.cancel", this.file()));
    command("rattle.run", () => this.task("run"));
    command("rattle.test", () => this.task("test"));
    command("rattle.restart", () => this.restart());
    command("rattle.showStatus", () => this.showStatus());
    command("rattle.acceptContracts", () => this.acceptContracts());

    context.subscriptions.push(
      vscode.workspace.onDidOpenTextDocument((it) => this.opened(it)),
      vscode.workspace.onDidChangeTextDocument((event) => {
        if (this.isOurs(event.document) && event.contentChanges.length > 0) {
          this.client?.notify("textDocument/didChange", {
            textDocument: { uri: event.document.uri.toString(), version: event.document.version },
            contentChanges: [{ text: event.document.getText() }],
          });
        }
      }),
      vscode.workspace.onDidSaveTextDocument((it) => {
        if (this.isOurs(it)) this.client?.notify("textDocument/didSave", { textDocument: { uri: it.uri.toString() } });
      }),
      vscode.workspace.onDidCloseTextDocument((it) => {
        if (this.isOurs(it)) this.client?.notify("textDocument/didClose", { textDocument: { uri: it.uri.toString() } });
      }),
      vscode.window.onDidChangeActiveTextEditor(() => this.show()),
      vscode.workspace.onDidChangeConfiguration((event) => {
        if (event.affectsConfiguration("rattle.path") || event.affectsConfiguration("rattle.home")) this.restart();
        else if (event.affectsConfiguration("rattle")) this.client?.notify("workspace/didChangeConfiguration", { settings: { rattle: this.settings() } });
      }),
      vscode.languages.registerHoverProvider(LANGUAGES, { provideHover: (document, position) => this.hover(document, position) }),
      vscode.languages.registerCodeActionsProvider(LANGUAGES, {
        provideCodeActions: (document, range) => this.codeActions(document, range),
      }, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }),
    );
    if (vscode.workspace.isTrusted) this.start();
    else context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(() => this.start()));
    this.show();
  }

  settings() {
    return { verifyOnSave: vscode.workspace.getConfiguration("rattle").get("verifyOnSave") === true };
  }

  program() {
    const settings = vscode.workspace.getConfiguration("rattle");
    const env = { ...process.env };
    if (settings.get("home")) env.RATTLE_LITEWAIT_HOME = settings.get("home");
    return { command: settings.get("path") || "rattle-litewait", env };
  }

  isOurs(document) {
    return document.uri.scheme === "file" && (document.languageId === "rattle" || document.languageId === "antt" || path.basename(document.uri.fsPath) === "rattle-litewait.conf");
  }

  // ---- The server ----

  start() {
    const { command, env } = this.program();
    const client = new Client({ command, args: ["lsp"], env }, {
      log: (text) => this.output.appendLine(text),
      notification: (method, params) => this.notification(method, params),
      request: (method, params) => this.request(method, params),
      closed: (error, code) => {
        if (this.client === client) this.crashed(command, error, code);
      },
    });
    this.client = client;
    client.request("initialize", {
      processId: process.pid,
      rootUri: null,
      initializationOptions: this.settings(),
      capabilities: { window: { workDoneProgress: true }, workspace: { didChangeWatchedFiles: { dynamicRegistration: true } } },
    }).then(() => {
      this.failures = 0;
      client.notify("initialized", {});
      for (const document of vscode.workspace.textDocuments) this.opened(document);
    }).catch(() => {});
  }

  opened(document) {
    if (!this.isOurs(document)) return;
    this.client?.notify("textDocument/didOpen", {
      textDocument: { uri: document.uri.toString(), languageId: document.languageId, version: document.version, text: document.getText() },
    });
  }

  forget() {
    // Nothing that a server said outlives it, VERIFIED least of all.
    this.client = undefined;
    this.statuses.clear();
    this.diagnostics.clear();
    for (const done of this.progress.values()) done.resolve();
    this.progress.clear();
    for (const it of this.watchers.splice(0)) it.dispose();
    this.show();
  }

  crashed(command, error, code) {
    this.forget();
    if (error && error.code === "ENOENT") {
      vscode.window.showErrorMessage(`Rattle: can't start '${command}'. Install Rattle Litewait, or set rattle.path to its whole path.`);
      return;
    }
    this.failures += 1;
    this.output.appendLine(`the language server ended (${error ? error.message : `exit ${code}`})`);
    if (this.failures <= RESTARTS) setTimeout(() => { if (!this.client && !this.isDone) this.start(); }, 1000 * this.failures);
    else vscode.window.showErrorMessage("Rattle: the language server keeps ending. See the Rattle output, then use Rattle: Restart the Language Server.");
  }

  async stop() {
    const client = this.client;
    this.forget();
    await client?.stop();
  }

  async restart() {
    if (!vscode.workspace.isTrusted) return;
    await this.stop();
    this.failures = 0;
    this.start();
  }

  async dispose() {
    this.isDone = true;
    await this.stop();
  }

  notification(method, params) {
    if (method === "textDocument/publishDiagnostics") {
      this.diagnostics.set(vscode.Uri.parse(params.uri), params.diagnostics.map((it) => this.diagnostic(it)));
    } else if (method === "rattle/status") {
      this.statuses.set(params.project, { ...params, folder: vscode.Uri.parse(params.project).fsPath });
      this.show();
    } else if (method === "window/showMessage") {
      vscode.window.showErrorMessage(`Rattle: ${params.message}`);
    } else if (method === "$/progress") {
      this.showProgress(params.token, params.value);
    }
  }

  request(method, params) {
    if (method !== "client/registerCapability") return;
    for (const { registerOptions } of params.registrations) {
      for (const { globPattern } of (registerOptions && registerOptions.watchers) || []) {
        const watcher = vscode.workspace.createFileSystemWatcher(globPattern);
        const tell = (type) => (uri) => this.client?.notify("workspace/didChangeWatchedFiles", { changes: [{ uri: uri.toString(), type }] });
        watcher.onDidCreate(tell(1));
        watcher.onDidChange(tell(2));
        watcher.onDidDelete(tell(3));
        this.watchers.push(watcher);
      }
    }
  }

  diagnostic(it) {
    const severity = it.severity === 2 ? vscode.DiagnosticSeverity.Warning : vscode.DiagnosticSeverity.Error;
    const shown = new vscode.Diagnostic(toRange(it.range), it.message, severity);
    shown.source = it.source;
    if (it.code) shown.code = it.code;
    if (it.relatedInformation) {
      shown.relatedInformation = it.relatedInformation.map((one) => new vscode.DiagnosticRelatedInformation(
        new vscode.Location(vscode.Uri.parse(one.location.uri), toRange(one.location.range)), one.message));
    }
    return shown;
  }

  showProgress(token, value) {
    if (value.kind === "begin") {
      const isProof = value.title.includes("proving");
      vscode.window.withProgress({
        location: isProof ? vscode.ProgressLocation.Notification : vscode.ProgressLocation.Window,
        title: value.title,
        cancellable: isProof && value.cancellable,
      }, (progress, cancelled) => new Promise((resolve) => {
        this.progress.set(token, { progress, resolve });
        cancelled.onCancellationRequested(() => this.client?.notify("window/workDoneProgress/cancel", { token }));
      }));
    } else if (value.kind === "report") {
      this.progress.get(token)?.progress.report({ message: value.message });
    } else {
      this.progress.get(token)?.resolve();
      this.progress.delete(token);
    }
  }

  // ---- What the person sees and does ----

  file() {
    const document = vscode.window.activeTextEditor?.document;
    if (!document || !this.isOurs(document)) throw new Error("open a file of a Rattle project first");
    return document.uri;
  }

  async execute(command, uri) {
    if (!this.client) throw new Error("the language server isn't running. Use Rattle: Restart the Language Server");
    await this.client.request("workspace/executeCommand", { command, arguments: [uri.toString()] });
  }

  status() {
    const document = vscode.window.activeTextEditor?.document;
    if (document && this.isOurs(document)) return statusOf(this.statuses, document.uri.fsPath);
    return this.statuses.size === 1 ? this.statuses.values().next().value : undefined;
  }

  show() {
    const status = this.status();
    const { text, tip, colour } = statusText(status);
    this.bar.text = text;
    this.bar.tooltip = status ? `${status.name}: ${tip}` : tip;
    this.bar.backgroundColor = colour ? new vscode.ThemeColor(`statusBarItem.${colour}Background`) : undefined;
    const document = vscode.window.activeTextEditor?.document;
    if (status || (document && this.isOurs(document))) this.bar.show();
    else this.bar.hide();
  }

  showStatus() {
    const status = this.status();
    if (!status) throw new Error("open a file of a Rattle project first");
    const lines = [`${status.name}: ${status.state === "verified" ? "VERIFIED" : `NOT VERIFIED (${status.state})`}`, status.detail];
    if (status.contracts.length) lines.push("", "What the proof covers:", ...status.contracts);
    if (status.state === "verified" || status.state === "changed") lines.push("", `Axioms: ${status.axioms.join("\n") || "none"}`);
    if (status.changes) lines.push("", "Contracts that changed since the last verified run:", status.changes);
    if (status.warnings.length) lines.push("", ...status.warnings.map((it) => `WARNING: ${it}`));
    this.output.appendLine(`${lines.join("\n")}\n`);
    this.output.show(true);
  }

  async acceptContracts() {
    const uri = this.file();
    const status = this.status();
    if (!status || status.state !== "changed") throw new Error("no changed contract is waiting. Prove the program first");
    const accept = "Accept These Contracts";
    const answer = await vscode.window.showWarningMessage("The code now promises something else than when it was last verified. Is that what you want?",
      { modal: true, detail: status.changes }, accept);
    if (answer === accept) await this.execute("rattle.acceptContracts", uri);
  }

  async task(command) {
    const folder = projectFolder(this.file().fsPath);
    if (!folder) throw new Error("no folder above this file has a src/main.rt or src/lib.rt");
    await vscode.workspace.saveAll(false);
    const { command: program, env } = this.program();
    const task = new vscode.Task({ type: "rattle", task: command }, vscode.TaskScope.Workspace, command, "Rattle",
      new vscode.ProcessExecution(program, [command], { cwd: folder, env: env.RATTLE_LITEWAIT_HOME ? { RATTLE_LITEWAIT_HOME: env.RATTLE_LITEWAIT_HOME } : {} }));
    task.presentationOptions = { reveal: vscode.TaskRevealKind.Always, clear: true };
    await vscode.tasks.executeTask(task);
  }

  async hover(document, position) {
    const found = await this.ask("textDocument/hover", { textDocument: { uri: document.uri.toString() }, position: { line: position.line, character: position.character } });
    return found ? new vscode.Hover(new vscode.MarkdownString(found.contents.value), toRange(found.range)) : undefined;
  }

  async codeActions(document, range) {
    const found = await this.ask("textDocument/codeAction", {
      textDocument: { uri: document.uri.toString() },
      range: { start: { line: range.start.line, character: range.start.character }, end: { line: range.end.line, character: range.end.character } },
      context: { diagnostics: [] },
    });
    return (found || []).map((it) => {
      const action = new vscode.CodeAction(it.title, vscode.CodeActionKind.QuickFix);
      action.edit = new vscode.WorkspaceEdit();
      for (const change of it.edit.documentChanges) {
        if (change.kind === "create") {
          action.edit.createFile(vscode.Uri.parse(change.uri), { ignoreIfExists: true });
        } else {
          for (const edit of change.edits) action.edit.replace(vscode.Uri.parse(change.textDocument.uri), toRange(edit.range), edit.newText);
        }
      }
      return action;
    });
  }

  async ask(method, params) {
    try {
      return await this.client?.request(method, params);
    } catch (error) {
      this.output.appendLine(`${method}: ${error.message}`);
      return undefined;
    }
  }
}

/** The nearest folder above a file that has a src/main.rt or src/lib.rt. */
function projectFolder(file) {
  for (let folder = path.dirname(file); ; folder = path.dirname(folder)) {
    if (["main.rt", "lib.rt"].some((it) => fs.existsSync(path.join(folder, "src", it)))) return folder;
    if (path.dirname(folder) === folder) return undefined;
  }
}

let extension;

function activate(context) {
  extension = new Extension(context);
}

async function deactivate() {
  await extension?.dispose();
  extension = undefined;
}

module.exports = { activate, deactivate, statusText };
