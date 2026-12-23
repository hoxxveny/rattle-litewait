"""The Node.js package: a Node-API addon with the library inside it, and a small JavaScript file that checks arguments."""
import json

from bind_c import C_TYPES, contract_lines, inputs, result_type, with_room
from model import NO_SUCH_VARIANT, NOT_TEXT, NUMBERS, OTHER, camel, check_distinct, check_names, is_float, is_signed, safe

WORDS = set("""await break case catch class const continue debugger default delete do else enum export extends false finally for function
if implements import in instanceof interface let new null package private protected public return static super switch this throw true try
typeof var void while with yield arguments eval undefined exports module require native Rejected""".split())

# The part of Node-API that the glue uses, so that it needs no Node.js headers. These are stable across versions.
GLUE = """// Written by rattle-litewait export: Node-API glue for {name}. No proof covers it. index.js checks the arguments first,
// and this checks their types again, so a wrong one throws even without it.
#include "{name}.h"

#include <stdlib.h>
#include <string.h>

typedef struct napi_env__ *napi_env;
typedef struct napi_value__ *napi_value;
typedef struct napi_callback_info__ *napi_callback_info;
typedef napi_value (*napi_callback)(napi_env, napi_callback_info);
typedef int napi_status;
extern napi_status napi_get_cb_info(napi_env, napi_callback_info, size_t *, napi_value *, napi_value *, void **);
extern napi_status napi_get_value_int64(napi_env, napi_value, int64_t *);
extern napi_status napi_get_value_double(napi_env, napi_value, double *);
extern napi_status napi_get_value_bool(napi_env, napi_value, bool *);
extern napi_status napi_get_value_bigint_int64(napi_env, napi_value, int64_t *, bool *);
extern napi_status napi_get_value_bigint_uint64(napi_env, napi_value, uint64_t *, bool *);
extern napi_status napi_is_typedarray(napi_env, napi_value, bool *);
extern napi_status napi_get_typedarray_info(napi_env, napi_value, int *, size_t *, void **, napi_value *, size_t *);
extern napi_status napi_create_int64(napi_env, int64_t, napi_value *);
extern napi_status napi_create_double(napi_env, double, napi_value *);
extern napi_status napi_get_boolean(napi_env, bool, napi_value *);
extern napi_status napi_create_bigint_int64(napi_env, int64_t, napi_value *);
extern napi_status napi_create_bigint_uint64(napi_env, uint64_t, napi_value *);
extern napi_status napi_create_string_utf8(napi_env, const char *, size_t, napi_value *);
extern napi_status napi_create_arraybuffer(napi_env, size_t, void **, napi_value *);
extern napi_status napi_create_typedarray(napi_env, int, size_t, napi_value, size_t, napi_value *);
extern napi_status napi_create_array_with_length(napi_env, size_t, napi_value *);
extern napi_status napi_set_element(napi_env, napi_value, uint32_t, napi_value);
extern napi_status napi_get_undefined(napi_env, napi_value *);
extern napi_status napi_create_function(napi_env, const char *, size_t, napi_callback, void *, napi_value *);
extern napi_status napi_set_named_property(napi_env, napi_value, const char *, napi_value);
extern napi_status napi_throw_type_error(napi_env, const char *, const char *);
extern napi_status napi_throw_error(napi_env, const char *, const char *);
extern napi_status napi_is_exception_pending(napi_env, bool *);

#define EXPORTED __attribute__((visibility("default")))

static inline napi_value failed(napi_env env) {{
    bool pending = false;
    napi_is_exception_pending(env, &pending);
    if (!pending) napi_throw_type_error(env, NULL, "an argument has the wrong type");
    return NULL;
}}

static inline bool get_array(napi_env env, napi_value value, int type, const void **data, size_t *length) {{
    bool is_array = false;
    int found;
    void *start = NULL;
    if (napi_is_typedarray(env, value, &is_array) || !is_array) return false;
    if (napi_get_typedarray_info(env, value, &found, length, &start, NULL, NULL) || found != type) return false;
    *data = start;
    if (!start) *length = 0;
    return true;
}}

static inline bool make_array(napi_env env, int type, const void *data, size_t length, size_t size, napi_value *out) {{
    void *start = NULL;
    napi_value buffer;
    if (length > SIZE_MAX / size || napi_create_arraybuffer(env, length * size, &start, &buffer)) return false;
    if (length) memcpy(start, data, length * size);
    return napi_create_typedarray(env, type, length, buffer, 0, out) == 0;
}}
"""

# napi_typedarray_type, and JavaScript's name for it
ARRAYS = {"i8": (0, "Int8Array"), "u8": (1, "Uint8Array"), "i16": (3, "Int16Array"), "u16": (4, "Uint16Array"), "i32": (5, "Int32Array"),
          "u32": (6, "Uint32Array"), "f32": (7, "Float32Array"), "f64": (8, "Float64Array"), "i64": (9, "BigInt64Array"),
          "isize": (9, "BigInt64Array"), "u64": (10, "BigUint64Array"), "usize": (10, "BigUint64Array")}

TS_NAMES = {"PROVED", "Rejected", "Error", "Array", "Object", "String", "Number", "Boolean", "BigInt", "Symbol", "Function",
            *(name for _, name in ARRAYS.values())}

SUPPORT = """
/** The function's Err. `error` is what it holds. */
class Rejected extends Error {
  constructor(error) {
    super(`rejected: ${typeof error === 'object' ? Object.values(error).join(', ') : String(error)}`);
    this.name = 'Rejected';
    this.error = error;
  }
}

function $int(name, value, low, high) {
  if (typeof value !== 'number') throw new TypeError(`${name} has to be a number, not a ${typeof value}`);
  if (!Number.isInteger(value) || value < low || value > high) {
    throw new RangeError(`${name} has to be a whole number from ${low} to ${high}, and it is ${value}`);
  }
  return value;
}

function $big(name, value, low, high) {
  if (Number.isSafeInteger(value)) value = BigInt(value);
  if (typeof value !== 'bigint') {
    throw new TypeError(`${name} has 64 bits, so it has to be a BigInt or a safe integer, and it is ${typeof value} ${String(value)}`);
  }
  if (value < low || value > high) throw new RangeError(`${name} has to be from ${low} to ${high}, and it is ${value}`);
  return value;
}

function $float(name, value, bits) {
  if (typeof value !== 'number') throw new TypeError(`${name} has to be a number, not a ${typeof value}`);
  if (bits === 32 && Number.isFinite(value) && !Number.isFinite(Math.fround(value))) {
    throw new RangeError(`${name} doesn't fit in an f32: ${value}`);
  }
  return value;
}

function $bool(name, value) {
  if (typeof value !== 'boolean') throw new TypeError(`${name} has to be a boolean, not a ${typeof value}`);
  return value;
}

function $variant(name, value, type, kind) {
  if (typeof value !== 'string' || !Object.hasOwn(kind, value)) {
    throw new TypeError(`${name} has to be a ${type} (${Object.keys(kind).join(', ')}), and it is ${String(value)}`);
  }
  return kind[value];
}

function $struct(name, value) {
  if (typeof value !== 'object' || value === null) throw new TypeError(`${name} has to be an object`);
  return value;
}

// What is so of a typed array itself, whatever its class or its own properties say.
const $typed = Object.getPrototypeOf(Uint8Array.prototype);
const $bufferOf = Object.getOwnPropertyDescriptor($typed, 'buffer').get;
const $lengthOf = Object.getOwnPropertyDescriptor($typed, 'length').get;
const $setAll = $typed.set, $entries = $typed.entries;
const $plainSize = Object.getOwnPropertyDescriptor(ArrayBuffer.prototype, 'byteLength').get;

function $isShared(buffer) {
  try {
    $plainSize.call(buffer);   // it throws for a SharedArrayBuffer, also for one of another realm
    return false;
  } catch {
    return true;
  }
}

function $array(name, value, Kind, check) {
  if (value instanceof Kind) {
    let buffer;
    try {
      buffer = $bufferOf.call(value);
      $entries.call(value);   // it throws if the buffer is detached, or too short now for this view
    } catch {
      throw new TypeError(`${name} is a ${Kind.name} whose buffer is detached or has shrunk, or it isn't really one`);
    }
    if (!$isShared(buffer)) return value;
    // A worker could change shared memory while the library reads it, so this takes a copy.
    const copy = new Kind($lengthOf.call(value));
    $setAll.call(copy, value);
    return copy;
  }
  if (!Array.isArray(value)) throw new TypeError(`${name} has to be a ${Kind.name} or an array`);
  return Kind.from(Array.from(value, (it, index) => check(`${name}[${index}]`, it)));
}

function $text(name, value) {
  if (typeof value !== 'string') throw new TypeError(`${name} has to be a string, not a ${typeof value}`);
  if (/[\\uD800-\\uDBFF](?![\\uDC00-\\uDFFF])|(?<![\\uD800-\\uDBFF])[\\uDC00-\\uDFFF]/.test(value)) {
    throw new TypeError(`${name} has half of a surrogate pair, so it isn't Unicode text`);
  }
  return new Uint8Array(Buffer.from(value, 'utf8'));
}

function $result(it) {
  if (it[0] === %d || it[0] === %d) throw new TypeError("an argument can't be a value of its type");
  return it;
}
""" % (NOT_TEXT, NO_SUCH_VARIANT)


def is_big(name):
    return NUMBERS[name] == 64 and not is_float(name)


def glue(library):
    text = GLUE.format(name=library.name) + with_room(library)
    for export in library.exports:
        text += glue_function(export)
    text += ("\nEXPORTED int32_t node_api_module_get_api_version_v1(void) { return 8; }\n\n"
             "EXPORTED napi_value napi_register_module_v1(napi_env env, napi_value exports) {\n    napi_value it;\n"
             f"    if (napi_get_boolean(env, {library.prefix}_is_proved(), &it) || napi_set_named_property(env, exports, \"isProved\", it)) return NULL;\n")
    for export in library.exports:
        text += (f"    if (napi_create_function(env, \"{export.name}\", SIZE_MAX, js_{export.symbol}, NULL, &it)\n"
                 f"        || napi_set_named_property(env, exports, \"{export.name}\", it)) return NULL;\n")
    return text + "    return exports;\n}\n"


def get_leaf(value, index, name):
    """C that reads argument `index` into `name`, and is true if that failed."""
    if value.kind == "bool":
        return "bool", f"napi_get_value_bool(env, argv[{index}], &{name})", name
    if value.kind == "number" and is_float(value.name):
        return "double", f"napi_get_value_double(env, argv[{index}], &{name})", f"({C_TYPES[value.name]}){name}"
    if value.kind == "number" and is_big(value.name):
        kind = "int64" if is_signed(value.name) else "uint64"
        return f"{kind}_t", f"napi_get_value_bigint_{kind}(env, argv[{index}], &{name}, &lossless) || !lossless", f"({C_TYPES[value.name]}){name}"
    return "int64_t", f"napi_get_value_int64(env, argv[{index}], &{name})", f"({'uint32_t' if value.kind == 'enum' else C_TYPES[value.name]}){name}"


def make_value(value, text):
    if value.kind == "bool":
        return f"napi_get_boolean(env, {text}, &it)"
    if value.kind == "number" and is_float(value.name):
        return f"napi_create_double(env, {text}, &it)"
    if value.kind == "number" and is_big(value.name):
        return f"napi_create_bigint_{'int64' if is_signed(value.name) else 'uint64'}(env, {text}, &it)"
    return f"napi_create_int64(env, {text}, &it)"


def glue_function(export):
    crossing = []
    for param in export.params:
        if param.how in ("leaf", "struct"):
            crossing += [value for _, value in param.parts] if param.how == "struct" else [param.value]
        else:
            crossing.append(param.value)
    count = len(crossing)
    text = f"\nstatic napi_value js_{export.symbol}(napi_env env, napi_callback_info info) {{\n"
    text += f"    size_t argc = {count};\n    napi_value argv[{max(count, 1)}], it;\n    bool lossless = true;\n    (void)lossless;\n"
    few = f" || argc < {count}" if count else ""
    text += f"    if (napi_get_cb_info(env, info, &argc, argv, NULL, NULL){few}) return failed(env);\n"
    args = []
    for index, value in enumerate(crossing):
        if value.is_buffer:
            text += f"    const void *in_{index} = NULL;\n    size_t size_{index} = 0;\n"
            text += f"    if (!get_array(env, argv[{index}], {ARRAYS[value.item][0]}, &in_{index}, &size_{index})) return failed(env);\n"
            args += [f"in_{index}", f"size_{index}"]
        else:
            kind, call, given = get_leaf(value, index, f"in_{index}")
            text += f"    {kind} in_{index} = 0;\n    if ({call}) return failed(env);\n"
            args.append(given)
    assert len(args) == len(inputs(export))
    if export.is_direct:
        call = f"{export.symbol}({', '.join(args)})"
        if not export.ok.parts:
            return text + f"    {call};\n    return napi_get_undefined(env, &it) ? failed(env) : it;\n}}\n"
        value = export.ok.parts[0][2]
        return text + f"    {C_TYPES.get(value.name, 'bool')} out = {call};\n    return {make_value(value, 'out')} ? failed(env) : it;\n}}\n"

    outs = export.outputs
    text += f"    {result_type(export)} out;\n    napi_value all;\n"
    if outs:
        text += "".join(f"    {C_TYPES[value.item]} *out_{c_name};\n" for c_name, value in outs)
        text += (f"    if (!call_{export.symbol}({', '.join([*args, *(f'&out_{c_name}' for c_name, _ in outs), '&out'])})) {{\n"
                 "        napi_throw_error(env, NULL, \"out of memory\");\n        return NULL;\n    }\n")
    else:
        text += f"    out = {export.symbol}({', '.join(args)});\n"
    steps = [f"!napi_create_array_with_length(env, {len(export.fields) + 1}, &all)",
             "!napi_create_int64(env, out.status, &it) && !napi_set_element(env, all, 0, it)"]
    for index, (c_name, value) in enumerate(export.fields):
        if value.is_buffer and value.is_text:
            make = f"!napi_create_string_utf8(env, (const char *)out_{c_name}, out.{c_name}_len, &it)"
        elif value.is_buffer:
            make = f"make_array(env, {ARRAYS[value.item][0]}, out_{c_name}, out.{c_name}_len, sizeof *out_{c_name}, &it)"
        else:
            make = "!" + make_value(value, f"out.{c_name}")
        steps.append(f"{make} && !napi_set_element(env, all, {index + 1}, it)")
    text += "    bool done = " + "\n        && ".join(steps) + ";\n"
    text += "".join(f"    free(out_{c_name});\n" for c_name, _ in outs)
    return text + "    return done ? all : failed(env);\n}\n"


def js_check(name, text, value):
    if value.kind == "enum":
        return f"$variant({name}, {text}, '{value.enum.name}', $numbers{value.enum.name})"
    if value.kind == "bool":
        return f"$bool({name}, {text})"
    return number_check(name, text, value.name)


def number_check(name, text, kind):
    if is_float(kind):
        return f"$float({name}, {text}, {NUMBERS[kind]})"
    bits = NUMBERS[kind]
    low, high = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if is_signed(kind) else (0, (1 << bits) - 1)
    return f"$big({name}, {text}, {low}n, {high}n)" if is_big(kind) else f"$int({name}, {text}, {low}, {high})"


def js_shape(shape, export):
    places = {c_name: index + 1 for index, (c_name, _) in enumerate(export.fields)}

    def one(c_name, value):
        text = f"$it[{places[c_name]}]"
        return f"$names{value.enum.name}[{text}]" if not value.is_buffer and value.kind == "enum" else text
    values = [one(c_name, value) for _, c_name, value in shape.parts]
    if shape.kind == "struct":
        return "{ " + ", ".join(f"{camel(name)}: {value}" for (name, _, _), value in zip(shape.parts, values)) + " }"
    return f"[{', '.join(values)}]" if shape.kind == "tuple" else values[0] if values else "undefined"


def ts_type(value):
    if value.is_buffer:
        return "string" if value.is_text else ARRAYS[value.item][1]
    if value.kind != "number":
        return value.enum.name if value.kind == "enum" else "boolean"
    return "bigint" if is_big(value.name) else "number"


def ts_shape(shape):
    if shape.kind == "struct":
        return shape.struct.name
    kinds = [ts_type(value) for _, _, value in shape.parts]
    return f"[{', '.join(kinds)}]" if shape.kind == "tuple" else kinds[0] if kinds else "void"


def files(library, version):
    names = [(it.name, safe(camel(it.name), WORDS)) for it in library.exports]
    check_distinct(names, "JavaScript")
    check_names("JavaScript", {"PROVED", "Rejected"}, [(f"the function `{name}`", it) for name, it in names])
    check_names("TypeScript", TS_NAMES, [(f"the type `{it.name}`", it.name) for it in library.enums + library.structs])
    names = dict(names)
    js = (f"// {library.name}, a Rattle library. {library.proof}. Written by `rattle-litewait export`.\n//\n"
          "// PROVED is about the crate's source. The compiled addon, and this file, aren't proved. This file checks each argument\n"
          "// before it crosses. The calls are synchronous, and each worker thread may load this too.\n'use strict';\n\n"
          f"const native = require('./{library.name}.node');\n" + SUPPORT)
    ts = (f"// {library.name}, a Rattle library. {library.proof}. Written by `rattle-litewait export`.\n\n"
          "/** Whether Rattle proved the crate's source when this was made. The addon itself says so. */\nexport const PROVED: boolean;\n\n"
          "/** The function's Err. `error` is what it holds. */\nexport class Rejected<E = unknown> extends Error {\n  error: E;\n}\n")
    for enum in library.enums:
        js += f"\nconst $names{enum.name} = Object.freeze([{', '.join(repr(it) for it in enum.variants)}]);\n"
        js += f"const $numbers{enum.name} = Object.freeze({{ {', '.join(f'{it}: {i}' for i, it in enumerate(enum.variants))} }});\n"
        ts += f"\nexport type {enum.name} = {' | '.join(repr(it) for it in enum.variants)};\n"
    fields = {}
    for export in library.exports:
        for param in export.params:
            if param.how == "struct":
                fields.setdefault(param.struct.name, (param.struct, param.parts))
        for shape in filter(None, (export.ok, export.other)):
            if shape.kind == "struct":
                fields[shape.struct.name] = (shape.struct, [(name, value) for name, _, value in shape.parts])
    for name, (_, parts) in fields.items():
        check_distinct([(field, camel(field)) for field, _ in parts], "JavaScript")
        ts += f"\nexport interface {name} {{\n" + "".join(f"  {camel(field)}: {ts_type(value)};\n" for field, value in parts) + "}\n"
    for export in library.exports:
        name = names[export.name]
        params = [(param, safe(camel(param.name), WORDS)) for param in export.params]
        check_distinct([(param.name, it) for param, it in params], "JavaScript")
        lines = contract_lines(export, library)
        if export.wrap == "result":
            lines += ["", f"Throws Rejected, whose `error` is a {ts_shape(export.other)}."]
        doc = "\n".join(["/**", *(f" * {line}".replace("*/", "* /").rstrip() for line in lines), " */"]) + "\n"
        args = []
        for param, local in params:
            if param.how == "leaf":
                args.append(js_check(f"'{local}'", local, param.value))
            elif param.how == "struct":
                args += [js_check(f"'{local}.{camel(field)}'", f"$struct('{local}', {local}).{camel(field)}", value) for field, value in param.parts]
            elif param.value.is_text:
                args.append(f"$text('{local}', {local})")
            else:
                item = param.value.item
                args.append(f"$array('{local}', {local}, {ARRAYS[item][1]}, (name, it) => {number_check('name', 'it', item)})")
        call = f"native.{export.name}({', '.join(args)})"
        js += f"\n{doc}function {name}({', '.join(it for _, it in params)}) {{\n"
        if export.is_direct:
            js += f"  return {call};\n}}\n"
        else:
            js += f"  const $it = $result({call});\n"
            if export.wrap == "option":
                js += f"  if ($it[0] === {OTHER}) return null;\n"
            if export.wrap == "result":
                js += f"  if ($it[0] === {OTHER}) throw new Rejected({js_shape(export.other, export)});\n"
            js += f"  return {js_shape(export.ok, export)};\n}}\n"

        def given(param):
            if param.how == "struct":
                return param.struct.name
            if param.how == "leaf":
                return "bigint | number" if ts_type(param.value) == "bigint" else ts_type(param.value)
            if param.value.is_text:
                return "string"
            return f"{ARRAYS[param.value.item][1]} | {'(bigint | number)' if is_big(param.value.item) else 'number'}[]"
        ts += (f"\n{doc}export function {name}({', '.join(f'{it}: {given(param)}' for param, it in params)}): "
               f"{ts_shape(export.ok)}{' | null' if export.wrap == 'option' else ''};\n")
    js += "\n// Whether Rattle proved the crate's source when this was made. The addon itself says so.\nexports.PROVED = native.isProved;\n"
    js += "exports.Rejected = Rejected;\n" + "".join(f"exports.{name} = {name};\n" for name in names.values())
    package = {"name": library.name.replace("_", "-").strip("-"), "version": version, "description": f"A Rattle library ({library.proof})",
               "main": "index.js", "types": "index.d.ts", "files": ["index.js", "index.d.ts", f"{library.name}.node"],
               "engines": {"node": ">=18"}, "os": ["linux"], "cpu": ["x64"], "libc": ["glibc"]}
    return {"index.js": js, "index.d.ts": ts, "package.json": json.dumps(package, indent=2) + "\n"}
