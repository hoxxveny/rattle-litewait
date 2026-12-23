# Troubleshooting

## Doctor lines

| Line | Fix |
|---|---|
| `[FAIL] not Linux` | Use WSL2 on Windows or a Linux VM on a Mac (`platforms.md`) |
| `[FAIL] CPU is aarch64` / `no AVX2` | This CPU can't run the compiler. Use another machine or Rattle Studio |
| `[FAIL] no compiler at …` | Install a bundle: `bash scripts/install.sh <bundle>`. Or set `RATTLE_LITEWAIT_HOME` |
| `[FAIL] bundle files do not match SHA256SUMS` | The bundle is damaged or was changed. Download it again, and don't use it until the sums match |
| `[FAIL] standard library files are missing` | The bundle is incomplete. It must come from `make-bundle.sh` |
| `[warn] no lib/mir` | This bundle can't interpret. `run-native` still works |
| `[warn] no systemd-run memory cap` | Runs are uncapped. On WSL2, turn on systemd (`platforms.md`, step 4) |
| `[FAIL] … is not a Linux executable` | `bin/rattle` is a script or a broken file, not Rattle's compiler. Get a real bundle |
| `[FAIL] the test build failed or printed the wrong thing` | Run `rattle-litewait new hello && cd hello && rattle-litewait build` to see the compiler's message. If it builds but prints the wrong text, the compiler isn't genuine |
| `[FAIL] the compiler accepted text that isn't Rattle` | Not a genuine compiler. Don't use this bundle |

## Out of memory

The signs: the process is "Killed", the machine freezes, or antt prints "out of room".

1. Use fewer threads: `RL_THREADS=1 rattle-litewait build`.
2. Close the browser and other large apps. They often hold 2-4 GB.
3. Add swap: `sudo bash scripts/add-swap.sh 8`. This sets up compressed RAM swap (zram) first, then a swap file.
4. On WSL2, raise `memory=` in `.wslconfig` and add `swap=16GB`, then `wsl --shutdown`.
5. Lower the cap only if other apps must keep memory: `RL_MEMORY_MAX=4G`. A cap that's too low makes the
   compiler fail instead of slowing down.

Don't use `ulimit -v`. It counts address space the proof checker only reserves, and it breaks it.

## "was written by another version of the compiler; build it again"

The compiler and the library files come from different builds. Every Rattle file carries its compiler's source
hash. Reinstall the whole bundle. Don't mix files from two bundles.

## Slow builds

- The first build after installing reads the whole standard library interface. Later builds are faster.
- Use `rattle-litewait watch` while editing. It rebuilds only what changed.
- On WSL2, keep the project under `~/`, not `/mnt/c/`.

## "this bundle has no proofs"

`verify` needs the larger bundle, the one with proofs. Install it the same way. It replaces the small one.

## C code

- "gcc is missing": `sudo apt install gcc libc6-dev`.
- An undefined C function is named in the error. Declare only functions that exist, and put libraries in `c/link.txt` (such as `-lz`).
- A wrong result or a crash: compare each declaration's types with the C header. Rattle can't check them.
