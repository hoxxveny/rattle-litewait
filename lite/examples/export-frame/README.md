# A frame parser for every language

`parse` reads a binary frame from bytes that may be anything at all. Rattle proves that it never reads outside them, never panics and always ends,
and that the payload it gives is exactly the bytes after the header, of the length that `size` says.

```sh
cd lite/examples/export-frame
rattle-litewait export
PYTHONPATH=export/python python3 use/python/app.py
```

`use/` has the same app for Python, Node.js, Java, Rust, Go and C, and `expected-output.txt` is what each prints. [docs/EXPORT.md](../../../docs/EXPORT.md)
says what the proof covers, and what it doesn't.

Try to break it: change `input.len() - 5 < length` to `input.len() - 4 < length`, or drop the first check, and export again. It is refused.
