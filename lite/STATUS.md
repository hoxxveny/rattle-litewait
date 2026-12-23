# Status (22 December 2026)

This page says what ran for real, what was only tested with a stand-in, and what nobody has run.

## The real compiler

We built upstream's compiler from source, at commit 3237c1496, on 2 cores and 8 GB of RAM (24 GB of swap).
[`docs/BUILDING.md`](../docs/BUILDING.md) has every measured time and size.

| What | Result |
|---|---|
| Stages 0 to 5 | Finished, in about 6 hours. Stages 4 and 5 are equal, byte for byte |
| Most memory | The biggest step's processes held 6.1 GB together. RAM and swap together rose by up to 9.0 GB |
| Upstream's 17 GB step (`std`'s names) | It took about 2 minutes, and stage 1 never held more than 6.1 GB. We don't know why it differs |

The compiler is not byte-identical to one that upstream's own toolchain makes: ours has stable Rust 1.97.0 and a musl
standard library that we built, because `static.rust-lang.org` was blocked. No theorem covers the compiler.

The whole standard library was then proved on the same machine: 40 minutes in all, of which 29 were `core` with the slow stage 2
compiler. The biggest step held 5.4 GB.

## The bundles

`builder/make-bundle.sh` packed both with the stage 5 compiler, without Bazel. Their `rattle-litewait` then passed `tests/test_real.sh`.

| What | Without proofs | With proofs |
|---|---|---|
| Download | about 58 MB | about 545 MB |
| Installed | about 156 MB | about 3.0 GB |

Installed from the download in a clean home folder, with swap off, on 2 cores and 8 GB:

| Command, on hello world | Time | Peak memory |
|---|---|---|
| `check` | 0.07 s | 70 MB |
| `run` (interpreter) | 0.09 s | 70 MB |
| `build` and `run-native` | 0.04 s | 35 MB |
| `build --release` | 0.2 s | 84 MB |
| `verify` | 5.4 s | 982 MB |

`verify` also accepted 26 of upstream's example programs, `io-cat`, `save` and a program of three crates, all with no axioms. It
refused a false contract, an addition that can overflow, and an index that can be out of bounds. All 27 examples that have an
expected output print it in the interpreter, natively and with `--release`.

## Other languages

`tests/test_foreign.sh` (C) and `tests/test_bridges.sh` (Python and Java) pass with the real compiler: Python 3.13 with NumPy and a virtual
environment, Java 21, and four threads that make 4,000 calls. All of it is unproved. Other versions of Python and Java are untested.

## The newer commands

| Part | Tests with the real compiler | Not tried |
|---|---|---|
| `verify` of a library | A verdict on a whole program that has it; false claims about C are refused | |
| `export` | `test_export.sh`: Python 3.13, Node 22, Java 21, Rust 1.97, Go, C and C++, with 100,000-call loops and threads | Other versions |
| `mcp`, `diagnose` | `test_mcp.sh`, by script. Claude Code connected to it | A task done by an AI model, Claude Desktop, Cursor |
| `lsp`, VS Code extension | `test_lsp.sh`, with a stand-in for VS Code's API | VS Code itself |
| `doubt`, `report` | `test_doubt.sh`, `test_report.sh` | Python older than 3.11 |
| Claude Code plugin | `test_skill.sh`; Claude Code 2.1.355 validated and installed it, and its setup script installed the real bundle from a local copy | The download from GitHub, and a model following the setup steps |
| Windows through WSL2 | On Windows Server 2025, a GitHub machine, with Ubuntu 24.04 from `wsl --install` and 4 GB of memory (`skill/tests/test_wsl.sh`): install, `run`, `build`, `test`, `verify`, `doubt`, `report`, on the Linux and the Windows drive, and most suites | Windows 10 and 11, and a laptop. Java, Rust and Go apps there |
| GitHub Action | `test_ci.sh`, its script on this machine | GitHub itself |

A separate reviewer attacked `export` and `mcp` before release and found ten problems, among them a false claim about C that counted as proved.
Each is fixed and has a test.

## Not run yet

- `builder/lowmem-bootstrap.sh` from start to finish. It was written after the build, from the scripts that did it.
  Its parts were tested (docs/BUILDING.md lists them), including stopping stage 2 and going on.
- The bootstrap with upstream's own Rust toolchain, and upstream's `notices.sh`. Both need `static.rust-lang.org`.
- Anything on a PC with less than 8 GB of RAM, on Windows 10 or 11, on a Mac, or with a desktop running.
- The memory cap (`RL_MEMORY_MAX`), because the test machine has no `systemd-run`. `.tar.zst` output, and `setup/add-swap.sh`.
- The Bazel rules against the public Bazel registry.
- Rattle Studio with this compiler.

## Tested with a stand-in compiler

`tests/stand-in/` has a test tool, not a compiler. It lets `tests/test_wrapper.sh` check the commands that
`rattle-litewait` builds and the files that it reads and writes, and that `doctor` fails a fake compiler.
`tests/test_edits.sh` checks the edits to upstream's scripts against a copy of upstream.
