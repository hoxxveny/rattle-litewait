"""The Go package: cgo only. It holds the library, and loads it at the first call."""
from bind_c import C_TYPES, contract_lines, inputs, outputs, result_type
from model import FIRST_ROOM, NO_ROOM, NO_SUCH_VARIANT, NOT_TEXT, NUMBERS, OTHER, camel, check_distinct, check_names, is_float, is_signed, safe

WORDS = set("""break case chan const continue default defer else fallthrough for func go goto if import interface map package range return
select struct switch type var append cap clear close complex copy delete imag len make max min new panic print println real recover
string error bool byte rune int uint any nil true false iota result err C unsafe errors""".split())

GO_TYPES = {**{f"{sign}{bits}": f"{'u' if sign == 'u' else ''}int{bits}" for sign in "ui" for bits in (8, 16, 32, 64)},
            "usize": "uint", "isize": "int", "f32": "float32", "f64": "float64"}

LOADER = """// Loads the library from memory, so that a program needs no other file beside it. NULL means that it worked.
static const char *load(const void *data, size_t size) {{
    int file = memfd_create("{name}", 1);
    if (file < 0) return "memfd_create failed";
    while (size) {{
        ssize_t count = write(file, data, size);
        if (count <= 0) return "write failed";
        data = (const char *)data + count;
        size -= (size_t)count;
    }}
    char path[40];
    snprintf(path, sizeof path, "/proc/self/fd/%d", file);
    void *library = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!library) return dlerror();
    // The file stays open: dlopen knows a library by its path, so the next one to load can't have this number.
{finds}    return NULL;
}}
"""


def go_type(value):
    if value.is_buffer:
        return "string" if value.is_text else "[]" + GO_TYPES[value.item].replace("uint8", "byte")
    return value.enum.name if value.kind == "enum" else "bool" if value.kind == "bool" else GO_TYPES[value.name]


def c_go(name):
    return "C." + C_TYPES[name]


def shape_types(shape):
    if shape.kind == "struct":
        return [shape.struct.name]
    return [go_type(value) for _, _, value in shape.parts]


def function(export, library, name):
    params, args, before = [], [], ""
    for param in export.params:
        local = safe(camel(param.name), WORDS)
        if param.how == "leaf":
            params.append((param.name, local, go_type(param.value)))
            args.append(crossing(local, param.value))
        elif param.how == "struct":
            params.append((param.name, local, param.struct.name))
            args += [crossing(f"{local}.{camel(field, first_up=True)}", value) for field, value in param.parts]
        else:
            value = param.value
            params.append((param.name, local, go_type(value)))
            if value.is_text:
                before += f"\tin_{param.name} := []byte({local})\n"
            else:
                before += f"\tin_{param.name} := append([]{GO_TYPES[value.item]}(nil), {local}...) // a copy that no other goroutine can change\n"
            c_kind = "C.char" if value.is_text else c_go(value.item)
            args += [f"(*{c_kind})(unsafe.Pointer(unsafe.SliceData(in_{param.name})))", f"C.size_t(len(in_{param.name}))"]
    check_distinct([(original, local) for original, local, _ in params], "Go")

    oks = shape_types(export.ok)
    results = [*oks, "bool"] if export.wrap == "option" else list(oks)
    fails = export.wrap == "result" or export.can_refuse
    if fails:
        results.append("error")
    shown = f" ({', '.join(results)})" if len(results) > 1 else f" {results[0]}" if results else ""
    doc = [f"{name} is `{export.name}` in Rattle.", "", *contract_lines(export, library)]
    if export.wrap == "option":
        doc += ["", "The bool is false for None."]
    if export.wrap == "result":
        doc += ["", f"An Err is a *Rejected[{error_type(export)}]."]
    if export.can_refuse:
        doc += ["", "It gives ErrArgument for a string that isn't UTF-8, or a number that stands for no variant."]
    text = "\n" + "".join(f"// {line}".rstrip() + "\n" for line in doc)
    text += f"func {name}({', '.join(f'{local} {kind}' for _, local, kind in params)}){shown} {{\n\tstart_()\n{before}"
    call = f"C.call_{export.symbol}"
    if export.is_direct:
        if not export.ok.parts:
            return text + f"\t{call}({', '.join(args)})\n}}\n"
        return text + f"\treturn {from_c(f'{call}({chr(44).join(args)})', export.ok.parts[0][2])}\n}}\n"

    outs = export.outputs
    if outs:
        for c_name, value in outs:
            text += f"\tout_{c_name} := make([]{GO_TYPES[value.item]}, {FIRST_ROOM})\n"
            c_kind = "C.char" if value.is_text else c_go(value.item)
            args += [f"(*{c_kind})(unsafe.Pointer(&out_{c_name}[0]))", f"C.size_t(len(out_{c_name}))"]
        text += f"\tvar it_ C.{result_type(export)}\n\tfor {{\n\t\tit_ = {call}({', '.join(args)})\n\t\tif it_.status != {NO_ROOM} {{\n\t\t\tbreak\n\t\t}}\n"
        for c_name, value in outs:
            text += (f"\t\tif int(it_.{c_name}_len) > len(out_{c_name}) {{\n\t\t\tout_{c_name} = make([]{GO_TYPES[value.item]}, int(it_.{c_name}_len))\n\t\t}}\n")
        text += "\t}\n"
    else:
        text += f"\tit_ := {call}({', '.join(args)})\n"

    def one(c_name, value):
        if value.is_buffer:
            cut = f"out_{c_name}[:it_.{c_name}_len]"
            return f"string({cut})" if value.is_text else cut
        return from_c(f"it_.{c_field(c_name)}", value)

    def whole(shape):
        values = [one(c_name, value) for _, c_name, value in shape.parts]
        return [f"{shape.struct.name}{{{', '.join(values)}}}"] if shape.kind == "struct" else values

    empties = "".join(f"\tvar none_{index} {kind}\n" for index, kind in enumerate(oks)) if export.wrap or export.can_refuse else ""
    text += empties
    nones = [f"none_{index}" for index in range(len(oks))]
    if export.can_refuse:
        given = [*nones, "false"] if export.wrap == "option" else nones
        text += f"\tif it_.status == {NOT_TEXT} || it_.status == {NO_SUCH_VARIANT} {{\n\t\treturn {', '.join([*given, 'ErrArgument'])}\n\t}}\n"
    if export.wrap == "option":
        text += f"\tif it_.status == {OTHER} {{\n\t\treturn {', '.join([*nones, 'false', *(['nil'] if fails else [])])}\n\t}}\n"
    if export.wrap == "result":
        errors = whole(export.other)
        kind = error_type(export)
        error = f"{kind}{{{', '.join(errors)}}}" if export.other.kind == "tuple" else errors[0]
        text += f"\tif it_.status == {OTHER} {{\n\t\treturn {', '.join([*nones, f'&Rejected[{kind}]{{{error}}}'])}\n\t}}\n"
    values = whole(export.ok) + (["true"] if export.wrap == "option" else []) + (["nil"] if fails else [])
    return text + (f"\treturn {', '.join(values)}\n" if values else "") + "}\n"


def error_type(export):
    kinds = shape_types(export.other)
    return camel(export.name, first_up=True) + "Error" if export.other.kind == "tuple" else kinds[0]


GO_WORDS = set("""break case chan const continue default defer else fallthrough for func go goto if import interface map package range return
select struct switch type var""".split())


def c_field(name):
    return "_" + name if name in GO_WORDS else name   # how cgo names a field that is a word of Go's


def crossing(text, value):
    if value.kind == "bool":
        return f"C.bool({text})"
    return f"{'C.uint32_t' if value.kind == 'enum' else c_go(value.name)}({text})"


def from_c(text, value):
    return f"{go_type(value)}({text})"


def files(library, version):
    names = [(it.name, camel(it.name, first_up=True)) for it in library.exports]
    types = {it.name for it in library.enums + library.structs}
    names = [(name, go + "Of" if go in types else go) for name, go in names]
    check_names("Go", {"C", "Rejected", "ErrArgument", "IsProved"},
                [(f"the type `{it.name}`", it.name) for it in library.enums + library.structs]
                + [(f"`{enum.name}::{it}`", enum.name + it) for enum in library.enums for it in enum.variants]
                + [(f"the error of `{it.name}`", error_type(it)) for it in library.exports if it.other and it.other.kind == "tuple"]
                + [(f"the function `{name}`", go) for name, go in names])
    finds, calls = "", f"static bool (*at_{library.prefix}_is_proved)(void);\nstatic bool call_{library.prefix}_is_proved(void) {{ return at_{library.prefix}_is_proved(); }}\n"
    for symbol in [f"{library.prefix}_is_proved", *(it.symbol for it in library.exports)]:
        finds += f"    if (!(at_{symbol} = dlsym(library, \"{symbol}\"))) return \"the library has no {symbol}\";\n"
    for export in library.exports:
        params = inputs(export) + outputs(export)
        typed = ", ".join(a + b for a, b in params) or "void"
        result = result_type(export)
        calls += (f"static {result} (*at_{export.symbol})({typed});\nstatic {result} call_{export.symbol}({typed}) {{ "
                  f"{'' if result == 'void' else 'return '}at_{export.symbol}({', '.join(b for _, b in params)}); }}\n")
    text = (f"// Package {library.name} is a Rattle library. {library.proof}. Written by `rattle-litewait export`.\n//\n"
            "// PROVED is about the crate's source. The compiled library, and this file, aren't proved.\n"
            "// Any goroutine may call these functions, and many at once. It needs cgo.\n"
            f"package {library.name}\n\n/*\n#cgo linux LDFLAGS: -ldl\n#define _GNU_SOURCE\n#include \"{library.name}.h\"\n"
            "#include <dlfcn.h>\n#include <stdio.h>\n#include <sys/mman.h>\n#include <unistd.h>\n\n"
            + calls + "\n" + LOADER.format(name=library.name, finds=finds) + "*/\nimport \"C\"\n\nimport (\n\t_ \"embed\"\n\t\"errors\"\n\t\"fmt\"\n\t\"sync\"\n\t\"unsafe\"\n)\n\n"
            f"//go:embed lib{library.name}.so\nvar library []byte\n\nvar once sync.Once\n\n"
            "func start_() {\n\tonce.Do(func() {\n\t\tif problem := C.load(unsafe.Pointer(&library[0]), C.size_t(len(library))); problem != nil {\n"
            f"\t\t\tpanic(\"{library.name}: can't load the library: \" + C.GoString(problem))\n\t\t}}\n\t}})\n}}\n\n"
            "// IsProved says whether Rattle proved the crate's source when this was made. The library itself says so.\n"
            f"func IsProved() bool {{\n\tstart_()\n\treturn bool(C.call_{library.prefix}_is_proved())\n}}\n\n"
            "// ErrArgument is for an argument that can't be a value of its type in Rattle.\n"
            f"var ErrArgument = errors.New(\"{library.name}: an argument can't be a value of its type\")\n\n"
            "// Rejected is a function's Err.\ntype Rejected[E any] struct{ Err E }\n\n"
            "func (it *Rejected[E]) Error() string { return fmt.Sprintf(\"rejected: %v\", it.Err) }\n")
    for enum in library.enums:
        text += (f"\ntype {enum.name} uint32\n\nconst (\n"
                 + "".join(f"\t{enum.name}{it}{f' {enum.name} = iota' if i == 0 else ''}\n" for i, it in enumerate(enum.variants)) + ")\n\n"
                 f"func (it {enum.name}) String() string {{\n\tnames := [...]string{{{', '.join(chr(34) + it + chr(34) for it in enum.variants)}}}\n"
                 f"\tif int(it) < len(names) {{\n\t\treturn names[it]\n\t}}\n\treturn fmt.Sprintf(\"{enum.name}(%d)\", uint32(it))\n}}\n")
    seen = {}
    for export in library.exports:
        for param in export.params:
            if param.how == "struct":
                seen.setdefault(param.struct.name, param.parts)
        for shape in filter(None, (export.ok, export.other)):
            if shape.kind == "struct":
                seen[shape.struct.name] = [(name, value) for name, _, value in shape.parts]
        if export.other and export.other.kind == "tuple":
            text += f"\ntype {error_type(export)} struct {{\n" + "".join(f"\tItem{i} {kind}\n" for i, kind in enumerate(shape_types(export.other))) + "}\n"
    for name, parts in seen.items():
        check_distinct([(field, camel(field, first_up=True)) for field, _ in parts], "Go")
        text += f"\ntype {name} struct {{\n" + "".join(f"\t{camel(field, first_up=True)} {go_type(value)}\n" for field, value in parts) + "}\n"
    given = dict(names)
    text += "".join(function(export, library, given[export.name]) for export in library.exports)
    return {f"{library.name}.go": text, "go.mod": f"module {library.name}\n\ngo 1.21\n"}


assert set(GO_TYPES) == set(NUMBERS) and is_float("f64") and is_signed("i8")
