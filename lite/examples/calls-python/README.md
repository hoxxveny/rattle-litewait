# calls-python: a Rattle program that uses Python libraries

**Unproved.** Rattle can't check Python, or the C bridge between them.

```sh
rattle-litewait run-native
```

It prints this, if NumPy is installed. Without NumPy, only the last line differs.

```text
statistics.mean: 2.5
a missing function failed: AttributeError: module 'math' has no attribute 'nothing'
greet: {"text": "héllo Rattle 🎉 héllo Rattle 🎉 ", "length": 6}
numpy.linalg.solve: [0.8, 1.4]
```

To do this in your own project, run `rattle-litewait add python`. It adds `src/python.rt`, and the bridge in `c/`.

- `python::call(module, function, arguments)`: the arguments are a JSON list, or an object for arguments by name. The result is
  JSON too, and an exception comes back as `Err`. Dotted names work, such as `linalg.solve`.
- `python::add_folder("python")` lets it import your own `.py` files.
- It uses the `python3` on your PATH and that Python's packages. Activate a virtual environment first if you use one.
- Whoever runs the program needs Python's shared library (Ubuntu, Debian, WSL: `sudo apt install libpython3-dev`).
- Values pass as JSON, so this suits a few big calls, not millions of tiny ones. Objects that JSON can't hold stay in Python: write
  a small function in Python that returns plain data. Calls run one at a time.
