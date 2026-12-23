# A thermostat

`target` should give the temperature that a person wants, kept within limits. The code is the same in both folders, and both verify. Only the contract differs.

| Folder | The contract says | `rattle-litewait doubt` finds |
|---|---|---|
| `weak/` | That the result is within the limits | The proof would still pass if the code did this: ignore the person, and always give the coldest or the warmest temperature allowed |
| `strong/` | What the result is in each of the three cases | Nothing slips through |

```sh
cd lite/examples/doubt-thermostat/weak
rattle-litewait verify     # it passes
rattle-litewait doubt      # and this is how little that says
```

[docs/DOUBT.md](../../../docs/DOUBT.md) explains the results.
