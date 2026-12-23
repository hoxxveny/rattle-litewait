"""The Python package: ctypes only."""
import builtins
import keyword
import re

from bind_c import contract_lines, result_type
from model import ExportError, FIRST_ROOM, NO_ROOM, NO_SUCH_VARIANT, NOT_TEXT, NUMBERS, OTHER, is_float, is_signed, check_names, safe

OWN_NAMES = {"Rejected", "PROVED", "ctypes", "enum", "math", "numbers", "operator", "os", "annotations", "Iterable", "NamedTuple"}

C_TYPES = {"usize": "c_size_t", "isize": "c_ssize_t", "f32": "c_float", "f64": "c_double",
           **{f"{sign}{bits}": f"c_{'u' if sign == 'u' else ''}int{bits}" for sign in "ui" for bits in (8, 16, 32, 64)}}

SUPPORT = '''

class Rejected(Exception):
    """The function's Err. `error` is what it holds."""

    def __init__(self, error):
        super().__init__(repr(error))
        self.error = error


def _int(name, value, low, high):
    if isinstance(value, bool):
        raise TypeError(f"{name} has to be an int, not a bool")
    try:
        value = int.__pos__(operator.index(value))   # an int of a class of its own becomes a plain one
    except TypeError:
        raise TypeError(f"{name} has to be an int, not {type(value).__name__}") from None
    if not low <= value <= high:
        raise OverflowError(f"{name} has to be from {low} to {high}, and it is {value}")
    return value


def _bool(name, value):
    if not isinstance(value, bool):
        raise TypeError(f"{name} has to be a bool, not {type(value).__name__}")
    return value


def _float(name, value, most):
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"{name} has to be a float, not {type(value).__name__}")
    value = float(value)
    if most <= abs(value) < math.inf:
        raise OverflowError(f"{name} doesn't fit in an f32: {value}")
    return value


def _enum(name, value, kind):
    if not isinstance(value, kind):
        raise TypeError(f"{name} has to be a {kind.__name__}, not {type(value).__name__}")
    return value


def _struct(name, value, kind):
    if not isinstance(value, kind):
        raise TypeError(f"{name} has to be a {kind.__name__}, not {type(value).__name__}")
    return value


def _bytes(name, value):
    # This gives real `bytes`, whose length can't lie, as a subclass's can. It copies all else, since another thread could
    # change a bytearray while the library reads it.
    if type(value) is bytes:
        return value
    if isinstance(value, memoryview):
        if value.format != "B" or value.ndim != 1:
            raise TypeError(f"{name} has to be a memoryview of single bytes, and its items have the format {value.format!r}")
        return value.tobytes()
    if not isinstance(value, (bytes, bytearray)):
        raise TypeError(f"{name} has to be bytes, not {type(value).__name__}")
    return b"".join((value,))


def _text(name, value):
    if not isinstance(value, str):
        raise TypeError(f"{name} has to be a str, not {type(value).__name__}")
    return str.encode(value, "utf-8")


def _array(name, values, kind, check):
    checked = [check(f"{name}[{index}]", value) for index, value in enumerate(values)]
    return (kind * len(checked))(*checked)   # an array knows its length
'''

# The builtins that a package uses itself. An export of such a name gets a `_`, so that it doesn't hide one from the package.
USED = {name for name in dir(builtins) if re.search(rf"\b{name}\b", SUPPORT)} | {"ValueError", "max", "print"}
RESERVED = set(keyword.kwlist) | USED | OWN_NAMES


def limits(name):
    bits = NUMBERS[name]
    return (f"-{1 << (bits - 1):#x}", f"{(1 << (bits - 1)) - 1:#x}") if is_signed(name) else ("0", f"{(1 << bits) - 1:#x}")


def py_type(value):
    if value.is_buffer:
        return "str" if value.is_text else "bytes" if value.item == "u8" else f"list[{'float' if is_float(value.item) else 'int'}]"
    return value.enum.name if value.kind == "enum" else "bool" if value.kind == "bool" else "float" if is_float(value.name) else "int"


def c_type(value):
    return {"bool": "ctypes.c_bool", "enum": "ctypes.c_uint32"}.get(value.kind) or f"ctypes.{C_TYPES[value.name]}"


def check(name, text, value):
    if value.kind == "enum":
        return f'_enum("{name}", {text}, {value.enum.name})'
    if value.kind == "bool":
        return f'_bool("{name}", {text})'
    return number_check(f'"{name}"', text, value.name)


def number_check(name, text, kind):
    if is_float(kind):
        return f"_float({name}, {text}, {'3.4028235677973366e+38' if kind == 'f32' else 'math.inf'})"
    return f"_int({name}, {text}, {', '.join(limits(kind))})"


def shape_type(shape):
    if shape.kind == "unit":
        return "None"
    if shape.kind == "struct":
        return shape.struct.name
    kinds = [py_type(value) for _, _, value in shape.parts]
    return f"tuple[{', '.join(kinds)}]" if shape.kind == "tuple" else kinds[0]


def function(export, library):
    params = [(param, safe(param.name, RESERVED)) for param in export.params]

    def in_type(param):
        if param.how == "struct":
            return param.struct.name
        if param.how == "leaf":
            return py_type(param.value)
        return "str" if param.value.is_text else "bytes" if param.value.item == "u8" else \
            f"Iterable[{'float' if is_float(param.value.item) else 'int'}]"

    result = shape_type(export.ok) + (" | None" if export.wrap == "option" else "")
    text = f"\n\ndef {safe(export.name, RESERVED)}({', '.join(f'{name}: {in_type(param)}' for param, name in params)}) -> {result}:\n"
    doc = [line.replace("\\", "\\\\").replace('"""', "'''") for line in contract_lines(export, library)]
    if export.wrap == "result":
        doc += ["", f"Raises Rejected, whose `error` is a {shape_type(export.other)}."]
    text += '    """' + "\n".join(f"    {line}".rstrip() for line in doc).strip() + '\n    """\n'

    args = []
    for param, name in params:
        if param.how == "leaf":
            args.append(check(param.name, name, param.value))
        elif param.how == "struct":
            text += f'    _struct("{param.name}", {name}, {param.struct.name})\n'
            args += [check(f"{param.name}.{field}", f"{name}.{safe(field, RESERVED)}", value) for field, value in param.parts]
        else:
            local = f"_in_{param.name}"
            if param.value.is_text:
                text += f'    {local} = _text("{param.name}", {name})\n'
            elif param.value.item == "u8":
                text += f'    {local} = _bytes("{param.name}", {name})\n'
            else:
                item = param.value.item
                text += (f'    {local} = _array("{param.name}", {name}, ctypes.{C_TYPES[item]}, '
                         f"lambda name, it: {number_check('name', 'it', item)})\n")
            args += [local, f"len({local})"]

    def python_value(c_name, value):
        if value.is_buffer:
            if value.item == "u8":
                return f"bytes(memoryview(_out_{c_name})[:_result.{c_name}_len])" + ('.decode("utf-8")' if value.is_text else "")
            return f"_out_{c_name}[:_result.{c_name}_len]"
        return f"{value.enum.name}(_result.{c_name})" if value.kind == "enum" else f"_result.{c_name}"

    def python_shape(shape):
        values = [python_value(c_name, value) for _, c_name, value in shape.parts]
        if shape.kind == "struct":
            return f"{shape.struct.name}({', '.join(values)})"
        return f"({', '.join(values)},)" if shape.kind == "tuple" else values[0] if values else "None"

    symbol = f"_library.{export.symbol}"
    if export.is_direct:
        return text + f"    return {symbol}({', '.join(args)})\n"
    if export.outputs:
        for index, arg in enumerate(args):   # they are used again if there wasn't enough room
            if not arg.startswith(("_in_", "len(")):
                text += f"    _arg_{index} = {arg}\n"
                args[index] = f"_arg_{index}"
        text += "".join(f"    _room_{c_name} = {FIRST_ROOM}\n" for c_name, _ in export.outputs)
        text += "    while True:\n"
        for c_name, value in export.outputs:
            text += f"        _out_{c_name} = (ctypes.{C_TYPES[value.item]} * _room_{c_name})()\n"
            args += [f"_out_{c_name}", f"_room_{c_name}"]
        text += f"        _result = {symbol}({', '.join(args)})\n        if _result.status != {NO_ROOM}:\n            break\n"
        text += "".join(f"        _room_{c_name} = max(_room_{c_name}, _result.{c_name}_len)\n" for c_name, _ in export.outputs)
    else:
        text += f"    _result = {symbol}({', '.join(args)})\n"
    if export.can_refuse:
        text += f"    if _result.status in ({NOT_TEXT}, {NO_SUCH_VARIANT}):\n        raise ValueError(\"an argument can't be a value of its type\")\n"
    if export.wrap == "option":
        text += f"    if _result.status == {OTHER}:\n        return None\n"
    if export.wrap == "result":
        text += f"    if _result.status == {OTHER}:\n        raise Rejected({python_shape(export.other)})\n"
    return text + f"    return {python_shape(export.ok)}\n"


def files(library, version):
    names = [safe(it.name, RESERVED) for it in library.exports]
    check_names("Python", set(), [(f"the function `{it.name}`", name) for it, name in zip(library.exports, names)]
                + [(f"the type `{it.name}`", it.name) for it in library.enums + library.structs])
    check_names("Python", RESERVED, [(f"the type `{it.name}`", it.name) for it in library.enums + library.structs])
    for struct in library.structs:
        for field, _ in struct.fields:
            if field.startswith("_") or field in ("index", "count"):
                raise ExportError(f"the field `{field}` of `{struct.name}` can't have that name in Python's NamedTuple. Rename it")
    text = (f'"""{library.name}, a Rattle library. {library.proof}.\n\nWritten by `rattle-litewait export`. It needs Python 3.9 or later, '
            'on x86-64 Linux with glibc.\n\n'
            "PROVED is about the crate's source. The compiled library, and this file, aren't proved. This file checks each\n"
            'argument before it crosses. Any thread may call these functions, and a call lets other threads run.\n"""\n'
            "from __future__ import annotations\n\nimport ctypes\nimport enum\nimport math\nimport numbers\nimport operator\nimport os\n"
            "from typing import Iterable, NamedTuple\n\n"
            f"_library = ctypes.CDLL(os.path.join(os.path.dirname(os.path.abspath(__file__)), \"lib{library.name}.so\"))\n"
            f"_library.{library.prefix}_is_proved.argtypes = []\n_library.{library.prefix}_is_proved.restype = ctypes.c_bool\n\n"
            "#: Whether Rattle proved the crate's source when this was made. The library itself says so.\n"
            f"PROVED: bool = _library.{library.prefix}_is_proved()\n\n"
            f"__all__ = {['PROVED', 'Rejected', *(it.name for it in library.enums + library.structs), *names]!r}\n")
    text += SUPPORT
    for enum in library.enums:
        text += f"\n\nclass {enum.name}(enum.IntEnum):\n" + "".join(
            f"    {safe(variant, RESERVED | {'name', 'value'})} = {index}\n" for index, variant in enumerate(enum.variants))
    for struct in library.structs:
        text += f"\n\nclass {struct.name}(NamedTuple):\n" + "".join(
            f"    {safe(name, RESERVED)}: {struct_field_type(node, library)}\n" for name, node in struct.fields)
    for export in library.exports:
        if export.is_direct:
            continue
        fields = [("status", "ctypes.c_uint32")] + [
            (f"{c_name}_len", "ctypes.c_size_t") if value.is_buffer else (c_name, c_type(value)) for c_name, value in export.fields]
        text += (f"\n\nclass _{result_type(export)}(ctypes.Structure):\n    _fields_ = ["
                 + ", ".join(f'("{name}", {kind})' for name, kind in fields) + "]\n")
    text += "\n\n"
    for export in library.exports:
        kinds = []
        for param in export.params:
            if param.how == "leaf":
                kinds.append(c_type(param.value))
            elif param.how == "struct":
                kinds += [c_type(value) for _, value in param.parts]
            else:
                item = f"ctypes.{C_TYPES[param.value.item]}"
                kinds += ["ctypes.c_char_p" if param.value.item == "u8" else f"ctypes.POINTER({item})", "ctypes.c_size_t"]
        for _, value in export.outputs:
            kinds += [f"ctypes.POINTER(ctypes.{C_TYPES[value.item]})", "ctypes.c_size_t"]
        result = f"_{result_type(export)}" if not export.is_direct else c_type(export.ok.parts[0][2]) if export.ok.parts else "None"
        text += f"_library.{export.symbol}.argtypes = [{', '.join(kinds)}]\n_library.{export.symbol}.restype = {result}\n"
    text += "".join(function(export, library) for export in library.exports)
    project = (f'[build-system]\nrequires = ["setuptools>=61"]\nbuild-backend = "setuptools.build_meta"\n\n[project]\nname = "{library.name}"\n'
               f'version = "{version}"\ndescription = "A Rattle library ({library.proof})"\nrequires-python = ">=3.9"\n\n'
               f'[tool.setuptools]\npackages = ["{library.name}"]\n\n[tool.setuptools.package-data]\n{library.name} = ["*.so", "py.typed"]\n')
    return {f"{library.name}/__init__.py": text, f"{library.name}/py.typed": "", "pyproject.toml": project}


def struct_field_type(node, library):
    if node[0] == "path" and node[1] == "Vec":
        return "bytes" if node[2][0][1] == "u8" else f"list[{'float' if is_float(node[2][0][1]) else 'int'}]"
    if any(enum.name == node[1] for enum in library.enums):
        return node[1]
    return {"String": "str", "bool": "bool", "f32": "float", "f64": "float"}.get(node[1], "int")
