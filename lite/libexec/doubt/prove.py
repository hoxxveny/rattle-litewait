# SPDX-License-Identifier: Apache-2.0
"""Runs Rattle on changed copies of a project. The options of each step aren't written again here: `rattle-litewait verify`
runs once on the unchanged copy with a compiler that notes its command line, and a trial repeats that line."""
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from project import ProjectError

_NOTING = """#!/bin/bash
# Notes its command line for `rattle-litewait doubt`, and then runs the bundle's compiler with it.
printf '%s\\0' "$@" > "$DOUBT_NOTES/$EPOCHREALTIME"
exec "$DOUBT_RATTLE" "$@"
"""


@dataclass
class Ran:
    code: Optional[int]        # None if it ran out of time
    out: str
    err: str
    seconds: float


def run(words: List[str], folder: Path, timeout: float, env: Optional[Dict[str, str]] = None) -> Ran:
    """Runs a program with no input. If this process is interrupted, or the time is up, it stops that one too."""
    started = time.monotonic()
    child = subprocess.Popen(words, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, start_new_session=True)
    try:
        out, err = child.communicate(timeout=timeout)
        code: Optional[int] = child.returncode
    except subprocess.TimeoutExpired:
        _stop(child)
        out, err = child.communicate()
        code = None
    except BaseException:
        _stop(child)
        child.wait()
        raise
    return Ran(code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), time.monotonic() - started)


def _stop(child: "subprocess.Popen[bytes]") -> None:
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


@dataclass
class Trial:
    verdict: str                      # proved, open, unfit, time or failed
    goals: List[str] = field(default_factory=list)
    detail: str = ""
    seconds: float = 0.0
    lacks_invariant: bool = False     # a loop has none, so an open goal says nothing of the code


class Prover:
    def __init__(self, project: Path, scratch: Path, cli: str, home: Path):
        self.project, self.scratch, self.cli, self.home = project, scratch, cli, home
        self.argv: List[str] = []
        self.crate = ""
        self.timeout = 120.0
        self.kept: Dict[str, str] = {}

    def verify(self, timeout: float) -> Ran:
        """The real `rattle-litewait verify`, on the copy."""
        noting, notes = self.scratch / "noting", self.scratch / "notes"
        (noting / "bin").mkdir(parents=True)
        notes.mkdir()
        for name in os.listdir(self.home):
            if name != "bin":
                (noting / name).symlink_to(self.home / name)
        shim = noting / "bin" / "rattle"
        shim.write_text(_NOTING)
        shim.chmod(0o755)
        env = dict(os.environ, RATTLE_LITEWAIT_HOME=str(noting), DOUBT_NOTES=str(notes),
                   DOUBT_RATTLE=str(self.home / "bin" / "rattle"), NO_COLOR="1")
        ran = run([self.cli, "verify"], self.project, timeout, env)
        if ran.code == 0:
            self._read_notes(notes)
        return ran

    def _read_notes(self, notes: Path) -> None:
        lines = [p.read_bytes().decode().split("\0")[:-1] for p in sorted(notes.iterdir())]
        # After a library's own steps, `verify` proves an empty program that has it. That one says nothing of the library's code.
        theorems = [w for w in lines if w[0] == "theorem" and w[w.index("--crate-name") + 1] != "rattle_litewait_whole"]
        if not theorems:
            raise ProjectError("`rattle-litewait verify` ran no theorem step, so there is nothing to repeat")
        last = theorems[-1]                                                     # the crates below come before it
        self.crate = last[last.index("--crate-name") + 1]
        own = f"{self.crate}.contracts"
        words: List[str] = ["theorem", "--trial"]
        records: List[str] = []
        i = 1
        while i < len(last):
            word = last[i]
            if word == "--output" or word == "--contracts" and Path(last[i + 1]).name == own:
                i += 2
                continue
            words.append(word)
            if word == "--contracts":
                words.append(last[i + 1])
                if (self.project / f"{last[i + 1]}.records").exists():
                    records.append(f"{last[i + 1]}.records")
                i += 1
            i += 1
        root = words.pop()
        # Records make a trial faster, if they are those of every crate below. A crate that is below only indirectly has no
        # --contracts of its own here.
        for path in sorted((self.project / ".rattle-litewait" / "proof.d").glob("*.contracts.records")):
            name = str(path.relative_to(self.project))
            if path.name != f"{own}.records" and name not in records:
                records.append(name)
        for name in records:
            words += ["--records", name]
        for step in lines:                                                     # a library's specs went to `contracts`
            if step[0] == "contracts" and step[step.index("--crate-name") + 1] == self.crate:
                for a, b in zip(step, step[1:]):
                    if a == "--antt":
                        words += ["--spec", b]
        self.argv = words + ["--output", ".rattle-litewait/doubt.theorem", root]

    def trial(self, only: List[str]) -> Trial:
        """Upstream's trial: it checks each proof, and writes no theorem. With names, it is for those functions alone."""
        words = [str(self.home / "bin" / "rattle")] + self.argv[:-1]
        for name in only:
            words += ["--only", name]
        ran = run(words + (["--no-callees"] if only else []) + [self.argv[-1]], self.project, self.timeout)
        return read_trial(ran)

    def check_trials(self, path: str) -> None:
        """Plants a false claim in the project's own root file, whose `path` doesn't come from the steps noted above. If a trial
        accepts it, trials don't look at that code, and no result of `doubt` would mean anything."""
        text = (self.project / path).read_bytes().decode()
        self.write(path, text + "\n#[total]\npub fn rattle_litewait_doubt_canary() -> u8\n    ensures { result ≡ 1 }\n{\n    0\n}\n")
        try:
            for only in ([], ["rattle_litewait_doubt_canary"]):
                trial = self.trial(only)
                if trial.verdict != "open":                     # the project's own goals are all proved already
                    raise ProjectError("`doubt` planted a false claim to test itself, and the proof step didn't reject it as it should "
                                       f"({trial.verdict}). So its results can't be trusted here, and it stopped. Please report this")
        finally:
            self.restore()

    # ---- The copy's files ----

    def write(self, path: str, text: str) -> None:
        if path not in self.kept:
            self.kept[path] = (self.project / path).read_bytes().decode()
        (self.project / path).write_bytes(text.encode())

    def restore(self) -> None:
        for path, text in self.kept.items():
            (self.project / path).write_bytes(text.encode())
        self.kept.clear()

    def drop_answers(self, names: List[str]) -> bool:
        """Takes one function's answers and invariants out of the copy's proofs. This never adds an assumption: Rattle
        still has to prove all of its goals, with less help. Returns whether there were any."""
        found = False
        for path in sorted((self.project / "proofs").rglob("*.antt")):
            text = path.read_bytes().decode()
            shorter = without_answers(text, names)
            if shorter != text:
                self.write(str(path.relative_to(self.project)), shorter)
                found = True
        return found

    def check(self) -> Tuple[bool, bytes, str]:
        """Whether the copy type checks, and its MIR."""
        env = dict(os.environ, RATTLE_LITEWAIT_HOME=str(self.home), RL_CRATE=self.crate, NO_COLOR="1")
        ran = run([self.cli, "check"], self.project, self.timeout, env)
        if ran.code != 0:
            return False, b"", ran.err
        return True, (self.project / ".rattle-litewait" / f"{self.crate}.rtm").read_bytes(), ""


def read_trial(ran: Ran) -> Trial:
    text = ran.out + ran.err
    if ran.code is None:
        return Trial("time", seconds=ran.seconds)
    if ran.code == 0:
        return Trial("proved", seconds=ran.seconds)
    goals = []
    for name in re.findall(r"^    goal (\S+?),? (?:line \d+ )?:", text, re.M):
        if name not in goals:
            goals.append(name)
    errors = re.findall(r"^error: (.*)\n *--> (?:\./)?(\S+?):\d+:\d+", text, re.M)
    unfit = [message for message, where in errors if where.startswith(("proofs/", "specs/", "lemmas/"))]
    first = next(iter(re.findall(r"^error: (.*)", text, re.M)), "")
    if unfit:
        return Trial("unfit", goals, unfit[0], ran.seconds)
    if goals or "has goals that its tactic doesn't prove" in text:
        return Trial("open", goals, "", ran.seconds, re.search(r"^    given \S*(loop|label|size)", text, re.M) is not None)
    return Trial("failed", [], first or f"the compiler ended with {ran.code}", ran.seconds)


def without_answers(text: str, names: List[str]) -> str:
    """The AnTT file without the definitions of these functions' answers, which start at the left margin."""
    own = lambda word: any(word == n or word.startswith(n + "-") for n in names)
    lines, kept, dropping = text.split("\n"), [], False
    for line in lines:
        if line[:1] not in ("", " ", "\t", "-", ")", "}"):
            words = [w for w in line.split() if w not in ("abbrev", "pub", "unfoldable")]
            dropping = bool(words) and own(words[0]) and words[0] not in ("from", "use", "mod", "infix")
        if not dropping:
            kept.append(line)
    if len(kept) == len(lines):
        return text
    return re.sub(r"^from \S+\.crate\.(?:given|needs|goals) use [^\n]*(?:\n[ \t]+[^\n]*)*",
                  lambda m: _shorter_import(m.group(0), own), "\n".join(kept), flags=re.M)


def _shorter_import(line: str, own) -> str:
    head, listed = re.split(r"\buse\b", line, maxsplit=1)
    left = [one.strip() for one in listed.split(",") if one.strip() and not own(one.split()[0])]
    return f"{head}use {', '.join(left)}" if left else ""


def mir_names(mir: bytes, crate: str) -> List[str]:
    """The paths of the crate's functions in its MIR, whose names each come after their length."""
    found = []
    for match in re.finditer(re.escape(crate.encode()) + rb"::", mir):
        at = match.start()
        lengths = [mir[at - 1]]
        if mir[at - 2] & 0x80:                                  # a length of 128 or more takes two bytes
            lengths.append(mir[at - 2] & 0x7F | mir[at - 1] << 7)
        for length in lengths:
            name = mir[at:at + length]
            if re.fullmatch(rb"[A-Za-z0-9_:<>,\- ]+", name) and name.decode() not in found:
                found.append(name.decode())
    return found


def names_for_only(names: List[str], module: Tuple[str, ...], function: str, is_method: bool) -> List[str]:
    """What `--only` calls a function: its path without the crate, with - for ::."""
    paths = [n.split("::")[1:] for n in names]
    if not is_method:
        wanted = [p for p in paths if p == list(module) + [function]]
    else:
        wanted = [p for p in paths if p[-1] == function and len(p) > len(module) + 1 and p[:len(module)] == list(module)]
    return sorted({"-".join(p) for p in wanted})
