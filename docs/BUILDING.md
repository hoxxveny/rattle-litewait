# Building the compiler, and making a bundle

Most people don't need this page: download a bundle instead. Read on if you want to build Anthropic's Rattle
compiler from source on an ordinary PC, or make a bundle for others.

We did it on 22 December 2026, on a virtual machine with **2 cores and 8 GB of RAM**. It took about 6 hours.
Upstream asks for 32 GB.

## What you need

| | |
|---|---|
| CPU | x86-64 with AVX2 (Intel Haswell 2013 or later, AMD Ryzen) |
| System | Linux, or WSL2 on Windows. We used Ubuntu 24.04 |
| Memory | 8 GB of RAM, and RAM + swap of 12 GB or more. 8 + 16 is comfortable |
| Disk | 12 GB free. Our files took about 9 GB |
| Software | [rustup](https://rustup.rs), git, gcc, python3; clang too if you can't reach `static.rust-lang.org` |

You do not need Bazel.

## Steps

1. Install the software (Ubuntu):
   ```sh
   sudo apt install build-essential git python3 clang curl
   ```
   Then install Rust from https://rustup.rs.
2. Get both repositories, side by side. Paths may not have spaces in them.
   ```sh
   git clone https://github.com/anthropics/rattle
   git -C rattle checkout 3237c1496bb7566637d2bacf51c67d8c984d4e56
   ```
   Clone Rattle Litewait beside it, as `rattle-litewait`.
3. If `free -g` shows less than 16 GB of RAM and swap together, add swap:
   ```sh
   sudo rattle-litewait/lite/setup/add-swap.sh 16
   ```
4. Check your PC. This changes nothing:
   ```sh
   rattle-litewait/lite/builder/lowmem-bootstrap.sh rattle --dry-run --optimize
   ```
5. Build. Leave out `--optimize` to stop half an hour earlier with a compiler that works but is slower:
   ```sh
   rattle-litewait/lite/builder/lowmem-bootstrap.sh rattle --optimize
   ```
   It prints a progress line every 5 minutes. If it stops, or you stop it with Ctrl-C, run the same command again.
   The result is `rattle/rattle/build/rattle` (without `--optimize`: `rattle/rattle/build/rattle-stage2`).
6. Collect the licences of what is linked into the compiler. The bootstrap prints this command for you at the end,
   with the right `--kit`, if you need one:
   ```sh
   rattle-litewait/lite/builder/collect-notices.sh rattle notices --kit rattle/rattle/build/lowmem/musl-kit
   ```
7. Make the bundle:
   ```sh
   rattle-litewait/lite/builder/make-bundle.sh rattle --notices notices
   ```
   Add `--proofs DIR` if you have a finished folder of library proofs. The script tests the bundle with
   `rattle-litewait doctor` before it packs it. The results are in `dist/`, each with a `.sha256`.

## What we measured

Two cores (Intel Xeon, virtual), 8 GB of RAM (8023 MB), 24 GB of swap, Ubuntu 24.04. Other work ran on the machine
at the same time, so these times are not the best possible.

"One process" is the largest resident memory of any single process. "Processes together" is the most that the step's
processes had resident at one moment. "RAM + swap" is how far the whole machine's use rose above its use at the
start, so it also counts whatever else ran.

| Step | Time | Memory | Result |
|---|---|---|---|
| Stage 0: Cargo builds antt | 21 min | about 5.6 GB, plus 2.3 GB of swap, in one compile (`antt-elab`) | antt, 57 MB |
| Generated sources | under 1 min | not measured | |
| Stage 1: antt compiles a first compiler | 4 h 06 min, **plus up to 25 min** (see below) | processes together 6.1 GB; RAM + swap 8.0 GB | 111 MB |
| &nbsp;&nbsp;names of all 76 crates | 31 min, without `core`; `std`'s import took 2 min 16 s | in the line above | |
| &nbsp;&nbsp;MIR, 2,679 batches | 2 h 07 min for the 2,139 that were left | in the line above | |
| &nbsp;&nbsp;survey, then 418 pieces of machine code | 35 min, then 45 min | in the line above | |
| Stage 2: that compiler compiles 209 crates | 26 min | about 350 MB in one process, noted during the run; its step log was not kept | |
| Cargo links antt into one image | 20 min 14 s | processes together 6.1 GB; RAM + swap 9.0 GB | stage 2 compiler, 132 MB |
| Stage 3: dev build | 10 min | 416 MB in one process | 107 MB |
| Stage 4: O3 build | 8 min | 429 MB in one process | 110 MB |
| Stage 5: O3 again | 10 min | 429 MB in one process | 110 MB, **equal to stage 4 byte for byte** |
| Standard library's files, for a bundle | 1.5 to 2.5 min | 174 MB in one process | 45 MB |
| musl std for stable Rust (only without `static.rust-lang.org`) | 1 min | not measured | 0.9 GB with its sources |

**Stage 1's time is not a clean measurement.** That run reused the results of a 25-minute trial that had compiled
only `core`: 60 of 509 syntax batches, `core`'s names, and 540 of 2,679 MIR batches. From nothing, expect about four
and a half hours. The memory figures of stage 1 don't cover the reused part either. The trial's own processes had
3.8 GB together.

**About upstream's 17 GB.** Upstream says that resolving `std`'s names takes 17 GB. In our run, with two antt threads
(`-j 2`), nothing in stage 1 had more than 6.1 GB resident, and the machine's RAM and swap together rose by 8.0 GB.
We don't know why it differs. If you have little swap and that step fails, add swap first.

**With less memory** than 8 GB of RAM, we have measured nothing.

### Why it fits

- The parallel steps wait in a queue, so that few run at a time. Upstream starts hundreds at once in stage 2.
- antt stops itself when it holds 90% of RAM. Four small edits to upstream's scripts
  (`lite/builder/apply-lowmem-edits.py`) raise that limit so that swap can be used. They do nothing unless
  `lowmem-bootstrap.sh` turns them on, and they change no compiler source.

### What a restart repeats

Each finished compiler step, antt evaluation and stage is kept. There are three exceptions: stage 1's survey and
machine code (the last 80 minutes) start again from the survey; Cargo repeats the crate that it was compiling; and if
any source file changed, the script refuses to mix old and new work until you pass `--clean`.

## What differs from upstream

| | Upstream | Our build |
|---|---|---|
| Rust | nightly-2026-08-15 | stable 1.97.0, with `RUSTC_BOOTSTRAP=1` for the image |
| Rust's musl standard library | rustup's | built from rust-lang/rust 1.97.0 by `build-musl-std.sh` |
| musl | 1.2.5, in rustup's target | 1.2.4, from Ubuntu's `musl-dev` package |
| antt for stage 0 | linked with musl | linked with the machine's own libc. It only runs the bootstrap, and is not in a bundle |
| Library files | built by Bazel, `.rts` at O3 | built by `make-bundle.sh` with the same steps; `.rts` is a dev build unless you pass `--level O3` |

The reason is that `static.rust-lang.org`, where rustup gets nightlies and the musl target, was blocked on our machine.
If you can reach it, `lowmem-bootstrap.sh` uses upstream's own toolchain. We have not tested that path.

So **our compiler is not byte-identical to one that upstream's `bootstrap.sh` makes**, and you can't compare its
sha256 with one. The equal stages 4 and 5 show that the compiler reproduces itself. They don't show that it is correct
or that nobody tampered with it, and no theorem covers it. The bundle's `manifest.json` records the stage, the Rust version
and the upstream commit.

## Licences

Upstream's `bootstrap/notices.sh` describes upstream's toolchain and needs `static.rust-lang.org`. For our toolchain,
`collect-notices.sh --kit` takes the same kinds of text from where the parts really came from:

- Rattle, AnTT and the x86 model: the files that `notices.sh` copies.
- Rust's standard library: its GitHub source at the commit that was compiled, and the licence report
  (`COPYRIGHT-library.html`) that came with the installed Rust 1.97.0.
- musl: the package's copyright file. LLVM's unwinder and start files: rust-lang/llvm-project at the commit compiled.
- 19 crates from crates.io: each one's own licence files.

It stops if a crate has no licence file or a licence that nobody has reviewed, and `--compiler FILE` checks that every
crate the executable names is listed. That check can show that one is missing, but not that none is.

## Which parts of the scripts were tested

`lowmem-bootstrap.sh` was written after the build, from the scripts that did it. **Nobody has run it from start to
finish.** These parts ran for real:

- the checks, `--dry-run`, the edits, and stage 0's start (interrupted after half a minute);
- the generated sources, which were equal to those of the full build;
- the first 14 steps of stage 2, with a Ctrl-C and two restarts: the outputs were equal byte for byte to the full
  build's, and no finished step ran again;
- the order of all steps, a failing step, and unequal stages, with stand-ins for the compiler.

`build-musl-std.sh`, `collect-notices.sh --kit` and `make-bundle.sh` ran in full. `../lite/STATUS.md` has the
bundle's results.

Each bundle's `manifest.json` names the Rattle Litewait commit that it was built from. For 0.2.0 that is `0e8d71a`, from before this repository's history
begins. Its `lite/` folder is the same as in the first commit here.
