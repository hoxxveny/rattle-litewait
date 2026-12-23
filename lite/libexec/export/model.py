"""What crosses the boundary: each exported function's parameters and result, in terms that every binding shares."""
import ctypes
import re

from source import FLOATS, MARK, NUMBERS, SIGNED, ExportError

# The result's `status`. A binding turns 2 to 4 into an error, and 3 into another try with more room.
OK, OTHER, NOT_TEXT, NO_ROOM, NO_SUCH_VARIANT = range(5)
FIRST_ROOM = 256   # how many elements a binding offers at first for each output


class Leaf:
    """A value of a fixed size. `kind` is number, bool or enum."""

    def __init__(self, kind, name, enum=None):
        self.kind, self.name, self.enum = kind, name, enum
        self.is_buffer = False


class Buffer:
    """Text or a list of numbers. `item` is the number type, and `is_text` says that the bytes are UTF-8."""

    def __init__(self, item, is_text=False):
        self.item, self.is_text = item, is_text
        self.is_buffer = True


class Param:
    """`how` is leaf, slice, text, vec, string or struct. A struct crosses as its fields, which `parts` has."""

    def __init__(self, name, how, value=None, struct=None, by_ref=False, parts=()):
        self.name, self.how, self.value, self.struct, self.by_ref, self.parts = name, how, value, struct, by_ref, parts


class Shape:
    """What an outcome holds. `kind` is unit, one, tuple or struct, and `parts` has (name in Rattle, C name, value)."""

    def __init__(self, kind, parts, struct=None):
        self.kind, self.parts, self.struct = kind, parts, struct


class Export:
    def __init__(self, function, symbol):
        self.function, self.name, self.symbol = function, function.name, symbol
        self.params, self.ok, self.other, self.wrap = [], None, None, None
        self.is_total = self.never_panics = self.unconfined = False
        self.carried = True   # whether the wrapper repeats the contract. Nothing else of a contract is ever shown
        self.repeated = []    # the wrapper's own clauses, as (what it is, text)

    @property
    def can_refuse(self):
        """Whether an input can be one that Rattle's types rule out."""
        return any(p.how in ("text", "string") or any(it.kind == "enum" for it in leaves(p)) for p in self.params)

    @property
    def outputs(self):
        """The buffers that a call fills, as (C name, Buffer)."""
        shapes = [self.ok] + ([self.other] if self.other else [])
        return [(c_name, value) for shape in shapes for _, c_name, value in shape.parts if value.is_buffer]

    @property
    def fields(self):
        """The fields of the C result, after its status."""
        shapes = [self.ok] + ([self.other] if self.other else [])
        return [(c_name, value) for shape in shapes for _, c_name, value in shape.parts]

    @property
    def is_direct(self):
        """Whether the C function returns its value itself, with no status."""
        plain = self.ok.kind == "unit" or (self.ok.kind == "one" and not self.ok.parts[0][2].is_buffer
                                           and self.ok.parts[0][2].kind != "enum")
        return plain and self.wrap is None and not self.can_refuse


def leaves(param):
    """The fixed-size values that a parameter crosses as."""
    if param.how == "struct":
        return [value for _, value in param.parts]
    return [param.value] if param.how == "leaf" else []


class Library:
    """All that the bindings need to know."""

    def __init__(self, crate, prefix):
        self.crate, self.name, self.prefix = crate, crate.name, prefix
        self.exports, self.structs, self.enums = [], [], []
        self.proof, self.axioms = "UNPROVED", []

    @property
    def is_proved(self):
        return self.proof == "PROVED"


def show(node):
    kind = node[0]
    if kind == "ref":
        return ("&mut " if node[1] else "&") + show(node[2])
    if kind == "slice":
        return f"[{show(node[1])}]"
    if kind == "tuple":
        return "(" + ", ".join(map(show, node[1])) + ("," if len(node[1]) == 1 else "") + ")"
    if kind == "path":
        return node[1] + (f"<{', '.join(map(show, node[2]))}>" if node[2] else "")
    return node[1]


class Builder:
    def __init__(self, crate, proved, safety_only):
        self.crate, self.proved, self.safety_only = crate, proved, safety_only
        self.library = Library(crate, crate.name)

    def build(self):
        for function in self.crate.functions:
            self.library.exports.append(self.export(function))
        symbols = [it.symbol for it in self.library.exports] + [f"{self.library.prefix}_is_proved"]
        for symbol in symbols:
            if symbols.count(symbol) > 1:
                raise ExportError(f"two exports would both be called `{symbol}`. Rename one of the functions")
        libc = ctypes.CDLL(None)
        for symbol in symbols:
            if hasattr(libc, symbol):
                raise ExportError(f"`{symbol}` is also a function of the C library, and an export would replace that one for "
                                  "the whole process. Rename it")
        return self.library

    def export(self, it):
        def refuse(why):
            raise ExportError(f"{it.where}: `{it.name}` can't be exported: {why}")

        if not it.public:
            refuse("it isn't `pub`")
        for word in it.qualifiers:
            if word == "unsafe":
                refuse("it is `unsafe`, and a caller in another language can't be held to what it asks. Export a safe function")
            if word != "const":
                refuse(f"it is `{word}`. Export an ordinary `pub fn`, and Rattle Litewait writes the `extern \"C\"` part")
        if it.generics:
            refuse("it is generic. Write a `pub fn` that calls it at the types you need")
        self.check_clauses(it, refuse)
        doubt = self.crate.doubts_about(it)
        if doubt:
            refuse(doubt)
        path = self.crate.path_of(it)
        if path is None and self.crate.comes_by_glob(it):
            refuse("it is reached by a `pub use ..::*`, and what that brings can be hidden by another function. Name it: "
                   f"`pub use {'::'.join((*it.module, it.name))};`")
        if path is None:
            refuse(f"another crate can't reach it. Make its modules `pub`, or put `pub use {'::'.join((*it.module, it.name))};` "
                   "in src/lib.rt")
        it.path = path

        out = Export(it, f"{self.library.prefix}_{it.name}")
        names = set(it.attributes)
        replaced = any(kind in ("total_if", "panics_only_if", "spec") for kind, _, _ in it.clauses)
        out.is_total = "total" in names or (self.crate.is_total and "partial" not in names and not replaced)
        out.never_panics = out.is_total or "never_panics" in names or (self.crate.never_panics and not replaced)
        out.unconfined = "unconfined" in names or self.crate.in_dialect
        out.params = [self.param(name, node, it, refuse) for name, node in it.params]
        self.result(out, it.result, it, refuse)
        out.carried = not (self.safety_only and any(kind == "spec" for kind, _, _ in it.clauses))
        return out

    def check_clauses(self, it, refuse):
        for kind, label, text in it.clauses:
            if kind == "requires":
                raise ExportError(self.about_requires(it, label, text))
            if kind == "ghost":
                refuse("it has a ghost parameter, which only a proof can give. Export a function that calls it")
            if kind == "canceled" or kind == "always" or label.split(" ")[0] in ("io", "*"):
                refuse(f"its `{kind} {label}` clause is about system calls or raw memory, which `export` doesn't cover")
            if kind == "spec" and not self.safety_only:
                refuse("it has a `spec`, which its C wrapper can't repeat. With --safety-only it is exported without it")
            if re.search(r"--|\{-|-\}", text) or not is_balanced(text):
                refuse(f"its `{' '.join(filter(None, [kind, label]))}` clause has a comment or an odd bracket. Take that out, so that what "
                       "a reader sees is what was proved")
        for line in it.imports:
            if re.search(r"--|[{}]", line.replace("◌", "")):
                refuse("a `ghost` import of its file has a comment. Take that out")

    def about_requires(self, it, label, text):
        params = ", ".join(f"{name}: {show(node)}" for name, node in it.params)
        names = ", ".join(name for name, _ in it.params)
        result = "" if it.result == ("tuple", []) else show(it.result)
        inner = result or "()"
        call = f"Some({it.name}({names}))" if result else f"{it.name}({names}); Some(())"
        title = f"requires {label} " if label else "requires "
        return (
            f"{it.where}: `{it.name}` can't be exported, because it has a precondition:\n"
            f"    {title}{{ {' '.join(text.split())} }}\n"
            "Rattle proves that of every call from Rattle, but a caller in Python or C could break it, and then the proof\n"
            "says nothing: the call could even corrupt memory. Export a function that checks it, and move the mark there:\n\n"
            f"    {MARK}\n"
            f"    pub fn {it.name}_checked({params}) -> Option<{inner}> {{\n"
            f"        if /* the precondition, as ordinary code */ {{ {call} }} else {{ None }}\n"
            "    }\n\n"
            "Rattle then proves that the check is enough. If it isn't, the export fails.")

    # -- types
    def named(self, name, near, refuse, what):
        found = self.crate.type_named(name, near)
        if found is None:
            refuse(f"{what} has the type `{name}`, which can't cross. {CROSSES}")
        if found == "ambiguous":
            refuse(f"{what} has the type `{name}`, and this crate has several with that name")
        if found.problem:
            refuse(f"{what} has the type `{name}`, and {found.problem} ({found.where})")
        path = self.crate.path_of(found)
        if path is None:
            refuse(f"{what} has the type `{name}`, which another crate can't reach. Make its module `pub`")
        found.path = path
        group = self.library.enums if hasattr(found, "variants") else self.library.structs
        if found not in group:
            if any(it.name == name for it in self.library.enums + self.library.structs):
                refuse(f"two of the types that would cross are called `{name}`")
            group.append(found)
        return found

    def leaf(self, node, near, refuse, what):
        if node[0] == "path" and not node[2]:
            name = node[1]
            if name in NUMBERS:
                return Leaf("number", name)
            if name == "bool":
                return Leaf("bool", "bool")
            found = self.named(name, near, refuse, what)
            if hasattr(found, "variants"):
                return Leaf("enum", found.name, found)
        return None

    def buffer(self, node):
        if node[0] != "path":
            return None
        if node[1] == "String" and not node[2]:
            return Buffer("u8", is_text=True)
        if node[1] == "Vec" and len(node[2]) == 1 and node[2][0][0] == "path" and node[2][0][1] in NUMBERS:
            return Buffer(node[2][0][1])
        return None

    def param(self, name, node, it, refuse):
        what = f"its parameter `{name}`"
        if node[0] == "ref":
            if node[1]:
                refuse(f"{what} is a `&mut`. Take a value, and return the new one")
            inner = node[2]
            if inner == ("path", "str", []):
                return Param(name, "text", Buffer("u8", is_text=True))
            if inner[0] == "slice" and inner[1][0] == "path" and inner[1][1] in NUMBERS:
                return Param(name, "slice", Buffer(inner[1][1]))
            if inner[0] == "path" and not inner[2] and inner[1] not in NUMBERS and inner[1] not in ("bool", "String"):
                return self.struct_param(name, inner, it, refuse, what, by_ref=True)
            refuse(f"{what} has the type `{show(node)}`, which can't cross. {CROSSES}")
        buffer = self.buffer(node)
        if buffer:
            return Param(name, "string" if buffer.is_text else "vec", buffer)
        if node[0] == "path" and not node[2]:
            leaf = self.leaf(node, it, refuse, what)
            if leaf:
                return Param(name, "leaf", leaf)
            return self.struct_param(name, node, it, refuse, what, by_ref=False)
        refuse(f"{what} has the type `{show(node)}`, which can't cross. {CROSSES}")

    def struct_param(self, name, node, it, refuse, what, by_ref):
        struct = self.named(node[1], it, refuse, what)
        if hasattr(struct, "variants"):
            refuse(f"{what} is a `&` to an enum. Take it by value")
        parts = []
        for field, inner in struct.fields:
            leaf = self.leaf(inner, struct, refuse, f"{what} has a field `{field}` that")
            if leaf is None:
                refuse(f"{what} has a field `{field}` of the type `{show(inner)}`. A struct that goes in can have only "
                       "numbers, bools and plain enums")
            parts.append((field, leaf))
        if not parts:
            refuse(f"{what} is a struct with no fields")
        return Param(name, "struct", struct=struct, by_ref=by_ref, parts=parts)

    def result(self, out, node, it, refuse):
        if node[0] == "path" and node[1] == "Option" and len(node[2]) == 1:
            out.wrap, node = "option", node[2][0]
        elif node[0] == "path" and node[1] == "Result" and len(node[2]) == 2:
            out.wrap = "result"
            out.other = self.shape(node[2][1], "error", it, refuse)
            node = node[2][0]
        out.ok = self.shape(node, "value", it, refuse)
        if out.wrap == "option" and out.ok.kind == "unit":
            refuse("it returns an `Option<()>`. Return a `bool`")
        if out.wrap == "result" and out.other.kind == "unit":
            refuse("its error is `()`. Return an `Option`, or an error that says something")

    def shape(self, node, prefix, it, refuse):
        what = "its result" if prefix == "value" else "its error"
        if node == ("tuple", []):
            return Shape("unit", [])
        if node[0] == "tuple":
            parts = [(str(index), f"{prefix}_{index}", self.value(part, it, refuse, what)) for index, part in enumerate(node[1])]
            return Shape("tuple", parts)
        if node[0] == "path" and not node[2] and node[1] not in NUMBERS and node[1] not in ("bool", "String"):
            found = self.named(node[1], it, refuse, what)
            if not hasattr(found, "variants"):
                parts = [(name, f"{prefix}_{name}", self.value(part, found, refuse, f"{what}'s field `{name}`"))
                         for name, part in found.fields]
                if not parts:
                    refuse(f"{what} is a struct with no fields")
                return Shape("struct", parts, found)
        return Shape("one", [("", prefix, self.value(node, it, refuse, what))])

    def value(self, node, near, refuse, what):
        found = self.buffer(node) or self.leaf(node, near, refuse, what)
        if found is None:
            refuse(f"{what} has the type `{show(node)}`, which can't cross. {CROSSES}")
        return found


def is_balanced(text):
    pairs, stack = {")": "(", "]": "[", "}": "{", "⟧": "⟦"}, []
    for char in re.sub(r'"(?:\\.|[^"\\])*"', "", text):
        if char in pairs.values():
            stack.append(char)
        elif char in pairs and (not stack or stack.pop() != pairs[char]):
            return False
    return not stack and '"' not in re.sub(r'"(?:\\.|[^"\\])*"', "", text)


def check_names(language, taken, names):
    """Stops if two things in a package would have one name, or one that the package uses itself. `names` has (what, name)."""
    seen = {}
    for what, name in names:
        if name in taken:
            raise ExportError(f"{what} would be called `{name}` in {language}, and the package uses that name itself. Rename it")
        if name in seen:
            raise ExportError(f"in {language}, {what} and {seen[name]} would both be called `{name}`. Rename one")
        seen[name] = what


CROSSES = ("These can: integers up to 64 bits, f32, f64, bool, &str, String, slices and Vecs of numbers, enums of plain variants, "
           "structs of these with public fields, and as a result also tuples of these, and one Option or Result around them")


def camel(name, first_up=False):
    parts = [part for part in name.split("_") if part]
    words = [part[:1].upper() + part[1:] for part in parts] or [name]
    text = "".join(words)
    return text if first_up else text[:1].lower() + text[1:]


def safe(name, reserved):
    """A name that isn't one of the target language's words."""
    name = re.sub(r"\W", "_", name)
    return name + "_" if name in reserved else name


def check_distinct(names, language):
    seen = {}
    for original, name in names:
        if name in seen and seen[name] != original:
            raise ExportError(f"in {language}, `{original}` and `{seen[name]}` would both be `{name}`. Rename one")
        seen[name] = original


def is_signed(name):
    return name in SIGNED


def is_float(name):
    return name in FLOATS
