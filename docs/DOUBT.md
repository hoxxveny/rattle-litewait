# `rattle-litewait doubt`

A proof shows that the code does what its contract says. It doesn't show that the contract says enough. A `sort` that promises only that
its result is in order can return an empty list, and still verify.

`doubt` looks for such gaps. It takes a project that verifies, makes one small change to the code at a time, and asks Rattle to prove
each changed version. The contracts and specs stay as they are. If a changed version still passes, your contract doesn't say which of the two you meant.

```
$ cd lite/examples/doubt-thermostat/weak && rattle-litewait doubt
target  (src/lib.rt:5)   score 82%: 9 of 11 changes rejected
    requires { coldest ≤ warmest }
    ensures { coldest ≤ result × result ≤ warmest }
  * Your proof would still pass if `target` did nothing but return `coldest` unchanged.
    For wanted = 1, coldest = 0, warmest = 1: your code gives 1, and the changed code gives 0.
```

It needs a bundle with proofs, and Python 3.9 or later.

| Option | What it does |
|---|---|
| `--function NAME` | Tries only this function, such as `sort` or `list::sort` |
| `--max N` | Tries at most N changes, shared out fairly among the functions (default: 100) |
| `--timeout SECONDS` | How long one proof may take (default: 60) |
| `--json` | Prints the results as JSON |

It works on a copy. In your project it writes only `.rattle-litewait/doubt.json`, which [`rattle-litewait report`](REPORT.md) can show. Ctrl-C stops it,
and it then gives what it has. The exit code is 0 if it ran to the end, whatever it found, 1 if it couldn't, and 130 if it was stopped.

## The changes

| Kind | For example |
|---|---|
| Comparison | `<` becomes `<=`, and `==` becomes `!=` |
| Operator | `+` becomes `-`, and `&&` becomes `\|\|` |
| Constant | `4` becomes `5` or `3`, `true` becomes `false`, and one variant of an enum without fields becomes another |
| Condition | `if a < b` becomes `if !(a < b)` |
| Statement | One that isn't a `let` is deleted |
| Arguments | Two neighbours of the same type are swapped, in a call of a function of this crate |
| Body | The function only returns a default, the largest number, or one of its arguments |

It changes only the bodies of functions. It reads tokens by the rules of upstream's own lexer, so it leaves contracts, `ghost` items, `prove!`, comments,
strings, types and `#[test]` functions alone. It doesn't change constants outside functions, what macros write, or local crates
in `crates/`. For those crates, run it in their own folders.

## What happened to each change

| Result | What it means | In the score |
|---|---|---|
| Survives | Rattle proves the changed version, and it gives another result on some input (or no input could be tried) | Yes |
| Survives, no difference seen | It gave the same result on every input tried, so perhaps it is the same function. `<` for `<=` in a `max` is one. | No |
| Rejected | Rattle doesn't prove it | Yes |
| Rejected, no difference seen | It isn't proved, and yet no input shows a difference. Here the tactic may have given up on a harmless change. | No |
| Undecided | The proof ran out of time, or a hand-written proof no longer fits the changed code | No |
| Doesn't compile, or the same program | The compiler refuses it, or makes the same MIR of it | No |

**The score is what was rejected, out of what was rejected and what survived.** It is no measure of quality:

- **It can be too high.** Rattle refuses whatever it can't prove, so a rejection doesn't show that the contract rules the change out. The output says how
  many of the rejected changes really broke the contract or safety on an input that it ran. For the others it knows only that no proof was found.
- **It can be too low** for a function whose inputs it can't make up. There a change that makes no difference counts as a survivor.
- **100% isn't proof of a complete contract.** It says that none of these changes gets through, and nothing of others.

A survivor is much firmer. Rattle proved that version for every input, by the same steps that `.dev` runs upstream. In our tests, `rattle-litewait verify` then
accepted each one that we gave it.

Sometimes the change removes a loop. Then its invariant in `proofs/` is about nothing, and Rattle refuses the file. `doubt` tries again without
that function's invariants and answers, and says "your contract would still hold". This assumes nothing: Rattle still has to prove every goal.

## The inputs

`doubt` runs both versions in Rattle's interpreter on up to 160 small inputs, and picks the numbers that your code and contract mention among them. It can
make up integers, `bool`, `char`, tuples, arrays, slices, `Vec`, `Option`, references to those, and enums without fields. It only uses
an input if it can work out that your `requires` allows it. If it can't, it gives no example, and says why.

## A function with no `ensures`

Nothing is claimed about its result, so any change to that would survive. `doubt` lists such functions, and doesn't test them. Methods of a trait's impl have their
trait's contract, and aren't tested yet unless they have clauses of their own.

## How long it takes

It proves the project once with `rattle-litewait verify`. Each change then took 2.7 seconds (the median, and at most 6) for our small examples on 2 cores: a type check, a trial of the
one function, a run in the interpreter, and for a survivor a trial of the whole crate. A larger crate takes longer. The steps run one at a time, and without the
memory cap of `RL_MEMORY_MAX`.

## The examples

Each has the same code twice, with a weak contract and with a stronger one. Both verify.

| In `lite/examples/` | Weak | Strong |
|---|---|---|
| `doubt-loudest` | 80%, 1 survivor | 100% |
| `doubt-thermostat` | 82%, 2 survivors | 100% |
| `doubt-dna` | 27%, 11 survivors | 100% |
| `doubt-sort` (its `sort`) | 25%, 3 survivors | 100% |
| `doubt-calendar` (its `february`) | 17%, 20 survivors | 100% |

`lite/tests/test_doubt.sh BUNDLE` checks all of this, in about eight minutes.
