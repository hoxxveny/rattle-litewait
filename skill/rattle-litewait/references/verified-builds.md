# Proving a program with `rattle-litewait verify`

`verify` runs Rattle's own proof checker. It prints `VERIFIED` and writes `.rattle-litewait/<crate>.verified` only if every proof the
program needs passes. Otherwise it prints the open goals, exits 1 and writes no executable.

## Needs

- The **proofs** bundle (about 545 MB to download, 3 GB installed). With the small bundle, `verify` says "this bundle has no proofs".
- Memory: a small program took 5-22 s and about 1 GB on 2 cores. Upstream measured 4-5 GB for a 3,000-line crate. If memory is short,
  close other programs or add swap (`scripts/add-swap.sh`).

## What to do

1. `rattle-litewait check`, then `rattle-litewait verify`.
2. If it says "goals that proofs/ doesn't answer", create `proofs/Lib.antt` with this one line, which tries an automatic tactic on
   every goal, and run it again:
   ```
   pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic
   ```
3. If a goal still fails, read it. Often it shows a counterexample, such as `known.args.x = 255`. That usually means the code or its
   contract is wrong. Fix that first, and don't look for a proof of something false. Typical fixes:
   - overflow or out-of-bounds: add `requires { … }`, or check at run time;
   - a caller can't use a result: the function it calls needs an `ensures { … }` that says what it returns.
4. If the goal is true but the tactic can't find it, a proof has to be written in AnTT. Upstream's guide explains how:
   https://github.com/anthropics/rattle/blob/main/rattle/docs/GUIDE.md . Tell the user that this can take real effort.

```rattle
#[total]
pub fn double(x: u8) -> u16
    ensures { result ≡ x + x }
{
    x as u16 + x as u16
}
```

## Never weaken a claim quietly

To make `verify` pass, it is tempting to delete an `ensures`, add an `unproved` or `axiom` line to `rattle-litewait.conf`, or add a `requires`
that no caller meets. Each of those changes what is proved. If you do any of them, tell the user exactly what is no longer proved.

## What to tell the user it means

- Proved: memory safety, and what the contracts claim, for every input.
- Not proved: anything that no contract states. In `#![dialect(Rust)]` code, a verified program may still panic, loop forever or print
  the wrong answer. `#[test]` functions aren't covered, and C code can't be verified.
- Trusted: Rattle itself (a research preview, "not security audited") and whoever built the bundle, since the library's proofs came
  checked in it. Report any axioms that `verify` lists.
