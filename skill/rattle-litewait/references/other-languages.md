# Calling C, Python and Java

All of this is UNPROVED. Rattle can't check code in other languages, so `verify` and `run` refuse such a program. Use `build` or
`run-native`. Building needs gcc. Say so to the user, and suggest keeping code that needs a proof in a separate program.

## Python

```sh
rattle-litewait add python        # adds src/python.rt and c/python_bridge.c
```
```rattle
#![dialect(Rust)]
mod python;

fn main() {
    match python::call("statistics", "mean", "[[1, 2, 3, 4]]") {
        Ok(json) => println!("{}", json),
        Err(error) => println!("Python said: {}", error),
    }
}
```

- `call(module, function, arguments)`: a JSON list is arguments in order, so one list argument is `[[1, 2]]`. A JSON object is arguments by
  name. The result is JSON text. Dotted names work: `linalg.solve`.
- For anything that JSON can't hold (files, models, DataFrames), write a small `.py` function that returns plain data, put it in `python/`,
  and call `python::add_folder("python")` first.
- It uses the `python3` on PATH, with its packages. For a virtual environment, activate it before running the program.
- "can't load Python's shared library": `sudo apt install libpython3-dev`.

## Java

```sh
rattle-litewait add java          # adds src/java.rt and c/java_bridge.c
```

`java::start("java:libs/some.jar")` once, then `java::call("com.example.Text", "shout", "hello")`. It calls only a
`public static String method(String)`, so to use any library, write a small class with such methods, and compile it with
`javac -cp libs/some.jar -d java Text.java`. It needs Java 9 or newer, from `$JAVA_HOME` or PATH.

## C

Put `.c` files in `c/`, and declare each function in Rattle in an `unsafe extern "C" { … }` block. `int` is `c_int`, `size_t` is `usize`,
`const char *` is `*const c_char` (from `std::ffi`), and `&[u8]` is two C parameters: the pointer, then the length. Compare each
declaration with the C header, because a wrong one isn't caught and corrupts memory. Libraries go in `c/link.txt`, one word on each line,
such as `-lz`. A program that calls only libc needs an empty `c/link.txt`.
