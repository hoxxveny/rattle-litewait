# Rattle in your editor

You see type errors on each save, and every claim that couldn't be proved on its own line, often with the values at which it fails:

```
not proved: overflow_add-result
(args.left + args.right) < (2 ^ 8)
fails at args.left = 255, args.right = 1
```

**What we tested:** the language server with the real compiler and proof checker, and the extension's code against a stand-in for VS Code's API.
The colours ran in VS Code's own grammar engine over 3,000 of upstream's files. **Nobody has run the extension in VS Code itself yet.**

## VS Code

You need Linux or WSL2, a bundle with proofs, and Python 3.9 or newer. On Windows, first open your folder with VS Code's WSL extension.

1. Download `rattle-litewait.vsix` from the Releases page, or make it:

   ```sh
   python3 editors/vscode/pack.py rattle-litewait.vsix
   ```

2. Install it. On Windows, do this in the WSL window's terminal:

   ```sh
   code --install-extension rattle-litewait.vsix
   ```

3. Open a folder that has a Rattle project, and trust it. If `rattle-litewait` isn't in your `PATH`, set `rattle.path` to its whole path.
4. Open a `.rt` file, and run **Rattle: Prove This Program** from the Command Palette, or with the button at the top right.

| Status bar | It means |
|---|---|
| VERIFIED | The checker accepted every proof, for the files as they are now |
| VERIFIED (safety only) | The same, but no function has a contract. So nothing shows that the results are right |
| stale | A file changed since the last proof run |
| not verified | A proof failed. The problems say which |
| contract changed, not verified | The proofs pass, but a contract isn't the one that was verified last time. Read the change, then run **Rattle: Accept the Changed Contracts** if you want it |
| not verified yet | Nothing was proved since the editor started |

Click it to see the contracts, axioms and warnings. If you undo a change and save, a proof of that very text counts again.

| Setting | Default | |
|---|---|---|
| `rattle.path` | `rattle-litewait` | The command, or its whole path. A project can't set it |
| `rattle.home` | empty | The bundle's folder, if the command doesn't find its own |
| `rattle.verifyOnSave` | off | Prove on each save. A small program takes seconds and about 1 GB of memory |

Hover over a failed line for its goal and all that is known there. Quick fixes are there only where the compiler names the fix: the automatic
tactic's line in `proofs/Lib.antt`, its outline of `proofs/Invariants.antt`, and names that it suggests.

## Other editors

`rattle-litewait lsp` is a language server over stdio. These settings are **untested**. For Neovim 0.11 or newer:

```lua
vim.filetype.add({ extension = { rt = 'rattle', antt = 'antt' } })
vim.lsp.config('rattle', { cmd = { 'rattle-litewait', 'lsp' }, filetypes = { 'rattle', 'antt' } })
vim.lsp.enable('rattle')
```

It has the commands `rattle.check`, `rattle.verify`, `rattle.cancel` and `rattle.acceptContracts`, each with the file's URI as its argument, and the
initialization option `{"verifyOnSave": true}`. The notification `rattle/status` has the state: only `verified` means verified.

AnTT's tree-sitter grammar for Neovim and Helix is upstream's, in `antt/editors/tree-sitter`.

## Limits

- The colours of `.rt` files are approximate, since upstream has no TextMate grammar for them. AnTT's grammar is upstream's own.
- There is no completion from types, no go-to-definition and no renaming. Upstream's `antt lsp` has some of that for AnTT alone. It isn't in the bundle,
  and can't read a crate's `proofs/`, whose imports Rattle's compiler generates.
- It reads files from the disk, so save first. **Prove This Program** saves for you.
- Goals of a macro are shown at the line that the compiler names.
