# Contributing

Thanks for helping make Rattle usable on ordinary computers.

## The most useful things right now

1. **Try it on a real laptop** and tell us what happened. So far it has run on cloud machines, one with Linux and one with Windows. Include the
   output of `rattle-litewait doctor`.
2. **Rebuild a bundle independently** ([docs/BUILDING.md](docs/BUILDING.md)) and open an issue with the SHA-256 of `bin/rattle`. Two
   builders who get the same file is the best evidence that a bundle is genuine.
3. **Measure.** Report the time and peak memory of `rattle-litewait verify` on larger programs, with your RAM and CPU.

## Ground rules

- **Never fake Rattle.** This project runs Anthropic's compiler and proof checker unchanged. Don't add a
  reimplementation, a mock that pretends to compile, or anything that reports a proof that wasn't checked.
- **Say what was tested.** A pull request says what it ran and on what machine. Guesses are marked as guesses.
- **Edits to upstream files** go through `lite/builder/apply-lowmem-edits.py` or
  `studio/toolchain/apply-thread-edit.py`. They must check the exact text they replace, and they must do nothing
  unless switched on.
- **Unproved stays labelled.** Anything built with `--unproved` is called UNPROVED wherever it is shown.

## Running the checks

```sh
bash lite/tests/test_wrapper.sh                 # rattle-litewait against a stand-in compiler
bash skill/tests/test_skill.sh                  # the skill's installer; run skill/build-skill.sh after editing lite/
bash lite/tests/test_edits.sh /path/to/rattle   # edits against upstream at the pinned commit
pip install shellcheck-py && shellcheck -S warning lite/bin/rattle-litewait lite/*/*.sh
cd studio/backend && pip install -e ".[test]" && pytest     # needs Postgres and Redis: studio/scripts/dev-services.sh
cd studio/web && npm ci && npm run typecheck && npm run build
```

CI runs all of these on every pull request.

## Licence

By contributing you agree that your contribution is licensed under Apache-2.0, like the rest of the project.
