# SPDX-License-Identifier: Apache-2.0
"""Reads Rattle source: its tokens, its functions, and what is contract or ghost text and what is code.

The token rules are those of upstream's lexer, and `antt_end` is a translation of the way that it finds the end of a
clause (https://github.com/anthropics/rattle, rattle/compiler/syntax/src: scan.rt, raw.rt, token.rt and antt_text.rt;
Copyright 2026 Anthropic PBC, Apache-2.0). They are written again here since upstream has no command that prints
tokens or a syntax tree. `doubt` and `report` use this file. It never changes a file.
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


class SourceError(Exception):
    """Text that this reader can't follow. The caller has to say so, and not guess."""


@dataclass
class Token:
    kind: str  # name, lifetime, number, quoted, punct, antt or unknown
    text: str
    start: int
    end: int


KEYWORDS = set("""_ as break continue else ensures false fn if let loop mut pub requires return true use while Self
async await const crate dyn enum extern final for ghost impl in match mod move ref self static struct super trait
type unsafe where""".split())
PUNCTUATION = ["<<=", ">>=", "..=", "<<", ">>", "<=", ">=", "==", "!=", "&&", "||", "::", "->", "=>", "..", "+=", "-=",
               "*=", "/=", "%=", "&=", "|=", "^="] + list("+-*/%&|^<>=!()[]{},:;.?#@$")
CLAUSE_WORDS = {"always", "canceled", "panics_only_if", "spec", "total_if"}
OPENERS, CLOSERS = {"(": ")", "[": "]", "{": "}"}, {")", "]", "}"}

_WORD = re.compile(r"[A-Za-z0-9_]+")
_NUMBER = re.compile(r"[0-9][0-9_]*(?:\.(?![.A-Za-z0-9_])|(?:\.[0-9][0-9_]*)?(?:[eE][+-])?[A-Za-z0-9_]*)")
_RAW = re.compile(r'(?:b|c)?r(#*)"')
_ANTT_LITERAL = re.compile(r"b'(?:[ -&(-\[\]-~]|\\[\\\"'nrt0])'(?=[ \n(){}.;,@\"\u00ab\u00bb\u2983\u2984])")


def antt_end(text: str, start: int) -> int:
    """Where the `{ .. }` of AnTT text that starts at `start` ends, by AnTT's rules for comments and strings."""
    mode, comments, depth, i, n = "gap", 0, 1, start + 1, len(text)
    while i < n:
        c, two = text[i], text[i:i + 2]
        if mode in ("gap", "word"):
            if c == "{" and two != "{-":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
            literal = _ANTT_LITERAL.match(text, i) if mode == "gap" else None
            if mode == "gap" and two == "--":
                mode = "line"
            elif literal:
                mode, i = "word", literal.end() - 1
            elif two == "{-":
                mode, comments, i = "block", 1, i + 1
            elif c == '"':
                mode = "string"
            elif c == "\u00ab":
                mode = "escaped"
            else:
                mode = "gap" if c in " \n(){}.;,@\u2983\u2984" else "word"
        elif mode == "block":
            if two == "{-":
                comments, i = comments + 1, i + 1
            elif two == "-}":
                comments, i = comments - 1, i + 1
                if comments == 0:
                    mode = "gap"
        elif c == "\n":
            mode = "gap"
        elif mode == "string" and c == '"' or mode == "escaped" and c == "\u00bb":
            mode = "gap"
        elif mode == "string" and c == "\\" and text[i + 1:i + 2] != "\n":
            i += 1
        i += 1
    raise SourceError("a clause's { is never closed")


def _block_comment_end(text: str, start: int) -> int:
    depth, i = 1, start + 2
    while i < len(text):
        two = text[i:i + 2]
        if two in ("/*", "*/"):
            depth, i = depth + (1 if two == "/*" else -1), i + 2
            if depth == 0:
                return i
        else:
            i += 1
    raise SourceError("a comment is never closed")


def _quoted_end(text: str, quote: int) -> int:
    i = quote + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == text[quote]:
            return i + 1
        else:
            i += 1
    raise SourceError("a quotation is never closed")


def _opens_antt(tokens: List[Token]) -> bool:
    """Whether the next `{` starts AnTT text: a clause, a ghost item, or a `prove!`."""
    words = [t.text for t in tokens[-6:]]
    if words[-2:] == ["prove", "!"] or words[-1:] == ["ghost"]:
        return True
    if len(words) >= 3 and words[-3] == "ghost" and words[-1] in (":", "="):
        return True                                             # ghost NAME: { .. }   and   ghost NAME = { .. }
    if len(tokens) >= 5 and words[-1] == "=" and tokens[-2].kind == "antt" and words[-3] == ":" and words[-5] == "ghost":
        return True                                             # ghost NAME: { .. } = { .. }
    if len(tokens) >= 2 and words[-2] == "for" and tokens[-1].kind == "quoted":
        return True
    at = len(tokens) - 1
    if at >= 1 and tokens[at].kind == "name" and tokens[at].text not in KEYWORDS and (
            tokens[at - 1].text in ("requires", "ensures", "*") or tokens[at - 1].text in CLAUSE_WORDS):
        at -= 1
    if at >= 1 and tokens[at].text == "*":
        at -= 1
    if at < 0:
        return False
    word = tokens[at].text
    if word in ("requires", "ensures"):
        return True
    if word not in CLAUSE_WORDS or at == 0:
        return False
    # These words are plain names elsewhere. A clause follows a signature or another clause, never an operator.
    before = tokens[at - 1]
    return before.kind == "antt" or before.text in (")", "]", ">", "!") or (
        before.kind == "name" and (before.text not in KEYWORDS or before.text == "Self"))


def lex(text: str, is_rs: bool = False) -> List[Token]:
    """The tokens, without space and comments. A clause's or a ghost item's `{ .. }` is one token, of kind `antt`."""
    tokens: List[Token] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in " \t\r\n\f":
            i += 1
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        if text.startswith("/*", i):
            i = _block_comment_end(text, i)
            continue
        raw = _RAW.match(text, i)
        if raw:
            closer = '"' + raw.group(1)
            end = text.find(closer, raw.end())
            if end < 0:
                raise SourceError("a raw string is never closed")
            kind, end = "quoted", end + len(closer)
        elif c == '"' or (c in "bc" and text[i + 1:i + 2] == '"'):
            kind, end = "quoted", _quoted_end(text, i if c == '"' else i + 1)
        elif c == "'" or (c == "b" and text[i + 1:i + 2] == "'"):
            quote = i if c == "'" else i + 1
            if text[quote + 1:quote + 2] == "\\" or text[quote + 2:quote + 3] == "'":
                kind, end = "quoted", _quoted_end(text, quote)
            elif c == "'" and _WORD.match(text, i + 1):
                kind, end = "lifetime", _WORD.match(text, i + 1).end()
            elif c == "b":
                kind, end = "name", _WORD.match(text, i).end()
            else:
                raise SourceError("a stray quotation mark")
        elif c.isdigit() and c.isascii():
            kind, end = "number", _NUMBER.match(text, i).end()
            if tokens and tokens[-1].text == "." and len(tokens) > 1:  # the 0 of `pair.0.1` is no float's
                end = re.compile(r"[0-9]+").match(text, i).end()
        elif text.startswith("r#", i) and _WORD.match(text, i + 2):
            kind, end = "name", _WORD.match(text, i + 2).end()
        elif _WORD.match(text, i):
            kind, end = "name", _WORD.match(text, i).end()
        elif c == "{" and not is_rs and _opens_antt(tokens):
            kind, end = "antt", antt_end(text, i)
        else:
            sign = next((p for p in PUNCTUATION if text.startswith(p, i)), None)
            kind, end = ("punct", i + len(sign)) if sign else ("unknown", i + 1)
        tokens.append(Token(kind, text[i:end], i, end))
        i = end
    return tokens


def match_brackets(tokens: List[Token]) -> Dict[int, int]:
    """For each opening bracket's index, its closing one's, and the other way round."""
    pairs: Dict[int, int] = {}
    stack: List[int] = []
    for i, t in enumerate(tokens):
        if t.kind != "punct":
            continue
        if t.text in OPENERS:
            stack.append(i)
        elif t.text in CLOSERS:
            if not stack or OPENERS[tokens[stack[-1]].text] != t.text:
                raise SourceError(f"a '{t.text}' closes nothing")
            pairs[i] = stack.pop()
            pairs[pairs[i]] = i
    if stack:
        raise SourceError(f"a '{tokens[stack[-1]].text}' is never closed")
    return pairs


@dataclass
class Clause:
    word: str              # requires, ensures, total_if, ...
    name: str              # its name, or io, or ""
    text: str              # what stands between the braces, as written
    line: int
    start: int
    end: int
    starred: bool = False

    @property
    def title(self) -> str:
        return self.word + ("*" if self.starred else "") + (f" {self.name}" if self.name else "")


@dataclass
class Parameter:
    pattern: str
    type: str

    @property
    def name(self) -> str:
        found = re.fullmatch(r"(?:mut\s+)?([A-Za-z_][A-Za-z0-9_]*)", self.pattern)
        return found.group(1) if found else ""


@dataclass
class Function:
    file: str
    module: Tuple[str, ...]
    name: str
    line: int
    is_pub: bool
    visibility: str
    attributes: List[str]
    comment: str
    signature: str
    parameters: List[Parameter]
    returns: str
    clauses: List[Clause]
    generics: str
    owner: str             # "" for a free function; else the header of its impl, trait or extern block
    owner_kind: str        # "", impl, trait impl, trait, extern
    body: Optional[Tuple[int, int]]          # the token indices of its { and }
    start: int = 0
    is_test: bool = False
    is_async: bool = False
    inner: List[Tuple[int, int]] = field(default_factory=list)   # token ranges of functions inside its body

    @property
    def path(self) -> str:
        owner = ""
        if self.owner_kind in ("impl", "trait impl"):
            owner = re.sub(r"^impl(\s*<.*?>)?\s*", "", self.owner) + "::"
        elif self.owner_kind == "trait":
            owner = re.sub(r"[^A-Za-z0-9_].*", "", self.owner.split("trait", 1)[-1].strip()) + "::"
        return "::".join(self.module) + ("::" if self.module else "") + owner + self.name

    def has(self, mark: str) -> bool:
        return any(re.fullmatch(mark + r"(\s*\(.*\))?", a, re.S) for a in self.attributes)

    @property
    def promises(self) -> List[Clause]:
        """The clauses that say something of what it does, and not only of its callers."""
        return [c for c in self.clauses if c.word in ("ensures", "always", "canceled", "spec", "panics_only_if")]


@dataclass
class SourceFile:
    path: str
    module: Tuple[str, ...]
    text: str
    tokens: List[Token]
    pairs: Dict[int, int]
    is_rs: bool
    inner_attributes: List[str] = field(default_factory=list)
    functions: List[Function] = field(default_factory=list)
    children: List[Tuple[str, str]] = field(default_factory=list)      # each `mod name;` and its #[path], if any
    invariants: List[Tuple[str, bool, Clause]] = field(default_factory=list)  # the type, whether it is pub, the field
    unit_enums: Dict[str, List[str]] = field(default_factory=dict)
    ghost_imports: Dict[str, str] = field(default_factory=dict)        # a name that clauses see, and its whole path
    macros: List[str] = field(default_factory=list)                    # macros defined, or used where an item can be
    foreign: List[str] = field(default_factory=list)
    dialects: Dict[Tuple[str, ...], str] = field(default_factory=dict)     # what each module says of its own
    modules: List[Tuple[int, bool]] = field(default_factory=list)      # each non-test `mod`: its token, and if pub

    def line(self, position: int) -> int:
        return self.text.count("\n", 0, position) + 1


def read_file(path: str, text: str, module: Tuple[str, ...] = ()) -> SourceFile:
    is_rs = path.endswith(".rs")
    tokens = lex(text, is_rs)
    source = SourceFile(path, module, text, tokens, match_brackets(tokens), is_rs)
    if is_rs:
        source.dialects[tuple(module)] = "Rust"
    _Items(source).read(0, len(tokens), module, "", "", False)
    for t, before in zip(tokens[1:], tokens):
        if t.kind == "antt" and before.text == "ghost":
            source.ghost_imports.update(_imports_of(t.text[1:-1]))
    return source


def _imports_of(text: str) -> Dict[str, str]:
    names = {}
    text = re.sub(r"--[^\n]*", "", text)
    for path, listed in re.findall(r"from\s+(\S+)\s+use\s+(.*?)(?=\bfrom\s|\buse\s+\S+\s+as\s|$)", text, re.S):
        for one in listed.split(","):
            words = one.split()
            if words:
                names[words[2] if len(words) == 3 and words[1] == "as" else words[0]] = f"{path}.{words[0]}"
    return names


class _Items:
    """Walks the items of a file. It knows only as much of the grammar as finding functions takes."""

    def __init__(self, source: SourceFile):
        self.s, self.t, self.pairs = source, source.tokens, source.pairs
        self.module: Tuple[str, ...] = ()

    def text(self, a: int, b: int) -> str:
        return self.s.text[self.t[a].start:self.t[b - 1].end] if b > a else ""

    def word(self, i: int) -> str:
        return self.t[i].text if i < len(self.t) else ""

    def attributes(self, i: int, end: int) -> Tuple[int, List[str]]:
        found = []
        while i < end and self.word(i) == "#":
            j = i + 1
            is_inner = self.word(j) == "!"
            j += is_inner
            if self.word(j) != "[":
                return i, found
            text = self.text(j + 1, self.pairs[j])
            if is_inner:
                if self.module == self.s.module:
                    self.s.inner_attributes.append(text)
                dialect = re.fullmatch(r"dialect\s*\(\s*(\w+)\s*\)", text)
                if dialect:
                    self.s.dialects[self.module] = dialect.group(1)
            else:
                found.append(text)
            i = self.pairs[j] + 1
        return i, found

    def skip_item(self, i: int, end: int) -> int:
        """Past the `;` that ends an item, or past its braces."""
        while i < end:
            word, kind = self.word(i), self.t[i].kind
            if word == ";" and kind == "punct":
                return i + 1
            if kind == "punct" and word in OPENERS:
                i = self.pairs[i] + 1
                if word == "{":
                    return i + (self.word(i) == ";")
                continue
            i += 1
        return end

    def comment_above(self, position: int) -> str:
        lines, found = self.s.text[:position].split("\n")[:-1], []
        while lines and (lines[-1].strip().startswith("///") or lines[-1].strip().startswith("#[")):
            line = lines.pop().strip()
            if line.startswith("///"):
                found.append(line[3:].strip())
        return "\n".join(reversed(found))

    def read(self, i: int, end: int, module, owner: str, owner_kind: str, is_test: bool) -> None:
        while i < end:
            begin, self.module = i, tuple(module)
            i, attributes = self.attributes(i, end)
            if i >= end:
                return
            tested = is_test or any(re.sub(r"\s", "", a) in ("cfg(test)", "test") for a in attributes)
            visibility = ""
            if self.word(i) == "pub":
                j = i + 1
                if self.word(j) == "(" and self.word(j + 1) in ("crate", "super", "self", "in"):
                    j = self.pairs[j] + 1
                visibility, i = self.text(i, j), j
            j = i
            while self.word(j) in ("const", "async", "unsafe", "final", "default", "extern", "safe") and j < end:
                if self.word(j) == "const" and self.word(j + 1) not in ("fn", "async", "unsafe", "extern"):
                    break
                j += 1
                if self.word(j - 1) == "extern" and j < end and self.t[j].kind == "quoted":
                    j += 1
            word = self.word(j)
            if word == "fn":
                i = self.function(begin, i, j, end, attributes, visibility, module, owner, owner_kind, tested)
            elif word == "{" and self.word(i) in ("extern", "unsafe"):
                abi = next((t.text for t in self.t[i:j] if t.kind == "quoted"), '"C"')
                if abi not in ('"Rust"', '"Rattle"'):
                    self.s.foreign.append(f"extern {abi} at {self.s.path}:{self.s.line(self.t[i].start)}")
                self.read(j + 1, self.pairs[j], module, self.text(i, j), "extern", tested)
                i = self.pairs[j] + 1
            elif word == "mod" and self.word(i) == "mod":
                name = self.word(j + 1)
                if not tested:
                    self.s.modules.append((j, bool(visibility)))
                if self.word(j + 2) == "{":
                    self.read(j + 3, self.pairs[j + 2], module + (name,), "", "", tested)
                    i = self.pairs[j + 2] + 1
                else:
                    if not tested:
                        path = next((a for a in attributes if re.match(r"path\s*=", a)), "")
                        self.s.children.append(("::".join(module + (name,)), path))
                    i = j + 3
            elif word == "impl" or word == "trait":
                k = j
                while k < end and not (self.word(k) == "{" and self.t[k].kind == "punct") and self.word(k) != ";":
                    k += 1
                if k >= end or self.word(k) == ";":
                    i = k + 1
                    continue
                header = self.text(j, k)
                kind = "trait" if word == "trait" else "trait impl" if _is_trait_impl(self.t[j:k]) else "impl"
                before = len(self.s.functions)
                self.read(k + 1, self.pairs[k], module, header, kind, tested)
                if kind == "trait" and visibility == "pub":
                    for f in self.s.functions[before:]:
                        f.is_pub = True
                i = self.pairs[k] + 1
            elif word in ("struct", "enum"):
                i = self.type_item(j, end, bool(visibility))
            elif word == "ghost":
                i = self.skip_item(j, end)
            elif j < end and self.t[j].kind == "name" and self.word(j + 1) == "!":
                self.s.macros.append(f"{word}! at {self.s.path}:{self.s.line(self.t[j].start)}")
                i = self.skip_item(j, end)
            else:
                i = self.skip_item(max(i, j), end)
            i = max(i, begin + 1)

    def type_item(self, i: int, end: int, is_pub: bool) -> int:
        name, k = self.word(i + 1), i + 1
        while k < end and self.word(k) not in ("{", ";", "("):
            k += 1
        if self.word(k) == "{":
            last, variants, plain = self.pairs[k], [], True
            j = k + 1
            while j < last:
                if self.t[j].kind == "antt" and self.word(j - 1) == ":" and self.word(j - 3) == "ghost":
                    at = self.t[j]
                    clause = Clause("invariant", self.word(j - 2), at.text[1:-1], self.s.line(at.start), at.start, at.end)
                    self.s.invariants.append((name, is_pub, clause))
                if self.word(i) == "enum":
                    if self.t[j].kind == "name" and self.word(j + 1) in (",", "}"):
                        variants.append(self.word(j))
                    elif self.word(j) != ",":
                        plain = False
                j += 1
            if self.word(i) == "enum" and plain and variants:
                self.s.unit_enums[name] = variants
        return self.skip_item(i, end)

    def function(self, begin, first, i, end, attributes, visibility, module, owner, owner_kind, tested) -> int:
        name, k = self.word(i + 1), i + 2
        generics = ""
        if self.word(k) == "<":
            start, k = k, _angle_end(self.t, k)
            generics = self.text(start, k)
        if self.word(k) != "(":
            raise SourceError(f"the function {name} has no parameter list that this can read")
        parameters = self.parameters(k + 1, self.pairs[k])
        k = self.pairs[k] + 1
        returns = ""
        after = k
        while k < end and self.t[k].kind != "antt" and not (self.t[k].kind == "punct" and self.word(k) in ("{", ";")):
            k = self.pairs[k] + 1 if self.t[k].kind == "punct" and self.word(k) in ("(", "[") else k + 1
        stop = k
        for m in range(after, k):
            if self.word(m) in ("where", "requires", "ensures", "ghost") or (
                    self.word(m) in CLAUSE_WORDS and self.t[k].kind == "antt") or (
                    self.word(m) == "for" and self.t[m + 1].kind == "quoted"):
                stop = m
                break
        if self.word(after) == "->":
            returns = self.text(after + 1, stop)
        clauses = []
        while k < end and not (self.t[k].kind == "punct" and self.word(k) in ("{", ";")):
            if self.t[k].kind == "antt":
                clauses.append(self.clause(k))
            k += 1
        body, after_it = None, k + 1
        if self.word(k) == "{":
            body, after_it = (k, self.pairs[k]), self.pairs[k] + 1
        signature_end = clauses[0].start if clauses else self.t[k].start if k < end else self.t[-1].end
        signature = self.s.text[self.t[first].start:signature_end]
        if clauses:
            signature = self.s.text[self.t[first].start:self.t[stop].start]
        found = Function(
            file=self.s.path, module=tuple(module), name=name, line=self.s.line(self.t[i].start),
            is_pub=visibility == "pub", visibility=visibility, attributes=attributes,
            comment=self.comment_above(self.s.text.rfind("\n", 0, self.t[first].start) + 1) if self.t[first].start else "",
            signature=signature.strip(), parameters=parameters, returns=returns.strip(), clauses=clauses,
            generics=generics, owner=owner, owner_kind=owner_kind, body=body, start=self.t[begin].start, is_test=tested,
            is_async=any(t.text == "async" for t in self.t[first:i]))
        self.s.functions.append(found)
        if body:
            for m in range(body[0] + 1, body[1]):
                if self.word(m) == "fn" and self.t[m].kind == "name" and m + 1 < body[1] and self.t[m + 1].kind == "name":
                    n = m
                    while n < body[1] and not (self.t[n].kind == "punct" and self.word(n) == "{"):
                        n += 1
                    found.inner.append((m, self.pairs.get(n, body[1])))
        return after_it

    def parameters(self, i: int, end: int) -> List[Parameter]:
        found, begin, depth = [], i, 0
        while i <= end:
            word = self.word(i) if i < end else ","
            if i < end and self.t[i].kind == "punct" and word in OPENERS:
                i = self.pairs[i] + 1
                continue
            depth += {"<": 1, ">": -1, ">>": -2, "<<": 2}.get(word, 0)
            if word == "," and (depth == 0 or i == end):
                if i > begin:
                    at, _ = self.attributes(begin, i)
                    colon = next((k for k in range(at, i) if self.word(k) == ":"), None)
                    if colon is None:
                        found.append(Parameter("self", self.text(at, i)))
                    else:
                        found.append(Parameter(self.text(at, colon), self.text(colon + 1, i)))
                begin = i + 1
            i += 1
        return found

    def clause(self, k: int) -> Clause:
        j, name, starred = k - 1, "", False
        if self.word(j) == ":":                                 # ghost limit: { .. }
            return Clause("ghost", self.word(j - 1), self.t[k].text[1:-1], self.s.line(self.t[j - 2].start),
                          self.t[j - 2].start, self.t[k].end)
        if self.word(j) not in ("requires", "ensures", "*") and self.word(j) not in CLAUSE_WORDS:
            name, j = self.word(j), j - 1
        if self.word(j) == "*":
            starred, j = True, j - 1
        return Clause(self.word(j), name, self.t[k].text[1:-1], self.s.line(self.t[j].start), self.t[j].start,
                      self.t[k].end, starred)


def _angle_end(tokens: List[Token], i: int) -> int:
    depth = 0
    while i < len(tokens):
        depth += {"<": 1, ">": -1, ">>": -2, "<<": 2}.get(tokens[i].text, 0) if tokens[i].kind == "punct" else 0
        i += 1
        if depth <= 0:
            return i
    raise SourceError("a '<' is never closed")


def _is_trait_impl(tokens: List[Token]) -> bool:
    i = 1
    if len(tokens) > 1 and tokens[1].text == "<":
        i = _angle_end(tokens, 1)
    depth = 0
    for a, t in enumerate(tokens[i:], i):
        depth += {"<": 1, ">": -1, ">>": -2}.get(t.text, 0)
        if t.text == "where":
            return False
        if t.text == "for" and depth == 0 and tokens[a + 1].text != "<":
            return True
    return False


@dataclass
class Crate:
    root: str
    files: List[SourceFile]
    problems: List[str]

    @property
    def functions(self) -> List[Function]:
        return [f for s in self.files for f in s.functions]

    def crate_mark(self, mark: str) -> bool:
        return bool(self.files) and mark in self.files[0].inner_attributes

    def is_rust_dialect(self, module: Tuple[str, ...]) -> bool:
        """A module has its own dialect, or else that of the one around it."""
        said = {m: d for s in self.files for m, d in s.dialects.items()}
        for size in range(len(module), -1, -1):
            if module[:size] in said:
                return said[module[:size]] == "Rust"
        return False

    def file_of(self, function: Function) -> SourceFile:
        return next(s for s in self.files if s.path == function.file)


def read_crate(folder, root: str) -> Crate:
    """Reads a crate from its root, following each `mod name;` as upstream does. Paths are relative to `folder`."""
    folder_path, files, problems = folder, [], []
    todo = [(root, ())]
    seen = set()
    while todo:
        path, module = todo.pop(0)
        if path in seen:
            continue
        seen.add(path)
        try:
            text = (folder_path / path).read_bytes().decode("utf-8")
            source = read_file(path, text, module)
        except (OSError, UnicodeDecodeError, SourceError, IndexError, KeyError) as error:
            problems.append(f"{path} can't be read here: {error}")
            continue
        files.append(source)
        base = path.rsplit("/", 1)[0]
        source_root = root.rsplit("/", 1)[0]
        for child, attribute in source.children:
            names = child.split("::")
            choices = []
            if attribute:
                quoted = re.search(r'"(.*)"', attribute)
                choices = [f"{base}/{quoted.group(1)}"] if quoted else []
            else:
                stem = f"{source_root}/" + "/".join(names)
                choices = [f"{stem}.rt", f"{stem}.rs", f"{stem}/mod.rs"]
            found = next((c for c in choices if (folder_path / c).is_file()), None)
            if found:
                todo.append((found, tuple(names)))
            else:
                problems.append(f"{path} has `mod {names[-1]};`, and its file wasn't found")
    return Crate(root, files, problems)
