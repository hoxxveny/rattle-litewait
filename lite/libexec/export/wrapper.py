"""Writes the wrapper crate: one `extern "C" fn` for each export, which only calls the author's function. A small crate
above it, which nothing is claimed of, gives a library the standard heap.

Rattle proves an `extern "C" fn` like any other. So these functions have no `requires`, and their theorem says that
no argument that a caller can pass breaks the author's function. They hold no `unsafe` code, hand out no pointer and
keep none: a caller gives the room for each list or text, and gets its length back.
"""
import itertools
import re

from model import ExportError, NO_ROOM, NO_SUCH_VARIANT, NOT_TEXT, OK, OTHER, camel, is_float, is_signed

MOST_CASES = 24   # a contract isn't repeated if that takes more cases than this

PROOFS = """-- Written by rattle-litewait export.
from Rattle.core.specs.Lemmas.Auto use auto
from native.List use take_left

pub ruleset default_tactic = (auto, take_left)
"""

HEADER = """// Written by rattle-litewait export: C functions for the crate `{crate}`.
// {proof}
//
// An error gives a `status`: 1 is None or Err, 2 is text that isn't UTF-8, 3 is too little room for an output, whose
// length then says how much it needs, and 4 is a number that stands for no variant.
"""

ALLOCATOR = """// Written by rattle-litewait export. A program's `main` gets this heap by default, and a library has to name it.
use std::alloc::Heap;

#[global_allocator]
static HEAP: Heap = Heap;
"""

PUT = """
/// Copies all of `source`, or nothing if there is too little room.
#[total]
fn put<T: Copy>(source: &[T], to: &mut [T]) -> usize
    ensures size {{ result ≡ length source.now }}{ensures}
{{
    let size = source.len();
    if size <= to.len() {{
        to.split_at_mut(size).0.copy_from_slice(source);
    }}
    size
}}
"""
STORED = "\n    ensures stored { length source.now ≤ length to.old → take (length source.now) to.new ≡ source.now }"


def result_name(export):
    return camel(export.symbol, first_up=True) + "Result"


def crossing(value):
    """The type that a fixed-size value has in C's structs and parameters."""
    return "u32" if value.kind == "enum" else value.name


def zero(value):
    if value.is_buffer:
        return "0"
    return "false" if value.kind == "bool" else "0.0" if is_float(value.name) else "0"


def field_name(c_name, value):
    return f"{c_name}_len" if value.is_buffer else c_name


class Wrapper:
    def __init__(self, library):
        self.library = library
        self.lines = []       # (first line, last line, export), to find whom an error is about
        self.imports = []

    def path(self, item):
        return f"{self.library.name}::{item.path}"

    def files(self):
        """The wrapper crate's files, by their path."""
        return {"src/lib.rt": self.source(), "proofs/Lib.antt": PROOFS}

    def source(self):
        library = self.library
        proof = ("Rattle proved that they are safe to call with any arguments, as far as their types allow."
                 if library.is_proved else "UNPROVED: they break no contract of the crate, but nobody checked that the crate meets those.")
        text = HEADER.format(crate=library.name, proof=proof)
        self.imports, functions = [], []
        for export in library.exports:
            functions.append((export, self.function(export)))
        if self.imports:
            text += "\n" + "".join(f"ghost {{ {line} }};\n" for line in dict.fromkeys(self.imports))
        if any(export.outputs for export in library.exports):
            text += PUT.format(ensures=STORED)
        text += ("\n/// Whether the crate and these functions were proved when this library was made.\n#[total]\n#[unsafe(no_mangle)]\n"
                 f"pub extern \"C\" fn {library.prefix}_is_proved() -> bool {{\n    {str(library.is_proved).lower()}\n}}\n")
        self.lines = []
        for export, body in functions:
            first = text.count("\n") + 1
            text += body
            self.lines.append((first, text.count("\n"), export))
        return text

    # -- one function
    def function(self, export):
        text = "\n"
        if not export.is_direct:
            text += f"#[repr(C)]\n#[derive(Clone, Copy)]\npub struct {result_name(export)} {{\n    pub status: u32,\n"
            for c_name, value in export.fields:
                text += f"    pub {field_name(c_name, value)}: {'usize' if value.is_buffer else crossing(value)},\n"
            text += "}\n\n"

        marks = ["#[total]"] if export.is_total else ["#[never_panics]"] if export.never_panics else []
        if export.unconfined:
            marks.append("#[unconfined]")
        params = self.params(export)
        result = result_name(export)
        if export.is_direct:
            result = crossing(export.ok.parts[0][2]) if export.ok.parts else ""
        text += "".join(f"{mark}\n" for mark in marks) + "#[unsafe(no_mangle)]\n"
        text += f"pub extern \"C\" fn {export.symbol}({', '.join(params)})" + (f" -> {result}" if result else "") + "\n"
        text += "".join(f"    {head} {{ {clause} }}\n" for head, clause in self.clauses(export))
        return text + "{\n" + self.body(export) + "}\n"

    def params(self, export):
        params = []
        for param in export.params:
            if param.how == "leaf":
                params.append(f"{param.name}: {crossing(param.value)}")
            elif param.how == "struct":
                params += [f"{param.name}_{name}: {crossing(value)}" for name, value in param.parts]
            else:
                params.append(f"{param.name}: &[{param.value.item}]")
        return params + [f"out_{c_name}: &mut [{value.item}]" for c_name, value in export.outputs]

    def failure(self, export, status):
        fields = [f"{field_name(c_name, value)}: {zero(value)}" for c_name, value in export.fields]
        return f"{result_name(export)} {{ {', '.join([f'status: {status}', *fields])} }}"

    def from_number(self, export, name, value):
        """Turns the number of a variant into that variant."""
        arms = [f"{index} => {self.path(value.enum)}::{variant}," for index, variant in enumerate(value.enum.variants)]
        return f"match {name} {{ {' '.join(arms)} _ => return {self.failure(export, NO_SUCH_VARIANT)} }}"

    def body(self, export):
        text, args = "", []
        for param in export.params:
            name = param.name
            if param.how in ("text", "string"):
                text += (f"    let {name} = match std::str::from_utf8({name}) {{\n        Ok(rl_text) => rl_text,\n"
                         f"        Err(_) => return {self.failure(export, NOT_TEXT)},\n    }};\n")
                if param.how == "string":
                    text += f"    let {name} = String::from({name});\n"
            elif param.how == "vec":
                text += f"    let {name} = {name}.to_vec();\n"
            elif param.how == "leaf" and param.value.kind == "enum":
                text += f"    let {name} = {self.from_number(export, name, param.value)};\n"
            elif param.how == "struct":
                fields = []
                for field, value in param.parts:
                    if value.kind == "enum":
                        text += f"    let {name}_{field} = {self.from_number(export, f'{name}_{field}', value)};\n"
                    fields.append(f"{field}: {name}_{field}")
                text += f"    let {name} = {self.path(param.struct)} {{ {', '.join(fields)} }};\n"
            args.append(f"&{name}" if param.by_ref else name)
        call = f"{self.path(export.function)}({', '.join(args)})"
        if export.is_direct:
            return text + f"    {call}\n"
        for c_name, _ in export.outputs:
            text += f"    let rl_room_{c_name} = out_{c_name}.len();\n"
        if export.wrap is None:
            return text + f"    let rl_it = {call};\n" + self.arm(export, export.ok, OK, "    ")
        good, bad = ("Some(rl_it)", "None") if export.wrap == "option" else ("Ok(rl_it)", "Err(rl_it)")
        other = self.arm(export, export.other, OTHER, "            ") if export.other else f"            {self.failure(export, OTHER)}\n"
        return (text + f"    match {call} {{\n        {good} => {{\n{self.arm(export, export.ok, OK, '            ')}        }}\n"
                f"        {bad} => {{\n{other}        }}\n    }}\n")

    def arm(self, export, shape, status, indent):
        """Takes `rl_it` apart, and gives the C struct for it."""
        text = ""
        names = {name: f"rl_{c_name}" for name, c_name, _ in shape.parts}
        if shape.kind == "one":
            text += f"{indent}let {names['']} = rl_it;\n"
        elif shape.kind == "tuple":
            text += f"{indent}let ({', '.join(names.values())},) = rl_it;\n"
        elif shape.kind == "struct":
            text += f"{indent}let {self.path(shape.struct)} {{ {', '.join(f'{k}: {v}' for k, v in names.items())} }} = rl_it;\n"
        else:
            text += f"{indent}let _ = rl_it;\n"
        given, room = {}, []
        for _, c_name, value in shape.parts:
            local = f"rl_{c_name}"
            if value.is_buffer:
                text += (f"{indent}let rl_size_{c_name} = put({local}.{'as_bytes' if value.is_text else 'as_slice'}(), "
                         f"out_{c_name});\n")
                room.append(f"rl_size_{c_name} <= rl_room_{c_name}")
                given[c_name] = f"rl_size_{c_name}"
            elif value.kind == "enum":
                arms = [f"{self.path(value.enum)}::{variant} => {index}" for index, variant in enumerate(value.enum.variants)]
                given[c_name] = f"match {local} {{ {', '.join(arms)} }}"
            else:
                given[c_name] = local
        said = f"if {' && '.join(room)} {{ {status} }} else {{ {NO_ROOM} }}" if room else str(status)
        text += f"{indent}{result_name(export)} {{\n{indent}    status: {said},\n"
        for c_name, value in export.fields:
            text += f"{indent}    {field_name(c_name, value)}: {given.get(c_name, zero(value))},\n"
        return text + f"{indent}}}\n"

    # -- the contract, said again about what crosses
    def clauses(self, export):
        """Pairs of a clause's head and text. The author's text stays as it is, under a `let` for what C sees otherwise."""
        clauses = export.repeated = []
        if not export.is_direct:
            last = NO_SUCH_VARIANT if export.can_refuse else NO_ROOM if export.outputs else OTHER if export.wrap else OK
            # The bindings go by this, so it stays even where the contract isn't said again.
            clauses.append(("ensures status", f"result.status ≤ {last}"))
        if not export.carried:
            return clauses
        cases = list(self.cases(export))
        written = [(label, text) for kind, label, text in export.function.clauses if kind == "ensures"]
        if written and len(cases) > MOST_CASES:
            raise ExportError(f"{export.function.where}: `{export.name}`'s contract would take {len(cases)} cases to say again about C's values, "
                              "for all the variants of its enums. With --safety-only it is exported without it")
        for kind, _, text in export.function.clauses:
            if kind in ("panics_only_if", "total_if"):
                inputs = {(tuple(conditions), tuple(lets), tuple(change)) for conditions, lets, change in self.input_cases(export)}
                if len(inputs) > 1:
                    raise ExportError(f"{export.function.where}: `{export.name}`'s `{kind}` can't be said again about the number that an enum "
                                      "crosses as. With --safety-only it is exported without it")
                _, lets, change = inputs.pop()
                clauses.append((kind, "".join(f"let {it} in " for it in lets) + self.changed(text, change)))
        if export.function.clauses:
            self.imports += [line.rstrip(";") for line in export.function.imports if line.startswith(("from ", "use "))]
        for number, (label, text) in enumerate(written):
            for index, (conditions, lets, change) in enumerate(cases):
                name = f"ensures {label or 'clause'}_{number}_{index}"
                clauses.append((name, "".join(f"{it} → " for it in conditions) + "".join(f"let {it} in " for it in lets)
                                + self.changed(text, change)))
        return clauses

    def changed(self, text, change):
        for old, new in change:
            text = re.sub(rf"(?<![\w.«'-]){re.escape(old)}(?![\w»'-])", new, text)

        # In a clause, `specs` and `types` are the author's crate's, so here they need another name.
        def module(match):
            self.imports.append(f"use Rattle.{self.library.name}.{match.group(1)} as author_{match.group(1)}")
            return f"author_{match.group(1)}."
        # A clause needs its text on one line, as it now starts beside other words.
        return " ".join(re.sub(r"(?<![\w.])(specs|types)\.", module, text).split())

    def type_name(self, item):
        self.imports.append(f"from Rattle.{self.library.name}.types use {'-'.join((*item.module, item.name))}"
                            + (f" as {item.name}" if item.module else ""))
        return item.name

    def antt_type(self, value):
        if value.is_buffer:
            return f"(List {self.number(value.item)})"
        if value.kind == "enum":
            return self.type_name(value.enum)
        return "Bool" if value.kind == "bool" else self.number(value.name)

    def number(self, name):
        if is_float(name):
            self.imports.append("from RattleIeee.Float use Float")
            return "Float"
        return "ℤ" if is_signed(name) else "ℕ"

    def variants(self, values):
        """For (name, Leaf) pairs, each choice of variants: conditions on the numbers, and the text of each value."""
        enums = [(name, value.enum) for name, value in values if not value.is_buffer and value.kind == "enum"]
        for choice in itertools.product(*(enumerate(enum.variants) for _, enum in enums)):
            conditions = [f"{name} ≡ {index}" for (name, _), (index, _) in zip(enums, choice)]
            yield conditions, {name: f"{self.type_name(enum)}.{variant}" for (name, enum), (_, variant) in zip(enums, choice)}

    def values_of(self, shape):
        """The type of a shape, and for each choice of variants its conditions and its value."""
        def text_of(c_name, value, chosen):
            if value.is_buffer:
                return f"take result.{c_name}_len out_{c_name}.new"
            return chosen.get(f"result.{c_name}", f"result.{c_name}")

        kinds = [self.antt_type(value) for _, _, value in shape.parts]
        if shape.kind == "unit":
            a_type = "⊤"
        elif shape.kind == "struct":
            a_type = self.type_name(shape.struct)
        else:
            a_type = f"({' × '.join(kinds)})" if len(kinds) > 1 else kinds[0]
        for conditions, chosen in self.variants([(f"result.{c_name}", value) for _, c_name, value in shape.parts]):
            texts = [text_of(c_name, value, chosen) for _, c_name, value in shape.parts]
            if shape.kind == "unit":
                it = "tt"
            elif shape.kind == "struct":
                it = "record { " + "; ".join(f"{name} = {text}" for (name, _, _), text in zip(shape.parts, texts)) + " }"
            else:
                it = f"({' , '.join(texts)})"
            yield a_type, conditions, it

    def outcomes(self, export):
        """What `result` stands for in each case, as (conditions, let, changes to the text)."""
        if export.is_direct:
            yield [], [], []
            return
        change = [("result", "outcome")]
        ok = list(self.values_of(export.ok))
        if export.wrap is None:
            for a_type, conditions, it in ok:
                yield [f"result.status ≡ {OK}", *conditions], [f"outcome : {a_type} = {it}"], change
        elif export.wrap == "option":
            for a_type, conditions, it in ok:
                yield [f"result.status ≡ {OK}", *conditions], [f"outcome : Option {a_type} = Some ({it})"], change
            yield [f"result.status ≡ {OTHER}"], [f"outcome : Option {ok[0][0]} = None"], change
        else:
            other = list(self.values_of(export.other))
            whole = f"Result {ok[0][0]} {other[0][0]}"
            for _, conditions, it in ok:
                yield [f"result.status ≡ {OK}", *conditions], [f"outcome : {whole} = Ok ({it})"], change
            for _, conditions, it in other:
                yield [f"result.status ≡ {OTHER}", *conditions], [f"outcome : {whole} = Err ({it})"], change

    def cases(self, export):
        """Each case of the inputs and the result, as (conditions, lets, changes to the text)."""
        for conditions, lets, change in self.input_cases(export):
            for more, let, also in self.outcomes(export):
                yield [*conditions, *more], [*lets, *let], [*change, *also]

    def input_cases(self, export):
        numbers = []
        for param in export.params:
            if param.how == "leaf":
                numbers.append((param.name, param.value))
            elif param.how == "struct":
                numbers += [(f"{param.name}_{field}", value) for field, value in param.parts]
        for conditions, chosen in self.variants(numbers):
            lets, change = [], []
            for param in export.params:
                name = param.name
                if param.how == "leaf" and param.value.kind == "enum":
                    lets.append(f"given_{name} : {param.value.enum.name} = {chosen[name]}")
                    change.append((name, f"given_{name}"))
                elif param.how == "struct":
                    fields = "; ".join(f"{field} = {chosen.get(f'{name}_{field}', f'{name}_{field}')}" for field, _ in param.parts)
                    lets.append(f"given_{name} : {self.type_name(param.struct)} = record {{ {fields} }}")
                    change.append((f"{name}.now" if param.by_ref else name, f"given_{name}"))
                elif param.how in ("vec", "string"):
                    change.append((name, f"{name}.now"))
            yield conditions, lets, change

    def blame(self, message):
        """The exports that an error of Rattle's points at."""
        found = [int(line) for line in re.findall(r"--> (?:\./)?src/lib\.rt:(\d+)", message)]
        return [export for first, last, export in self.lines if any(first <= line <= last for line in found)]
