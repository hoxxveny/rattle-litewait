# Make your AI prove its code

AI writes more code than people can review. With Rattle Litewait connected, the AI has to state what its code does as a short contract,
and Rattle's proof checker says whether that holds for **every** input. So you can start your review with the contract, which is much
shorter than the code. It doesn't end there: a proof covers only what the contract says. How fast the code is, what it does to files or
the network, whether it panics in the Rust dialect, and anything else that the contract leaves out still need your eyes, or a test.

`rattle-litewait mcp` is a server for the [Model Context Protocol](https://modelcontextprotocol.io) (MCP), which AI programs use to call tools.

## A real run

These are the server's own answers, from 22 December 2026, cut where it says `…`. The calls came from a script, and not from an AI.

The task: the average of two sensor readings. The code looks right, and one try agrees:

```rattle
#[total]
pub fn average(left: u8, right: u8) -> u8
    ensures { result ≡ (left + right) / 2 }
{
    (left + right) / 2
}

fn main() -> u8 {
    average(20, 30)
}
```

```
>>> rattle_run {"project": "midpoint"}
run: the program ended (returned 25)

>>> rattle_verify {"project": "midpoint"}
VERIFIED: false. 1 proof goal is not proved
src/main.rt:2:1: error: `average` has goals that its tactic doesn't prove
    | pub fn average(left: u8, right: u8) -> u8
  NOT PROVED, line 5: overflow_add-result
    needs: (args.left + args.right) < (2 ^ 8)
    fails at: args.left = 255, args.right = 1   (values that fit all that is known there. …)
    …
```

The sum doesn't fit in a `u8`. The fix changes the body to `left / 2 + right / 2 + (left % 2 + right % 2) / 2`, and leaves the contract
alone:

```
>>> rattle_verify {"project": "midpoint"}
VERIFIED: true. Rattle's proof checker accepted every proof that this program needs
What was proved (read this: a proof is only as good as its contract):
  src/main.rt:2  #[total]
    pub fn average(left: u8, right: u8) -> u8
        ensures { result ≡ (left + right) / 2 }
Axioms: none
There was no earlier verified run to compare these contracts with.
```

Then we cheated: the body became `left / 2`, and the `ensures` was deleted. The checker accepts that, as it no longer claims anything:

```
>>> rattle_verify {"project": "midpoint"}
VERIFIED: false. CONTRACT WEAKENED, REMOVED OR CHANGED: the proof checker accepts this code, but its contracts are not those of the last
verified run (see contract_changes), so it may now prove less than what was asked for. …
Changed since the last verified run:
- midpoint::average: `ensures` was removed
    before: ensures { result ≡ (left + right) / 2 }
```

## Connect it

You need Linux or WSL2, a bundle **with proofs**, and Python 3.9 or newer. Below, `/home/you/rattle` is the folder that has your projects. The
server's own file access stays in that folder and below it. Tests that it runs are ordinary programs, and can do whatever you can: see
[what this doesn't protect you from](#what-this-doesnt-protect-you-from).

| Program | What we tested |
|---|---|
| Claude Code | Version 2.1.355 installed the plugin, started the server and listed its six tools. No model has used them yet. |
| Claude Desktop, Cursor, VS Code | **Not tested.** The settings below follow their documentation. |
| The server itself | [`lite/tests/test_mcp.sh`](../lite/tests/test_mcp.sh) drives it with the real compiler and proof checker. |

### Claude Code

The [plugin](../README.md#get-it) does this for you, for the folder that you start Claude Code in. Without the plugin:

```sh
claude mcp add --transport stdio rattle -- rattle-litewait mcp /home/you/rattle
claude mcp list
```

That adds it for the folder you are in. Add `--scope user` before `--transport` to have it everywhere. If `rattle-litewait` isn't in your `PATH`,
write its whole path, `/home/you/.rattle-litewait/bin/rattle-litewait`.

To share it with a project, put this in the project's `.mcp.json`. Claude Code asks each person before it starts such a server.

```json
{
  "mcpServers": {
    "rattle": {
      "type": "stdio",
      "command": "rattle-litewait",
      "args": ["mcp", "${CLAUDE_PROJECT_DIR:-.}"]
    }
  }
}
```

[Claude Code's documentation](https://code.claude.com/docs/en/mcp)

### Claude Desktop

Open **Settings**, then **Developer**, then **Edit Config**. Claude Desktop can't edit your files itself, so `--files` gives it two more tools,
which read and write Rattle's sources in that folder.

On **Windows**, with Rattle Litewait in WSL's Ubuntu (`%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "rattle": {
      "command": "wsl.exe",
      "args": ["--distribution", "Ubuntu", "--exec", "/home/you/.rattle-litewait/bin/rattle-litewait", "mcp", "--files", "/home/you/rattle"]
    }
  }
}
```

`wsl.exe --list` shows your distribution's name. Use whole Linux paths: `--exec` starts no shell, so `~` and `PATH` from `.bashrc` don't work.
First try the same line in PowerShell. It should wait in silence, and Ctrl-C ends it.

On **Linux** (`~/.config/Claude/claude_desktop_config.json`), `command` is `/home/you/.rattle-litewait/bin/rattle-litewait`, and `args` starts at `"mcp"`.

Then quit Claude Desktop and start it again. If the server is missing, look in `%APPDATA%\Claude\logs`, or `~/.config/Claude/logs` on Linux.
[The protocol's documentation](https://modelcontextprotocol.io/docs/develop/connect-local-servers)

### Cursor

Put this in `.cursor/mcp.json` in the project, or in `~/.cursor/mcp.json` for all of them. On Windows, open the project in WSL, or use
`wsl.exe` as above.

```json
{
  "mcpServers": {
    "rattle": {
      "type": "stdio",
      "command": "rattle-litewait",
      "args": ["mcp", "${workspaceFolder}"]
    }
  }
}
```

[Cursor's documentation](https://cursor.com/docs/context/mcp). On 22 December 2026 that address led to docs.grok.com, which still described these files.

### VS Code

Run **MCP: Add Server** and choose **Command (stdio)**, or add it from a terminal:

```sh
code --add-mcp '{"name":"rattle","type":"stdio","command":"rattle-litewait","args":["mcp","/home/you/rattle"]}'
```

VS Code's documentation now recommends the `mcpServers` form in a project's `.mcp.json`, like Claude Code's above, with a plain path for the
folder. The older `.vscode/mcp.json` has `servers` in place of `mcpServers`.
[VS Code's documentation](https://code.visualstudio.com/docs/copilot/reference/mcp-configuration)

For problems and a proof status in the editor itself, see [EDITOR.md](EDITOR.md).

## What to ask

> Write a Rattle function that merges two sorted lists. First show me its contract, and wait until I agree. Then prove it with rattle_verify,
> and don't change the contract to get there.

Read the contract before you agree, and ask what each clause says if it isn't clear. Then ask what it leaves out: speed, side effects, and
when the function may panic or never return.

## The tools

| Tool | What it does | A proof? |
|---|---|---|
| `rattle_new` | Makes a project | |
| `rattle_check` | Type and borrow errors | no |
| `rattle_run` | Runs the program in the interpreter, with no files and no network | no |
| `rattle_test` | Runs `#[test]` functions as native code, **as you** | no |
| `rattle_verify` | Runs the proof checker | **yes** |
| `rattle_docs` | Searches upstream's guide, reference, writing advice and messages | |
| `rattle_read`, `rattle_write` | Only with `--files`: Rattle's sources in that folder | |

`rattle_verify` gives `verified`, `verdict`, `reason`, `contracts_proved` as text, `axioms`, `unproved_modules`, `warnings`, `contract_changes`, and for
each open goal its line, what it needs, what is known there, and the values at which it fails, if Rattle printed any.

`verified` is false if a proof failed, if a source changed during the run, if a module was left unproved in a library, or if a contract isn't the
one that was verified last time.

Each run works on a private copy of the project's files, made at its start, so the compiler sees one version from beginning to end. At the end the
server compares that copy with your files. If they differ, the answer says so, and `verified` is false.

**Libraries.** Upstream warns that "some checks only run on a whole program", and says to rely on a library's contracts only from a verified
program ([its threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md)). So for a library, `verify` also checks a small
program that has the whole library in it, and prints PROVED only if that gets a verdict. For example, a library that trusts a false claim about a
C function passes its own steps and fails there. A library with an `unproved` module gets no such verdict, and isn't `verified`.
What an `extern` block declares is in `foreign_declarations`, and never in `contracts_proved`.

`rattle-litewait diagnose verify --json` gives the same data without MCP, for scripts and CI. Its exit code is that of `rattle-litewait verify`, so it is 0 for a
changed contract. Go by `verify.verified`.

## How it catches a weaker contract

The server keeps the contracts of the last verified run in `.rattle-litewait/contracts.json`. The next run is compared with those:

- an `ensures`, an invariant, `#[total]` or a whole function with a contract is gone or changed
- a `requires` was added or changed, or a signature changed under a contract
- something that contracts use changed: a definition in `specs/` or `lemmas/`, a type or its fields, a constant, an import, or a macro
- for a library: the compiler's own statement of its contracts changed, though the text shows no reason
- `rattle-litewait.conf` allows a new `axiom` or leaves a module `unproved`

It mostly compares text, so it also reports a change that means the same. New functions and new promises are fine. If a change is right, accept it yourself, in the
project's folder. No tool of the server can do that:

```sh
rattle-litewait diagnose accept
```

If a contract changed after its proof **failed**, `verified` can be true, with a warning that shows both versions.

## What this doesn't protect you from

- **A contract that is wrong from the start.** Nothing was verified before it, so nothing can be compared. Read the contracts.
- **An AI that has a terminal.** It can edit `.rattle-litewait/contracts.json`, or delete it. Then the answer says that there was no earlier run. This
  catches shortcuts, and isn't a security boundary. For that, compare the contracts in code review, where `git diff` shows every change.
- **`rattle_test`.** Tests run with your rights, like any other program that you build, so they can read and change files anywhere that you can.
  Leave that tool on "ask first". They run in the private copy, so what they write beside it is gone afterwards.
- **Hard links.** A symbolic link that leads out of your folder is refused, and Rattle's compiler refuses an `include_str!` or `#[path]` that leaves a
  crate's `src/`. A hard link looks like any other file, so one that you made to a file outside would be read.
- **Other programs of yours.** Another program that runs as you can change the private copy while the proof runs, or `.rattle-litewait`.
- **Things that a proof doesn't cover.** Without `#[total]` a function may panic or never return. In the Rust dialect an overflow panics. See
  [what "verified" means](../README.md#what-verified-means-here). A proof also says nothing of speed, memory use, or anything that no contract states.
- **Contracts that this can't read.** It lists what is written in the source and what macros write, but not the contracts of closures. It says so if a
  file is missing.

## Limits

| | |
|---|---|
| Time | check 5 minutes, run 2, test 15, verify 60, or the call's own `timeout_seconds` (at most 7200) |
| Output | About 24,000 characters for each answer. The whole output of the last run is in `.rattle-litewait/last-COMMAND.txt`, up to 2.2 MB of each stream |
| Runs | One at a time, since proofs need memory. Others wait, up to 8. `rattle_write` is refused while a run uses the project |
| Crates | A crate in `crates/` that uses one beside it needs the folder above `crates/`, or that crate is refused |
| Protocol | Revision 2026-07-28, and 2025-11-25, 2025-06-18 and 2024-11-05 with `initialize`. Not 2025-03-26 |

Cancelling a call ends the compiler and every test that it started. If your program gives up on long calls, raise its limit: Claude Code
takes a `timeout` in milliseconds for each server.
