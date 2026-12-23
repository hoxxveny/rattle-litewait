# SPDX-License-Identifier: Apache-2.0
"""Reads the small part of AnTT that most contracts are made of. It has two uses: a careful reading in English, by
fixed rules, and working out whether a `requires` holds for some numbers.

Whatever isn't in these rules raises NotCovered. Then the caller shows the clause as written, and says so. A
name counts as known only if it means what every clause's prelude says (upstream's logic/generated/src/Prelude.antt), so
one that a file imports from elsewhere, or defines itself, is only ever quoted.
"""
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


class NotCovered(Exception):
    """The clause uses something that these rules don't have."""


@dataclass
class Node:
    op: str
    args: Tuple = ()
    text: str = ""


# Levels from upstream's libraries: std.Logic, std.Path, std.Bool, std.Nat, std.List and the Prelude.
OPERATORS = {"↔": (0, "n"), "⊎": (1, "r"), "×": (2, "r"), "≡": (4, "n"), "≢": (4, "n"), "||": (30, "l"), "&&": (35, "l"),
             "<": (50, "n"), "≤": (50, "n"), ">": (50, "n"), "≥": (50, "n"), "<ℤ": (50, "n"), "≤ℤ": (50, "n"),
             ">ℤ": (50, "n"), "≥ℤ": (50, "n"), "+": (65, "l"), "-": (65, "l"), "++": (65, "l"), "+ℤ": (65, "l"),
             "-ℤ": (65, "l"), "∷": (67, "r"), "*": (70, "l"), "/": (70, "l"), "%": (70, "l"), "*ℤ": (70, "l"),
             "^": (75, "r")}
TYPES = {"ℕ": "natural number", "ℤ": "integer", "Bool": "true-or-false value"}
PRELUDE = set("bit_and bit_or bit_xor max min pos eqb leb ltb drop length take false not true cond None Some [] ⊤ ⊥".split())
_WORD = re.compile(r'"(?:[^"\\]|\\.)*"|[(){};,]|[^\s(){};,"]+')


def words_of(text: str) -> List[str]:
    if "{-" in text:
        raise NotCovered("it has a block comment")
    text = "\n".join(re.split(r"(?:^|(?<=[\s(){};,]))--", line)[0] for line in text.split("\n"))
    return _WORD.findall(text)


class Parser:
    def __init__(self, text: str):
        self.words, self.at = words_of(text), 0

    def peek(self, ahead: int = 0) -> str:
        return self.words[self.at + ahead] if self.at + ahead < len(self.words) else ""

    def take(self, wanted: str = "") -> str:
        word = self.peek()
        if not word or (wanted and word != wanted):
            raise NotCovered(f"it has '{word or 'an end'}' where these rules expect '{wanted or 'more'}'")
        self.at += 1
        return word

    def whole(self) -> Node:
        node = self.arrow()
        if self.peek():
            raise NotCovered(f"these rules don't have '{self.peek()}'")
        return node

    def binder(self) -> Optional[Tuple[List[str], Node, str]]:
        """`(i j : T) →` or `(i : T) ×`, if one is next."""
        if self.peek() != "(":
            return None
        k = 1
        while re.fullmatch(r"[^\W\d][\w'-]*", self.peek(k)):
            k += 1
        if k == 1 or self.peek(k) != ":":
            return None
        names = [self.peek(m) for m in range(1, k)]
        self.at += k + 1
        kind = self.arrow()
        self.take(")")
        joint = self.take()
        if joint not in ("→", "×"):
            raise NotCovered(f"a binder is followed by '{joint}'")
        return names, kind, joint

    def arrow(self) -> Node:
        bound = self.binder()
        if bound:
            names, kind, joint = bound
            return Node("forall" if joint == "→" else "exists", (names, kind, self.arrow()))
        left = self.level(0)
        if self.peek() == "→":
            self.take()
            return Node("→", (left, self.arrow()))
        return left

    def level(self, least: int) -> Node:
        if self.peek() == "¬":
            if least > 3:
                raise NotCovered("it has a ¬ inside an operator")
            self.take()
            left = Node("¬", (self.level(4),))
        else:
            left = self.apply()
        last = None
        while self.peek() in OPERATORS:
            sign = self.peek()
            precedence, side = OPERATORS[sign]
            if precedence < least:
                break
            if last == precedence and side == "n":
                raise NotCovered(f"it chains '{sign}'")
            self.take()
            if self.binder_is_next():
                raise NotCovered("it has a quantifier inside an operator, without parentheses")
            right = self.level(precedence if side == "r" else precedence + 1)
            left, last = Node(sign, (left, right)), precedence
        return left

    def binder_is_next(self) -> bool:
        at, found = self.at, False
        try:
            found = self.binder() is not None
        except NotCovered:
            pass
        self.at = at
        return found

    def apply(self) -> Node:
        head = self.atom()
        arguments = []
        while self.peek() and self.peek() not in OPERATORS and self.peek() not in (")", ",", "]", "→", "¬", ";", "}", ":"):
            arguments.append(self.atom())
        if not arguments:
            return head
        if head.op != "name":
            raise NotCovered("it applies something that isn't a name")
        return Node("call", tuple(arguments), head.text)

    def atom(self) -> Node:
        word = self.take()
        if word == "(":
            first = self.arrow()
            if self.peek() == ",":
                parts = [first]
                while self.peek() == ",":
                    self.take()
                    parts.append(self.arrow())
                self.take(")")
                return Node("tuple", tuple(parts))
            self.take(")")
            return Node("group", (first,))
        if word == "[":
            parts = [self.arrow()]
            while self.peek() == ",":
                self.take()
                parts.append(self.arrow())
            self.take("]")
            return Node("list", tuple(parts))
        if re.fullmatch(r"[0-9]+", word):
            return Node("number", (), word)
        if word in ("λ", "elim", "let", "if", "do", "record", "_", "{", "?") or word.startswith(("λ", "⦃", '"', "∥", "∣", "«")):
            raise NotCovered(f"these rules don't have '{word.split('.')[0] if word[0] == 'λ' else word}'")
        if re.search(r"[◌⦃⦄∃∀∥∣⌊⟦]", word) or word in ("]", "}", ";", ",", ":", "="):
            raise NotCovered(f"these rules don't have '{word}'")
        if not re.fullmatch(r"(?:[^\W\d]|⊤|⊥|\[\])[\w'?.-]*", word):
            raise NotCovered(f"these rules don't have '{word}'")
        return Node("name", (), word)


def parse(text: str) -> Node:
    node = Parser(text).whole()
    return node


@dataclass
class Scope:
    """What the names in a clause stand for."""
    parameters: Dict[str, str]              # each parameter and its Rattle type, with self and result
    imports: Dict[str, str]                 # what the file's ghost blocks bring
    bound: Tuple[str, ...] = ()

    def with_bound(self, names) -> "Scope":
        return Scope(self.parameters, self.imports, self.bound + tuple(names))

    def is_known(self, name: str) -> bool:
        """Whether a name has the meaning that the prelude gives it, or get_elem? that of native.List."""
        if name in self.parameters or name in self.bound:
            return False
        if name in self.imports:
            path = self.imports[name]
            return path in (f"native.List.{name}", f"RattleGenerated.Prelude.{name}") and (name in PRELUDE or name == "get_elem?")
        return name in PRELUDE

    def meaning(self, name: str) -> str:
        """The known name that this one stands for, such as get_elem? for an alias of it, or ''."""
        if self.is_known(name):
            return name
        if name in self.imports and name not in self.parameters and name not in self.bound:
            path = self.imports[name]
            if path.startswith("native.List.") and path.rsplit(".", 1)[1] in ("get_elem?", "length", "take", "drop"):
                return path.rsplit(".", 1)[1]
        return ""


# ---- English -------------------------------------------------------------------------------------------------------

_COMPARE = {"<": "is less than", "≤": "is at most", ">": "is greater than", "≥": "is at least", "≡": "equals",
            "≢": "is different from"}
_BOOLEAN = {"eqb": "equals", "leb": "is at most", "ltb": "is less than"}


def _name(node: Node, scope: Scope) -> str:
    word = node.text
    base, _, rest = word.partition(".")
    if word in scope.bound:
        return f"`{word}`"
    if base in scope.parameters or base in scope.bound:
        what = "the result" if base == "result" else f"`{base}`"
        kind = scope.parameters.get(base, "")
        is_mut = re.match(r"&\s*('\w+\s*)?(pin\s+)?mut\b", kind) is not None
        is_ref = kind.startswith("&")
        fields = rest.split(".") if rest else []
        when = ""
        if fields and fields[0] == "now" and is_ref and not is_mut:
            fields = fields[1:]
        elif fields and fields[0] in ("old", "new") and is_mut:
            when = " before the call" if fields[0] == "old" else " after the call"
            fields = fields[1:]
        elif is_mut:
            raise NotCovered("it names a &mut without .old or .new")
        elif is_ref and base != "self":
            raise NotCovered("it names a reference without .now")
        for one in fields:
            if one.isdigit():
                what = f"part {int(one) + 1} of {what}"
            elif re.fullmatch(r"\w+", one):
                what = f"the field `{one}` of {what}"
            else:
                raise NotCovered(f"these rules don't have '{word}'")
        return what + when
    if scope.is_known(word):
        fixed = {"true": "true", "false": "false", "[]": "the empty list", "None": "None"}
        if word in fixed:
            return fixed[word]
        raise NotCovered(f"'{word}' stands without its arguments")
    if word in ("⊤", "⊥") or word in TYPES:
        raise NotCovered(f"'{word}' stands where a value is expected")
    return f"`{word}`"


def _and(listed: List[str]) -> str:
    return ", ".join(listed[:-1]) + (" and " if len(listed) > 1 else "") + listed[-1]


def _group(node: Node) -> Node:
    while node.op == "group":
        node = node.args[0]
    return node


def _value(node: Node, scope: Scope, is_inner: bool = False) -> str:
    """A noun phrase. With is_inner it is safe inside another one."""
    node = _group(node)
    wrap = (lambda t: f"({t})") if is_inner else (lambda t: t)
    if node.op == "number":
        return node.text
    if node.op == "name":
        return _name(node, scope)
    if node.op in ("list", "tuple"):
        inner = ", ".join(_value(a, scope, True) for a in node.args)
        return f"the list [{inner}]" if node.op == "list" else f"the tuple ({inner})"
    if node.op in ("+", "+ℤ", "*", "*ℤ", "-ℤ", "^", "-", "/", "%", "++", "∷"):
        a, b = (_value(x, scope, True) for x in node.args)
        return wrap({"+": f"{a} + {b}", "+ℤ": f"{a} + {b}", "-ℤ": f"{a} − {b}", "*": f"{a} × {b}", "*ℤ": f"{a} × {b}",
                     "^": f"{a} to the power {b}", "-": f"{a} − {b} (or 0 if that would be negative)",
                     "/": f"{a} divided by {b}, rounded down", "%": f"the remainder of {a} divided by {b}",
                     "++": f"{a} followed by {b}", "∷": f"{a} followed by the items of {b}"}[node.op])
    if node.op in ("&&", "||"):
        return wrap(f"whether {_truth(node, scope)}")
    if node.op == "call":
        known = scope.meaning(node.text)
        arguments = node.args
        if not known:
            if node.text.split(".")[0] in scope.parameters or node.text in scope.bound:
                raise NotCovered("it applies a parameter")
            listed = [_value(a, scope, True) for a in arguments]
            said = f"`{node.text}` of " + _and(listed)
            return wrap(said) if len(listed) > 1 else said
        if (known in _BOOLEAN and len(arguments) == 2) or (known == "not" and len(arguments) == 1):
            return wrap(f"whether {_truth(node, scope)}")
        if known == "cond" and len(arguments) == 3:
            yes, no = (_value(a, scope, True) for a in arguments[1:])
            return f"({yes} if {_truth(arguments[0], scope)}, and otherwise {no})"
        said = [_value(a, scope, True) for a in arguments]
        forms = {("length", 1): "the length of {0}", ("max", 2): "the larger of {0} and {1}",
                 ("min", 2): "the smaller of {0} and {1}", ("take", 2): "the first {0} items of {1}",
                 ("drop", 2): "{1} without its first {0} items", ("pos", 1): "{0}", ("Some", 1): "Some({0})",
                 ("get_elem?", 2): "the item at index {1} of {0} (None if there is none)",
                 ("bit_and", 2): "the bitwise AND of {0} and {1}", ("bit_or", 2): "the bitwise OR of {0} and {1}",
                 ("bit_xor", 2): "the bitwise XOR of {0} and {1}"}
        form = forms.get((known, len(arguments)))
        if form:
            return wrap(form.format(*said)) if len(said) > 1 else form.format(*said)
    raise NotCovered(f"these rules don't have '{node.text or node.op}' as a value here")


def _truth(node: Node, scope: Scope) -> str:
    """A Bool expression, said as a statement that may be true or false."""
    node = _group(node)
    if node.op in ("&&", "||"):
        a, b = (_truth(x, scope) for x in node.args)
        a, b = (f"({t})" if _group(x).op in ("&&", "||") and _group(x).op != node.op else t for t, x in zip((a, b), node.args))
        return f"{a} {'and' if node.op == '&&' else 'or'} {b}"
    if node.op == "call":
        known = scope.meaning(node.text)
        if known in _BOOLEAN and len(node.args) == 2:
            return f"{_value(node.args[0], scope, True)} {_BOOLEAN[known]} {_value(node.args[1], scope, True)}"
        if known == "not" and len(node.args) == 1:
            return f"it is false that {_truth(node.args[0], scope)}"
    return f"{_value(node, scope, True)} is true"


def _claim(node: Node, scope: Scope, is_inner: bool = False) -> str:
    """A statement."""
    node = _group(node)
    wrap = (lambda t: f"({t})") if is_inner else (lambda t: t)
    if node.op == "name" and node.text == "⊤" and scope.is_known("⊤"):
        return "nothing (this is always true)"
    if node.op == "name" and node.text == "⊥":
        return "something impossible (this is never true)"
    if node.op in ("≡", "≢"):
        left, right = (_group(a) for a in node.args)
        for one, other in ((left, right), (right, left)):
            if other.op == "name" and other.text in ("true", "false") and scope.is_known(other.text):
                positive = (other.text == "true") == (node.op == "≡")
                if one.op == "name":
                    return f"{_value(one, scope)} is {'true' if positive else 'false'}"
                return wrap(_truth(one, scope) if positive else f"it is false that {_truth(one, scope)}")
        return f"{_value(left, scope, True)} {_COMPARE[node.op]} {_value(right, scope, True)}"
    sign = node.op.rstrip("ℤ") if node.op != "ℤ" else ""
    if sign in _COMPARE:
        return f"{_value(node.args[0], scope, True)} {_COMPARE[sign]} {_value(node.args[1], scope, True)}"
    if node.op in ("×", "⊎"):
        parts = _flat(node, node.op)
        said = [_claim(p, scope, True) for p in parts]
        return wrap((" and " if node.op == "×" else " or ").join(said))
    if node.op == "¬":
        return wrap(f"it is false that {_claim(node.args[0], scope, True)}")
    if node.op == "↔":
        return wrap(f"{_claim(node.args[0], scope, True)} exactly when {_claim(node.args[1], scope, True)}")
    if node.op == "→":
        conditions = []
        while node.op == "→":
            left = _group(node.args[0])
            if left.op == "name" and left.text in TYPES or left.op == "call" and left.text in ("List", "Option"):
                raise NotCovered("it has a function type")
            conditions.append(_claim(left, scope, True))
            node = _group(node.args[1]) if _group(node.args[1]).op == "→" else node.args[1]
        return wrap(f"if {' and '.join(conditions)}, then {_claim(node, scope, True)}")
    if node.op in ("forall", "exists"):
        names, kind, body = node.args
        kind = _group(kind)
        if kind.op != "name" or kind.text not in TYPES or kind.text in scope.imports:
            raise NotCovered("it speaks of every value of a type that these rules don't name")
        what = TYPES[kind.text]
        said = _claim(body, scope.with_bound(names), True)
        each = _and([f"`{n}`" for n in names])
        if node.op == "forall":
            return wrap(f"for every {what} {each}: {said}")
        return wrap(f"there is {'an' if what[0] == 'i' else 'a'} {what} {each} such that {said}")
    if node.op == "call" and not scope.meaning(node.text) and node.text.split(".")[0] not in scope.parameters:
        listed = [_value(a, scope, True) for a in node.args]
        return f"`{node.text}` holds for " + _and(listed)
    raise NotCovered(f"these rules don't have '{node.text or node.op}' as a statement")


def _flat(node: Node, op: str) -> List[Node]:
    """The parts of `A × B × C`. `(x : A) ×` isn't one of these."""
    if node.op != op:
        return [node]
    return [node.args[0]] + _flat(node.args[1], op)


def parts(text: str) -> List[Node]:
    """The parts of a clause that × joins."""
    return [_group(p) for p in _flat(_group(parse(text)), "×")]


def names_in(node: Node) -> List[str]:
    if node.op in ("forall", "exists"):
        return names_in(node.args[1]) + names_in(node.args[2])
    return ([node.text] if node.op in ("name", "call") else []) + [n for a in node.args for n in names_in(a)]


def english(text: str, scope: Scope) -> List[str]:
    """The clause in English, a line for each part that it joins by ×. Raises NotCovered if any part isn't covered."""
    return [_claim(part, scope) for part in parts(text)]


def quoted_names(text: str, scope: Scope) -> List[str]:
    """The names that a clause takes from specs/, from types, or from an import."""
    found = []
    try:
        listed = words_of(text)
    except NotCovered:
        listed = text.split()
    for word in listed:
        word = word.strip("[]")
        if (word.startswith(("specs.", "types.")) or word in scope.imports) and word not in found and not scope.is_known(word):
            found.append(word)
    return found


# ---- Working one out -------------------------------------------------------------------------------------------------

def evaluate(node: Node, values: Dict[str, Any], scope: Scope) -> Any:
    """The value of a clause's part, or whether it holds. Lists are Python lists, and an Option is None or ('Some', x)."""
    node = _group(node)
    of = lambda n: evaluate(n, values, scope)
    op = node.op
    if op == "number":
        return int(node.text)
    if op == "name":
        base, _, rest = node.text.partition(".")
        if base in values:
            value, fields = values[base], rest.split(".") if rest else []
            if fields and fields[0] == "new":
                if f"{base}.new" not in values:
                    raise NotCovered(f"'{node.text}' can't be worked out")
                value, fields = values[f"{base}.new"], fields[1:]
            for one in fields:
                if one in ("now", "old"):
                    continue
                if not one.isdigit() or not isinstance(value, tuple):
                    raise NotCovered(f"'{node.text}' can't be worked out")
                value = value[int(one)]
            return value
        fixed = {"true": True, "false": False, "[]": [], "None": None, "⊤": True}
        if (node.text in fixed and scope.is_known(node.text)) or node.text == "⊥":
            return fixed.get(node.text, False)
        raise NotCovered(f"'{node.text}' can't be worked out")
    if op == "list":
        return [of(a) for a in node.args]
    if op == "tuple":
        return tuple(of(a) for a in node.args)
    if op == "×" or op == "&&":
        return bool(of(node.args[0])) and bool(of(node.args[1]))
    if op == "⊎" or op == "||":
        return bool(of(node.args[0])) or bool(of(node.args[1]))
    if op == "→":
        return not of(node.args[0]) or bool(of(node.args[1]))
    if op == "↔":
        return bool(of(node.args[0])) == bool(of(node.args[1]))
    if op == "¬":
        return not of(node.args[0])
    if op in ("forall", "exists"):
        raise NotCovered("it has a quantifier")
    if op in OPERATORS:
        a, b = of(node.args[0]), of(node.args[1])
        sign = op.rstrip("ℤ")
        if sign in ("/", "%") and b == 0 or sign == "^" and b > 256:
            raise NotCovered("it divides by 0, or has a huge power")
        table = {"≡": lambda: a == b, "≢": lambda: a != b, "<": lambda: a < b, "≤": lambda: a <= b, ">": lambda: a > b,
                 "≥": lambda: a >= b, "+": lambda: a + b, "*": lambda: a * b, "/": lambda: a // b, "%": lambda: a % b,
                 "^": lambda: a ** b, "-": lambda: a - b if op == "-ℤ" else max(0, a - b), "++": lambda: a + b,
                 "∷": lambda: [a] + b}
        return table[sign]()
    if op == "call":
        known, arguments = scope.meaning(node.text), node.args
        if known == "cond" and len(arguments) == 3:
            return of(arguments[1]) if of(arguments[0]) else of(arguments[2])
        table = {("length", 1): len, ("max", 2): max, ("min", 2): min, ("pos", 1): lambda a: a,
                 ("take", 2): lambda n, a: a[:n], ("drop", 2): lambda n, a: a[n:], ("not", 1): lambda a: not a,
                 ("eqb", 2): lambda a, b: a == b, ("leb", 2): lambda a, b: a <= b, ("ltb", 2): lambda a, b: a < b,
                 ("Some", 1): lambda a: ("Some", a), ("bit_and", 2): lambda a, b: a & b,
                 ("bit_or", 2): lambda a, b: a | b, ("bit_xor", 2): lambda a, b: a ^ b,
                 ("get_elem?", 2): lambda a, i: ("Some", a[i]) if i < len(a) else None}
        if (known, len(arguments)) in table:
            return table[(known, len(arguments))](*(of(a) for a in arguments))
    raise NotCovered(f"'{node.text or op}' can't be worked out")
