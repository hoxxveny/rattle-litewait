<div align="center">

# Rattle Litewait

### Anthropic's Rattle, without the 32 GB of RAM 

Your tests check the inputs you thought of. A proof checks all of them.

[![CI](https://github.com/hoxxveny/rattle-litewait/actions/workflows/ci.yml/badge.svg)](https://github.com/hoxxveny/rattle-litewait/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Status: early preview](https://img.shields.io/badge/status-early%20preview-orange.svg)
![Platform: Linux · WSL2](https://img.shields.io/badge/platform-Linux%20%C2%B7%20WSL2-lightgrey.svg)

<sub>Unofficial community project. Not made, endorsed or supported by Anthropic.</sub>

</div>

## Find the bug

This averages two sensor readings.

```rust
pub fn average(left: u8, right: u8) -> u8
    ensures { result ≡ (left + right) / 2 }
{
    (left + right) / 2
}
```

20 and 30 gives 25. 100 and 50 gives 75. Looks done, right?

```
$ rattle-litewait diagnose verify
VERIFIED: false. 1 proof goal is not proved
  NOT PROVED, line 4: overflow_add-result
    needs: (args.left + args.right) < (2 ^ 8)
    fails at: args.left = 255, args.right = 1
```

255 + 1 doesn't fit in a `u8`. You didn't write a test for that. You didn't have to.

Do the sum in a `u16` and check again:

```
PROVED library average
```

That took 6 seconds, and it covers every pair of readings there is. (Outputs on this page are real, and shortened.)

## Then it goes after your proof

Here's a sort function. It has a proof that its output is always sorted. Good enough to ship?

```
$ rattle-litewait doubt
sort   score 25%: 1 of 4 changes rejected
  * Your contract would still hold if `sort` did nothing but return `Vec::new()`.
```

An empty list is always sorted. So a function that throws away all your data passes the same proof.

`doubt` breaks your code on purpose and shows you what your proof never noticed. [See how](docs/DOUBT.md)

## Keep your stack

You don't have to rewrite anything. Prove the one function that scares you, then call it from the app you already have:

```python
from arm_limits import Limits, next_position

limits = Limits(low=100, high=900, max_step=50)
next_position(limits, now=890, target=5000)    # 900. It can't go past the limit.
```

`rattle-litewait export` makes packages for **Python, Node, Java, Rust, Go, C and C++**. [See how](docs/EXPORT.md)

## Make your AI prove it

Your AI says the code works. Ask for the proof.

Rattle Litewait gives Claude Code the real proof checker. If the AI quietly deletes a promise to get a pass, it gets caught:

```
VERIFIED: false. CONTRACT WEAKENED, REMOVED OR CHANGED
```

You read the promise. The checker does the rest. [Set it up](docs/AI.md)

## Get it

**With Claude Code,** two lines:

```
/plugin install rattle-litewait --marketplace hoxxveny/rattle-litewait
/rattle-litewait:setup
```

Claude checks your PC, asks before it downloads anything, installs it and runs your first program.

**By hand:** download the `with-proofs` file from [Releases](https://github.com/hoxxveny/rattle-litewait/releases), then:

```sh
git clone https://github.com/hoxxveny/rattle-litewait && cd rattle-litewait
bash skill/rattle-litewait/scripts/install.sh ~/Downloads/rattle-litewait-with-proofs-3237c1496bb7-x86_64-linux.tar.xz --add-to-path
source ~/.bashrc

rattle-litewait new hello && cd hello
rattle-litewait run        # run it
rattle-litewait verify     # prove it
```

**On Windows,** run `wsl --install -d Ubuntu` in PowerShell as administrator first, restart, and do the steps above inside Ubuntu. Your Windows downloads are in
`/mnt/c/Users/YOUR-NAME/Downloads` there.

**You need** Linux, or [Windows with WSL2](skill/rattle-litewait/references/platforms.md), and a CPU with AVX2 (most Intel Core chips since 2013, any AMD
Ryzen). Some commands also want Python 3.9 or later, and `export` wants gcc.

**On a Mac?** This doesn't run there. Look at [Pavanspoojary/rattle-lite](https://github.com/Pavanspoojary/rattle-lite), a separate project with
its own small compiler for Apple Silicon.

## How light is it?

| | Building Rattle yourself | Rattle Litewait |
|---|---|---|
| Getting the compiler | 4-6 hours on 12 cores | a 358 MB download |
| Memory you need | 32 GB to build it, 16 GB to use it | about 1 GB to prove a small program |
| Building a small program, no proof | | 0.2 s or less |
| Proving a small program | | 6 to 9 s |

The first column is what Anthropic's docs ask for. We measured the second on a 2-core, 8 GB cloud machine. Big programs need more: Anthropic
measured 4-5 GB for a 3,000-line crate.

It's the same compiler, library and proof checker, built from [Anthropic's source](https://github.com/anthropics/rattle) and not changed. We only edited four build
scripts so that it fits on a small machine. [How we built it](docs/BUILDING.md)

## Read this before you trust it

- **A proof is only as good as its promise.** Prove the wrong thing and you've proved the wrong thing. That's why `doubt` exists.
- **Proved isn't perfect.** A proved program can still panic or run forever, unless its contract rules that out.
- **You're trusting our build.** The standard library was proved once, on our machine, and your PC reuses that. Don't want to? [Build it yourself](docs/BUILDING.md).
- **It's early.** It passed over 700 checks on a cloud Linux machine, and works in WSL2 on a real Windows machine with 4 GB for Linux. Home laptops, VS Code and
  an actual AI model using it are still untested. Tell us what breaks.
- **Not for production.** Anthropic calls Rattle a research preview, not security audited and not maintained.

[Exactly what ran, and what nobody has run yet](lite/STATUS.md)

<details>
<summary><b>All commands</b></summary>

| Command | What it does | Proved? |
|---|---|---|
| `new [--lib] NAME` | Starts a project | |
| `check` | Finds type and ownership errors | no |
| `run` | Runs it in an interpreter that stops at overflow and undefined behaviour | no |
| `build [--release]`, `run-native` | Makes a native program, and runs it | **UNPROVED** |
| `test [FILTER]` | Runs your `#[test]` functions | no |
| `verify` | Checks every proof, then writes the program. No proof, no program | **yes** |
| `diagnose verify` | The same check, with clearer errors and an input that fails, when it finds one | |
| `doubt` | Finds what your contracts forgot to promise | |
| `export` | Packages for Python, Node, Java, Rust, Go, C and C++ | the source is; the packages are tested |
| `report` | One page, in plain English: what's proved and what isn't ([docs](docs/REPORT.md)) | |
| `mcp` | Connects an AI agent ([docs](docs/AI.md)) | |
| `add python`, `add java` | Calls Python or Java libraries from Rattle | **UNPROVED** |
| `watch`, `expand`, `doctor` | Rebuilds on save, shows macro output, checks your PC | |

There's also a [GitHub Action](docs/CI.md) that fails a pull request when a proof breaks, a [VS Code extension](docs/EDITOR.md), [C calls](lite/examples/calls-c)
and [Bazel rules](docs/BAZEL.md).

</details>

<details>
<summary><b>What's in this repo</b></summary>

```
lite/      the command, examples, tests, and the scripts that build the downloads
skill/     the Claude Code plugin, the Claude skill and the installer
editors/   the VS Code extension
studio/    Rattle Studio, a browser IDE (prototype, not run with the real compiler yet)
docs/      the details
```

The Claude app can use the skill too: upload `rattle-litewait.skill` from Releases under [Plugins](https://claude.ai/plugins).

</details>

---

**Broke something, or proved something cool?** [Open an issue](https://github.com/hoxxveny/rattle-litewait/issues).

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Privacy](PRIVACY.md) · Apache-2.0. Rattle is © Anthropic PBC. The downloads carry the licences of everything inside them.
