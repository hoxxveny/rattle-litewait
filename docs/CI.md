# Proofs on every pull request

This GitHub Action proves your Rattle projects on each push. If a change breaks a proof, the check fails, the goal is marked on the
line, and the job's summary shows it. Make the check required in your branch rules, and such a change can't be merged.

```yaml
# .github/workflows/proofs.yml
name: Proofs
on: [push, pull_request]
permissions: { contents: read }
jobs:
  prove:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: hoxxveny/rattle-litewait@v0.2.0
        with:
          bundle: https://github.com/hoxxveny/rattle-litewait/releases/download/v0.2.0/rattle-litewait-with-proofs-3237c1496bb7-x86_64-linux.tar.xz
          sha256: PUT_THE_BUNDLE_SHA256_HERE
          projects: |
            core-logic
            parser
          commands: check test verify
```

- The bundle is cached after the first run (about 3 GB, so it uses a good part of a repository's 10 GB cache).
- `test` runs unproved. Only `verify` proves anything.
- A pull request can change a contract as well as the code. The check can't know whether a weaker contract is what you want, so
  review changes to `requires`, `ensures`, `specs/` and `rattle-litewait.conf` by hand.

**Tested:** the script behind the action, with a real bundle, on passing and failing projects (`lite/tests/test_ci.sh`). It has **not** run on
GitHub itself yet.
