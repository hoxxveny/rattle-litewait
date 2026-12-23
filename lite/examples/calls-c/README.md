# calls-c: a Rattle program that calls C

**Unproved.** Rattle checks no C code, and nothing checks that the declarations in `src/main.rt` match the
functions in `c/`. A mistake there compiles, links, and corrupts memory when it runs.

| File | What it is |
|---|---|
| `src/main.rt` | The program. Its `unsafe extern "C"` block declares each C function that it calls. |
| `c/helpers.c`, `c/helpers.h` | Our own C. Every `c/*.c` file is compiled with `gcc -O2 -Wall`. |
| `c/link.txt` | Optional, and not used here. One linker word on each line, such as `-lz` or `path/to/libfoo.a`. |

It calls three kinds of function: C that takes integers, C that fills a buffer, and libc's `strlen` and `getpid`.

## Run it

You need a Rattle Litewait bundle and gcc (`sudo apt install gcc libc6-dev`). In this folder:

```sh
rattle-litewait run-native
```

The exact steps behind it are at the top of `lite/libexec/foreign.sh`.

It prints:

```text
add_scaled(2, 3, -10) = -50
fill_squares gave [0, 1, 4, 9, 16], total 30
strlen("banana") = 6, and it has 3 a's
getpid() is positive: true
```

## Declaring a C function

- The block is always `unsafe extern "C" { .. }`. A function in it is `unsafe` to call, unless you mark it `safe`.
  Do that only if no arguments can make the C misbehave.
- Match the types exactly: `int` is `c_int`, `size_t` is `usize`, `const char *` is `*const c_char`, from `std::ffi`.
- `&mut [u32]` is **two** C parameters: `uint32_t *start, size_t length`. `&[u32]` is the same with `const`.
- C strings end with a zero byte, and Rattle's don't, so add `\0` yourself.
- For a variadic function such as `snprintf`, declare it once for each list of argument types, with `#[link_name = ".."]`.

The full rules are in upstream's `compiler/backend/abi/ffi/README.md`.

## What doesn't work

- Proofs. This kit can only build such a program unproved.
- `rattle-litewait run`: the interpreter can't call C.
- C++ files, and headers of your own outside `c/`. Compile those yourself, and list the `.a` or `.o` in `c/link.txt`.
- C with its own `main`, and C variables: Rattle can declare only functions.
- A declaration that nothing defines, even if the program never calls it. The build says which one it is.
- `setjmp`, `vfork`, or C that jumps or unwinds past Rattle code.
- C that needs more than 100 KiB of stack, unless you pass `--foreign-stack BYTES` to `rattle link`.
- A shared library that the system's loader can't find. `-L` helps only while linking, so set `LD_LIBRARY_PATH` too.
