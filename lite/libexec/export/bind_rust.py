"""The Rust crate: std only. It holds the library, and loads it at the first call."""
from bind_c import contract_lines, result_type
from model import FIRST_ROOM, NO_ROOM, OTHER, camel, check_names, is_float, safe

WORDS = set("""as break const continue crate else enum extern false fn for if impl in let loop match mod move mut pub ref return self static
struct super trait true type unsafe use where while async await dyn abstract become box do final macro override priv typeof unsized
virtual yield try gen""".split())

OWN_NAMES = set("""Api OnceLock String Vec Option Some None Ok Err Result Clone Copy Debug PartialEq Eq Hash Default Box Self Drop Fn
FnMut FnOnce Send Sync Sized From Into Iterator""".split())

LOADER = """
mod library {{
    use std::ffi::{{c_char, c_int, c_uint, c_void, CStr}};

    extern "C" {{
        fn memfd_create(name: *const c_char, flags: c_uint) -> c_int;
        fn write(file: c_int, data: *const c_void, size: usize) -> isize;
        fn dlopen(path: *const c_char, flags: c_int) -> *mut c_void;
        fn dlsym(library: *mut c_void, name: *const c_char) -> *mut c_void;
        fn dlerror() -> *const c_char;
    }}

    /// The joined library, which `rattle-litewait export` made.
    static BYTES: &[u8] = include_bytes!("../lib{name}.so");

    /// Loads it from memory, so that a program needs no other file beside it.
    pub fn load() -> *mut c_void {{
        // SAFETY: each pointer is to memory that lives through its call, and the library's own start has no conditions.
        unsafe {{
            let file = memfd_create(b"{name}\\0".as_ptr().cast(), 1);
            assert!(file >= 0, "{name}: memfd_create failed: {{}}", std::io::Error::last_os_error());
            let mut rest = BYTES;
            while !rest.is_empty() {{
                let count = write(file, rest.as_ptr().cast(), rest.len());
                assert!(count > 0, "{name}: write failed: {{}}", std::io::Error::last_os_error());
                rest = &rest[count as usize..];
            }}
            let path = format!("/proc/self/fd/{{file}}\\0");
            let library = dlopen(path.as_ptr().cast(), 2);
            if library.is_null() {{
                panic!("{name}: dlopen failed: {{}}", CStr::from_ptr(dlerror()).to_string_lossy());
            }}
            // The file stays open: dlopen knows a library by its path, so the next one to load can't have this number.
            library
        }}
    }}

    pub fn find(library: *mut c_void, name: &CStr) -> *mut c_void {{
        // SAFETY: `library` came from `load`, which never closes it.
        let found = unsafe {{ dlsym(library, name.as_ptr()) }};
        assert!(!found.is_null(), "{name}: the library has no {{name:?}}");
        found
    }}
}}
"""


def crossing(value):
    return "u32" if value.kind == "enum" else value.name


def rust_type(value):
    if value.is_buffer:
        return "String" if value.is_text else f"Vec<{value.item}>"
    return value.enum.name if value.kind == "enum" else value.name


def shape_type(shape):
    if shape.kind == "struct":
        return shape.struct.name
    kinds = [rust_type(value) for _, _, value in shape.parts]
    return kinds[0] if shape.kind == "one" else f"({', '.join(kinds)}{',' if len(kinds) == 1 else ''})"


def pointer_type(export):
    params = []
    for param in export.params:
        if param.how == "leaf":
            params.append(crossing(param.value))
        elif param.how == "struct":
            params += [crossing(value) for _, value in param.parts]
        else:
            params += [f"*const {param.value.item}", "usize"]
    for _, value in export.outputs:
        params += [f"*mut {value.item}", "usize"]
    result = f" -> {struct_name(export)}" if not export.is_direct else f" -> {crossing(export.ok.parts[0][2])}" if export.ok.parts else ""
    return f"unsafe extern \"C\" fn({', '.join(params)}){result}"


def struct_name(export):
    return camel(result_type(export), first_up=True)


def function(export, library):
    text = "\n" + "".join(f"/// {line}".rstrip() + "\n" for line in ["```text", *contract_lines(export, library), "```"])
    params, args, before = [], [], ""
    for param in export.params:
        name = safe(param.name, WORDS)
        if param.how == "leaf":
            params.append(f"{name}: {rust_type(param.value)}")
            args.append(f"{name} as u32" if param.value.kind == "enum" else name)
        elif param.how == "struct":
            params.append(f"{name}: {'&' if param.by_ref else ''}{param.struct.name}")
            args += [f"{name}.{safe(field, WORDS)}" + (" as u32" if value.kind == "enum" else "") for field, value in param.parts]
        else:
            params.append(f"{name}: " + ("&str" if param.value.is_text else f"&[{param.value.item}]"))
            args += [f"{name}.as_ptr()", f"{name}.len()"]

    def value_of(c_name, value):
        if value.is_buffer:
            return f"String::from_utf8(rl_out_{c_name}).expect(\"the library's text is UTF-8\")" if value.is_text else f"rl_out_{c_name}"
        return f"{value.enum.name}::ALL[rl_it.{c_name} as usize]" if value.kind == "enum" else f"rl_it.{c_name}"

    def whole(shape):
        values = [value_of(c_name, value) for _, c_name, value in shape.parts]
        if shape.kind == "struct":
            return f"{shape.struct.name} {{ {', '.join(f'{safe(name, WORDS)}: {value}' for (name, _, _), value in zip(shape.parts, values))} }}"
        return values[0] if shape.kind == "one" else f"({', '.join(values)}{',' if len(values) == 1 else ''})"

    result = shape_type(export.ok)
    if export.wrap == "option":
        result = f"Option<{result}>"
    if export.wrap == "result":
        result = f"Result<{result}, {shape_type(export.other)}>"
    text += f"pub fn {safe(export.name, WORDS)}({', '.join(params)})" + (f" -> {result}" if result != "()" else "") + " {\n" + before
    safety = "    // SAFETY: the pointers are to memory that the borrows keep, with its true length, and the library keeps none.\n"
    if export.is_direct:
        return text + safety + f"    unsafe {{ (rl_api().{export.name})({', '.join(args)}) }}\n}}\n"
    outs = export.outputs
    if outs:
        for c_name, value in outs:
            zero = "0.0" if is_float(value.item) else "0"
            text += f"    let mut rl_out_{c_name} = vec![{zero}{value.item}; {FIRST_ROOM}];\n"
            args += [f"rl_out_{c_name}.as_mut_ptr()", f"rl_out_{c_name}.len()"]
        text += "    let rl_it = loop {\n    " + safety + f"        let rl_it = unsafe {{ (rl_api().{export.name})({', '.join(args)}) }};\n"
        text += f"        if rl_it.status != {NO_ROOM} {{\n            break rl_it;\n        }}\n"
        for c_name, value in outs:
            zero = "0.0" if is_float(value.item) else "0"
            text += f"        rl_out_{c_name}.resize(rl_out_{c_name}.len().max(rl_it.{c_name}_len), {zero});\n"
        text += "    };\n" + "".join(f"    rl_out_{c_name}.truncate(rl_it.{c_name}_len);\n" for c_name, _ in outs)
    else:
        text += safety + f"    let rl_it = unsafe {{ (rl_api().{export.name})({', '.join(args)}) }};\n"
    if export.wrap == "option":
        return text + f"    if rl_it.status == {OTHER} {{ None }} else {{ Some({whole(export.ok)}) }}\n}}\n"
    if export.wrap == "result":
        return text + f"    if rl_it.status == {OTHER} {{ Err({whole(export.other)}) }} else {{ Ok({whole(export.ok)}) }}\n}}\n"
    return text + f"    {whole(export.ok)}\n}}\n"


def files(library, version):
    check_names("Rust", OWN_NAMES, [(f"the type `{it.name}`", it.name) for it in library.enums + library.structs]
                + [(f"the result of `{it.name}`", struct_name(it)) for it in library.exports if not it.is_direct])
    check_names("Rust", {"rl_api", "is_proved"}, [(f"the function `{it.name}`", safe(it.name, WORDS)) for it in library.exports])
    text = (f"//! {library.name}, a Rattle library. {library.proof}. Written by `rattle-litewait export`.\n//!\n"
            "//! PROVED is about the crate's source. The compiled library, and this file, aren't proved.\n"
            "//! Any thread may call these functions, and many at once.\n\n"
            "#![allow(clippy::all, clippy::pedantic)]\n\nuse std::sync::OnceLock;\n" + LOADER.format(name=library.name))
    text += "\nstruct Api {\n    is_proved: unsafe extern \"C\" fn() -> bool,\n"
    text += "".join(f"    {it.name}: {pointer_type(it)},\n" for it in library.exports) + "}\n\n"
    text += ("fn rl_api() -> &'static Api {\n    static API: OnceLock<Api> = OnceLock::new();\n    API.get_or_init(|| {\n"
             "        let library = library::load();\n        // SAFETY: these are the types that the same export gave the library's functions.\n"
             "        unsafe {\n            Api {\n")
    for field, symbol in [("is_proved", f"{library.prefix}_is_proved"), *((it.name, it.symbol) for it in library.exports)]:
        text += f"                {field}: std::mem::transmute(library::find(library, c\"{symbol}\")),\n"
    text += ("            }\n        }\n    })\n}\n\n/// Whether Rattle proved the crate's source when this was made. The library itself says so.\n"
             "pub fn is_proved() -> bool {\n    // SAFETY: it takes nothing.\n    unsafe { (rl_api().is_proved)() }\n}\n")
    for enum in library.enums:
        names = [safe(it, WORDS) for it in enum.variants]
        text += (f"\n#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]\npub enum {enum.name} {{\n" + "".join(f"    {it},\n" for it in names)
                 + f"}}\n\nimpl {enum.name} {{\n    pub const ALL: [{enum.name}; {len(names)}] = [{', '.join(f'{enum.name}::{it}' for it in names)}];\n}}\n")
    seen = {}
    for export in library.exports:
        for param in export.params:
            if param.how == "struct":
                seen.setdefault(param.struct.name, param.parts)
        for shape in filter(None, (export.ok, export.other)):
            if shape.kind == "struct":
                seen[shape.struct.name] = [(name, value) for name, _, value in shape.parts]
    for name, parts in seen.items():
        copy = "" if any(value.is_buffer for _, value in parts) else "Copy, "
        text += f"\n#[derive(Clone, {copy}Debug, PartialEq)]\npub struct {name} {{\n" + "".join(
            f"    pub {safe(field, WORDS)}: {rust_type(value)},\n" for field, value in parts) + "}\n"
    for export in library.exports:
        if not export.is_direct:
            text += f"\n#[repr(C)]\nstruct {struct_name(export)} {{\n    status: u32,\n" + "".join(
                f"    {c_name}_len: usize,\n" if value.is_buffer else f"    {c_name}: {crossing(value)},\n" for c_name, value in export.fields) + "}\n"
        text += function(export, library)
    cargo = (f'[package]\nname = "{library.name}"\nversion = "{version}"\nedition = "2021"\nrust-version = "1.77"\n'
             f'description = "A Rattle library ({library.proof})"\ninclude = ["src/**", "*.so"]\n\n[workspace]\n')
    return {"Cargo.toml": cargo, "src/lib.rs": text}
