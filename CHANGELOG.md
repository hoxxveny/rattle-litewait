# Changelog

## Plugin 0.2.1 — 2026-12-23

The bundles are still those of 0.2.0.

- The plugin has its own README, icon and licence, and says which hosts it downloads from. [PRIVACY.md](PRIVACY.md) is new.
- The proof tools take the open project from Claude Code's environment, and no longer from an argument.

## 0.2.0 — 2026-12-22 (early preview)

The first public version, for upstream Rattle commit `3237c1496bb7566637d2bacf51c67d8c984d4e56`.

- **Bundles:** a ready-to-run Rattle compiler and optimized standard library, with or without the library's checked proofs. Built
  from upstream's source on 2 cores and 8 GB of RAM.
- **Claude Code plugin:** `/rattle-litewait:setup` checks the PC, downloads the pinned bundle after asking, installs it and tests it. The plugin also
  gives Claude the proof checker as tools, and live errors for `.rt` files.
- **Windows, through WSL2:** scripts keep their line endings with Git for Windows, and a proof file with Windows line endings gets a message with
  the fix. A crashed test no longer waits for WSL2's crash report. Tested on Windows Server 2025.
- **`rattle-litewait`:** `doctor`, `new`, `check`, `run`, `build [--release]`, `run-native`, `test`, `verify`, `watch`, `expand`. Local
  crates, and C code in unproved builds. No Bazel needed.
- **`rattle-litewait verify`:** real proof checking on an 8 GB PC, in about 1 GB for a small program.
- **`rattle-litewait add python` and `add java`:** call Python and Java libraries from an unproved program.
- **`rattle-litewait export`:** a proved library as ready packages for Python, Node.js, Java, Rust, Go, C and C++. It refuses functions
  with preconditions, and proves the wrapper that it generates.
- **`rattle-litewait mcp`, `lsp`, `diagnose`:** for AI agents, editors and scripts. A run whose contracts were weakened isn't called verified.
- **`rattle-litewait doubt` and `report`:** find weak contracts by breaking the code on purpose, and explain in plain English what was proved.
- **GitHub Action** that proves projects on every push, and a **VS Code extension**.
- **Claude skill:** installs a bundle and lets Claude write, run and prove Rattle with real compiler output.
- **Bazel rules** (optional), and **build scripts** to make a bundle yourself on an 8 GB PC.
- **Rattle Studio:** a browser IDE prototype. It hasn't run with the real compiler yet.
