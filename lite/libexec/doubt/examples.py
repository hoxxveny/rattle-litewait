# SPDX-License-Identifier: Apache-2.0
"""Runs the original and a changed function on the same small inputs in Rattle's interpreter, to find one where they
differ. It uses `rattle-litewait run` on a copy whose `main` calls the function. Nothing is compiled to machine code."""
import ast
import itertools
import os
import random
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import antt_clause
from mutate import INTEGERS
from prove import run
from rattle_source import Crate, Function, lex

MAX_CASES = 160
MAX_STEPS = 5_000_000
HARNESS = "doubt__harness"
OLD_MAIN = "doubt__main"


class CantTry(Exception):
    """There is no way here to make inputs for this function, or to see its result."""


@dataclass
class Value:
    code: str            # how Rattle writes it
    plain: Any           # the same for the clause evaluator
    declared: str = ""   # the type to declare a variable with, for what is passed by reference


@dataclass
class Case:
    values: List[Value]

    def said(self, function: Function) -> str:
        names = [p.name or "self" for p in function.parameters]
        return ", ".join(f"{n} = {show(v.plain)}" for n, v in zip(names, self.values))


@dataclass
class Outcomes:
    lines: Dict[int, str] = field(default_factory=dict)    # what each case printed
    stopped: Optional[int] = None                          # the case that never came back
    how: str = ""


def show(plain: Any) -> str:
    if isinstance(plain, bool):
        return "true" if plain else "false"
    if isinstance(plain, list):
        return "[" + ", ".join(show(p) for p in plain) + "]"
    if isinstance(plain, tuple) and len(plain) == 2 and plain[0] == "Some":
        return f"Some({show(plain[1])})"
    if isinstance(plain, tuple) and plain and plain[0] == "variant":
        return plain[1]
    if isinstance(plain, tuple):
        return "(" + ", ".join(show(p) for p in plain) + ")"
    if isinstance(plain, str):
        return '"' + plain + '"'
    return str(plain)


def _split(text: str) -> List[str]:
    parts, depth, begin = [], 0, 0
    for i, c in enumerate(text):
        depth += {"(": 1, "[": 1, "<": 1, ")": -1, "]": -1, ">": -1}.get(c, 0)
        if c == "," and depth == 0:
            parts.append(text[begin:i])
            begin = i + 1
    return [p.strip() for p in parts + [text[begin:]] if p.strip()]


class Inputs:
    """Makes values of simple types. The numbers that the function's code and contract name are among them."""

    def __init__(self, function: Function, code: str, enums: Dict[str, Tuple[str, List[str]]]):
        self.enums = enums
        self.constants: List[int] = []
        text = code + " " + " ".join(c.text for c in function.clauses)
        for number in re.findall(r"(?<![\w.])([0-9][0-9_]*)(?:[ui](?:8|16|32|64|128|size))?\b", text):
            self._note(int(number.replace("_", "")))
        for letter in re.findall(r"b?'([ -&(-\[\]-~])'", code):
            self._note(ord(letter))

    def _note(self, value: int) -> None:
        if value not in self.constants:
            self.constants.append(value)

    def integers(self, kind: str, few: bool = False) -> List[Value]:
        bits, signed = INTEGERS[kind], kind[0] == "i"
        low, high = (-(1 << bits - 1), (1 << bits - 1) - 1) if signed else (0, (1 << bits) - 1)
        near = [c + d for c in self.constants for d in ((0,) if few else (0, 1, -1))]
        base = [1, 2, 0, 3] if few else [0, 1, 2, 3, 5, 10, 100]
        if signed:
            base += [-1, -5] if not few else [-1]
        wanted = base + near + ([high] if few else [high, high - 1, low, low + 1])
        found = sorted({v for v in wanted if low <= v <= high}, key=lambda v: (abs(v), v < 0))
        return [Value(f"{kind}::MIN" if signed and v == low else f"{v}{kind}", v) for v in found]

    def of(self, kind: str, few: bool = False) -> List[Value]:
        kind = re.sub(r"\s+", " ", kind).strip()
        if kind in INTEGERS:
            return self.integers(kind, few)
        if kind == "bool":
            return [Value("false", False), Value("true", True)]
        if kind == "char":
            return [Value(f"'{c}'", ord(c)) for c in "aZ0 "]
        if kind == "()":
            return [Value("()", ())]
        if kind in self.enums:
            path, variants = self.enums[kind]
            return [Value(f"{path}::{v}", ("variant", v)) for v in variants]
        option = re.fullmatch(r"Option ?<(.*)>", kind)
        if option:
            return [Value(f"None::<{option.group(1)}>", None)] + [
                Value(f"Some({v.code})", ("Some", v.plain)) for v in self.of(option.group(1), True)]
        array = re.fullmatch(r"\[(.*); ?([0-9]+)\]", kind)
        if array and int(array.group(2)) <= 16:
            size = int(array.group(2))
            return [Value(f"[{', '.join(v.code for v in items)}]", [v.plain for v in items])
                    for items in self._lists(array.group(1)) if len(items) == size] or self._cycled(array.group(1), size)
        vector = re.fullmatch(r"Vec ?<(.*)>", kind)
        if vector:
            return [Value(f"vec![{', '.join(v.code for v in items)}]" if items else "Vec::new()", [v.plain for v in items])
                    for items in self._lists(vector.group(1))]
        if kind.startswith("(") and kind.endswith(")"):
            parts = [self.of(p, True)[:4] for p in _split(kind[1:-1])]
            return [Value("(" + ", ".join(v.code for v in items) + ("," if len(items) == 1 else "") + ")",
                          tuple(v.plain for v in items)) for items in itertools.product(*parts)]
        borrowed = re.fullmatch(r"& ?(?:'\w+ )?(mut )?(.*)", kind)
        if borrowed:
            is_mut, inner = borrowed.group(1) or "", borrowed.group(2).strip()
            if inner == "str":
                raise CantTry("it takes text")
            if inner.startswith("[") and ";" not in inner:
                inner = f"Vec<{inner[1:-1]}>"
            if inner.startswith("&"):
                raise CantTry("it takes a reference to a reference")
            return [Value(v.code, v.plain, f"{is_mut}{inner}") for v in self.of(inner)]
        raise CantTry(f"it takes a `{kind}`, and this can't make one up")

    def _lists(self, kind: str) -> List[List[Value]]:
        items = self.of(kind, True)
        picked = items[:4]
        lists: List[List[Value]] = [[]] + [[v] for v in items]
        for shape in ((1, 0), (0, 1), (0, 0), (2, 0, 1), (0, 1, 2), (1, 0, 1), (3, 1, 2, 1), (0, 1, 2, 3), (3, 2, 1, 0)):
            if max(shape) < len(picked):
                lists.append([picked[i] for i in shape])
        if len(items) > 1:
            lists.append(items[:12])
        return lists

    def _cycled(self, kind: str, size: int) -> List[Value]:
        items = self.of(kind, True)
        return [Value(f"[{', '.join(v.code for v in row)}]", [v.plain for v in row]) for row in (
            [items[(i + d) % len(items)] for i in range(size)] for d in range(len(items)))]


def _size(plain: Any) -> int:
    """How hard a value is to take in at a glance, so that the simplest example comes first."""
    if isinstance(plain, bool) or plain is None or isinstance(plain, str):
        return 1
    if isinstance(plain, int):
        return 1 + abs(plain).bit_length()
    return 2 + sum(_size(p) + 2 for p in plain)


class Examples:
    """The inputs for one function, and what the original gives for each."""

    def __init__(self, project: Path, scratch: Path, cli: str, home: Path, crate_name: str, crate: Crate, function: Function):
        self.scratch, self.cli, self.home, self.crate_name = scratch, cli, home, crate_name
        self.project, self.crate, self.function = project, crate, function
        self.source = crate.file_of(function)
        self.scope = scope_of(function, self.source.ghost_imports)
        if function.generics and "<" in function.generics and re.search(r"[<,]\s*(?!')", function.generics):
            raise CantTry("it is generic")
        if function.owner_kind not in ("", "impl"):
            raise CantTry("it is a trait's method")
        if function.is_async:
            raise CantTry("it is async")
        self.enums = {name: ("::".join(("crate",) + s.module + (name,)), variants)
                      for s in crate.files for name, variants in s.unit_enums.items()}
        self.owner = re.sub(r"^impl\s*", "", function.owner).strip()
        if function.owner_kind == "impl" and not re.fullmatch(r"\w+", self.owner):
            raise CantTry("its type is generic")
        self.gives_enum = function.returns in self.enums or function.returns == "Self" and self.owner in self.enums
        self.cases = self._cases()
        self.checks = [c for c in function.clauses if c.word == "ensures" and not c.starred and c.name != "io"]
        self.pinned = self._pinned()
        self.original = self._run_original()

    def _pinned(self) -> List[int]:
        """Which printed parts (the result, then each &mut) a clause gives outright, as `result ≡ E` does if E has only
        what was there before the call. The original meets that clause, so another value there can't meet it."""
        changed = [p.name or "self" for p in self.function.parameters if re.match(r"&\s*('\w+\s+)?mut\b", p.type)]
        outputs = {"result": 0, **{f"{name}.new": k for k, name in enumerate(changed, 1)}}
        found = []
        for clause in self.checks:
            try:
                parts = antt_clause.parts(clause.text)
            except antt_clause.NotCovered:
                continue
            for part in parts:
                if part.op != "≡":
                    continue
                for one, other in (part.args, part.args[::-1]):
                    name = one.text[:-4] if one.text == "result.now" else one.text
                    if one.op == "name" and name in outputs and not any(
                            w == "result" or w.startswith("result.") or ".new" in w for w in antt_clause.names_in(other)):
                        found.append(outputs[name])
        return found

    def _cases(self) -> List[Case]:
        code = self.source.text[self.source.tokens[self.function.body[0]].start:self.source.tokens[self.function.body[1]].end]
        inputs = Inputs(self.function, code, self.enums)
        kinds = []
        for p in self.function.parameters:
            kind = p.type
            if p.pattern == "self":
                kind = p.type.replace("self", self.owner) if p.type.startswith("&") else self.owner
            elif not p.name:
                raise CantTry("a parameter is a pattern")
            kinds.append(kind)
        choices = [inputs.of(k) for k in kinds]
        requires = []
        for clause in self.function.clauses:
            if clause.word == "ghost" or clause.word == "requires" and (clause.starred or clause.name == "io"):
                raise CantTry("its `requires` can't be worked out here")
            if clause.word == "requires":
                try:
                    requires.append(antt_clause.parse(clause.text))
                except antt_clause.NotCovered as why:
                    raise CantTry(f"its `requires` can't be worked out here ({why})") from None
        total = 1
        for c in choices:
            total *= len(c)
        if total <= 20000:
            rows = list(itertools.product(*choices))
            random.Random(1).shuffle(rows)
        else:
            dice = random.Random(1)
            rows = [tuple(dice.choice(c) for c in choices) for _ in range(20000)]
        rows.sort(key=lambda row: sum(_size(v.plain) for v in row))
        cases = [Case(list(row)) for row in rows if self._meets(requires, row)]
        if not cases:
            raise CantTry("no input that this tried meets its `requires`")
        if len(cases) > MAX_CASES:                     # the simplest third, and the rest spread over all the others
            few = MAX_CASES // 3
            step = (len(cases) - few) / (MAX_CASES - few)
            cases = cases[:few] + [cases[few + int(i * step)] for i in range(MAX_CASES - few)]
        return cases

    def _meets(self, requires, row) -> bool:
        values = {p.name or "self": v.plain for p, v in zip(self.function.parameters, row)}
        try:
            return all(antt_clause.evaluate(r, values, self.scope) for r in requires)
        except (antt_clause.NotCovered, TypeError) as why:
            raise CantTry(f"its `requires` can't be worked out here ({why})") from None

    def _harness(self, skipped: List[int]) -> str:
        """A module in the Rust dialect, as that can print any value, which calls the function once for each case."""
        path = "::".join(("crate",) + self.function.module + ((self.owner,) if self.function.owner_kind else ())
                         + (OLD_MAIN if self.function.name == "main" and self.source.path == self.crate.root else self.function.name,))
        lines = ["#![dialect(Rust)]", "#![allow(unused)]", "pub fn run() {"]
        for i, case in enumerate(self.cases):
            if i in skipped:
                continue
            words, after, lines_of = [], [], []
            for k, value in enumerate(case.values):
                if value.declared:
                    is_mut = value.declared.startswith("mut ")
                    kind = value.declared[4:] if is_mut else value.declared
                    lines_of.append(f"let {'mut ' if is_mut else ''}a{k}: {kind} = {value.code};")
                    words.append(f"&{'mut ' if is_mut else ''}a{k}")
                    if is_mut:
                        after.append(f"a{k}")
                else:
                    words.append(value.code)
            called = f"{path}({', '.join(words)})"
            returned = self.function.returns
            if self.gives_enum:
                name, variants = self.enums[self.owner if returned == "Self" else returned]
                called = f"match {called} {{ " + ", ".join(f'{name}::{v} => "{v}"' for v in variants) + " }"
            lines_of.append(f"let r = {called};")
            shapes = "|".join(["{:?}"] * (1 + len(after)))
            lines_of.append(f'println!("@doubt {i}|{shapes}", {", ".join(["r"] + after)});')
            lines.append("    { " + " ".join(lines_of) + " }")
        return "\n".join(lines + ["}"]) + "\n"

    def run(self, path: str, text: str, skipped: List[int]) -> Outcomes:
        """What each case gives when the file at `path` has this text."""
        folder = self.scratch / "run" / self.project.name
        if folder.parent.exists():
            shutil.rmtree(folder.parent)
        shutil.copytree(self.project, folder, ignore=shutil.ignore_patterns(".rattle-litewait", "proofs", "specs", "lemmas"))
        if self.project.parent.name == "crates":
            (folder / "crates").symlink_to(self.project.parent)
        for source in self.crate.files:
            now = text if source.path == path else source.text
            (folder / source.path).write_text(self._opened(source.path, now, source.path == self.crate.root))
        conf = folder / "rattle-litewait.conf"
        if conf.is_file():                                      # printing needs std, whatever the crate itself uses
            conf.write_text("\n".join(x for x in conf.read_text().split("\n") if x.split()[:1] != ["no-std"]))
        root = folder / self.crate.root
        with open(root, "a") as opened:
            opened.write(f"\nmod {HARNESS};\nfn main() {{ {HARNESS}::run() }}\n")
        if root.name == "lib.rt":
            root.rename(folder / "src" / "main.rt")
        (folder / "src" / f"{HARNESS}.rt").write_text(self._harness(skipped))
        env = dict(os.environ, RATTLE_LITEWAIT_HOME=str(self.home), RL_CRATE=self.crate_name, NO_COLOR="1")
        ran = run([self.cli, "run", "--max-steps", str(MAX_STEPS)], folder, 60, env)
        if "has errors" in ran.err and "@doubt" not in ran.out or "failed; its message is above" in ran.err:
            first = next(iter(re.findall(r"^error: (.*)", ran.err, re.M)), "the harness didn't compile")
            raise CantTry(f"its result can't be printed here ({first})")
        outcomes = Outcomes()
        for index, line in re.findall(r"^@doubt (\d+)\|(.*)$", ran.out, re.M):
            outcomes.lines[int(index)] = line
        missing = [i for i in range(len(self.cases)) if i not in skipped and i not in outcomes.lines]
        if missing:
            outcomes.stopped = missing[0]
            outcomes.how = {132: "panics", 133: "runs out of stack or memory", 71: "doesn't end soon", None: "doesn't end soon",
                            70: "has undefined behaviour"}.get(ran.code, f"stops with {ran.code}")
        return outcomes

    def _opened(self, path: str, text: str, is_root: bool) -> str:
        """The file with each module and the function itself made `pub`, so that the harness can call it. In the root, the
        program's own `main` gets another name."""
        edits: List[Tuple[int, int, str]] = []
        tokens = lex(text, path.endswith(".rs"))
        depth = 0
        for i, t in enumerate(tokens):
            if t.kind == "punct":
                depth += {"{": 1, "}": -1}.get(t.text, 0)
            after = tokens[i + 1].text if i + 1 < len(tokens) else ""
            before = tokens[i - 1].text if i else ""
            if t.kind != "name":
                continue
            if t.text == "mod" and before not in ("pub", ")"):
                edits.append((t.start, t.start, "pub "))
            if t.text == "fn" and after == "main" and is_root and depth == 0:
                edits.append((tokens[i + 1].start, tokens[i + 1].end, OLD_MAIN))
            if t.text == "fn" and after == self.function.name and not is_root and before not in (
                    "pub", ")", "const", "unsafe", "async", "extern"):
                edits.append((t.start, t.start, "pub "))
        for start, end, new in sorted(edits, reverse=True):
            text = text[:start] + new + text[end:]
        return text

    def _run_original(self) -> Outcomes:
        skipped: List[int] = []
        for _ in range(6):
            found = self.run(self.source.path, self.source.text, skipped)
            if found.stopped is None:
                break
            skipped.append(found.stopped)              # the original panics or runs forever here, so this case is no use
        else:
            raise CantTry("the original stops on too many of the inputs that this tried")
        self.skipped = skipped
        if self.breaks_contract(found.lines) is not None:   # it is proved, so this would be a mistake in the evaluator
            self.checks = []
        return found

    @property
    def count(self) -> int:
        return len(self.original.lines)

    def breaks_contract(self, lines: Dict[int, str]) -> Optional[int]:
        """The first case whose result makes an `ensures` false, by our own evaluator. None says nothing."""
        for index, line in sorted(lines.items()):
            values = self._values(self.cases[index], line)
            if values is None:
                return None
            for clause in self.checks:
                try:
                    if not antt_clause.evaluate(antt_clause.parse(clause.text), values, self.scope):
                        return index
                except (antt_clause.NotCovered, TypeError, RecursionError):
                    continue
        return None

    def _values(self, case: Case, line: str) -> Optional[Dict[str, Any]]:
        parts = line.split("|")
        values = {p.name or "self": v.plain for p, v in zip(self.function.parameters, case.values)}
        try:
            values["result"] = _plain(parts[0])
            changed = [p for p, v in zip(self.function.parameters, case.values) if v.declared.startswith("mut ")]
            for p, part in zip(changed, parts[1:]):
                values[f"{p.name or 'self'}.new"] = _plain(part)
        except (ValueError, SyntaxError):
            return None
        return values

    def compare(self, text: str) -> Optional[Dict[str, Any]]:
        """The simplest input where the changed file gives something else, or None. Raises CantTry."""
        changed = self.run(self.source.path, text, self.skipped)
        broken = self.breaks_contract(changed.lines)
        for index, line in sorted(changed.lines.items()):
            if broken is None and self.pinned and index in self.original.lines:
                ours, theirs = self.original.lines[index].split("|"), line.split("|")
                if len(ours) == len(theirs) and any(ours[k] != theirs[k] for k in self.pinned if k < len(ours)):
                    broken = index
        for index in sorted(self.original.lines):
            if index in changed.lines and changed.lines[index] == self.original.lines[index]:
                continue
            if index not in changed.lines and index != changed.stopped:
                break
            at = broken if broken is not None else index
            said = lambda line: _said(line.replace('"', "") if self.gives_enum else line)
            return {"input": self.cases[at].said(self.function), "original": said(self.original.lines[at]),
                    "changed": said(changed.lines[at]) if at in changed.lines else changed.how,
                    "stops": at not in changed.lines, "breaks_contract": broken is not None}
        return None


def _said(line: str) -> str:
    first, *others = line.split("|")
    if first == "()" and others:
        return " and ".join(others)
    return first + (f", leaving {' and '.join(others)}" if others else "")


def _plain(text: str) -> Any:
    """A Python value for what `{:?}` printed."""
    if '"' in text or "'" in text:
        raise ValueError("text")
    text = re.sub(r"\bSome\(", '("Some", ', text)
    text = re.sub(r"\btrue\b", "True", re.sub(r"\bfalse\b", "False", text))
    return ast.literal_eval(text)


def scope_of(function: Function, imports: Dict[str, str]) -> antt_clause.Scope:
    names = {}
    for p in function.parameters:
        names[p.name or "self"] = p.type if p.pattern != "self" else p.type.replace("self", "Self")
    names["result"] = function.returns
    return antt_clause.Scope(names, imports)
