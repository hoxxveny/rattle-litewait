# Prove it

`double` promises that its result equals `x + x`. `rattle-litewait verify` checks that promise for **every** `x`, not just a
few test values.

```sh
cd lite/examples/prove-it
rattle-litewait verify
```

Now break it. Each of these edits to `src/main.rt` must be rejected, with no executable written:

| Edit | What the checker says |
|---|---|
| Claim `result ≡ x + x + 1` | "the goal does not follow" |
| Return `u8` and drop the casts: `x + x` | it can overflow |

`proofs/Lib.antt` turns on Rattle's automatic tactic, which tries every goal by itself. When it can't decide one,
you write the proof: see upstream's [guide](https://github.com/anthropics/rattle/blob/main/rattle/docs/GUIDE.md).
