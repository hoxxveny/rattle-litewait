# SPDX-License-Identifier: Apache-2.0
"""Makes small changes to the code of one function. It works on tokens, and only on those of the function's body, so it
never touches a contract, a ghost item, a `prove!`, a comment, a string, an attribute or a type."""
import re
from dataclasses import dataclass
from typing import Dict, List, Tuple

from rattle_source import Function, SourceFile

INTEGERS = {"u8": 8, "u16": 16, "u32": 32, "u64": 64, "u128": 128, "usize": 64,
            "i8": 8, "i16": 16, "i32": 32, "i64": 64, "i128": 128, "isize": 64}
_COMPARE = {"<": ["<="], "<=": ["<"], ">": [">="], ">=": [">"], "==": ["!="], "!=": ["=="]}
_ARITHMETIC = {"+": ["-"], "-": ["+"], "*": ["/"], "/": ["*"], "%": ["/"], "&&": ["||"], "||": ["&&"], "+=": ["-="],
               "-=": ["+="], "*=": ["/="], "/=": ["*="], "<<": [">>"], ">>": ["<<"], "&": ["|"], "|": ["&"], "^": ["&"]}
# What can end an operand, so that the sign after it joins two.
_CLOSES = {")", "]", "}", "self", "true", "false"}
_NOT_OPERANDS = set("""as break continue else fn for if in let loop match move mut ref return static unsafe while where
dyn impl pub use mod const crate enum struct trait type extern async""".split())
_CODE_MACROS = {"assert", "assert_eq", "assert_ne", "debug_assert", "debug_assert_eq", "debug_assert_ne", "matches", "vec"}
_PRINTS = {"println", "print", "eprintln", "eprint"}


@dataclass
class Mutant:
    kind: str            # which rule made it
    start: int           # where the text that it replaces starts and ends
    end: int
    new: str
    line: int
    old_text: str        # both as a person would quote them
    new_text: str
    says: str            # finishes the sentence "your proof would still pass if .."

    def apply(self, text: str) -> str:
        return text[:self.start] + self.new + text[self.end:]


class _Maker:
    def __init__(self, source: SourceFile, function: Function, signatures: Dict[str, Function],
                 enums: Dict[str, List[str]]):
        self.enums = enums                       # those whose variants have no fields
        self.s, self.f, self.t, self.pairs = source, function, source.tokens, source.pairs
        self.signatures = signatures
        self.first, self.last = function.body
        self.found: List[Mutant] = []
        self.skipped = self._skipped()

    def _skipped(self) -> set:
        """Tokens that aren't this function's code: attributes, functions inside it, most macros' arguments, types."""
        out = set()
        for a, b in self.f.inner:
            out.update(range(a, b + 1))
        i = self.first + 1
        while i < self.last:
            t = self.t[i]
            if t.kind == "antt":
                out.add(i)
            elif t.text == "#" and self.word(i + 1) in ("[", "!"):
                close = self.pairs[i + 1 + (self.word(i + 1) == "!")]
                out.update(range(i, close + 1))
                i = close
            elif t.text == "!" and self.t[i - 1].kind == "name" and self.t[i + 1].kind == "punct" \
                    and self.word(i + 1) in "([{" and self.word(i - 1) not in _CODE_MACROS and i - 1 not in out \
                    and self.word(i - 1) not in _NOT_OPERANDS:
                out.update(range(i + 1, self.pairs[i + 1] + 1))
            elif t.text == "let" or t.text == "as" or t.text == "::" and self.word(i + 1) == "<":
                out.update(self._type_tokens(i))
            i += 1
        return out

    def _type_tokens(self, i: int) -> range:
        if self.word(i) == "let":
            k = i + 1
            while k < self.last and self.word(k) not in ("=", ";", ":", "{"):
                k = self.pairs[k] + 1 if self.t[k].kind == "punct" and self.word(k) in "([" else k + 1
            if self.word(k) != ":":
                return range(0)
            j = k + 1
            while j < self.last and self.word(j) not in ("=", ";"):
                j = self.pairs[j] + 1 if self.t[j].kind == "punct" and self.word(j) in "([{" else j + 1
            return range(k, j)
        if self.word(i) == "as":
            return range(i + 1, i + 2)
        depth, j = 0, i + 1
        while j < self.last:
            depth += {"<": 1, ">": -1, ">>": -2, "<<": 2}.get(self.word(j), 0)
            j += 1
            if depth <= 0:
                break
        return range(i + 1, j)

    def word(self, i: int) -> str:
        return self.t[i].text

    def text(self, a: int, b: int) -> str:
        """The text of the tokens from a up to and with b."""
        return self.s.text[self.t[a].start:self.t[b].end]

    def add(self, kind: str, a: int, b: int, new: str, says: str) -> None:
        start, end = self.t[a].start, self.t[b].end
        old = self.s.text[start:end]
        if new != old and not any(m.start == start and m.end == end and m.new == new for m in self.found):
            self.found.append(Mutant(kind, start, end, new, self.s.line(start), _short(old), _short(new), says))

    def ends_operand(self, i: int) -> bool:
        t = self.t[i]
        return t.kind in ("number", "quoted") or t.text in _CLOSES or (t.kind == "name" and t.text not in _NOT_OPERANDS)

    def make(self) -> List[Mutant]:
        self.whole_body()
        for i in range(self.first + 1, self.last):
            if i in self.skipped:
                continue
            t = self.t[i]
            if t.kind == "punct":
                self.operator(i)
            elif t.kind == "number" and self.word(i - 1) != ".":
                self.constant(i)
            elif t.kind == "quoted" and re.fullmatch(r"b?'[A-Za-z0-8]'", t.text):
                other = t.text[:-2] + chr(ord(t.text[-2]) + 1) + "'"
                if other[-2].isalnum():
                    self.add("constant", i, i, other, f"line {{line}} said `{other}` instead of `{t.text}`")
            elif t.kind == "name" and t.text in ("true", "false"):
                other = "false" if t.text == "true" else "true"
                self.add("constant", i, i, other, f"line {{line}} said `{other}` instead of `{t.text}`")
            elif t.kind == "name" and t.text in ("if", "while"):
                self.condition(i)
            elif t.text in self.enums and self.word(i + 1) == "::" and self.word(i + 2) in self.enums[t.text]:
                self.variant(i)
            elif t.kind == "name" and self.word(i + 1) == "(" and self.word(i - 1) != "fn":
                self.arguments(i)
        self.statements(self.first + 1, self.last)
        self.found.sort(key=lambda m: (m.start, m.end))
        said = [(m.says, m.line) for m in self.found]
        for m, one in zip(self.found, said):
            if said.count(one) > 1:
                column = m.start - self.s.text.rfind("\n", 0, m.start)
                m.says = m.says.replace("line {line}", f"line {{line}}, column {column},", 1)
        return self.found

    def operator(self, i: int) -> None:
        sign = self.word(i)
        if not self.ends_operand(i - 1):
            return
        if sign == "<" and self.t[i - 1].end == self.t[i].start and self.word(i - 1)[:1].isupper():
            return                                                # Vec<u8>, not a comparison
        for new in _COMPARE.get(sign, []) + _ARITHMETIC.get(sign, []):
            kind = "comparison" if sign in _COMPARE else "operator"
            self.add(kind, i, i, new, f"line {{line}} said `{new}` instead of `{sign}`")

    def constant(self, i: int) -> None:
        found = re.fullmatch(r"([0-9][0-9_]*)((?:[ui](?:8|16|32|64|128|size))?)", self.word(i))
        if not found:
            return
        value, suffix = int(found.group(1).replace("_", "")), found.group(2)
        for new in [value + 1] + ([value - 1] if value > 0 else []):
            said = f"{new}{suffix}"
            self.add("constant", i, i, said, f"line {{line}} said `{said}` instead of `{self.word(i)}`")

    def variant(self, i: int) -> None:
        if self.word(i + 3) in ("=>", "|", "if"):
            return                                                # a pattern
        variants, now = self.enums[self.word(i)], self.word(i + 2)
        other = variants[(variants.index(now) + 1) % len(variants)]
        if other != now:
            name = self.word(i)
            self.add("constant", i, i + 2, f"{name}::{other}", f"line {{line}} said `{name}::{other}` instead of `{name}::{now}`")

    def condition(self, i: int) -> None:
        k = i + 1                                                 # it ends at its block, or at the => or ) after a guard
        while k < self.last and not (self.t[k].kind == "punct" and self.word(k) in ("{", "=>", ")", "}")):
            if self.word(k) == "let" or k in self.skipped and self.t[k].kind == "antt":
                return
            k = self.pairs[k] + 1 if self.t[k].kind == "punct" and self.word(k) in "([" else k + 1
        if k == i + 1 or self.word(k) == "}":
            return
        said = self.text(i + 1, k - 1)
        self.add("condition", i + 1, k - 1, f"!({said})", f"line {{line}} tested the opposite of `{_short(said)}`")

    def arguments(self, i: int) -> None:
        """Swaps two neighbouring arguments of the same type, in a call of a function whose signature this file set has."""
        callee = self.signatures.get(self.word(i))
        if callee is None or self.word(i - 1) == "!":
            return
        parameters = [p for p in callee.parameters if p.pattern != "self"]
        if len(parameters) != len(callee.parameters) and self.word(i - 1) != ".":
            return
        parts, begin, k, close = [], i + 2, i + 2, self.pairs[i + 1]
        while k < close:
            if self.word(k) == "," and self.t[k].kind == "punct":
                parts.append((begin, k - 1))
                begin = k + 1
            k = self.pairs[k] + 1 if self.t[k].kind == "punct" and self.word(k) in "([{" else k + 1
        if begin < close:
            parts.append((begin, close - 1))
        if len(parts) != len(parameters):
            return
        squeeze = lambda s: re.sub(r"\s+", "", s)
        for (a, b), (c, d), p, q in zip(parts, parts[1:], parameters, parameters[1:]):
            if squeeze(p.type) == squeeze(q.type) and self.text(a, b) != self.text(c, d):
                new = self.text(c, d) + self.s.text[self.t[b].end:self.t[c].start] + self.text(a, b)
                self.add("arguments", a, d, new, f"line {{line}} called `{self.word(i)}` with `{_short(self.text(a, b))}` "
                         f"and `{_short(self.text(c, d))}` swapped")

    def whole_body(self) -> None:
        returns = re.sub(r"\s+", " ", self.f.returns)
        a, b = self.first, self.last
        owner = re.sub(r"^impl\s*", "", self.f.owner).strip()
        named = owner if returns == "Self" else returns
        fixed = [(f"{named}::{v}", f"return `{named}::{v}`") for v in self.enums.get(named, [])[:2]]
        for value, words in fixed + _defaults(returns, self.f):
            self.add("body", a, b, "{ " + value + " }", f"`{self.f.name}` did nothing but {words}")
        if not returns and b > a + 1:
            self.add("body", a, b, "{}", f"`{self.f.name}` did nothing at all")

    # ---- Statements ----

    def statements(self, i: int, end: int) -> None:
        """Finds the statements of the block between two tokens, and deletes each that isn't a `let`."""
        while i < end:
            if i in self.skipped and (self.t[i].kind == "antt" or self.word(i) == "#"):
                i += 1
                continue
            begin = i
            word = self.word(i)
            if word in ("fn", "struct", "enum", "impl", "const", "use", "ghost", "static", "type", "mod", "trait"):
                i = self._item_end(i, end)
                continue
            if self.t[i].kind == "lifetime" and self.word(i + 1) == ":":
                word = self.word(i + 2)
            is_block_like = word in ("if", "match", "for", "while", "loop", "unsafe", "{")
            i, has_else, ended = self._statement(i, end, is_block_like)
            if word in ("let", ";") or not ended or begin in self.skipped:
                continue
            if word == "prove" and self.word(begin + 1) == "!" or word in _PRINTS and self.word(begin + 1) == "!":
                continue
            if is_block_like and (has_else or word in ("match", "unsafe", "{")):
                continue
            said = _short(self.text(begin, i - 1))
            self.add("statement", begin, i - 1, "", f"line {{line}} didn't have `{said}`")

    def _item_end(self, i: int, end: int) -> int:
        while i < end:
            if self.t[i].kind == "punct" and self.word(i) == ";":
                return i + 1
            if self.t[i].kind == "punct" and self.word(i) == "{":
                return self.pairs[i] + 1
            i += 1
        return end

    def _statement(self, i: int, end: int, is_block_like: bool) -> Tuple[int, bool, bool]:
        """Reads one statement, and goes into its blocks. Gives its end, whether it has an else, and if it ends itself."""
        header, has_else, begin = "", False, i
        while i < end:
            t, word = self.t[i], self.word(i)
            if t.kind == "punct" and word == ";":
                return i + 1, has_else, True
            if t.kind == "name" and word in ("if", "while", "for", "match"):
                header = word
            elif t.kind == "punct" and word in ("(", "["):
                self._inside(i + 1, self.pairs[i])
                i = self.pairs[i] + 1
                continue
            elif t.kind == "punct" and word == "{":
                close, before = self.pairs[i], self.word(i - 1)
                is_block = header or i == begin or before in ("else", "loop", "unsafe", "=>", "async", "move", "|", ":")
                if header == "match":
                    self._inside(i + 1, close)
                elif is_block:
                    self.statements(i + 1, close)
                else:
                    self._inside(i + 1, close)
                header = ""
                i = close + 1
                if i < end and self.word(i) == "else":
                    has_else = True
                elif is_block_like and i < end and self.word(i) not in (".", "?"):
                    return (i + 1 if self.word(i) == ";" else i), has_else, True
                elif is_block_like and i >= end:
                    return i, has_else, not self.f.returns or end != self.last
                continue
            i += 1
        return end, has_else, False

    def _inside(self, i: int, end: int) -> None:
        """Looks for blocks inside brackets, and in a match's arms."""
        while i < end:
            if self.t[i].kind == "punct" and self.word(i) == "{":
                if self.word(i - 1) in ("=>", "else", "loop", "unsafe", "|", "async", "move"):
                    self.statements(i + 1, self.pairs[i])
                else:
                    self._inside(i + 1, self.pairs[i])
                i = self.pairs[i]
            elif self.t[i].kind == "name" and self.word(i) in ("if", "while", "for") and i not in self.skipped:
                k = i
                while k < end and not (self.t[k].kind == "punct" and self.word(k) in ("{", "=>")):
                    k = self.pairs[k] + 1 if self.t[k].kind == "punct" and self.word(k) in "([" else k + 1
                if k < end and self.word(k) == "{":
                    self.statements(k + 1, self.pairs[k])
                    i = self.pairs[k]
            i += 1


def _defaults(returns: str, function: Function) -> List[Tuple[str, str]]:
    """Values of the result's type that need no work: the plainest, the largest, and an argument as it came."""
    found = []
    plain = _default(returns)
    if plain:
        found.append((plain, f"return `{plain}`"))
    if returns in INTEGERS:
        found.append((f"{returns}::MAX", f"return the largest `{returns}`"))
    if returns == "bool":
        found.append(("true", "return `true`"))
    squeeze = lambda s: re.sub(r"\s+|&|'\w+", "", s)
    for p in function.parameters:
        if not p.name or p.pattern == "self" or p.type.startswith("&mut"):
            continue
        if re.sub(r"\s+", "", p.type) == re.sub(r"\s+", "", returns):
            found.append((p.name, f"return `{p.name}` unchanged"))
        elif returns.startswith("Vec<") and squeeze(p.type) in (f"[{squeeze(returns)[4:-1]}]", squeeze(returns)):
            found.append((f"{p.name}.to_vec()", f"return a copy of `{p.name}`"))
    return found


def _default(kind: str) -> str:
    kind = kind.strip()
    fixed = {"bool": "false", "String": "String::new()", "&str": '""', "&'static str": '""', "char": "'a'",
             "f32": "0.0", "f64": "0.0"}
    if kind in INTEGERS:
        return "0"
    if kind in fixed:
        return fixed[kind]
    if re.fullmatch(r"Option\s*<.*>", kind):
        return "None"
    if re.fullmatch(r"Vec\s*<.*>", kind):
        return "Vec::new()"
    array = re.fullmatch(r"\[\s*(\w+)\s*;\s*([0-9]+)\s*\]", kind)
    if array and _default(array.group(1)):
        return f"[{_default(array.group(1))}; {array.group(2)}]"
    if re.fullmatch(r"\((\s*\w+\s*,)+(\s*\w+\s*)?\)", kind):
        parts = [_default(p) for p in kind.strip("()").split(",") if p.strip()]
        if all(parts):
            return "(" + ", ".join(parts) + ("," if len(parts) == 1 else "") + ")"
    return ""


def _short(text: str, limit: int = 60) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"//[^\n]*", "", text)).strip()
    return text if len(text) <= limit else text[:limit - 2].rstrip() + " …"


def mutants_of(source: SourceFile, function: Function, signatures: Dict[str, Function],
               enums: Dict[str, List[str]]) -> List[Mutant]:
    if not function.body:
        return []
    return _Maker(source, function, signatures, enums).make()
