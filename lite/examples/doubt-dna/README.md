# Counting letters in DNA

`count_gc` should count the letters G and C in a DNA sequence. The code is the same in both folders, and both verify. Only the contract differs.

| Folder | The contract says | `rattle-litewait doubt` finds |
|---|---|---|
| `weak/` | That the count is at most the length | The proof would still pass if the code did this: count the wrong letters, or nothing at all |
| `strong/` | What a count is, by a definition in `specs/` | Nothing slips through |

```sh
cd lite/examples/doubt-dna/weak
rattle-litewait verify     # it passes
rattle-litewait doubt      # and this is how little that says
```

[docs/DOUBT.md](../../../docs/DOUBT.md) explains the results.
