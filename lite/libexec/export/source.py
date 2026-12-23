"""Reads just enough of a Rattle crate to export it: the marked functions, their contracts, and the types they name.

This isn't the compiler's parser, so it can be wrong about what the source means, and no claim may rest on it. What it
reads only becomes a wrapper crate. The compiler decides which function the wrapper calls, and Rattle proves the wrapper:
that it breaks no `requires`, never does what a mark rules out, and meets each contract that a package shows. `export`
stops if any of that fails, also with --unproved. Where one name could mean two things, this refuses to guess.
"""
import os
import re

MARK = "//@ export"

UNSIGNED = {"u8": 8, "u16": 16, "u32": 32, "u64": 64, "usize": 64}
SIGNED = {"i8": 8, "i16": 16, "i32": 32, "i64": 64, "isize": 64}
FLOATS = {"f32": 32, "f64": 64}
NUMBERS = {**UNSIGNED, **SIGNED, **FLOATS}


# What may stand on an exported function, or on a module around one. Another, such as `cfg`, could change what it is.
KNOWN_ATTRIBUTES = {"total", "never_panics", "partial", "unconfined", "inline", "cold", "must_use", "doc", "allow", "warn", "expect",
                    "deny", "deprecated", "track_caller", "dialect", "forbid"}


def first_word(attribute):
    return re.match(r"\w*", attribute.strip()).group()


class ExportError(Exception):
    """What the author has to change. It is printed with no traceback."""


# ---- Tokens ----------------------------------------------------------------------------------------------------------

TOKEN = re.compile(
    r"""(?P<space>\s+)
      | (?P<line>//[^\n]*)
      | (?P<raw>b?r(?P<hashes>\#*)".*?"(?P=hashes))
      | (?P<string>b?"(?:\\.|[^"\\])*")
      | (?P<char>(?:\bb)?'(?:\\(?:x[0-9a-fA-F]{2}|u\{[^}]*\}|.)|[^\\'])')
      | (?P<name>[^\W\d]\w*'*)
      | (?P<number>\d\w*)
      | (?P<life>'\w+)
      | (?P<arrow>->|=>|::)
      | (?P<other>.)""",
    re.X | re.S,
)


class Token:
    __slots__ = ("end", "kind", "start", "text")

    def __init__(self, kind, text, start, end):
        self.kind, self.text, self.start, self.end = kind, text, start, end


def tokens_of(text, where):
    found, at = [], 0
    while at < len(text):
        if text.startswith("/*", at):
            depth, end = 1, at + 2
            while depth:
                step = re.compile(r"/\*|\*/").search(text, end)
                if not step:
                    raise ExportError(f"{where}: a /* comment has no end")
                depth += 1 if step.group() == "/*" else -1
                end = step.end()
            at = end
            continue
        match = TOKEN.match(text, at)
        kind = match.lastgroup if match.lastgroup != "hashes" else "raw"
        if kind == "line":
            if match.group().rstrip() == MARK:
                found.append(Token("mark", MARK, at, match.end()))
            elif re.match(r"//[/!]?\s*@\s*exports?\b", match.group()):
                line = text.count("\n", 0, at) + 1
                raise ExportError(f"{where}:{line}: write the mark as exactly `{MARK}`, on a line of its own")
            elif match.group().startswith("///"):
                found.append(Token("doc", match.group()[3:].rstrip(), at, match.end()))
        elif kind != "space":
            found.append(Token(kind, match.group(), at, match.end()))
        at = match.end()
    return found


# ---- Items -----------------------------------------------------------------------------------------------------------

class Function:
    def __init__(self, name, module, where):
        self.name, self.module, self.where = name, module, where
        self.attributes, self.doc, self.qualifiers, self.public = [], [], [], False
        self.generics, self.params, self.result, self.clauses = [], [], ("tuple", []), []
        self.imports, self.path, self.signature = [], "", ""


class Struct:
    def __init__(self, name, module, where):
        self.name, self.module, self.where = name, module, where
        self.fields, self.problem, self.doc, self.path = [], None, [], ""


class Enum:
    def __init__(self, name, module, where):
        self.name, self.module, self.where = name, module, where
        self.variants, self.problem, self.doc, self.path = [], None, [], ""


CLAUSES = {"requires", "ensures", "spec", "ghost", "total_if", "panics_only_if", "canceled", "always", "where"}
CLOSERS = {"(": ")", "[": "]", "{": "}"}


class Reader:
    """Reads one file's items."""

    def __init__(self, crate, text, module, where):
        self.crate, self.text, self.module, self.where = crate, text, module, where
        self.tokens = tokens_of(text, where)
        self.at = 0
        self.imports = []
        self.handled = set()   # the marks that this found a function for

    # -- small steps
    def line(self, token=None):
        start = token.start if token else (self.tokens[self.at].start if self.at < len(self.tokens) else len(self.text))
        return self.text.count("\n", 0, start) + 1

    def fail(self, message, token=None):
        raise ExportError(f"{self.where}:{self.line(token)}: {message}")

    def peek(self, ahead=0):
        index = self.at + ahead
        return self.tokens[index].text if index < len(self.tokens) else ""

    def kind(self, ahead=0):
        index = self.at + ahead
        return self.tokens[index].kind if index < len(self.tokens) else ""

    def take(self, expected=None):
        if self.at >= len(self.tokens):
            self.fail(f"the file ends where {expected or 'more'} should be")
        token = self.tokens[self.at]
        if expected is not None and token.text != expected:
            self.fail(f"this has `{token.text}` where `{expected}` should be", token)
        self.at += 1
        return token

    def skip_group(self):
        """Skips a bracketed group, and gives the text inside it."""
        first = self.take()
        depth = 1
        while depth:
            token = self.take("a closing bracket" if self.at >= len(self.tokens) else None)
            if token.kind in ("other",):
                if token.text in "([{":
                    depth += 1
                elif token.text in ")]}":
                    depth -= 1
        return self.text[first.end:token.start]

    def skip_item(self):
        """Skips to the end of an item: its `;`, or its `{}`."""
        while self.at < len(self.tokens):
            here = self.peek()
            if here in ("(", "["):
                self.skip_group()
            elif here == "{":
                self.skip_group()
                return
            else:
                self.at += 1
                if here == ";":
                    return

    def skip_generics(self):
        """Skips `<..>`, and gives its parts' first words."""
        self.take("<")
        depth, start = 1, self.tokens[self.at].start if self.at < len(self.tokens) else 0
        while depth:
            token = self.take()
            if token.text == "<":
                depth += 1
            elif token.text == ">":
                depth -= 1
        return [part.strip() for part in self.text[start:token.start].split(",") if part.strip()]

    # -- items
    def items(self, until=None):
        attributes, doc, marked = [], [], None
        while self.at < len(self.tokens) and self.peek() != until:
            kind, text = self.kind(), self.peek()
            if kind == "mark":
                marked = self.take()
                continue
            if kind == "doc":
                doc.append(self.take().text)
                continue
            if text == "#":
                inner = self.peek(1) == "!"
                self.at += 2 if inner else 1
                attribute = self.skip_group().strip()
                if inner:
                    self.crate.inner_attribute(self.module, attribute)
                else:
                    attributes.append(attribute)
                continue
            self.item(attributes, doc, marked)
            attributes, doc, marked = [], [], None
        if marked:
            self.fail(f"`{MARK}` has no function below it", marked)

    def file(self):
        self.items()
        for token in self.tokens:
            if token.kind == "mark" and token.start not in self.handled:
                self.fail(f"this `{MARK}` is inside a macro or a function's body, where `export` can't tell what it marks", token)

    def item(self, attributes, doc, marked):
        first = self.tokens[self.at]
        public = False
        if self.peek() == "pub":
            self.at += 1
            public = True
            if self.peek() == "(":
                self.skip_group()
                public = False
        qualifiers = []
        while self.peek() in ("const", "async", "unsafe", "extern", "asm", "final") or self.kind() == "string":
            # `const NAME: ..` is a constant, and `unsafe impl` and `extern {` are other items.
            if self.peek() == "const" and self.peek(1) not in ("fn", "async", "unsafe", "extern"):
                break
            qualifiers.append(self.take().text)
        word = self.peek()
        if marked and word != "fn":
            self.fail(f"`{MARK}` goes above a `pub fn`, and this is something else", first)
        if word == "fn":
            self.function(attributes, doc, marked, public, qualifiers, first)
        elif word == "mod":
            self.at += 1
            name = self.take().text
            path = (*self.module, name)
            if any(first_word(it) == "path" for it in attributes):
                self.fail("`export` reads only the files where `mod` usually looks, so it can't do a crate with a `#[path]`", first)
            if path in self.crate.modules:
                self.crate.unsure[path] = "there is more than one module of its module's name"
            self.crate.modules[path] = public
            self.crate.doubt(path, attributes)
            if self.peek() == ";":
                self.at += 1
                return
            self.take("{")
            outer, outer_imports = self.module, self.imports
            self.module, self.imports = (*self.module, name), list(self.imports)
            self.items(until="}")
            self.module, self.imports = outer, outer_imports
            self.take("}")
        elif word == "ghost" and self.peek(1) == "{":
            self.at += 1
            self.imports.append(" ".join(self.skip_group().split()))
            if self.peek() == ";":
                self.at += 1
        elif word == "use" and public:
            start = self.take().end
            while self.peek() != ";":
                self.take()
            self.crate.reexport(self.module, self.text[start:self.take().start], attributes)
        elif word == "struct":
            self.struct(attributes, doc)
        elif word == "enum":
            self.enum(attributes, doc)
        elif word in ("impl", "trait"):
            while self.peek() not in ("{", ";", ""):
                self.at += 1
            start = self.at
            if self.peek():
                self.skip_group() if self.peek() == "{" else self.take()
            for token in self.tokens[start:self.at]:
                if token.kind == "mark":
                    self.fail("a method can't be exported. Write a `pub fn` outside the `impl` that calls it", token)
        else:
            self.skip_item()

    def struct(self, attributes, doc):
        token = self.take("struct")
        it = Struct(self.take().text, self.module, f"{self.where}:{self.line(token)}")
        it.doc = doc
        self.crate.types.append(it)
        if self.peek() == "<":
            self.skip_generics()
            it.problem = "it is generic"
        if self.peek() != "{":
            it.problem = it.problem or "only a struct with named fields can cross"
            self.skip_item()
            return
        self.take("{")
        while self.peek() != "}":
            while self.peek() == "#" or self.kind() in ("doc", "mark"):
                self.at += 1
                if self.peek() == "[":
                    self.skip_group()
            if self.peek() == "ghost":
                it.problem = it.problem or "it has a ghost field, whose rule another language can't keep"
                self.at += 2
                self.take(":")
                self.skip_group()
            else:
                public = self.peek() == "pub" and self.peek(1) != "("
                if self.peek() == "pub":
                    self.at += 1
                    if self.peek() == "(":
                        self.skip_group()
                name = self.take().text
                if not public:
                    it.problem = it.problem or f"its field `{name}` is private"
                self.take(":")
                it.fields.append((name, self.type()))
            if self.peek() == ",":
                self.at += 1
        self.take("}")

    def enum(self, attributes, doc):
        token = self.take("enum")
        it = Enum(self.take().text, self.module, f"{self.where}:{self.line(token)}")
        it.doc = doc
        self.crate.types.append(it)
        if self.peek() == "<":
            self.skip_generics()
            it.problem = "it is generic"
        while self.peek() not in ("{", ""):
            self.at += 1
        self.take("{")
        while self.peek() != "}":
            while self.peek() == "#" or self.kind() in ("doc", "mark"):
                self.at += 1
                if self.peek() == "[":
                    self.skip_group()
            name = self.take().text
            it.variants.append(name)
            if self.peek() in ("(", "{"):
                self.skip_group()
                it.problem = it.problem or f"its variant `{name}` holds a value, and only plain variants can cross"
            while self.peek() not in (",", "}"):
                self.take()
            if self.peek() == ",":
                self.at += 1
        self.take("}")
        if not it.variants:
            it.problem = it.problem or "it has no variant"

    def function(self, attributes, doc, marked, public, qualifiers, first):
        self.take("fn")
        name = self.take()
        it = Function(name.text, self.module, f"{self.where}:{self.line(name)}")
        it.attributes, it.doc, it.public, it.qualifiers = attributes, doc, public, qualifiers
        it.imports = self.imports
        self.crate.names.append((*self.module, it.name))
        if marked:
            self.handled.add(marked.start)
        if not marked:
            # Nothing else of it matters, and it may be more than this reader understands.
            if public:
                self.crate.other_functions.append(it)
            self.skip_function()
            return
        self.crate.functions.append(it)
        if self.peek() == "<":
            it.generics = [part for part in self.skip_generics() if not part.startswith("'")]
        self.take("(")
        while self.peek() != ")":
            if self.peek() == "mut":
                self.at += 1
            if self.peek() in ("&", "self") or self.peek(1) != ":":
                self.fail("an exported function's parameters have to be plain names with types", self.tokens[self.at])
            param = self.take().text
            self.take(":")
            it.params.append((param, self.type()))
            if self.peek() == ",":
                self.at += 1
        self.take(")")
        if self.peek() == "->":
            self.at += 1
            it.result = self.type()
        it.signature = " ".join(self.text[first.start:self.tokens[self.at - 1].end].split())
        while self.peek() != "{":
            word = self.take()
            if word.text == "where":
                while self.peek() != "{" and self.peek() not in CLAUSES:
                    self.take()
                continue
            if word.text not in CLAUSES:
                self.fail(f"`{word.text}` isn't a clause that `export` knows", word)
            label = [word.text]
            while self.peek() != "{":
                label.append(self.take().text)
            it.clauses.append((label[0], " ".join(label[1:]), self.clause()))
        self.skip_group()

    def skip_function(self):
        while self.peek() != "{":
            if self.peek() in CLAUSES - {"where"}:
                while self.peek() not in ("{", ""):
                    self.at += 1
                self.clause()
            elif self.peek() in ("(", "["):
                self.skip_group()
            elif self.peek() == ";":
                self.at += 1
                return
            else:
                self.take()
        self.skip_group()

    def clause(self):
        """Reads a clause's `{ .. }`, which is AnTT: only braces and strings matter."""
        start = self.take("{").end
        depth, at = 1, start
        for match in re.compile(r'"(?:\\.|[^"\\])*"|[{}]').finditer(self.text, start):
            depth += {"{": 1, "}": -1}.get(match.group(), 0)
            if depth == 0:
                at = match.start()
                break
        else:
            self.fail("this clause has no closing brace")
        while self.at < len(self.tokens) and self.tokens[self.at].start <= at:
            self.at += 1
        return self.text[start:at].strip()

    # -- types, as tuples: ("ref", is_mut, T), ("slice", T), ("path", NAME, [T..]), ("tuple", [T..]), ("other", TEXT)
    def type(self):
        start = self.at
        text = self.peek()
        if text == "&":
            self.at += 1
            if self.kind() == "life":
                self.at += 1
            is_mut = self.peek() == "mut"
            self.at += is_mut
            return ("ref", is_mut, self.type())
        if text == "(":
            self.at += 1
            parts, comma = [], False
            while self.peek() != ")":
                parts.append(self.type())
                comma = self.peek() == ","
                self.at += comma
            self.take(")")
            return parts[0] if len(parts) == 1 and not comma else ("tuple", parts)
        if text == "[":
            inner = self.skip_group()
            if ";" in inner:
                return ("other", f"[{inner}]")
            self.at = start + 1
            item = self.type()
            self.take("]")
            return ("slice", item)
        if self.kind() == "name" and text not in ("impl", "dyn", "fn", "unsafe", "extern", "for"):
            name = self.take().text
            while self.peek() == "::":
                self.at += 1
                name = self.take().text
            args = []
            if self.peek() == "<":
                self.at += 1
                while self.peek() != ">":
                    if self.kind() == "life":
                        self.at += 1
                    else:
                        args.append(self.type())
                    self.at += self.peek() == ","
                self.take(">")
            return ("path", name, args)
        while self.peek() not in (",", ")", "{", "}", ""):
            self.skip_group() if self.peek() in ("(", "[") else self.take()
        return ("other", self.text[self.tokens[start].start:self.tokens[max(start, self.at - 1)].end])


# ---- A crate ---------------------------------------------------------------------------------------------------------

class Crate:
    def __init__(self, name, folder):
        self.name = name
        self.modules, self.reexports = {(): True}, []
        self.names = []    # every function's path, also a private one's
        self.unsure = {}   # why a module's items may not be what they seem
        self.functions, self.other_functions, self.types = [], [], []
        self.is_total = self.never_panics = self.in_dialect = False
        for file in source_files(folder):
            path = os.path.relpath(file, os.path.join(folder, "src"))
            parts = tuple(re.sub(r"\.(rt|rs)$", "", path).split(os.sep))
            module = parts[:-1] if parts[-1] in ("lib", "mod") else parts
            Reader(self, read_text(file), module, f"src/{path}").file()

    def doubt(self, module, attributes):
        for attribute in attributes:
            if first_word(attribute) not in KNOWN_ATTRIBUTES:
                self.unsure[module] = f"its module has the attribute `{attribute}`"

    def inner_attribute(self, module, text):
        self.doubt(module, [text])
        if module == ():
            self.is_total |= text == "total"
            self.never_panics |= text == "never_panics"
            self.in_dialect |= "".join(text.split()) == "dialect(Rust)"

    def reexport(self, module, text, attributes):
        """Records what a `pub use` at the root brings there, as PATH -> NAME, with None for a glob."""
        if module != () or any(first_word(it) not in KNOWN_ATTRIBUTES for it in attributes):
            return

        def walk(prefix, tree):
            tree = tree.strip()
            brace = tree.find("{")
            if brace >= 0:
                start = [*prefix, *(part.strip() for part in tree[:brace].split("::") if part.strip())]
                depth, part = 0, ""
                for char in tree[brace + 1:tree.rindex("}")] + ",":
                    depth += {"{": 1, "}": -1}.get(char, 0)
                    if char == "," and depth == 0:
                        if part.strip():
                            walk(start, part)
                        part = ""
                    else:
                        part += char
                return
            path, _, alias = tree.partition(" as ")
            parts = tuple(p for p in [*prefix, *(x.strip() for x in path.split("::"))] if p not in ("self", "crate"))
            if parts and parts[-1] == "*":
                self.reexports.append((parts[:-1], None))
            elif parts:
                self.reexports.append((parts, alias.strip() or parts[-1]))
        walk([], text)

    def path_of(self, item):
        """The path by which another crate reaches an item, or None. A glob doesn't count, as another item can hide what it brings."""
        chain = [item.module[:end] for end in range(1, len(item.module) + 1)]
        if all(self.modules.get(module) for module in chain):
            return "::".join((*item.module, item.name))
        if all(module in self.modules for module in chain):
            for path, name in self.reexports:
                if path == (*item.module, item.name):
                    return name
        return None

    def comes_by_glob(self, item):
        return any(name is None and path == item.module for path, name in self.reexports)

    def doubts_about(self, item):
        """Why a function's text may not be what the compiler takes for it, or None."""
        for attribute in item.attributes:
            if first_word(attribute) not in KNOWN_ATTRIBUTES:
                return f"it has the attribute `{attribute}`, with which it may be another function, or none, in the library"
        for end in range(len(item.module) + 1):
            if item.module[:end] in self.unsure:
                return f"{self.unsure[item.module[:end]]}, so it may be another function, or none, in the library"
        path = (*item.module, item.name)
        at_root = [target for target, name in self.reexports if name == item.name]
        if self.names.count(path) > 1 or (path in at_root and (((item.name,) in self.names) or len(at_root) > 1)):
            return f"there is more than one function `{item.name}`, and only the compiler knows which of them the library has"
        return None

    def type_named(self, name, near):
        same = [it for it in self.types if it.name == name]
        close = [it for it in same if it.module == near.module]
        return (close or same or [None])[0] if len(close or same) <= 1 else "ambiguous"


def source_files(folder):
    found = []
    for base, _, names in os.walk(os.path.join(folder, "src"), followlinks=True):
        found += [os.path.join(base, name) for name in names if name.endswith((".rt", ".rs"))]
    return sorted(found)


def read_text(path):
    with open(path, encoding="utf-8") as file:
        return file.read()


def foreign_words(folder):
    """What a crate has that `export` can't vouch for: foreign functions, and exports of its own."""
    has_allocator = False
    for file in source_files(folder):
        tokens = tokens_of(read_text(file), file)
        for index, token in enumerate(tokens):
            after = [it.text for it in tokens[index + 1:index + 3]]
            if token.kind != "name":
                continue
            where = f"{os.path.relpath(file, folder)}:{read_text(file).count(chr(10), 0, token.start) + 1}"
            if token.text == "include" and after[:1] == ["!"]:
                raise ExportError(f"{where}: `export` can't see what `include!` brings, so it can't do this crate")
            if token.text in ("no_mangle", "export_name"):
                raise ExportError(f"{where}: `{token.text}` puts a function in the library that `export` can't check. Take it "
                                  f"off, and put `{MARK}` above an ordinary `pub fn`")
            if token.text == "extern" and after and (after[0] == "{" or (after[0].startswith('"') and after[1:] == ["{"])):
                raise ExportError(f"{where}: this crate calls foreign code, whose contract no proof covers, so it can't be exported")
            has_allocator |= token.text == "global_allocator"
    return has_allocator
