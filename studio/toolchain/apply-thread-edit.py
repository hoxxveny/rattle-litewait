#!/usr/bin/env python3
"""apply-thread-edit.py RATTLE_REPO

Lets `--define proof_threads=N` lower the thread count of proof steps for crates that are NOT the standard
library and NOT the logic. Upstream forces at least 12 threads (rattle/bazel/proofs.bzl, _PROOF_THREADS) and
notes that a theorem "needs more memory with each thread". The library and logic keep 12, because their
`--threads 12` is part of the key of the prechecked proofs that `--define checked=take` looks up.
Without the define, nothing changes.
"""
import pathlib
import sys

OLD = """    else:
        common.add("--threads", max(threads, _PROOF_THREADS))
"""
NEW = """    elif ctx.var.get("proof_threads") and step != "logic" and not is_library(ctx):
        # rattle-litewait: fewer threads, so less memory, for the user's own crates only
        common.add("--threads", int(ctx.var["proof_threads"]))
    else:
        common.add("--threads", max(threads, _PROOF_THREADS))
"""

path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve() / "rattle/bazel/proofs.bzl"
text = path.read_text()
if NEW in text:
    print("already done: rattle/bazel/proofs.bzl")
elif text.count(OLD) == 1:
    path.write_text(text.replace(OLD, NEW))
    print("edited: rattle/bazel/proofs.bzl")
else:
    sys.exit("ERROR: rattle/bazel/proofs.bzl differs from the version this edit was written for")
