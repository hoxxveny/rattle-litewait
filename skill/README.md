# Rattle Litewait for Claude Code

Tests check the inputs you thought of. This plugin lets Claude write code in Rattle, a Rust-like language, and have a proof checker look at
**every** input. It sets everything up on an ordinary PC, so you don't need the 32 GB of RAM that building Rattle from source asks for.

**Unofficial community project.** Rattle is Anthropic's open-source language. This plugin isn't made, endorsed or supported by Anthropic. It
packages Rattle's own compiler and proof checker, and changes neither.

## What you need

- Linux on an x86-64 processor with AVX2, or Windows with WSL2. It doesn't run on a Mac.
- 4 GB of free disk space for the version with proofs, or 1 GB for the small one that can't prove anything.
- For the version with proofs, 4 GB of RAM is enough for small programs. Bigger proofs need more.

## Start

1. In Claude Code, install the plugin:

   ```
   /plugin install rattle-litewait --marketplace hoxxveny/rattle-litewait
   ```
2. Run `/rattle-litewait:setup`. Claude checks your PC, asks before it downloads, and installs.
3. Run `/reload-plugins`, so that the proof checker connects.
4. Ask Claude for something.

## Things to ask

- "Write a function in Rattle that averages two sensor readings, and prove that it can never overflow."
- "Write a binary search in Rattle and prove that every index it uses is inside the list. Show me the inputs that break it, if any do."
- "This function is verified. Check whether its contract is too weak: change the code on purpose and see what the proof still accepts."
- "Explain in plain English what was proved in this project, and what wasn't."

## What's in it

| Part | What it does |
| - | - |
| Skill `setup` | Checks the PC, then downloads and installs Rattle Litewait. |
| Skill `rattle-litewait` | Teaches Claude the commands, the language and the usual errors. |
| MCP server `rattle` | Six tools on your own PC: new project, check, run, test, verify and docs. |
| Language server `rattle` | Shows errors and unproved goals in `.rt` files. |

## What it downloads, runs and changes

- **One download, and only when you say yes.** Setup gets one bundle from this project's
  [GitHub releases](https://github.com/hoxxveny/rattle-litewait/releases): 358 MB with proofs, or 60 MB without. It holds compiled programs:
  Rattle's compiler and proof checker, built from [anthropics/rattle](https://github.com/anthropics/rattle), with the wrapper scripts from this
  repository. The plugin pins the SHA-256 of each bundle and refuses any other file. How they were built is in
  [BUILDING.md](https://github.com/hoxxveny/rattle-litewait/blob/main/docs/BUILDING.md).
- **Where it goes.** `~/.rattle-litewait`, in your home folder. It never uses `sudo`. If you agree, setup adds two lines to `~/.bashrc` (and to `~/.zshrc`, if
  you have one) so that you can type `rattle-litewait` in a terminal.
- **What runs.** The two servers start with Claude Code, run on your PC and talk only to Claude Code. The proof tools work in the project that you have open. Running
  or testing a program runs that program with your own rights, so don't run code that you don't trust.
- **What is sent.** Nothing. After the download the plugin makes no network connection of its own. It has no account, no tracking and no
  analytics. See the [privacy note](https://github.com/hoxxveny/rattle-litewait/blob/main/PRIVACY.md).

## Limits

- A proof covers only what the contract says. It says nothing about speed, or about what the contract leaves out.
- `rattle-litewait build` makes programs that are **not** proved, and the tools call them UNPROVED. Only `verify` proves anything.
- Rattle is a research preview. Anthropic says that it isn't security audited and isn't maintained. Don't rely on it alone for code that has to be safe.

## Remove it

Uninstall the plugin, delete `~/.rattle-litewait` and `~/.rattle-litewait.old`, and take out the two lines after `# Rattle Litewait` in `~/.bashrc`
(and in `~/.zshrc`).

## Help

- Something fails: ask Claude to "check my Rattle setup", or read
  [troubleshooting](https://github.com/hoxxveny/rattle-litewait/blob/main/skill/rattle-litewait/references/troubleshooting.md).
- Bugs and questions: [GitHub issues](https://github.com/hoxxveny/rattle-litewait/issues).
- Security problems: [report privately](https://github.com/hoxxveny/rattle-litewait/security).

License: Apache-2.0.
