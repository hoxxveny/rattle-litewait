"""Reads what a crate claims (its contracts and the definitions that they rest on), and compares two such lists.

Rattle's checker says whether the claims hold. This only shows people and AI agents which claims those were, and which of
them changed. It is a reader for source that the compiler already accepted, and not a second front end:

- The clause ends where upstream's own scanner ends it (compiler/syntax/src/antt_text.rt), and a module's file is found
  as upstream finds it (compiler/driver/src/modules.rt).
- What macros write comes from upstream's `rattle expand`, which exists so that people can read such contracts.
- It compares text. It can't tell whether a changed contract means the same, so it reports every change of an old one, and of
  each type, constant, import and definition that it may rest on.
- For a library there is also `stated`: a hash of what upstream's `contracts` step wrote, the compiler's own statement of the
  crate's contracts. It stays the same when only bodies and comments change, so it shows a change that the text doesn't.
"""

import os
import re

from rattle_project import crate_name, local_crates, root_file, settings

PROMISES = ("ensures", "ensures*", "always", "canceled", "panics_only_if", "total_if", "spec")
CLAUSE = re.compile(r"(requires|ensures|always|canceled|panics_only_if|total_if|spec|ghost)\b(\s*\*)?\s*((?:r#)?\w+)?\s*:?\s*(?=\{)")
CLAUSE_WORDS = {"requires", "ensures", "always", "canceled", "panics_only_if", "total_if", "spec", "ghost"}
WORD = re.compile(r"(?:r#)?[^\W\d]\w*")
MARKS = ("total", "never_panics", "partial", "unconfined")
WEAKENING_MARKS = ("partial", "unconfined")


# ---- Reading text ------------------------------------------------------------------------------------------------

def antt_end(text, start):
    """The index after the `}` that closes the `{` at `start`, by antt's rules for comments and strings."""
    at, depth, gap = start, 0, True
    while at < len(text):
        it = text[at]
        if gap and text.startswith("--", at):
            end = text.find("\n", at)
            at = len(text) if end < 0 else end
            continue
        if text.startswith("{-", at):
            at = _nested(text, at, "{-", "-}")
            continue
        if it == '"':
            at = _string(text, at)
            gap = True
            continue
        if it == "«":
            end = text.find("»", at)
            at = len(text) if end < 0 else end + 1
            continue
        if it == "{":
            depth += 1
        elif it == "}":
            depth -= 1
            if depth == 0:
                return at + 1
        gap = it.isspace() or it in "(){},;⦃⦄@"
        at += 1
    return len(text)


def _nested(text, at, opening, closing):
    depth = 0
    while at < len(text):
        if text.startswith(opening, at):
            depth += 1
            at += 2
        elif text.startswith(closing, at):
            depth -= 1
            at += 2
            if depth == 0:
                return at
        else:
            at += 1
    return at


def _string(text, at):
    at += 1
    while at < len(text) and text[at] != '"':
        at += 2 if text[at] == "\\" else 1
    return at + 1


def skip_trivia(text, at):
    """The index of the next token: past spaces and comments."""
    while at < len(text):
        if text[at].isspace():
            at += 1
        elif text.startswith("//", at):
            end = text.find("\n", at)
            at = len(text) if end < 0 else end
        elif text.startswith("/*", at):
            at = _nested(text, at, "/*", "*/")
        else:
            break
    return at


def skip_token(text, at):
    """The index after one token of Rattle, which isn't a comment."""
    raw = re.compile(r'(?:b|c)?r(#*)"').match(text, at)
    if raw:
        end = text.find('"' + raw.group(1), raw.end())
        return len(text) if end < 0 else end + 1 + len(raw.group(1))
    if text[at] == '"' or (text[at] in "bc" and text[at + 1:at + 2] == '"'):
        return _string(text, text.index('"', at))
    if text.startswith("b'", at):
        at += 1
    if text[at] == "'":
        if text[at + 1:at + 2] == "\\":
            end = text.find("'", at + 3)
            return len(text) if end < 0 else end + 1
        return at + 3 if text[at + 2:at + 3] == "'" else at + 1
    word = WORD.match(text, at)
    if word:
        return word.end()
    number = re.compile(r"\d\w*").match(text, at)
    return number.end() if number else at + 1


def skip_group(text, at):
    """The index after the bracket that closes the one at `at`. Clauses in it are antt, and are skipped as such."""
    depth = 0
    while at < len(text):
        at = skip_trivia(text, at)
        if at >= len(text):
            break
        if text[at] in "([{":
            depth += 1
        elif text[at] in ")]}":
            depth -= 1
            if depth <= 0:
                return at + 1
        clause = _clause_at(text, at)
        at = antt_end(text, clause.end()) if clause else skip_token(text, at)
    return len(text)


def _clause_at(text, at):
    word = WORD.match(text, at)
    if not word:
        return None
    if word.group() == "prove" or word.group() == "ghost":
        return re.compile(r"(?:prove\s*!|ghost\s*(?:\w+\s*:)?)\s*(?=\{)").match(text, at)
    return CLAUSE.match(text, at) if word.group() in CLAUSE_WORDS else None


def plain(text):
    """The text without its comments. Two texts that have the same plain form say the same.

    Antt reads columns, so only a text of one line gets single spaces. One of several lines keeps its indents.
    """
    text, _, values = text.partition(" -- where ")   # the values of a macro's arguments count
    kept, at, gap = [], 0, True
    while at < len(text):
        if text[at] == '"':
            end = _string(text, at)
            kept.append(text[at:end])
            at, gap = end, False
        elif gap and text.startswith("--", at):
            end = text.find("\n", at)
            at = len(text) if end < 0 else end
        elif text.startswith("{-", at):
            at = _nested(text, at, "{-", "-}")
            kept.append(" ")
        else:
            gap = text[at].isspace() or text[at] in "(){},;⦃⦄@"
            kept.append(text[at])
            at += 1
    return _joined("".join(kept)) + (" where " + values if values else "")


def _joined(text):
    lines = [it.rstrip() for it in text.strip().split("\n") if it.strip()]
    if len(lines) <= 1:
        return " ".join(text.split())
    margin = min(len(it) - len(it.lstrip()) for it in lines[1:])
    return "\n".join(lines[:1] + [it[margin:] for it in lines[1:]])


def plain_code(text):
    """The same for Rattle's own syntax."""
    kept, at = [], 0
    while True:
        at = skip_trivia(text, at)
        if at >= len(text):
            return " ".join(kept)
        end = skip_token(text, at)
        kept.append(text[at:end])
        at = end


# ---- Reading a crate ---------------------------------------------------------------------------------------------

class Claims:
    """What one or more crates claim. `as_json` is what is kept from one verified run for the next."""

    def __init__(self):
        self.functions = {}     # "crate::path" to a function's contract
        self.invariants = {}    # "crate::Type.name" to the text of an invariant or of a ghost member
        self.definitions = {}   # what the texts above rest on: specs/, imports, constants, macros
        self.settings = {}      # "crate: axiom NAME" and so on
        self.foreign = {}       # like `functions`: declared in an `extern` block, so that nothing here proves them
        self.stated = {}        # a library crate to the compiler's name and a hash of its contracts
        self.dialect = []       # files in the Rust dialect
        self.problems = []      # what this couldn't read, so that nobody takes the list for a whole one

    def as_json(self):
        return {name: getattr(self, name)
                for name in ("functions", "invariants", "definitions", "settings", "foreign", "stated", "dialect", "problems")}

    @staticmethod
    def from_json(value):
        claims = Claims()
        for name in claims.as_json():
            if isinstance(value.get(name), type(getattr(claims, name))):
                setattr(claims, name, value[name])
        return claims

    def promising(self):
        """The functions whose contract says more than that they are safe."""
        return {name: it for name, it in self.functions.items() if promises(it)}


def promises(function):
    return [it for it in function["clauses"] if it["kind"] in PROMISES] or \
        [it for it in function["marks"] if it in ("total", "never_panics")]


def _is_built(attributes):
    """Whether an item with these attributes is in a build for this machine: True, False, or None if this can't tell."""
    result = True
    for it in attributes:
        if it == "test":
            return False
        match = re.fullmatch(r"cfg\s*\((.*)\)", it, re.S)
        if match:
            value = _condition(match.group(1).strip().rstrip(","))
            if value is False:
                return False
            result = result if value else None
    return result


def _condition(text):
    simple = {"test": False, "unix": True, "windows": False, 'target_os="linux"': True, 'target_arch="x86_64"': True,
              'target_pointer_width="64"': True, 'target_endian="little"': True, 'target_family="unix"': True}
    bare = re.sub(r"\s", "", text)
    if bare in simple:
        return simple[bare]
    if re.fullmatch(r'target_(os|arch|pointer_width|endian|family)="\w+"', bare):
        return False
    match = re.fullmatch(r"(not|all|any)\((.*)\)", bare)
    if not match:
        return None
    parts, depth, start, inner = [], 0, 0, match.group(2)
    for at, it in enumerate(inner + ","):
        depth += (it == "(") - (it == ")")
        if it == "," and depth == 0:
            parts.append(inner[start:at])
            start = at + 1
    values = [_condition(it) for it in parts if it]
    if match.group(1) == "not":
        return None if values[:1] in ([None], []) else not values[0]
    wanted = match.group(1) == "any"
    return wanted if wanted in values else None if None in values else not wanted


def _add(table, name, value):
    """Two impls may have one name, so the second gets a number."""
    key, count = name, 1
    while key in table:
        if table[key] == value:
            return
        count += 1
        key = "%s #%d" % (name, count)
    table[key] = value


class _File:
    """Reads the items of one file."""

    def __init__(self, claims, crate, project, path, text, from_macros=False, conditions=()):
        self.conditions = list(conditions)   # each `cfg` around it that this can't decide
        self.claims, self.crate, self.text = claims, crate, text
        self.file = os.path.relpath(path, project)
        self.modules = []   # the names of the modules that have files of their own
        self.marks = []     # the crate's marks, if this is its root
        self.from_macros = from_macros

    def items(self, at, end, path, foreign=False):
        text, attributes, start = self.text, [], None
        while True:
            at = skip_trivia(text, at)
            if at >= end or text[at] == "}":
                return
            if start is None:
                start = at
            if text[at] == "#":
                inner = text.startswith("#!", at)
                bracket = text.find("[", at)
                close = skip_group(text, bracket)
                attribute = " ".join(text[bracket + 1:close - 1].split())
                at = close
                if inner:
                    self.inner_attribute(attribute, path)
                else:
                    attributes.append(attribute)
                    start = None
                continue
            word = WORD.match(text, at)
            if not word:
                at = skip_group(text, at) if text[at] in "([{" else skip_token(text, at)
                if text[at - 1:at] in (";", "}"):
                    attributes, start = [], None
                continue
            name = word.group()
            after = skip_trivia(text, word.end())
            built = _is_built(attributes)
            is_absent = built is False
            unsure = [it for it in attributes if it.startswith("cfg")] if built is None else []
            if name == "fn" and WORD.match(text, after):
                at = self.function(start, after, path, attributes, is_absent, foreign, unsure)
            elif name in ("mod", "trait") and WORD.match(text, after):
                inner_name = WORD.match(text, after)
                brace = self.find(inner_name.end(), "{;")
                if name == "mod" and text[brace:brace + 1] == ";":
                    if not is_absent:
                        self.modules.append((path + [inner_name.group()], attributes, self.conditions + unsure))
                    at = brace + 1
                else:
                    close = skip_group(text, brace)
                    if not is_absent:
                        self.within(unsure, brace + 1, close - 1, path + [inner_name.group()])
                    at = close
            elif name in ("impl", "extern") and text[after:after + 1] != "fn" and self.has_block(name, after):
                brace = self.find(after, "{")
                header = _tidy(plain_code(text[at:brace]))
                close = skip_group(text, brace)
                if not is_absent:
                    self.within(unsure, brace + 1, close - 1, path + ([] if name == "extern" else [header]), name == "extern")
                at = close
            elif name in ("struct", "enum") and WORD.match(text, after):
                at = self.type(at, after, path, is_absent)
            elif name == "type" and WORD.match(text, after):
                close = self.find(after, ";") + 1
                if not is_absent:
                    self.definition("type " + "::".join(path + [WORD.match(text, after).group()]), plain_code(text[at:close]))
                at = close
            elif name == "use":
                close = self.find(after, ";") + 1
                if not is_absent:
                    for local, whole in _uses(text[after:close - 1]):
                        self.definition("use in %s: %s" % ("::".join([self.file] + path), local), whole)
                at = close
            elif name in ("const", "static") and WORD.match(text, after) \
                    and WORD.match(text, after).group() not in ("fn", "unsafe", "async", "extern"):
                close = self.find(after, ";") + 1
                if not is_absent:
                    self.definition("constant " + "::".join(path + [WORD.match(text, after).group()]),
                                    plain_code(text[at:close]))
                at = close
            elif name == "ghost":
                at = self.ghost(at, path)
            elif name == "macro_rules" and text[after:after + 1] == "!":
                named = WORD.match(text, skip_trivia(text, after + 1))
                body = skip_trivia(text, named.end() if named else after + 1)
                close = skip_group(text, body)
                if named and re.search(r"\b(requires|ensures|ghost)\b|#!?\[(total|never_panics|partial|unconfined)", text[body:close]):
                    self.definition("macro " + named.group(), plain_code(text[at:close]))
                at = close
            else:
                at = word.end()
                continue
            attributes, start = [], None

    def within(self, unsure, at, end, path, foreign=False):
        before = self.conditions
        self.conditions = before + unsure
        self.items(at, end, path, foreign)
        self.conditions = before

    def has_block(self, name, after):
        """`extern "C" fn` is a function, and `extern "C" {` is a block."""
        if name == "impl":
            return True
        at = after
        if self.text[at:at + 1] == '"':
            at = skip_trivia(self.text, _string(self.text, at))
        return self.text[at:at + 1] == "{"

    def find(self, at, wanted):
        """The index of the next of these characters that is in no bracket."""
        text = self.text
        while True:
            at = skip_trivia(text, at)
            if at >= len(text) or text[at] in wanted:
                return at
            at = skip_group(text, at) if text[at] in "([{" else skip_token(text, at)

    def inner_attribute(self, attribute, path):
        name = attribute.partition("(")[0].strip()
        if name == "dialect" and "Rust" in attribute:
            self.claims.dialect.append(self.file)
        if name in ("total", "never_panics", "targets"):
            self.marks.append(attribute)
            self.claims.settings["%s: #![%s]" % ("::".join([self.crate] + path), attribute)] = "mark"

    def definition(self, name, text):
        _add(self.claims.definitions, "%s, %s" % (self.crate, name), text)

    def function(self, start, name_at, path, attributes, is_absent, foreign=False, unsure=()):
        text = self.text
        name = WORD.match(text, name_at).group()
        at, clauses, signature_end = name_at + len(name), [], None
        while True:
            at = skip_trivia(text, at)
            if at >= len(text) or text[at] in ";{":
                break
            clause = CLAUSE.match(text, at)
            if clause:
                signature_end = signature_end or at
                close = antt_end(text, clause.end())
                kind = clause.group(1) + ("*" if clause.group(2) else "")
                written = text[clause.end() + 1:close - 1].strip()
                values = re.compile(r"\s*/\*(.*?)\*/", re.S).match(text, close) if self.from_macros else None
                if values:   # `expand` says there what a macro's `$n` stands for
                    written += " -- where" + values.group(1).rstrip()
                clauses.append({"kind": kind, "name": clause.group(3) or "", "text": written})
                at = close
            else:
                at = skip_group(text, at) if text[at] in "([" else skip_token(text, at)
        signature = plain_code(text[start:signature_end or at])
        body = at
        close = skip_group(text, at) if text[at:at + 1] == "{" else at + 1
        if is_absent:
            return close
        marks = [it for it in attributes if it.partition("(")[0].strip() in MARKS]
        full = "::".join([self.crate] + path + [name])
        value = {"file": self.file, "line": text.count("\n", 0, name_at) + 1, "signature": signature,
                 "marks": marks, "clauses": clauses}
        conditions = self.conditions + list(unsure)
        if conditions:
            value["conditions"] = conditions
        if self.from_macros:
            value["written_by_macro"] = True
        _add(self.claims.foreign if foreign else self.claims.functions, full, value)
        if foreign:
            return close
        self.inner_functions(body + 1, close - 1, path + [name])
        return close

    def inner_functions(self, at, end, path):
        """A body may have functions of its own."""
        text = self.text
        while at < end:
            at = skip_trivia(text, at)
            if at >= end:
                return
            clause = _clause_at(text, at)
            word = WORD.match(text, at)
            if clause:
                at = antt_end(text, clause.end())
            elif word and word.group() == "fn" and WORD.match(text, skip_trivia(text, word.end())):
                at = self.function(at, skip_trivia(text, word.end()), path, [], False)
            else:
                at = skip_token(text, at)

    def type(self, at, name_at, path, is_absent):
        text = self.text
        name = WORD.match(text, name_at).group()
        end = self.find(name_at + len(name), "{;")
        close = skip_group(text, end) if text[end:end + 1] == "{" else end + 1
        full = "::".join(path + [name])
        if is_absent:
            return close
        inner = end + 1
        while inner < close - 1:
            inner = skip_trivia(text, inner)
            if inner >= close - 1:
                break
            ghost = re.compile(r"ghost\s+(\w+)\s*:\s*(?=\{)").match(text, inner)
            if ghost:
                stop = antt_end(text, ghost.end())
                _add(self.claims.invariants, "%s::%s.%s" % (self.crate, full, ghost.group(1)),
                     text[ghost.end() + 1:stop - 1].strip())
                inner = stop
            else:
                inner = skip_token(text, inner)
        self.definition("type " + full, plain_code(text[at:close]))
        return close

    def ghost(self, at, path):
        """`ghost { from .. use .. };`, or a ghost member of a trait or an impl."""
        text = self.text
        end = at + len("ghost")
        while end < len(text) and text[end] != ";":
            end = antt_end(text, end) if text[end] == "{" else end + 1
        written = text[at + len("ghost"):end].strip()
        if written.startswith("{"):
            for name, value in _imports(written[1:-1]):
                self.definition("import in %s: %s" % (self.file, name), value)
        else:
            name = re.match(r"\w*", written).group()
            _add(self.claims.invariants, "::".join([self.crate] + path) + "." + name, written)
        return end + 1


def _uses(text):
    """`a::{b, c as d}` as [("b", "a::b"), ("d", "a::c as d")]. A glob's local name is its path."""
    text = " ".join(plain_code(text).split())
    text = re.sub(r"\s*(: :|[{},*])\s*", lambda it: it.group(1).replace(" ", ""), text)

    def read(text, before):
        found, depth, start = [], 0, 0
        for at, it in enumerate(text + ","):
            depth += (it == "{") - (it == "}")
            if it == "," and depth == 0:
                part = text[start:at].strip()
                start = at + 1
                if part.endswith("}") and "{" in part:
                    head, _, rest = part.partition("{")
                    found += read(rest[:-1], before + head)
                elif part:
                    whole = before + part
                    local = whole if part.endswith("*") else part.split(" as ")[-1].split("::")[-1]
                    if local == "self":
                        local = before.rstrip(":").split("::")[-1]
                    found.append((local.strip(), whole))
        return found
    return read(text, "")


def _imports(text):
    """`from M use a, b as c` as [("a", "from M use a"), ("c", "from M use b as c")]."""
    text = plain(text)
    match = re.fullmatch(r"((?:pub )?from .+?) use (.+)", text)
    if not match:
        return [(text, text)]
    return [(it.split(" as ")[-1].strip(), "%s use %s" % (match.group(1), it.strip())) for it in match.group(2).split(",")]


def _antt_definitions(text):
    """The top-level definitions of an AnTT file, as [(name, text)]."""
    text = re.sub(r"[ \t\r]+$", "", text, flags=re.M)
    blocks, at, lines = [], 0, []
    # Comments go first, so that a line in one doesn't look like a definition.
    kept = []
    while at < len(text):
        if text[at] == '"':
            end = _string(text, at)
        elif text.startswith("{-", at):
            end = _nested(text, at, "{-", "-}")
            at = end
            continue
        elif text.startswith("--", at) and (at == 0 or text[at - 1].isspace() or text[at - 1] in "(){},;"):
            end = text.find("\n", at)
            at = len(text) if end < 0 else end
            continue
        else:
            end = at + 1
        kept.append(text[at:end])
        at = end
    for line in "".join(kept).split("\n"):
        if line.strip() and not line[0].isspace() and line[0] not in ")]}":
            if lines:
                blocks.append("\n".join(lines))
            lines = [line]
        elif line.strip():
            lines.append(line)
    if lines:
        blocks.append("\n".join(lines))
    found = {}
    for block in blocks:
        body = block.rstrip()
        if re.match(r"(pub\s+)?(from|use|mod)\s", body):
            body = " ".join(body.split())
            for name, value in _imports(body):
                found.setdefault("import " + name, []).append(value)
            continue
        words = re.sub(r"^((pub|abbrev|unfoldable|instance|pattern|mutual|record|data|axiom)\s+)*", "", body)
        name = re.match(r"[^\s:{(]+", words)
        found.setdefault(name.group() if name else body[:40], []).append(body)
    return [(name, "\n".join(parts)) for name, parts in found.items()]   # a definition has a type and some equations


def _module_file(folder):
    folder = folder.replace("r#", "")
    for path in (folder + ".rt", folder + ".rs", folder + "/mod.rs"):
        if os.path.isfile(path):
            return path
    return None


def _read(path):
    with open(path, encoding="utf-8", errors="replace") as file:
        return file.read()


def _read_crate(claims, project, folder, crate, expanded):
    root = os.path.join(folder, root_file(folder) or "src/lib.rt")
    top = os.path.dirname(root)
    left, seen = [(root, [], [])], set()   # a file, its module's path, and the conditions that it is under
    while left:
        path, names, conditions = left.pop(0)
        if path in seen:
            continue
        seen.add(path)
        text = _read(path)
        if path.endswith(".rs"):
            claims.dialect.append(os.path.relpath(path, project))
        file = _File(claims, crate, project, path, text, conditions=conditions)
        file.items(0, len(text), names)
        for inner, attributes, conditions in file.modules:
            other = next((re.match(r'path\s*=\s*"(.*)"', it) for it in attributes if it.startswith("path")), None)
            found = os.path.join(os.path.dirname(path), other.group(1)) if other else _module_file(os.path.join(top, *inner))
            if found and os.path.isfile(found):
                left.append((found, inner, conditions))
            else:
                claims.problems.append("the file of the module %s wasn't found" % "::".join([crate] + inner))
    if expanded:
        # `rattle expand` prints each piece under a comment with the place of the call.
        for piece in re.split(r"(?m)^(?=// .+:\d+$)", expanded):
            place = re.match(r"// (.+):(\d+)\n", piece)
            if place and "mod __default_allocator" not in piece:
                before = set(claims.functions)
                part = _File(claims, crate, project, os.path.join(project, place.group(1)), piece, from_macros=True)
                part.items(place.end(), len(piece), ["(macro)"])
                for name in set(claims.functions) - before:
                    # It prints an item of the source again if a macro wrote something around it.
                    here = claims.functions[name]
                    if any(other in before and other.split("::")[-1] == name.split("::")[-1].split(" #")[0]
                           and it["clauses"] == here["clauses"] and it["signature"] == here["signature"]
                           for other, it in claims.functions.items()):
                        del claims.functions[name]
                    else:
                        here["line"] = int(place.group(2))

    for name in ("specs", "lemmas"):
        for at, folders, files in os.walk(os.path.join(folder, name), followlinks=True):
            folders.sort()
            for file in sorted(files):
                _add_antt(claims, crate, folder, os.path.join(at, file))
    _add_antt(claims, crate, folder, os.path.join(folder, "proofs/Impls.antt"))   # it goes with the specs
    conf = settings(folder)
    for key in ("axiom", "unproved"):
        for value in conf.get(key, []):
            claims.settings["%s: %s %s" % (crate, key, value)] = key
    if conf.get("type-depth"):
        claims.settings["%s: type-depth" % crate] = conf["type-depth"][-1]


def _add_antt(claims, crate, folder, path):
    if path.endswith(".antt") and os.path.isfile(path):
        for name, text in _antt_definitions(_read(path)):
            _add(claims.definitions, "%s, %s: %s" % (crate, os.path.relpath(path, folder), name), text)


def read(project, expanded=None):
    """The claims of a project and of the local crates that it uses. `expanded` is {crate: what `expand` printed}."""
    claims, expanded = Claims(), expanded or {}
    crate = crate_name(project)
    for name, folder in [(crate, project), *local_crates(project).items()]:
        try:
            _read_crate(claims, project, folder, name, expanded.get(name, ""))
        except (OSError, IndexError, ValueError, RecursionError) as error:
            claims.problems.append("couldn't read the contracts of %s: %s" % (name, error))
    claims.dialect = sorted(set(claims.dialect))
    return claims


# ---- Showing -----------------------------------------------------------------------------------------------------

def clause_text(clause):
    name = " " + clause["name"] if clause["name"] else ""
    if clause["kind"] == "ghost":
        name += ":"
    # A comment could make the text look like another contract.
    return "%s%s { %s }" % (clause["kind"], name, plain(clause["text"]))


def function_text(function):
    """A contract as it stands in the source, but for its spaces."""
    lines = ["#[%s]" % it for it in function["marks"]] + [_tidy(function["signature"])]
    return "\n".join(lines + ["    " + clause_text(it) for it in function["clauses"]])


def _tidy(signature):
    text = re.sub(r"\s*([(\[<])\s*", r"\1", signature)
    text = re.sub(r"\s+([)\],;:>?])", r"\1", text)
    text = re.sub(r"\s*:\s*:\s*", "::", text)
    text = re.sub(r"\s*- ?>\s*", " -> ", text)
    text = re.sub(r"([&'*#!])\s+", r"\1", text)
    return re.sub(r"= >", "=>", text).strip()


def says_nothing(clause):
    text = plain(clause["text"])
    same = re.fullmatch(r"(\S+) ≡ (\S+)", text)
    return text in ("⊤", "tt ≡ tt") or bool(same and same.group(1) == same.group(2))


# ---- Comparing ---------------------------------------------------------------------------------------------------

def _keyed(clauses):
    """Each clause by its kind and name, and those with no name by their order."""
    found = {}
    for it in clauses:
        key, count = (it["kind"], it["name"]), 1
        while key in found:
            count += 1
            key = (it["kind"], "%s #%d" % (it["name"], count))
        found[key] = it
    return found


def _change(effect, where, what, before="", after=""):
    return {"effect": effect, "where": where, "what": what, "before": before, "after": after}


def _compare_function(name, old, new):
    changes = []
    before, after = _keyed(old["clauses"]), _keyed(new["clauses"])
    old_texts = {(it["kind"], plain(it["text"])) for it in old["clauses"]}
    new_texts = {(it["kind"], plain(it["text"])) for it in new["clauses"]}
    for key, it in before.items():
        if (it["kind"], plain(it["text"])) in new_texts:
            continue
        other = after.get(key)
        if it["kind"] in PROMISES or it["kind"] == "ghost":
            if other:
                changes.append(_change("changed", name, "`%s` changed" % it["kind"], clause_text(it), clause_text(other)))
            else:
                changes.append(_change("weaker", name, "`%s` was removed" % it["kind"], clause_text(it)))
    for key, it in after.items():
        if it["kind"].startswith("requires") and (it["kind"], plain(it["text"])) not in old_texts:
            other = before.get(key)
            if other:
                changes.append(_change("changed", name, "`%s` changed" % it["kind"], clause_text(other), clause_text(it)))
            else:
                changes.append(_change("weaker", name, "a `%s` was added, so callers have to prove more" % it["kind"],
                                       "", clause_text(it)))
    for mark in old["marks"]:
        if mark not in new["marks"] and mark.partition("(")[0].strip() not in WEAKENING_MARKS:
            changes.append(_change("weaker", name, "`#[%s]` was removed" % mark, "#[%s]" % mark))
    for mark in new["marks"]:
        if mark not in old["marks"] and mark.partition("(")[0].strip() in WEAKENING_MARKS:
            changes.append(_change("weaker", name, "`#[%s]` was added" % mark, "", "#[%s]" % mark))
    if (old["clauses"] or promises(old)) and old["signature"] != new["signature"]:
        changes.append(_change("changed", name, "the signature under this contract changed",
                               _tidy(old["signature"]), _tidy(new["signature"])))
    return changes


def _reached(claims):
    """The names of definitions that the contracts may rest on: those that they mention, those that these mention, and so on."""
    texts = [it["signature"] + " " + " ".join(clause["text"] for clause in it["clauses"])
             for it in claims.functions.values() if it["clauses"] or promises(it)] + list(claims.invariants.items()) \
        + [text for name, text in claims.definitions.items() if ".antt: " in name or ", import in " in name]
    if not any(it["clauses"] for it in claims.functions.values()) and not claims.invariants:
        return set()
    by_word = {}
    for name in claims.definitions:
        by_word.setdefault(_last_word(name), []).append(name)
    left, words, found = [str(it) for it in texts], set(), set()
    while left:
        for word in set(re.findall(r"[^\W\d]\w*", left.pop())) - words:
            words.add(word)
            for name in by_word.get(word, []):
                found.add(name)
                left.append(claims.definitions[name])
    return found | {name for name in claims.definitions if ".antt: " in name or ", import in " in name or ", macro " in name
                    or name.endswith("*")}


def _last_word(name):
    """`c, type a::B` and `c, use in src/lib.rt: B` both define `B`."""
    words = re.findall(r"\w+", name.split(" #")[0])
    return words[-1] if words else ""


def _compare_definitions(old, new):
    changes, reached = [], _reached(old)
    for name in sorted(reached):
        after = new.definitions.get(name)
        if after != old.definitions[name]:
            changes.append(_change("changed", name, "a definition that contracts use " + ("changed" if after else "was removed"),
                                   old.definitions[name], after or ""))
    # A new item can hide an old one of the same name, such as one that a glob brought.
    names = {_last_word(name) for name in reached}
    hidden = {_last_word(name) for name in old.definitions}
    words = {word for it in old.functions.values() if it["clauses"] for word in re.findall(r"[^\W\d]\w*", it["signature"])}
    for name, text in new.definitions.items():
        if name not in old.definitions and re.match(r"[^,]+, (type|constant|use in) ", name) \
                and (_last_word(name) in names & hidden or _last_word(name) in words):
            changes.append(_change("changed", name, "a new definition has a name that contracts use", "", text))
    return changes


def compare(old, new):
    """Every way in which `new` may claim less than `old`. New claims, and dropped assumptions, aren't in the list."""
    changes = []
    for name, it in old.functions.items():
        if name not in new.functions:
            if promises(it):
                changes.append(_change("weaker", name, "the function and its contract are gone", function_text(it)))
        else:
            changes += _compare_function(name, it, new.functions[name])
    for name, text in old.invariants.items():
        if name not in new.invariants:
            changes.append(_change("weaker", name, "this invariant or ghost member was removed", text))
        elif plain(text) != plain(new.invariants[name]):
            changes.append(_change("changed", name, "this invariant or ghost member changed", text, new.invariants[name]))

    changes += _compare_definitions(old, new)
    for name, kind in old.settings.items():
        if kind == "mark" and "targets" not in name and name not in new.settings:
            changes.append(_change("weaker", name, "this mark of the whole crate was removed", name))
        elif name.endswith("type-depth") and new.settings.get(name) != kind:
            changes.append(_change("changed", name, "`type-depth` changed", kind, new.settings.get(name, "")))
    for name, kind in new.settings.items():
        if name in old.settings:
            continue
        if kind in ("axiom", "unproved") or "targets" in name:
            changes.append(_change("weaker", name, {
                "axiom": "an axiom was allowed, which is a fact that nothing proves",
                "unproved": "a module was left unproved",
            }.get(kind, "the crate now holds for fewer targets"), "", name))
    for name in new.dialect:
        if name not in old.dialect and any(it["file"] == name and it["clauses"] for it in old.functions.values()):
            changes.append(_change("weaker", name, "this file is now in the Rust dialect, where an overflow or a bad index "
                                                   "panics and needs no proof"))
    for name in new.problems:
        if name not in old.problems:
            changes.append(_change("changed", name, "the list of contracts is no longer complete"))
    for crate, before in old.stated.items():
        after = new.stated.get(crate, before)
        if before != after and before.split()[0] == after.split()[0] and not any(it["where"].startswith(crate) for it in changes) \
                and _shape(old, crate) == _shape(new, crate):
            changes.append(_change("changed", crate, "the compiler's own statement of this crate's contracts changed, for a reason that "
                                                     "this list can't show"))
    return changes


def _shape(claims, crate):
    """What a crate's text shows of all its items. New items change the compiler's statement too, and are no reason to worry."""
    return ({name: it["signature"] for name, it in claims.functions.items() if name.startswith(crate + "::")},
            {name: it for name, it in claims.definitions.items() if name.startswith(crate + ", ")}, claims.invariants, claims.foreign)


def keep_first(asked, claims):
    """Adds to `asked` each contract that it doesn't have yet, so that it holds the first form of each."""
    for name, it in claims.functions.items():
        if it["clauses"] or promises(it):
            asked.functions.setdefault(name, it)
    for name, it in claims.invariants.items():
        asked.invariants.setdefault(name, it)
    return asked
