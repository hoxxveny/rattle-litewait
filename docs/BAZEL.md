# Building with Bazel, and calling C

**You don't need Bazel for Rattle Litewait.** `rattle-litewait build` works without it, and also links C from a project's `c/`
folder. Use this page if your project already uses Bazel.

**Everything here is unproved.** These rules run no proof step. Also, Rattle checks no C, and can't check that an
`extern "C"` declaration matches the C function that it names: a wrong one compiles, links, and corrupts memory.
Every executable's file is called `NAME.unproved`, so that nobody mistakes it.

## Use it

You need x86-64 Linux or WSL2, Bazel 9, an unpacked Rattle Litewait bundle, and gcc if you call C
(`sudo apt install gcc libc6-dev`). You don't need Rust.

1. In `MODULE.bazel`, with the path of this repository's `lite/bazel` folder:

   ```python
   bazel_dep(name = "rattle_litewait")
   local_path_override(module_name = "rattle_litewait", path = "../rattle-litewait/lite/bazel")
   ```

2. Say where the bundle is. With nothing, it is `$RATTLE_LITEWAIT_HOME`, or else `~/.rattle-litewait`. Or add one of these:

   ```python
   rattle_litewait = use_extension("@rattle_litewait//:extensions.bzl", "rattle_litewait")
   rattle_litewait.bundle(path = "/opt/rattle-litewait")
   # or: rattle_litewait.bundle(url = "https://...tar.gz", sha256 = "...", strip_prefix = "rattle-litewait-...")
   ```

   With `url`, Bazel downloads the bundle itself, and everybody who builds the project gets the same one.

3. In `BUILD.bazel`, beside `src/main.rt`:

   ```python
   load("@rattle_litewait//:defs.bzl", "rattle_litewait_binary")

   rattle_litewait_binary(
       name = "calls_c",
       c_srcs = ["c/helpers.c", "c/helpers.h"],
   )
   ```

4. Run `bazel run :calls_c`. The executable is `bazel-bin/calls_c.unproved`.

[`lite/bazel/example`](../lite/bazel/example) is a whole project, with a crate that brings C of its own. It prints:

```text
add_scaled(2, 3, -10) = -50
fill_squares gave [0, 1, 4, 9, 16], total 30
adler32("Wikipedia") = 300286872
getpid() is positive: true
```

[`lite/examples/calls-c`](../lite/examples/calls-c/README.md) says how to declare a C function.

On an 8 GB PC, add `build --jobs=2` to `.bazelrc`. Otherwise Bazel runs one compiler for each CPU.

## The rules

`rattle_litewait_binary` makes an executable from `src/main.rt`, and `rattle_litewait_library` makes a crate from `src/lib.rt`
that others name in `deps`. Both take:

| Attribute | What it is |
|---|---|
| `srcs`, `root` | The sources, and the root module's file. The defaults are all of `src/`, and the file above. |
| `deps` | The `rattle_litewait_library` targets that it names. Every crate can name `core` and `std`. |
| `c_srcs` | `.c` files to compile with `gcc -O2 -Wall`, and the `.h` files that they include. |
| `copts` | More options for that. |
| `c_deps` | `.a` or `.o` files, or targets that make them. |
| `linkopts` | Installed C libraries, as in `["-lz"]`. Nothing else is allowed. |
| `calls_c` | Set it to `True` if the crate calls only libc or libm, so has none of the three above. |
| `crate_name` | The name in Rattle code, if it isn't the target's. |
| `threads` | Threads for each compiler step. The default is 1. |

A binary also takes `foreign_stack`, the bytes of stack that its C can count on. The default is 100 KiB.

## Limits

- No proofs, tests (`rattle_test`), `-O3`, or cargo-style features. For those, use upstream's rules.
- No C++, and no C with its own `main`.
- gcc and libc are the system's, not a pinned toolchain. Bazel rebuilds if `gcc --version` changes, but it can't see
  a change to an installed header or library. Don't share a remote cache between different Linux versions.
- `c_deps` takes only the files that a target itself makes. For a `cc_library`, list each library below it too.

## What was tested

On 2026-12-22, `lite/bazel/test.sh BUNDLE` passed all 21 checks, with Bazel 9.3.1 on x86-64 Linux, gcc, and a real
compiler (its SHA-256 starts with `25a9cbfd213d`) with a standard library that it built at the dev level. The script
builds and runs the example and three smaller programs, and checks edits, repeated builds and mistakes. By hand,
`linkopts = ["-lz"]` worked too.

That machine couldn't reach Bazel's module registry. So the modules that Bazel itself always asks for (`platforms`,
`rules_cc` and others) were empty or minimal stand-ins on disk. The rules load none of them, but these are **untested**:

- a build with the real registry, which is what you will have;
- `c_deps` with a `cc_library` (a `genrule` that makes an `.a` works);
- a bundle from `https://` (a `file://` URL works), and `git_override` or `archive_override` in place of a local path;
- macOS, ARM and Bazel 8, which can't work or weren't tried.

## Upstream's own rules

Upstream's `rattle_binary` takes C as `cc_deps = [":my_cc_library"]`, and can also prove a program, given `axioms` for
its C. Prefer it if your machine can build upstream. Put the bundle's `bin/rattle` at `rattle/build/rattle` in a copy
of upstream, and depend on that copy as its `tests/outside` does.

We tried this with an unproved program that calls C, and it is **untested**: Bazel stopped while it loaded the modules.
It needs more of the network than the rules above:

- `bcr.bazel.build`, for `rules_rust`, `rules_cc` and the modules below them. This is the host that stopped us.
- `static.rust-lang.org`, for the Rust toolchain. Upstream links C with rustc, even with no Rust code of your own.
  You also have to pick that toolchain in your `MODULE.bazel`, since `rules_rust` reads only the root module's.
- `github.com`, for the modules' sources.

It also compiles the standard library at `-O3` first, where the bundle already has it built.
