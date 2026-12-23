---
name: rattle-litewait
description: Install and use Anthropic's Rattle language on an ordinary 8 GB PC with Rattle Litewait. Covers installing the rattle-litewait command from a prebuilt bundle, writing Rattle code (.rt files), type and borrow checking, safe runs in the interpreter, tests, native builds, calling C, Python and Java libraries, exporting proved functions to Python, Node, Java, Rust, Go and C apps, and proving that code is safe and correct with rattle-litewait verify. Use this skill whenever the user wants to write, run, test, build, verify or prove Rattle code, set up Rattle on Linux or WSL2, understand a failed proof goal, or mentions rattle-litewait, Rattle Studio or Rattle bundles, even if they don't say "skill".
license: Apache-2.0
compatibility: Needs a shell on x86-64 Linux with AVX2 (native, or WSL2 on Windows) and a Rattle Litewait bundle. Proving needs the bundle with proofs. C code needs gcc.
---

# Rattle Litewait

Rattle (https://github.com/anthropics/rattle) is Anthropic's research language: Rust-like code whose safety
is proved by a checker. Upstream publishes only source, which takes 32 GiB of RAM and hours to build. Rattle Litewait is an unofficial
community project that ships it prebuilt as a **bundle**, with the `rattle-litewait` command to use it on an 8 GB machine.

The command is `rattle-litewait`. A copy ships in this skill at `scripts/rattle-litewait`. Use the installed one
(`~/.rattle-litewait/bin/rattle-litewait`) once a bundle is installed.

## Ground rules

These matter because Rattle is about trust. A wrong "it works" or "it's proved" is worse than no answer.

- **Only report what the compiler actually printed.** Run the command and show its real output. Never
  invent compiler output, a passing check or a proof. If you cannot run commands on the user's machine, give
  them the exact commands and ask for the output.
- **Unproved is not verified.** `build`, `run-native`, `test` and `watch` check no proofs. Upstream says such builds
  make "no guarantees", and "even safe code can corrupt memory". Call their results UNPROVED. Only say
  "verified" when `rattle-litewait verify` printed `VERIFIED`. Before proving anything, read `references/verified-builds.md`.
- **Prefer `run` over `run-native` for testing.** `run` uses Rattle's interpreter, which catches overflow and
  other undefined behaviour that a native unproved build would silently allow.
- **Never invent a bundle download link.** Use only a file or URL that the user gives you, or one published on
  the project's GitHub releases page that they point you to.
- Rattle is not security audited (upstream). Don't use it to run untrusted code.

## Step 1: find out where Rattle will run

Rattle runs on the user's own machine, not in a chat sandbox, unless the sandbox is where they want to work.

- On Windows, Rattle runs inside WSL2 (Ubuntu). On a Mac, it runs inside an x86-64 Linux VM. If they are not
  set up yet, read `references/platforms.md` and walk them through it **one step at a time**.
- Check the basics: `uname -sm` must say `Linux x86_64`, and `grep -m1 -o avx2 /proc/cpuinfo` must print `avx2`.
  Without AVX2 the compiler cannot run on that CPU, and no setting changes that. Suggest Rattle Studio (a browser
  IDE that compiles on a server) or another machine.

## Step 2: install, or confirm the install

1. Run `rattle-litewait doctor` if it is on PATH, otherwise `bash <skill>/scripts/rattle-litewait doctor`.
2. If it reports no compiler, the user needs a bundle (`rattle-litewait-<commit>-x86_64-linux.tar.gz`). Ask them
   for its path or URL, then install it:
   ```sh
   bash <skill>/scripts/install.sh /path/or/url/to/rattle-litewait-...tar.gz
   ```
   The script checks the bundle's SHA-256 sums, unpacks it to `~/.rattle-litewait`, and runs `doctor`. Then ask
   before changing their shell profile. If they agree, run `bash <skill>/scripts/install.sh --path-only`, which
   only adds `~/.rattle-litewait/bin` to PATH in `~/.bashrc` (no second install).
   There are two bundles: a small one (about 58 MB), and one with proofs (about 545 MB) that `verify` needs. Ask which they want.
3. If they have no bundle, point them to the Releases page of the Rattle Litewait repository that they got this skill from. Anyone can also
   build one (`docs/BUILDING.md` in that repository; about 6 hours on 2 cores and 8 GB).
4. Read `doctor`'s output. Every line should be `[ok]` (a `[warn]` is advice). Checksums only prove the files
   weren't damaged. The last two checks show that the compiler really works: a test program prints what its source
   says, and text that isn't Rattle is rejected. If either fails, stop. Don't write or run code with that
   bundle; tell the user it isn't a working Rattle compiler, and where to get a real one. (A real bundle is
   tens to hundreds of MB, not a few KB.)

## Step 3: pick the command for what the user wants

Run project commands inside a folder that has `src/main.rt` or `src/lib.rt`.

| The user wants to… | Command | Notes |
|---|---|---|
| start a project | `rattle-litewait new NAME` | `--lib` for a library |
| see type and borrow errors | `rattle-litewait check` | no proofs |
| try the program safely | `rattle-litewait run` | interpreter; ends with `ended: returned N`, or how it failed |
| run tests | `rattle-litewait test` | `#[test]` functions, UNPROVED |
| prove it | `rattle-litewait verify` | `VERIFIED` or the open goals; needs the proofs bundle |
| get a fast native program | `rattle-litewait build --release` | UNPROVED |
| build and run natively | `rattle-litewait run-native [ARGS]` | UNPROVED |
| rebuild on every save | `rattle-litewait watch` | Ctrl-C stops it |
| use a proved function from Python, Node, Java, Rust, Go or C | `rattle-litewait export` | read `references/export-doubt-report.md` |
| know if a contract is too weak | `rattle-litewait doubt` | same reference |
| explain a proof to someone | `rattle-litewait report` | same reference |
| call C code | put it in `c/`, then `build` | UNPROVED; needs gcc |
| use a Python or Java library | `rattle-litewait add python` or `add java`, then `run-native` | UNPROVED; needs gcc; read `references/other-languages.md` |
| check the machine and bundle | `rattle-litewait doctor` | |

Full details (settings, outputs, exit codes) are in `references/commands.md`.

## Step 4: read the result correctly

- **`check` or `build` failed:** the compiler's message names the file, line and problem. Fix the code, then
  rerun the same command. Rattle follows Rust closely (`#![dialect(Rust)]` at the top of a file), but upstream's
  docs are the authority: https://github.com/anthropics/rattle/blob/main/rattle/docs/GUIDE.md
- **`run` ended with `returned N`:** the program finished, and `main` returned N.
- **`run` reports a fault** (for example overflow): the program has undefined behaviour. A native unproved
  build might not show it, which is why `run` comes first.
- **Native program exit codes:** 132 means it panicked (SIGILL). 133 means it overflowed its stack (SIGTRAP).
  Other codes above 128 mean it was stopped by signal (code − 128). `run-native` prints which.
- **Killed, frozen machine, or "out of room":** it ran out of memory. Read `references/troubleshooting.md`. The
  usual fixes: `RL_THREADS=1`, close the browser, add swap (`scripts/add-swap.sh`), and on WSL2 give it more
  memory in `.wslconfig`.

## Writing Rattle code for the user

- Start from what `rattle-litewait new` writes. `#![dialect(Rust)]` at the top gives Rust's behaviour, where overflow panics. Leave it out for
  plain Rattle, where overflow and out-of-range indexing have to be proved impossible.
- Use the standard library (`core`, `std`). C, Python and Java work in unproved builds only. If the user wants a proof, keep the part to be
  proved in a program or crate of its own that calls none of them.
- After writing code, run `rattle-litewait check`, then `rattle-litewait run`, and show the real output. If the user has the proofs bundle and
  cares about correctness, run `rattle-litewait verify` too. Only call the code finished when those pass.

## References

- `references/commands.md`: every command, setting and output file.
- `references/platforms.md`: setup on Windows (WSL2), Mac and Linux, one step at a time.
- `references/verified-builds.md`: proving programs, fixing failed goals, and what a proof does and doesn't mean.
- `references/export-doubt-report.md`: using proved code in other apps, finding weak contracts, and plain-English reports.
- `references/other-languages.md`: calling C, Python and Java.
- `references/troubleshooting.md`: memory problems, doctor failures, common errors.
