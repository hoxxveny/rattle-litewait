# `rattle-litewait report`

Writes one page that tells a reader who doesn't know Rattle what was proved, what wasn't, and what that rests on.

```sh
rattle-litewait report                        # writes .rattle-litewait/report.html
rattle-litewait report --out proof.html       # writes it somewhere else
rattle-litewait report --json                 # prints the same facts as JSON too
rattle-litewait report --recorded             # doesn't prove again, if nothing has changed
```

The page is a single HTML file with no scripts, images or network addresses. It follows the reader's light or dark setting, and prints. It needs Python 3.9
or later to make.

## The word at the top

| Word | When | Exit code |
|---|---|---|
| VERIFIED | `rattle-litewait verify` just gave the program a verdict | 0 |
| PROVED | It just proved the library. Some checks only run on a whole program, and the page says so. | 0 |
| PARTLY PROVED | The same, but `rattle-litewait.conf` leaves modules of the library out | 0 |
| STALE | A file, the compiler or the bundle has changed since the run that passed, or a file changed during it | 1 |
| NOT VERIFIED | `verify` failed. The page has the open goals and the whole message. Or there is no record of a run. | 1 |

`report` runs `verify` itself. It decides by that command's exit code and last words, and by nothing in your sources. When a run passes, it notes the SHA-256
of every source file, of the compiler, and of the bundle's manifest in `.rattle-litewait/report-run.json`. `--recorded` uses that note, but only if all of those are still the same. That file isn't signed, so
someone who can write to your folder can forge it. If you didn't make the page yourself, run `rattle-litewait report` again.

A page can't know what happens after it was written. It lists its files' hashes, so you can compare them:

```sh
sha256sum src/lib.rt
```

## The contracts in English

Next to each clause, as written, is a reading of it. Fixed rules make that, in `lite/libexec/doubt/antt_clause.py`, and no language model does. They cover comparisons, arithmetic,
"and", "or", "if", "not", lists, `Option`, and "for every" over numbers. A name from `specs/` is quoted and not explained, and the page shows the files that define it.
A clause that isn't covered is shown as written, and the page says that it wasn't put in English. The rules read 86% of the plain
`requires` and `ensures` in upstream's own sources.

**If the two seem to differ, the one as written counts.** The rules know AnTT's grammar only in part, and the proof is about the clause and not about our reading of it.

## What it also says

- **What isn't claimed.** For each function: no `ensures`, may panic, may run forever, may do IO. For all: stack and memory, speed, tests, and whether the contract is what you want.
- **What it rests on.** The axioms that `verify` listed, modules without proof, foreign code, the standard library's proofs that came checked in the bundle, and Rattle's own trusted parts.
- **[`rattle-litewait doubt`](DOUBT.md)'s results,** if they are about the same sources and the same compiler.

## Limits

- It finds functions by reading the source, and doesn't expand macros. If a macro is used where items can be, the page says that it may have missed some.
- It lists every `pub` function, even one in a module that isn't public.
- It shows only this crate's contracts. The local crates that were proved with it are named.
- It doesn't check the bundle's files against their list. `rattle-litewait doctor` does.
- `spec` clauses, starred clauses and those about IO are only shown as written.

`lite/tests/test_report.sh BUNDLE` checks this against a real bundle, in about a minute.
