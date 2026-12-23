# lite/: the `rattle-litewait` command and how its bundle is made

> Unofficial community project; not made, endorsed or supported by Anthropic. Start with the [main README](../README.md).

| Path | What it is |
|---|---|
| `bin/rattle-litewait` | The command. `rattle-litewait help` lists everything, and `rattle-litewait help config` explains projects with several crates |
| `libexec/` | Its parts: C code (`foreign.sh`), the Python and Java bridges (`bridges/`), the test runner (`run-tests.sh`, `harness/`), and the layout of the proofs |
| `examples/prove-it` | A claim that is proved for every input. Break it and watch it be rejected |
| `examples/calls-c`, `calls-python`, `calls-java` | Programs that use other languages' libraries (unproved) |
| `bazel/` | Optional Bazel rules ([docs/BAZEL.md](../docs/BAZEL.md)) |
| `builder/` | Building the compiler on an 8 GB PC, and packing a bundle ([docs/BUILDING.md](../docs/BUILDING.md)) |
| `setup/` | Adding swap, and memory settings for WSL2 |
| `tests/` | `test_wrapper.sh` needs no compiler. `test_real.sh BUNDLE` runs everything with a real one, and `test_foreign.sh` and `test_bridges.sh` cover other languages |
| `STATUS.md` | What ran for real, and what nobody has run yet |
