// A small client for the Language Server Protocol over stdio, for just what `rattle-litewait lsp` does. It uses Node alone, so
// that the extension has no dependency. It knows nothing of VS Code, so tests can run it without one.
"use strict";

const { spawn } = require("node:child_process");

class Client {
  /**
   * @param {{command: string, args: string[], env?: object, cwd?: string}} server
   * @param {{notification: Function, request: Function, closed: Function, log: Function}} on
   */
  constructor(server, on) {
    this.on = on;
    this.waiting = new Map();
    this.count = 0;
    this.buffer = Buffer.alloc(0);
    this.isOpen = true;
    // No shell: a path with spaces or quotes is just a path.
    this.process = spawn(server.command, server.args, { cwd: server.cwd, env: server.env, stdio: ["pipe", "pipe", "pipe"] });
    this.process.stdout.on("data", (data) => this.read(data));
    this.process.stderr.on("data", (data) => on.log(String(data).trimEnd()));
    this.process.stdin.on("error", () => {});   // `close` tells the same
    this.process.on("error", (error) => this.close(error));
    this.process.on("close", (code) => this.close(null, code));
  }

  close(error, code) {
    if (!this.isOpen) return;
    this.isOpen = false;
    for (const { reject } of this.waiting.values()) reject(new Error("the language server ended"));
    this.waiting.clear();
    this.on.closed(error, code);
  }

  send(message) {
    if (!this.isOpen) return;
    const body = Buffer.from(JSON.stringify({ jsonrpc: "2.0", ...message }), "utf8");
    this.process.stdin.write(Buffer.concat([Buffer.from(`Content-Length: ${body.length}\r\n\r\n`, "ascii"), body]));
  }

  notify(method, params) {
    this.send({ method, params });
  }

  request(method, params) {
    if (!this.isOpen) return Promise.reject(new Error("the language server isn't running"));
    const id = ++this.count;
    return new Promise((resolve, reject) => {
      this.waiting.set(id, { resolve, reject });
      this.send({ id, method, params });
    });
  }

  read(data) {
    this.buffer = Buffer.concat([this.buffer, data]);
    for (;;) {
      const end = this.buffer.indexOf("\r\n\r\n");
      if (end < 0) return;
      const size = /content-length: *(\d+)/i.exec(this.buffer.toString("ascii", 0, end));
      if (!size) {
        this.buffer = this.buffer.subarray(end + 4);
        continue;
      }
      const stop = end + 4 + Number(size[1]);
      if (this.buffer.length < stop) return;
      const body = this.buffer.toString("utf8", end + 4, stop);
      this.buffer = this.buffer.subarray(stop);
      try {
        this.take(JSON.parse(body));
      } catch (error) {
        this.on.log(`a message from the server couldn't be used: ${error.stack}`);
      }
    }
  }

  take(message) {
    if (message.method !== undefined && message.id !== undefined) {
      this.on.request(message.method, message.params);
      this.send({ id: message.id, result: null });
    } else if (message.method !== undefined) {
      this.on.notification(message.method, message.params);
    } else {
      const waiting = this.waiting.get(message.id);
      this.waiting.delete(message.id);
      if (!waiting) return;
      if (message.error) waiting.reject(new Error(message.error.message));
      else waiting.resolve(message.result);
    }
  }

  /** Asks the server to end, and ends it if it doesn't. */
  async stop() {
    if (!this.isOpen) return;
    const ended = new Promise((resolve) => this.process.once("close", resolve));
    const late = setTimeout(() => this.process.kill(), 3000);
    this.request("shutdown", null).then(() => this.notify("exit", null)).catch(() => {});
    await ended;
    clearTimeout(late);
  }
}

module.exports = { Client };
