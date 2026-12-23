"""The Java package: JNI glue with the library inside it, and a class that checks arguments. JNI works in every Java."""
from bind_c import C_TYPES, contract_lines, inputs, result_type, with_room
from model import NO_SUCH_VARIANT, NOT_TEXT, NUMBERS, OTHER, ExportError, camel, check_distinct, check_names, is_float, is_signed, safe

WORDS = set("""abstract assert boolean break byte case catch char class const continue default do double else enum extends final finally
float for goto if implements import instanceof int interface long native new package private protected public return short static
strictfp super switch synchronized this throw throws transient try void volatile while true false null _ record sealed permits var
yield getClass notify notifyAll wait hashCode toString clone finalize equals""".split())

# How Java has a number: its type, and the array type that JNI copies.
SCALARS = {"i8": "byte", "u8": "int", "i16": "short", "u16": "int", "i32": "int", "u32": "long", "i64": "long", "isize": "long",
           "u64": "BigInteger", "usize": "long", "f32": "float", "f64": "double"}
RAW = {"8": "byte", "16": "short", "32": "int", "64": "long", "f32": "float", "f64": "double"}

OWN_NAMES = set("""Rejected Native Object String RuntimeException IllegalArgumentException ArithmeticException Optional BigInteger
ByteBuffer CharBuffer CharacterCodingException StandardCharsets Arrays Byte Short Integer Long Float Double Boolean Math Record Enum
Override System Thread Class Throwable Error Exception""".split())

GLUE = """// Written by rattle-litewait export: JNI glue for {name}. No proof covers it.
#include "{name}.h"

#include <jni.h>
#include <stdlib.h>
#include <string.h>

static inline void out_of_memory(JNIEnv *env) {{
    if ((*env)->ExceptionCheck(env)) return;
    jclass kind = (*env)->FindClass(env, "java/lang/OutOfMemoryError");
    if (kind) (*env)->ThrowNew(env, kind, "{name}");
}}

static inline jlong bits_of(double value) {{
    jlong bits;
    memcpy(&bits, &value, sizeof bits);
    return bits;
}}
"""

SUPPORT = """
    private static int $whole(String name, long value, long low, long high) {
        return (int) $wide(name, value, low, high);
    }

    private static long $wide(String name, long value, long low, long high) {
        if (value < low || value > high) {
            throw new IllegalArgumentException(name + " has to be from " + low + " to " + high + ", and it is " + value);
        }
        return value;
    }

    private static final BigInteger PAST_U64 = BigInteger.ONE.shiftLeft(64);

    private static long $big(String name, BigInteger value) {
        if (value.signum() < 0 || value.compareTo(PAST_U64) >= 0) {
            throw new IllegalArgumentException(name + " has to be from 0 to 2^64 - 1, and it is " + value);
        }
        return value.longValue();
    }

    private static BigInteger $big(long bits) {
        BigInteger value = BigInteger.valueOf(bits);
        return bits < 0 ? value.add(PAST_U64) : value;
    }

    private static long $size(long bits) {
        if (bits < 0) throw new ArithmeticException("a usize is over 2^63 - 1, which a long can't hold");
        return bits;
    }

    private static byte[] $text(String name, String value) {
        try {
            ByteBuffer bytes = StandardCharsets.UTF_8.newEncoder().encode(CharBuffer.wrap(value));   // it refuses half a surrogate pair
            return Arrays.copyOf(bytes.array(), bytes.limit());
        } catch (CharacterCodingException error) {
            throw new IllegalArgumentException(name + " isn't Unicode text", error);
        }
    }

    private static short[] $raw16(String name, int[] values) {
        short[] raw = new short[values.length];
        for (int i = 0; i < raw.length; i++) raw[i] = (short) $whole(name + "[" + i + "]", values[i], 0, 0xFFFF);
        return raw;
    }

    private static int[] $from16(short[] raw) {
        int[] values = new int[raw.length];
        for (int i = 0; i < raw.length; i++) values[i] = Short.toUnsignedInt(raw[i]);
        return values;
    }

    private static int[] $raw32(String name, long[] values) {
        int[] raw = new int[values.length];
        for (int i = 0; i < raw.length; i++) raw[i] = (int) $wide(name + "[" + i + "]", values[i], 0, 0xFFFFFFFFL);
        return raw;
    }

    private static long[] $from32(int[] raw) {
        long[] values = new long[raw.length];
        for (int i = 0; i < raw.length; i++) values[i] = Integer.toUnsignedLong(raw[i]);
        return values;
    }

    private static long[] $raw64(String name, BigInteger[] values) {
        long[] raw = new long[values.length];
        for (int i = 0; i < raw.length; i++) raw[i] = $big(name + "[" + i + "]", values[i]);
        return raw;
    }

    private static BigInteger[] $from64(long[] raw) {
        BigInteger[] values = new BigInteger[raw.length];
        for (int i = 0; i < raw.length; i++) values[i] = $big(raw[i]);
        return values;
    }

    private static long[] $sizes(String name, long[] values) {
        long[] copy = values.clone();
        for (int i = 0; i < copy.length; i++) $wide(name + "[" + i + "]", copy[i], 0, Long.MAX_VALUE);
        return copy;
    }

    private static long[] $sizes(long[] raw) {
        for (long bits : raw) $size(bits);
        return raw;
    }
"""

NATIVE = """package {package};

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;

/** The library inside this jar. */
final class Native {{
    static {{
        try {{
            Path file = Files.createTempFile("{name}-", ".so");
            try (InputStream from = Native.class.getResourceAsStream("lib{name}_jni.so")) {{
                if (from == null) throw new UnsatisfiedLinkError("lib{name}_jni.so isn't in the jar");
                Files.copy(from, file, StandardCopyOption.REPLACE_EXISTING);
                System.load(file.toAbsolutePath().toString());
            }} finally {{
                Files.deleteIfExists(file);   // a loaded library needs its file no more
            }}
        }} catch (IOException error) {{
            throw new ExceptionInInitializerError(error);
        }}
    }}

    private Native() {{}}

    static native boolean isProved();
"""


def raw_kind(name):
    return name if is_float(name) else str(NUMBERS[name])


def crossing_type(value):
    """The Java type that a value has in the native method."""
    if value.is_buffer:
        return RAW[raw_kind(value.item)] + "[]"
    if value.kind == "bool":
        return "boolean"
    return "double" if value.kind == "number" and is_float(value.name) else "long"


def java_type(value):
    if value.is_buffer:
        if value.is_text:
            return "String"
        return "byte[]" if value.item == "u8" else SCALARS[value.item] + "[]"
    return {"enum": value.name, "bool": "boolean"}.get(value.kind) or SCALARS[value.name]


def mangled(name):
    return name.replace("_", "_1")


def java_check(name, text, value):
    """Java that checks a value and gives what crosses."""
    if value.kind == "enum":
        return f"{text}.ordinal()"
    if value.kind == "bool" or is_float(value.name) or is_signed(value.name):
        return text
    if value.name == "u64":
        return f"$big({name}, {text})"
    most = "Long.MAX_VALUE" if value.name == "usize" else f"0x{(1 << NUMBERS[value.name]) - 1:X}L"
    return f"$wide({name}, {text}, 0, {most})"


ARRAY_IN = {"u16": "$raw16", "u32": "$raw32", "u64": "$raw64", "usize": "$sizes"}
ARRAY_OUT = {"u16": "$from16", "u32": "$from32", "u64": "$from64", "usize": "$sizes"}


def from_long(value, text):
    """Java that makes a value of the `long` that it crossed as."""
    if value.kind == "enum":
        return f"{value.enum.name}.values()[(int) {text}]"
    if value.kind == "bool":
        return f"{text} != 0"
    if is_float(value.name):
        return ("(float) " if value.name == "f32" else "") + f"Double.longBitsToDouble({text})"
    if value.name in ("u64", "usize"):
        return f"{'$big' if value.name == 'u64' else '$size'}({text})"
    kind = SCALARS[value.name]
    return text if kind == "long" else f"({kind}) {text}"


def boxed(name):
    return {"byte": "Byte", "int": "Integer", "short": "Short", "long": "Long", "float": "Float", "double": "Double", "boolean": "Boolean"}.get(name, name)


def tuple_record(name, shape):
    parts = ", ".join(f"{java_type(value)} item{index}" for index, (_, _, value) in enumerate(shape.parts))
    return f"\n    /** A tuple. */\n    public record {name}({parts}) {{}}\n"


def crossings(export):
    found = []
    for param in export.params:
        found += [value for _, value in param.parts] if param.how == "struct" else [param.value]
    return found


def glue(library):
    text = GLUE.format(name=library.name) + with_room(library)
    start = f"Java_{mangled(library.name)}_Native_"
    text += (f"\nJNIEXPORT jboolean JNICALL {start}isProved(JNIEnv *env, jclass class) {{\n    (void)env; (void)class;\n"
             f"    return {library.prefix}_is_proved();\n}}\n")
    for export in library.exports:
        text += glue_function(export, start)
    return text


def glue_function(export, start):
    values = crossings(export)
    jni = {"byte": "jbyte", "short": "jshort", "int": "jint", "long": "jlong", "float": "jfloat", "double": "jdouble", "boolean": "jboolean"}
    params = [f"{jni[crossing_type(value).removesuffix('[]')]}{'Array' if value.is_buffer else ''} in_{i}" for i, value in enumerate(values)]
    direct = export.is_direct
    result = "jobjectArray"
    if direct:
        result = jni[crossing_type(export.ok.parts[0][2])] if export.ok.parts else "void"
    text = (f"\nJNIEXPORT {result} JNICALL {start}{mangled(camel(export.name))}({', '.join(['JNIEnv *env', 'jclass class', *params])}) {{\n"
            "    (void)env; (void)class;\n")
    buffers = [(i, value) for i, value in enumerate(values) if value.is_buffer]
    if not direct:
        text += "    jobjectArray all = NULL;\n"
    elif export.ok.parts:
        text += f"    {result} out = 0;\n"
    for i, value in buffers:
        text += (f"    jsize size_{i} = (*env)->GetArrayLength(env, in_{i});\n"
                 f"    {C_TYPES[value.item]} *copy_{i} = malloc((size_t)size_{i} * sizeof *copy_{i} + 1);\n")
    args = []
    for i, value in enumerate(values):
        if value.is_buffer:
            args += [f"{'(const char *)' if value.is_text else ''}copy_{i}", f"(size_t)size_{i}"]
        else:
            args.append(f"({'bool' if value.kind == 'bool' else 'uint32_t' if value.kind == 'enum' else C_TYPES[value.name]})in_{i}")
    assert len(args) == len(inputs(export))
    inner = "    "
    if buffers:
        text += f"    if ({' || '.join(f'!copy_{i}' for i, _ in buffers)}) {{\n        out_of_memory(env);\n    }} else {{\n"
        inner = "        "
        for i, value in buffers:
            java = RAW[raw_kind(value.item)]
            text += f"{inner}(*env)->Get{java.capitalize()}ArrayRegion(env, in_{i}, 0, size_{i}, ({jni[java]} *)copy_{i});\n"
    if direct:
        call = f"{export.symbol}({', '.join(args)})"
        text += f"{inner}{f'out = ({result})' if export.ok.parts else ''}{call};\n"
    else:
        text += glue_result(export, args, inner, jni)
    if buffers:
        text += "    }\n" + "".join(f"    free(copy_{i});\n" for i, _ in buffers)
    return text + (f"    return {'out' if direct else 'all'};\n" if not direct or export.ok.parts else "") + "}\n"


def glue_result(export, args, inner, jni):
    outs = export.outputs
    text = f"{inner}{result_type(export)} out;\n" + "".join(f"{inner}{C_TYPES[value.item]} *out_{c_name};\n" for c_name, value in outs)
    if outs:
        text += (f"{inner}if (!call_{export.symbol}({', '.join([*args, *(f'&out_{c_name}' for c_name, _ in outs), '&out'])})) {{\n"
                 f"{inner}    out_of_memory(env);\n{inner}}} else {{\n")
    else:
        text += f"{inner}out = {export.symbol}({', '.join(args)});\n{inner}{{\n"
    more = inner + "    "
    numbers = ["out.status"]
    for c_name, value in export.fields:
        if not value.is_buffer:
            numbers.append(f"bits_of(out.{c_name})" if value.kind == "number" and is_float(value.name) else f"(jlong)out.{c_name}")
    text += f"{more}jlong numbers[] = {{{', '.join(numbers)}}};\n"
    text += (f"{more}jclass object = (*env)->FindClass(env, \"java/lang/Object\");\n"
             f"{more}jlongArray first = object ? (*env)->NewLongArray(env, {len(numbers)}) : NULL;\n"
             f"{more}if (first) (*env)->SetLongArrayRegion(env, first, 0, {len(numbers)}, numbers);\n"
             f"{more}all = first ? (*env)->NewObjectArray(env, {len(outs) + 1}, object, first) : NULL;\n")
    for index, (c_name, value) in enumerate(outs):
        java = RAW[raw_kind(value.item)]
        text += (f"{more}if (all) {{\n{more}    j{java}Array part = out.{c_name}_len > INT32_MAX ? NULL : (*env)->New{java.capitalize()}Array(env, (jsize)out.{c_name}_len);\n"
                 f"{more}    if (part) {{\n{more}        (*env)->Set{java.capitalize()}ArrayRegion(env, part, 0, (jsize)out.{c_name}_len, (const {jni[java]} *)out_{c_name});\n"
                 f"{more}        (*env)->SetObjectArrayElement(env, all, {index + 1}, part);\n"
                 f"{more}        (*env)->DeleteLocalRef(env, part);\n"
                 f"{more}    }} else {{\n{more}        out_of_memory(env);\n{more}        all = NULL;\n{more}    }}\n{more}}}\n")
    text += "".join(f"{more}free(out_{c_name});\n" for c_name, _ in outs)
    return text + f"{inner}}}\n"


def files(library):
    package, main = library.name, camel(library.name, first_up=True)
    names = [(it.name, safe(camel(it.name), WORDS)) for it in library.exports]
    check_distinct(names, "Java")
    native = NATIVE.format(package=package, name=library.name)
    types = [(f"the type `{it.name}`", it.name) for it in library.enums + library.structs]
    for export in library.exports:
        for shape, suffix in ((export.ok, "Result"), (export.other, "Error")):
            if shape and shape.kind == "tuple":
                types.append((f"the tuple that `{export.name}` gives", camel(export.name, first_up=True) + suffix))
    if main in OWN_NAMES:
        raise ExportError(f"the crate's class would be called `{main}` in Java, which its code needs for something else. Rename the crate")
    check_names("Java", OWN_NAMES | {main}, types)
    body = ""
    for enum in library.enums:
        body += f"\n    public enum {enum.name} {{ {', '.join(safe(it, WORDS) for it in enum.variants)} }}\n"
    shapes = {}
    for export in library.exports:
        for param in export.params:
            if param.how == "struct":
                shapes.setdefault(param.struct.name, param.parts)
        for shape in filter(None, (export.ok, export.other)):
            if shape.kind == "struct":
                shapes[shape.struct.name] = [(name, value) for name, _, value in shape.parts]
    for name, parts in shapes.items():
        check_distinct([(field, camel(field)) for field, _ in parts], "Java")
        body += f"\n    public record {name}({', '.join(f'{java_type(value)} {safe(camel(field), WORDS)}' for field, value in parts)}) {{}}\n"

    methods = ""
    for export, (_, name) in zip(library.exports, names):
        tuples = {}
        for shape, suffix in ((export.ok, "Result"), (export.other, "Error")):
            if shape and shape.kind == "tuple":
                tuples[id(shape)] = record = camel(export.name, first_up=True) + suffix
                body += tuple_record(record, shape)
        methods += method(export, library, name, tuples)
        cross = [f"{crossing_type(value)} in{i}" for i, value in enumerate(crossings(export))]
        result = (crossing_type(export.ok.parts[0][2]) if export.ok.parts else "void") if export.is_direct else "Object[]"
        native += f"\n    static native {result} {camel(export.name)}({', '.join(cross)});\n"
    text = (f"package {package};\n\nimport java.math.BigInteger;\nimport java.nio.ByteBuffer;\nimport java.nio.CharBuffer;\n"
            "import java.nio.charset.CharacterCodingException;\nimport java.nio.charset.StandardCharsets;\nimport java.util.Arrays;\nimport java.util.Optional;\n\n"
            f"/**\n * {library.name}, a Rattle library. {library.proof}. Written by `rattle-litewait export`.\n *\n"
            " * <p>PROVED is about the crate's source. The compiled library, its JNI glue and this class aren't proved. This class checks each\n"
            " * argument before it crosses. Any thread may call these methods, and many at once.\n */\n"
            f"public final class {main} {{\n    private {main}() {{}}\n\n"
            "    /** Whether Rattle proved the crate's source when this was made. The library itself says so. */\n"
            "    public static final boolean PROVED = Native.isProved();\n\n"
            "    /** The function's Err. {@code error()} is what it holds. */\n    public static final class Rejected extends RuntimeException {\n"
            "        private static final long serialVersionUID = 1L;\n        private final transient Object error;\n\n"
            "        Rejected(Object error) {\n            super(String.valueOf(error));\n            this.error = error;\n        }\n\n"
            "        public Object error() {\n            return error;\n        }\n    }\n" + body + methods + SUPPORT + "}\n")
    return {f"src/{package}/{main}.java": text, f"src/{package}/Native.java": native + "}\n"}


def method(export, library, name, tuples):
    def shape_type(shape):
        if shape.kind == "unit":
            return "void"
        return {"struct": lambda: shape.struct.name, "tuple": lambda: tuples[id(shape)], "one": lambda: java_type(shape.parts[0][2])}[shape.kind]()

    params = [(param, safe(camel(param.name), WORDS)) for param in export.params]
    check_distinct([(param.name, it) for param, it in params], "Java")
    lines = contract_lines(export, library)
    if export.wrap == "result":
        lines += ["", f"Throws Rejected, whose error() is a {shape_type(export.other)}."]
    escaped = [line.replace("&", "&amp;").replace("<", "&lt;").replace("*/", "* /").replace("@", "&#64;").replace("\\", "&#92;") for line in lines]
    text = "\n    /**\n     * <pre>\n" + "".join(f"     * {line}".rstrip() + "\n" for line in escaped) + "     * </pre>\n     */\n"
    args, before = [], ""
    for param, local in params:
        if param.how == "leaf":
            args.append(java_check(f'"{local}"', local, param.value))
        elif param.how == "struct":
            args += [java_check(f'"{local}.{camel(field)}"', f"{local}.{safe(camel(field), WORDS)}()", value) for field, value in param.parts]
        elif param.value.is_text:
            args.append(f'$text("{local}", {local})')
        else:
            change = ARRAY_IN.get(param.value.item)
            args.append(f'{change}("{local}", {local})' if change else f"java.util.Objects.requireNonNull({local})")

    result = shape_type(export.ok)
    shown = f"Optional<{boxed(result)}>" if export.wrap == "option" else result
    kinds = [param.struct.name if param.how == "struct" else java_type(param.value) for param, _ in params]
    text += f"    public static {shown} {name}({', '.join(f'{kind} {local}' for kind, (_, local) in zip(kinds, params))}) {{\n" + before
    call = f"Native.{camel(export.name)}({', '.join(args)})"
    if export.is_direct:
        if not export.ok.parts:
            return text + f"        {call};\n    }}\n"
        value = export.ok.parts[0][2]
        if value.kind == "bool":
            return text + f"        return {call};\n    }}\n"
        if is_float(value.name):
            return text + f"        return {'(float) ' if value.name == 'f32' else ''}{call};\n    }}\n"
        return text + f"        return {from_long(value, call)};\n    }}\n"

    places, buffers, at = {}, {}, 1
    for c_name, value in export.fields:
        if value.is_buffer:
            buffers[c_name] = len(buffers) + 1
        else:
            places[c_name] = at
            at += 1

    def one(c_name, value):
        if not value.is_buffer:
            return from_long(value, f"$numbers[{places[c_name]}]")
        raw = f"(({RAW[raw_kind(value.item)]}[]) $all[{buffers[c_name]}])"
        if value.is_text:
            return f"new String({raw}, StandardCharsets.UTF_8)"
        change = ARRAY_OUT.get(value.item)
        return f"{change}({raw})" if change else raw

    def whole(shape):
        values = [one(c_name, value) for _, c_name, value in shape.parts]
        return values[0] if shape.kind == "one" else f"new {shape_type(shape)}({', '.join(values)})"

    text += f"        Object[] $all = {call};\n        long[] $numbers = (long[]) $all[0];\n"
    if export.can_refuse:
        text += (f"        if ($numbers[0] == {NOT_TEXT} || $numbers[0] == {NO_SUCH_VARIANT}) {{\n"
                 "            throw new IllegalArgumentException(\"an argument can't be a value of its type\");\n        }\n")
    if export.wrap == "option":
        text += f"        if ($numbers[0] == {OTHER}) return Optional.empty();\n        return Optional.of({whole(export.ok)});\n"
        return text + "    }\n"
    if export.wrap == "result":
        text += f"        if ($numbers[0] == {OTHER}) throw new Rejected({whole(export.other)});\n"
    return text + (f"        return {whole(export.ok)};\n" if export.ok.parts else "") + "    }\n"
