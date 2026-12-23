"""The C header, and the C code that the Node.js and Java glue share."""
import re

from model import FIRST_ROOM, FLOATS, NO_ROOM, NO_SUCH_VARIANT, NOT_TEXT, NUMBERS, OK, OTHER, check_distinct, check_names, safe

C_WORDS = set("""auto break case char const constexpr continue default do double else enum extern float for goto if inline int
long nullptr register restrict return short signed sizeof static struct switch typedef typeof union unsigned void volatile while bool
true false and and_eq asm bitand bitor catch class compl concept const_cast consteval constinit co_await co_return co_yield
decltype delete dynamic_cast explicit export friend mutable namespace new noexcept not not_eq operator or or_eq private protected
public reinterpret_cast requires static_assert static_cast template this thread_local throw try typeid typename using virtual
wchar_t xor xor_eq""".split())

MACROS = {"RATTLE_STATUS", "RATTLE_OK", "RATTLE_OTHER", "RATTLE_NOT_TEXT", "RATTLE_NO_ROOM", "RATTLE_NO_VARIANT"}

C_TYPES = {"usize": "size_t", "isize": "ptrdiff_t", "f32": "float", "f64": "double",
           **{f"{sign}{bits}": f"{'u' if sign == 'u' else ''}int{bits}_t" for sign in "ui" for bits in (8, 16, 32, 64)}}


def c_type(value):
    return {"bool": "bool", "enum": "uint32_t"}.get(value.kind) or C_TYPES[value.name]


def result_type(export):
    if export.is_direct:
        return c_type(export.ok.parts[0][2]) if export.ok.parts else "void"
    return f"{export.symbol}_result"


def inputs(export):
    """The C parameters that go in, as (type, name)."""
    found = []
    for param in export.params:
        if param.how == "leaf":
            found.append((c_type(param.value) + " ", safe(param.name, C_WORDS)))
        elif param.how == "struct":
            found += [(c_type(value) + " ", f"{param.name}_{name}") for name, value in param.parts]
        else:
            item = "char" if param.value.is_text else C_TYPES[param.value.item]
            found += [(f"const {item} *", safe(param.name, C_WORDS)), ("size_t ", f"{param.name}_len")]
    return found


def outputs(export):
    found = []
    for c_name, value in export.outputs:
        found += [(f"{'char' if value.is_text else C_TYPES[value.item]} *", f"out_{c_name}"), ("size_t ", f"out_{c_name}_room")]
    return found


def prototype(export, name=None):
    params = inputs(export) + outputs(export)
    check_distinct([(f"{index}: {it}", it) for index, (_, it) in enumerate(params)], f"C, the parameters of `{export.name}`")
    return f"{result_type(export)} {name or export.symbol}({', '.join(a + b for a, b in params) or 'void'})"


def spaced(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)


def constant(library, enum, variant):
    return f"{library.prefix}_{spaced(enum.name)}_{spaced(variant)}".upper()


def comment(lines, start=" * ", first="/**", last=" */"):
    return "\n".join([first, *((start + line.replace("*/", "* /")).rstrip() for line in lines), last]) + "\n"


def contract_lines(export, library):
    """The author's words and contract, for the documentation in every language."""
    lines = [line.strip() for line in export.function.doc]
    lines += [""] if lines else []
    lines.append("Rattle: " + export.function.signature)
    for kind, label, text in export.function.clauses if export.carried else []:   # only what the wrapper's proof bears out
        lines.append(f"  {' '.join(filter(None, [kind, label]))} {{ {' '.join(text.split())} }}")
    if export.function.clauses and not export.carried:
        lines.append("  Its contract is left out: the C function couldn't be proved to meet it.")
    lines.append("")
    if library.is_proved:
        said = "PROVED of the source, for all arguments: it has no undefined behaviour"
        said += ", never panics and always ends." if export.is_total else \
            " and never panics." if export.never_panics else ". It may panic, which ENDS THIS PROCESS (SIGILL), or never return."
    else:
        said = "UNPROVED: nobody checked that this meets its contract or is safe. A panic ENDS THIS PROCESS (SIGILL)."
    return [*lines, said]


def header(library):
    guard = f"RATTLE_{library.prefix.upper()}_H"
    names = [("the package's own function", f"{library.prefix}_is_proved")]
    for export in library.exports:
        names.append((f"the function `{export.name}`", export.symbol))
        if not export.is_direct:
            names.append((f"the result of `{export.name}`", result_type(export)))
    for enum in library.enums:
        names += [(f"`{enum.name}::{it}`", constant(library, enum, it)) for it in enum.variants]
    check_names("C", MACROS | {guard}, names)
    text = comment([
        f"{library.name}: C functions of a Rattle crate, written by `rattle-litewait export`. {library.proof}.",
        "",
        "Each list or text goes in as a pointer and a length, in elements. NULL is fine if the length is 0. Pointers have",
        "to be aligned, and nothing may write to that memory during the call. Outputs may not overlap inputs or each other.",
        "",
        "A function with a list or a text in its result takes `out_X` and `out_X_room`, the memory that it may fill and that",
        "memory's size in elements. If `status` is NO_ROOM, nothing usable was written, and `X_len` says how much it needs:",
        "call again with that much. The library keeps no pointer and hands none out, so there is nothing to free.",
        "",
        "Any thread may call these, and many at once. Don't call them from a signal handler, or `longjmp` past them.",
        "Only the length of the memory that you name, and what you pass, are up to you: C can't check those.",
    ])
    text += (f"#ifndef {guard}\n#define {guard}\n\n#include <stdbool.h>\n#include <stddef.h>\n#include <stdint.h>\n\n"
             "#ifdef __cplusplus\nextern \"C\" {\n#endif\n\n"
             "/* The values of a result's `status`. */\n#ifndef RATTLE_STATUS\n#define RATTLE_STATUS\n"
             f"#define RATTLE_OK {OK}            /* the result is in `value` */\n"
             f"#define RATTLE_OTHER {OTHER}         /* None, or an Err, which is in `error` */\n"
             f"#define RATTLE_NOT_TEXT {NOT_TEXT}      /* an input text wasn't UTF-8, and the function wasn't called */\n"
             f"#define RATTLE_NO_ROOM {NO_ROOM}       /* an output needs more room */\n"
             f"#define RATTLE_NO_VARIANT {NO_SUCH_VARIANT}    /* a number stood for no variant, and the function wasn't called */\n"
             "#endif\n\n"
             f"/* Whether Rattle proved the crate's source when this library was made. The compiled library isn't proved. */\n"
             f"bool {library.prefix}_is_proved(void);\n")
    for enum in library.enums:
        names = [constant(library, enum, variant) for variant in enum.variants]
        text += f"\n/* {enum.name}, as a uint32_t */\nenum {{ {', '.join(f'{name} = {i}' for i, name in enumerate(names))} }};\n"
    for export in library.exports:
        text += "\n" + comment(contract_lines(export, library))
        if not export.is_direct:
            text += "typedef struct {\n    uint32_t status;\n"
            for c_name, value in export.fields:
                note = f"  /* {value.enum.name} */" if not value.is_buffer and value.kind == "enum" else ""
                text += f"    {'size_t' if value.is_buffer else c_type(value)} {c_name}{'_len' if value.is_buffer else ''};{note}\n"
            text += f"}} {result_type(export)};\n"
        text += prototype(export) + ";\n"
    return text + "\n#ifdef __cplusplus\n}\n#endif\n\n#endif\n"


def with_room(library):
    """For glue: calls each function that has outputs with enough room. False means that there was no memory."""
    text = ""
    for export in library.exports:
        outs = export.outputs
        if not outs:
            continue
        params = inputs(export) + [(f"{C_TYPES[value.item]} **", f"out_{c_name}") for c_name, value in outs]
        text += (f"\nstatic bool call_{export.symbol}({', '.join(a + b for a, b in params)}{', ' if params else ''}"
                 f"{result_type(export)} *result) {{\n")
        for c_name, _ in outs:
            text += f"    size_t room_{c_name} = {FIRST_ROOM};\n    *out_{c_name} = NULL;\n"
        text += "    for (;;) {\n"
        for c_name, _ in outs:
            text += (f"        if (!*out_{c_name}) *out_{c_name} = room_{c_name} > SIZE_MAX / 8 ? NULL "
                     f": malloc(room_{c_name} * sizeof **out_{c_name});\n")
        frees = " ".join(f"free(*out_{c_name});" for c_name, _ in outs)
        text += f"        if ({' || '.join(f'!*out_{c_name}' for c_name, _ in outs)}) {{\n            {frees}\n            return false;\n        }}\n"
        args = [name for _, name in inputs(export)]
        for c_name, value in outs:
            args += [f"{'(char *)' if value.is_text else ''}*out_{c_name}", f"room_{c_name}"]
        text += f"        *result = {export.symbol}({', '.join(args)});\n        if (result->status != RATTLE_NO_ROOM) return true;\n"
        for c_name, _ in outs:
            text += (f"        if (result->{c_name}_len > room_{c_name}) {{\n            free(*out_{c_name});\n"
                     f"            *out_{c_name} = NULL;\n            room_{c_name} = result->{c_name}_len;\n        }}\n")
        text += "    }\n}\n"
    return text


def files(library):
    return {f"{library.name}.h": header(library)}


assert set(C_TYPES) == set(NUMBERS) and set(FLOATS) <= set(NUMBERS)
