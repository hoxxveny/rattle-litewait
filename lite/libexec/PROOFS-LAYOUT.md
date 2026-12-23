# The proofs/ folder of a bundle

`rattle-litewait verify` needs this folder beside `bin/` and `lib/`. Without it, it says "this bundle has no proofs" and
exits with 1. All of it comes from upstream's own steps. The compiler that made it has to be built with the same
logic as `bin/rattle`, and the library's `.rti` and `.rtc` files that it read have to be those in `lib/`.

```
proofs/
  logic.hashes            one line for each library of the logic: NAME SHA256 FILE...  (bazel/hash_library.sh)
  logic.words             where each of those is: NAME=PATH
  linux.hashes            the same for the logic with our Linux, which verdicts use
  linux.words
  logic-src/NAME/*.antt   the source of each library in linux.words, which has all of logic.words' too
  checked_logic/          the output of `rattle logic` for logic.hashes
  checked_linux_logic/    the same for linux.hashes
  lib/CRATE.contracts     the output of `rattle contracts` for core, os, access, global, alloc, heap and std
  lib/CRATE.contracts.below, .layouts, .records     which that step writes beside it
  lib/CRATE.theorem       the output of `rattle theorem --sliced` for the same crates
```

Not needed: `*.cache` folders, `out/`, `rt/`, `*.list` and `*.ok`.

**Paths.** Each line of a `.words` file is `NAME=PATH`, and a relative PATH starts at `proofs/`:

```
std=logic-src/std
native=logic-src/native
```

`verify` turns those into `--logic NAME=/where/the/bundle/is/proofs/logic-src/NAME` when it runs, so the bundle can be
moved. An absolute PATH works too, and lines that say only `--logic` are skipped, so the folder that a proof run on the
build machine leaves can be used as it is. The order of the lines matters: a library comes after those that it
imports. A `.hashes` file holds no folder, so it needs no change. It has to list exactly the `.antt` files that are in
each library, or the compiler refuses it.

**Making it.** `builder/make-bundle.sh` copies a finished proof run into this layout with its option `--proofs`. It may leave
other files here too, such as licences. `verify` doesn't read those.

**Trust.** The steps believe `checked_logic/`, `checked_linux_logic/`, and the library's contracts and theorems. Someone who can
change those can make `verify` pass for a false proof. SHA256SUMS shows only that the files are the ones that the
bundle's maker packed.

## What `verify` runs

These are the steps of upstream's `bazel/proofs.bzl`. Each starts with no `OUTPUT.cache` folder, since antt trusts it.

| Step | For | Logic |
|---|---|---|
| `contracts`, `theorem`, `typing` | each local library crate, after those that it uses | `logic` |
| `theorem` | the program | `logic` |
| `verdict` | every theorem, from `core`'s to the program's | `linux` |

A crate's steps read the contracts of the crates that it names, and of every standard library crate below it. A library's
`contracts` step gets those as `--library-crates` too. `VERIFIED` is printed only after `verdict` exits with 0 and
its executable exists.

A library gets `PROVED` only after a verdict too, on an empty program that has the whole library, not sliced to what the program uses. A
library's own steps take what an `extern` block claims about C on trust, and upstream's threat model says to rely on a library's contracts
only from a verified program.
