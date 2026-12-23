# Rattle Litewait for VS Code

Rattle is a Rust-like language whose compiler proves what the code claims. This extension shows what the real compiler and
the real proof checker say. Unofficial: not made, endorsed or supported by Anthropic.

- **Problems on each save:** type, borrow and syntax errors, in under a second for a small program.
- **Rattle: Prove This Program** runs the proof checker. Each claim that it can't prove is a problem on its own line, often with
  the values at which it fails: `fails at args.x = 255, args.y = 1`. Hover over the line for the goal and what is known there.
- **The status bar** says VERIFIED only after the checker accepted everything, and `stale` as soon as a file changes.
  `VERIFIED (safety only)` means that no function has a contract, so nothing shows that its results are right.
- **Changed contracts are caught.** If the code passes only because a promise was removed or changed since the last verified run,
  it says so, and waits for you to accept that.
- **Quick fixes** where the compiler names the fix, such as turning on the automatic tactic in `proofs/Lib.antt`.
- Colours and snippets for `.rt` and `.antt`. Type `\equiv` for `≡`, `\N` for `ℕ`, `\to` for `→`.

## You need

[Rattle Litewait](https://github.com/hoxxveny/rattle-litewait) on Linux or in WSL2, and Python 3.9 or newer. On Windows, open your folder with the
WSL extension, and install this one there. If `rattle-litewait` isn't in your `PATH`, set `rattle.path` to its whole path.

## Limits

- The colours of `.rt` files are approximate: upstream has no TextMate grammar for them. AnTT's grammar is upstream's own.
- There is no completion from types and no go-to-definition.
- Results are about the files on the disk. Proving saves your files first.
- `Rattle: Run the Tests` runs your project's code as you. Nothing but colours works until you trust the folder.
