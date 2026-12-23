# The length of February

`february` should give 28 or 29, by the rule for leap years. The code is the same in both folders, and both verify. Only the contract differs.

| Folder | The contract says | `rattle-litewait doubt` finds |
|---|---|---|
| `weak/` | That the result is 28 or 29 | The proof would still pass if the code did this: get almost any part of the rule for leap years wrong |
| `strong/` | The rule itself, by a definition in `specs/`. The code and the rule look alike here, so read the rule with care | Nothing slips through |

```sh
cd lite/examples/doubt-calendar/weak
rattle-litewait verify     # it passes
rattle-litewait doubt      # and this is how little that says
```

[docs/DOUBT.md](../../../docs/DOUBT.md) explains the results.
