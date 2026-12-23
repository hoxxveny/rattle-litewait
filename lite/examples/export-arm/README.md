# A robot joint that stays inside its limits

`step` moves a joint towards its target. It promises that the joint stays inside its limits and moves at most `max_step`, and it asks that the joint is inside them now.
A caller in another language can't prove that, so `export` refuses `step`. `next_position` checks it first, and Rattle proves that the check is enough.

```sh
cd lite/examples/export-arm
rattle-litewait export
PYTHONPATH=export/python python3 use/python/app.py
```

`use/` has an app for Python, Node.js, Java, Rust, Go and C. [docs/EXPORT.md](../../../docs/EXPORT.md) says what the proof covers, and what it doesn't.

Try to break it: take `limits.low <= now &&` out of `next_position`, or move the `//@ export` line to `step`, and export again.
