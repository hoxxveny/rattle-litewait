# rattle-litewait commands

`rattle-litewait` runs only upstream's own `rattle` steps, with the prebuilt standard library from the bundle. The
"Runs" column shows the exact upstream step.

| Command | What it does | Runs |
|---|---|---|
| `rattle-litewait doctor` | Checks the PC, the bundle's checksums, and that the compiler really compiles | — |
| `rattle-litewait new [--lib] NAME` | A hello project, or a library | — |
| `rattle-litewait check` | Type and borrow errors | `rattle mir` |
| `rattle-litewait run` | `check`, then runs `main` in the interpreter, then prints `ended: …` | `rattle interpret` |
| `rattle-litewait build [--release]` | Native executable `.rattle-litewait/<crate>`. UNPROVED | `rattle build --unproved` |
| `rattle-litewait run-native [--release] [--] [ARGS]` | Builds, then runs it. UNPROVED | the executable |
| `rattle-litewait test [FILTER]` | Runs `#[test]` functions. Also `--crate NAME`, `--all`, `--list`, `--timeout S`. UNPROVED | a harness |
| `rattle-litewait verify` | Checks the proofs, then writes `.rattle-litewait/<crate>.verified` (`verified-builds.md`) | `rattle theorem`, `verdict` |
| `rattle-litewait watch` | Rebuilds on every change, until Ctrl-C. UNPROVED | `rattle build --watch` |
| `rattle-litewait add python\|java` | Copies a bridge into `src/` and `c/` (`other-languages.md`) | — |
| `rattle-litewait expand` | What the crate's macros write | `rattle expand` |
| `rattle-litewait help [COMMAND]`, `--version` | Help. Also `help config`, `help settings`, `help exit-codes` | — |

## Project layout

```
my_app/
  src/main.rt                    a program (or src/lib.rt, a library)
  proofs/ specs/                 proofs, and the definitions that contracts use (optional)
  c/*.c                          C code to link (optional; needs gcc; c/link.txt holds words like -lz)
  rattle-litewait.conf               settings (optional), such as: deps geometry
  crates/geometry/src/lib.rt     a local crate
  .rattle-litewait/                  outputs
```

`rattle-litewait help config` lists the settings. A program that calls only libc needs an empty `c/link.txt`.

## Settings (environment variables)

| Variable | Default | Effect |
|---|---|---|
| `RL_THREADS` | `2` | Compiler threads. `1` uses the least memory. Upstream's `build` would otherwise use one per processor |
| `RL_MEMORY_MAX` | 75% of RAM | Memory cap per compiler run, as a cgroup limit through `systemd-run` (for example `4G`). `off` turns it off. Without `systemd-run`, runs are uncapped |
| `RL_CRATE` | folder name | Crate name |
| `RATTLE_LITEWAIT_HOME` | folder above the script | Where the bundle is (`bin/rattle`, `lib/`) |

The cap is a cgroup, not `ulimit -v`. Upstream warns that `ulimit -v` breaks the proof checker, which reserves
far more address space than it uses.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | It worked |
| 1 | Errors in the source, a failed test, a failed proof, or a problem with the bundle |
| 2 | Wrong command line or `rattle-litewait.conf` |
| 70, 71 | `run` only: undefined behaviour; the interpreter couldn't finish |
| 132, 133 | The program panicked; it ran out of stack or memory |

Otherwise `run` and `run-native` give the program's own exit code.

## Limits

- `run`, `watch` and `verify` don't work with C code. Rattle can't check that a C function was declared with the right types.
- There is no optimized verified build yet (`verify --release`).
- `run` takes no arguments or environment variables, and can't open files.
