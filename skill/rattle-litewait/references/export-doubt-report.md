# Using, questioning and explaining proofs

All three need the bundle with proofs and Python 3.9 or later. Each has `--help`.

## `rattle-litewait export`: use a proved function in an existing app

1. In a library's folder (`rattle-litewait new --lib NAME`), put `//@ export` on the line above each `pub fn` that other languages may call.
2. Run `rattle-litewait export`. It proves the crate first, and stops if that fails. It needs gcc, and a JDK for Java.
3. `export/README.md` has the line that each language needs.

- A function with a `requires` is refused, because a caller in Python can't be made to keep that promise. The message shows the checked function
  to write instead, which returns an `Option`. Don't get round this with `--unproved`.
- Mark exported functions `#[total]` if you can. A panic in Rattle ends the whole app that called it.
- Proved: the crate's source, and the generated C wrapper's source. Not proved: the compiled library, and the code for each language. Tell the
  user this.
- It runs on x86-64 Linux with glibc only. That includes WSL2, and not Windows or macOS apps.

## `rattle-litewait doubt`: is the contract too weak?

It changes the code on purpose and proves it again. Each change that still passes is something that the contract doesn't promise. Expect about
3 seconds for each change. `--function NAME` limits it.

- Read each survivor with the user: either the contract should say more, or they don't mind.
- Strengthen the contract, and not the code, then run it again.
- 100% doesn't mean that the contract is complete.

After `verify` passes on something that matters, suggest running `doubt`. AI-written contracts are often too weak, yours included.

## `rattle-litewait report`: explain it to people

It writes one HTML page: what is proved, in the contract's words and in plain English, and what isn't. If a file changed since, it says STALE.
