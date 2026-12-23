# Sorting

`sort` should give the same numbers, smallest first. The code is the same in both folders, and both verify. Only the contract differs.

| Folder | The contract says | `rattle-litewait doubt` finds |
|---|---|---|
| `weak/` | That the result is in order | The proof would still pass if the code did this: return an empty list, which is always in order |
| `strong/` | That each number is in the result as often as it was in the input | Nothing slips through |

```sh
cd lite/examples/doubt-sort/weak
rattle-litewait verify     # it passes
rattle-litewait doubt      # and this is how little that says
```

[docs/DOUBT.md](../../../docs/DOUBT.md) explains the results.
