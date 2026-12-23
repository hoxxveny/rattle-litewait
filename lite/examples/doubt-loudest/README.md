# The louder of two sounds

`louder` should give the larger of two sound levels. The code is the same in both folders, and both verify. Only the contract differs.

| Folder | The contract says | `rattle-litewait doubt` finds |
|---|---|---|
| `weak/` | That the result is at least both | The proof would still pass if the code did this: return the largest `u32` for any two sounds |
| `strong/` | That the result is one of the two | Nothing slips through |

```sh
cd lite/examples/doubt-loudest/weak
rattle-litewait verify     # it passes
rattle-litewait doubt      # and this is how little that says
```

[docs/DOUBT.md](../../../docs/DOUBT.md) explains the results.
