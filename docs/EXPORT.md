# Use a proved function in the app that you already have

`rattle-litewait export` turns a Rattle library into packages for Python, Node.js, Java, Rust, Go, C and C++. You write one
critical function in Rattle, prove its contract, and import it like any other library.

It needs a bundle with proofs, gcc and Python 3.9 or later. The Java package also needs a JDK, 17 or later. The result runs on
x86-64 Linux with glibc (so on WSL2 too, and not on Alpine). `manifest.json` says which glibc it needs, which depends on yours.

## The steps

1. In a library's folder (`rattle-litewait new --lib NAME` makes one), put the line `//@ export` above each `pub fn` that other languages may call:

   ```rattle
   /// The joint's next position on its way to `target`, or None if it is outside its limits now.
   //@ export
   #[total]
   pub fn next_position(limits: Limits, now: u32, target: u32) -> Option<u32>
       ensures inside { elim result [ Some it ↦ (limits.low ≤ it) × (it ≤ limits.high) | None ↦ ⊤ ] }
   ```

2. Run `rattle-litewait export`. It proves the crate and the C functions around it, and stops if a proof fails.

3. Import what is in `export/`:

   ```python
   from arm_limits import Limits, next_position
   next_position(Limits(low=100, high=900, max_step=50), now=890, target=5000)   # 900
   next_position(Limits(low=100, high=900, max_step=50), now=-1, target=5000)    # OverflowError
   ```

`export/README.md` has the line that each language needs. Two whole examples, each with an app in every language, are
[`export-frame`](../lite/examples/export-frame), a parser of binary frames, and [`export-arm`](../lite/examples/export-arm),
the limits of a robot's joint.

| Option | Does |
|---|---|
| `--out DIR` | Writes there, and not in `export/`. It replaces only a folder that `export` made. |
| `--lang python,node,java,rust,go,c` | Writes only those packages |
| `--release` | Optimizes the library with `-O3` |
| `--safety-only` | Also exports a function whose C version can't be proved to meet its contract. The package then shows no contract for it. |
| `--unproved` | Skips your crate's proofs, and marks everything UNPROVED |

## Preconditions

A `requires` is a promise that each caller proves. A caller in Python or C proves nothing, and a broken promise can corrupt
memory. So `export` **refuses a function with a `requires`**. With
`--unproved` too: Rattle still checks there that the exported functions ask nothing of their callers. The message has the function to
write in its place, which checks the condition with ordinary code:

```rattle
//@ export
#[total]
pub fn next_position(limits: Limits, now: u32, target: u32) -> Option<u32> {
    if limits.low <= now && now <= limits.high { Some(step(limits, now, target)) } else { None }
}
```

A check that is too weak can't slip through. `step` requires `limits.low ≤ now` and `now ≤ limits.high`, so without either half the proof fails and
there is no export.

## What a package may claim

`export` reads your source to find the marks, the types and the contracts. That reading isn't the compiler's, so it could be wrong about what
the source means. So nothing is claimed because of it:

1. For each export it writes a C function with no `requires`, in a crate of its own, which calls yours. **The compiler decides which function
   that is, and Rattle proves that crate too.** So the theorem says that no argument, of any value that its type has, breaks your function.
2. The C function repeats your `ensures` about the values that C sees, and Rattle proves that as well. **A package shows only contracts that were
   proved again in this way.** If one can't be, there is no export. That happens if the proof is too hard to find by itself, or if the contract
   in the source isn't the one of the function that the library has. With `--safety-only` you get the function without its contract.
3. `verify` then gets a verdict on an empty program that has your whole library and these C functions. That fails if any of it calls foreign code,
   however that is declared.

`export/wrapper/src/lib.rt` is what was proved, and `c_contract` in the manifest has each clause as it was proved of the C function. The words
of your doc comments are copied as they are, and nothing checks those.

With `--unproved`, steps 1 and 2 still run, but from your crate's contracts and without their proofs. So a hidden precondition is
found there too, and that is why `export` needs a bundle with proofs even then. Step 3 doesn't run.

`export` also refuses what it can't be sure to read as the compiler does: a mark on a function that has a `cfg`, or whose module or re-export has one; a name that two functions
have, or that comes by a `pub use ..::*`; a mark inside a macro; a contract with a comment in it; and a crate with a `#[path]` or an `include!`.

## What the proof covers

| Part | Proved? |
|---|---|
| Your crate's source: its contracts, and that it has no undefined behaviour | Yes |
| The C functions' source: the same | Yes |
| That neither calls foreign code | Yes, by the verdict on a whole program |
| Four lines that give the library the standard heap, which every program has by default | **No** (`wrapper/heap/lib.rt`) |
| The machine code in the library | **No.** Upstream proves the compiled code only of whole programs |
| The step that joins it to a shared object, gcc, libc | **No.** Upstream says that no verdict covers it |
| The C glue in the Node.js and Java packages | **No** |
| The binding for each language, which checks the arguments | **No.** They are tested: see below |
| The standard library's proofs | They came checked in the bundle, so you trust whoever made that |

Each package can say whether it is proved: `PROVED` in Python, Node.js and Java, `is_proved()` in Rust, `IsProved()` in Go and `CRATE_is_proved()` in C.
The answer comes from the library itself, and is about the source. `manifest.json` has each contract, the axioms, the hashes of the sources and of
every file, and the versions of Rattle and gcc. A contract is only as good as what it says, so read it.

With `--unproved`, nobody checks that your code meets its contracts or is safe. Plain Rattle has no run-time check of overflow or of indices, so
such a library can corrupt memory at an input that a proof would have refused.

## Types

| Rattle | Python | Node.js | Java | Rust | Go | C |
|---|---|---|---|---|---|---|
| `u8` to `u32`, `i8` to `i32` | `int` | `number` | `int`, and `long` for `u32`; `byte`, `short`, `int` | the same | the same | `uint8_t`.. |
| `u64`, `i64` | `int` | `bigint` | `BigInteger`, `long` | the same | the same | `uint64_t`.. |
| `usize`, `isize` | `int` | `bigint` | `long` | the same | `uint`, `int` | `size_t`, `ptrdiff_t` |
| `f32`, `f64`, `bool` | `float`, `bool` | `number`, `boolean` | `float`.. | the same | `float32`.. | `float`.. |
| `&[u8]`, `Vec<u8>` | `bytes` | `Uint8Array` | `byte[]` | `&[u8]`, `Vec<u8>` | `[]byte` | pointer and length |
| Lists of other numbers | a list | a typed array | an array | the same | a slice | pointer and length |
| `&str`, `String` | `str` | `string` | `String` | the same | `string` | UTF-8 and length |
| A plain enum | `IntEnum` | its name, as a string | an enum | an enum | constants | `uint32_t` |
| A struct with public fields | `NamedTuple` | an object | a record | a struct | a struct | its fields |
| `Option<T>` | `None` | `null` | `Optional` | the same | a second `bool` | `status` |
| `Result<T, E>` | raises `Rejected` | throws `Rejected` | throws `Rejected` | the same | a `*Rejected[E]` | `status` |

- **What goes in** can be any of these but an `Option`, a `Result` or a tuple. A struct that goes in can have only numbers, bools and enums.
- **What comes out** can be any of them, with one `Option` or `Result` around it, or a tuple of them. It can't nest further.
- **What can't cross:** `&mut`, `char`, 128-bit integers, arrays such as `[u8; 4]`, lists of structs, generics, closures, and types with a `ghost` field or a
  private one. The message names the type.
- **The bindings check before they call.** They refuse a number that doesn't fit, a wrong type, text with half of a surrogate pair, a `memoryview` whose items aren't single bytes, and a typed array whose
  buffer is detached or has shrunk. Python and
  Node.js don't take a `bool` for a number. In JavaScript, a 64-bit number can also be given as a safe integer. An `f32` is rounded, and refused if it is finite and too large.
- **The library checks too**, whoever calls: that text is UTF-8, and that a number stands for a variant.
- Floats cross as they are, NaN and infinity included. They need the default float mode, which all these languages keep.

## Memory, threads and panics

- **The library never hands out a pointer, and keeps none.** For a list or a text, the caller gives the room, and a call that needs more says how much. So there is
  nothing to free, and nothing to use after it is freed. The bindings do this by themselves. They offer room for 256 elements first, so a function with a larger result **runs twice**.
- **Any thread may call, and many at once**, also threads that end. In Python, other threads run during a call. The bindings copy what another thread
  could change meanwhile (a `bytearray`, shared memory in Node.js, Java's arrays, Go's slices). In C, that is up to you.
- Don't call from a signal handler, and don't `longjmp` past a call.
- **A panic ends the whole process** with SIGILL. No language can catch it. `export` warns of each function that isn't `#[never_panics]` or
  `#[total]`, and with one of those marks Rattle proves that it doesn't happen. `#[total]` says that it ends, too.
- No mark rules out running out of memory or stack, which also ends the process.
- The library reserves 256 MiB of address space, but uses only what it needs. It stays loaded until the process ends.
- The Rust and Go packages, and the jar, hold the library inside, so there is no `.so` to deploy beside your app. Rust and Go load it from a memory file, which needs `/proc`. Java
  writes it to the temporary folder, loads it and deletes it.

## Two exports at once

A second export in the same project stops with a message while one is running. The finished folder is put in place in one step, so nobody sees half of one. If an export fails, the one from before stays, and `export` says so.

## Refused names and crates

A name that a package uses itself, such as a type called `Rejected`, or that hides something of the language's, such as a crate called `json` for Python. The message says which.
One with `extern "C"` declarations or a `c/` folder, since no proof covers foreign code. One with its own `no_mangle` or `export_name`, which would put
unchecked functions in the library. One that `rattle-litewait.conf` leaves partly `unproved`, unless you say `--unproved`.

## What was tested

`lite/tests/test_export.sh BUNDLE` exports the examples and calls them from every language, with 34 functions that cover each type. In each language it
checks boundary values, refused inputs, results larger than the first room, 100,000 loops with stable memory, and hundreds of threads. In C it also runs under valgrind, and with a
signal every 50 microseconds. It also checks that a false contract, a check that is too weak and every refusal above block an export. For the claims above, it also
switches off `export`'s own doubts about the source, and checks that the proofs alone find a hidden precondition and a contract of another function.

It ran with Python 3.13, Node.js 22, Java 21, Rust 1.97, Go 1.24 and 1.25, and gcc 13, on Ubuntu 24.04. In WSL2 it ran with Python 3.12, Node.js 18 and gcc 13. Other versions and macOS are untested. Upstream calls
both contracts' syntax and its C calling support provisional, so a later Rattle may need changes here.
