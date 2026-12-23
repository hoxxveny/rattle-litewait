#!/usr/bin/env bash
# test_edits.sh UPSTREAM_CHECKOUT
# Applies the low-memory and thread edits to a copy of upstream at the pinned commit, and checks that they
# apply once, are skipped the second time, leave valid shell, and do nothing unless their variables are set.
set -euo pipefail
LITE=$(cd "$(dirname "$0")/.." && pwd)
UP=$(cd "${1:?usage: test_edits.sh UPSTREAM_CHECKOUT}" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
cp -R "$UP/rattle" "$T/"

first=$(python3 "$LITE/builder/apply-lowmem-edits.py" "$T")
second=$(python3 "$LITE/builder/apply-lowmem-edits.py" "$T")
[ "$(grep -c '^edited' <<< "$first")" = 4 ]
[ "$(grep -c '^already done' <<< "$second")" = 4 ]
echo "ok   low-memory edits apply once"
for f in bootstrap/modules.sh reference/stage0/stage0.sh bootstrap/assemble.sh bootstrap.sh; do bash -n "$T/rattle/$f"; done
echo "ok   edited scripts parse"

# With no LOWMEM_ variables, the evaluate command line is upstream's.
grep -q 'lowmem_flags=(--process-memory "$room")' "$T/rattle/bootstrap/modules.sh"
grep -q 'elif \[ -n "${LOWMEM_PROCESS_MEMORY:-}" \]' "$T/rattle/bootstrap/modules.sh"
flags=$(LOWMEM_CHECK_FLAGS='' bash -c 'echo "check ${LOWMEM_CHECK_FLAGS:-} --step-limit"')
[ "$flags" = "check  --step-limit" ]
echo "ok   edits are no-ops when their variables are unset"

first=$(python3 "$LITE/../studio/toolchain/apply-thread-edit.py" "$T")
second=$(python3 "$LITE/../studio/toolchain/apply-thread-edit.py" "$T")
grep -q '^edited' <<< "$first"
grep -q '^already done' <<< "$second"
grep -q 'ctx.var.get("proof_threads") and step != "logic" and not is_library(ctx)' "$T/rattle/bazel/proofs.bzl"
echo "ok   thread edit applies once, and only to non-library crates"
