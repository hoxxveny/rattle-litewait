"""Calls every function of all_types with boundary values, bad inputs, 100,000 calls and threads."""
import array
import math
import os
import sys
import threading

import all_types as t
from all_types import Look, Part


def refused(kind, call, *args):
    try:
        call(*args)
    except kind:
        return
    raise AssertionError(f"{call.__name__}{args} wasn't refused")


def resident():
    with open("/proc/self/statm") as file:
        return int(file.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")


assert t.PROVED is (sys.argv[1] == "PROVED")
for name, bits in {"8": 8, "16": 16, "32": 32, "64": 64, "size": 64}.items():
    for sign, low, high in (("u", 0, 2**bits - 1), ("i", -(2 ** (bits - 1)), 2 ** (bits - 1) - 1)):
        echo, copy = getattr(t, f"echo_{sign}{name}"), getattr(t, f"copy_{sign}{name}")
        assert [echo(low), echo(high), echo(1)] == [low, high, 1]
        values = [low, high, 1] * 400   # more than the first try has room for
        given = bytes(values) if (sign, bits) == ("u", 8) else values
        assert copy(given) == given and len(copy(given[:0])) == 0
        for bad in (low - 1, high + 1, 2**200, -(2**200)):
            refused(OverflowError, echo, bad)
        for bad in (1.0, "1", None, True):
            refused(TypeError, echo, bad)
        refused(TypeError if (sign, bits) == ("u", 8) else OverflowError, copy, [high + 1])

for value in (0.0, -0.0, 5e-324, 1.7976931348623157e308, math.inf, -math.inf, 0.1):
    assert t.echo_f64(value) == value and math.copysign(1, t.echo_f64(value)) == math.copysign(1, value)
assert math.isnan(t.echo_f64(math.nan)) and t.echo_f32(0.5) == 0.5 and t.echo_f32(math.inf) == math.inf
assert t.copy_f64([0.1, math.inf]) == [0.1, math.inf] and t.copy_f32([0.5]) == [0.5]
refused(OverflowError, t.echo_f32, 1e39)
refused(TypeError, t.echo_f64, "1.0")
assert t.echo_bool(True) is True and t.echo_bool(False) is False
refused(TypeError, t.echo_bool, 1)

for text in ("", "héllo \0 😀", "x" * 5000):
    assert t.same_text(text) == text
refused(UnicodeEncodeError, t.same_text, "\ud800")
refused(TypeError, t.same_text, b"bytes")
assert t.sizes("héllo", [1, 2, 3]) == (6, 3)
assert t.sort_out(range(-500, 500), True) == (list(range(-500, 500)), "good")
try:
    t.sort_out([3, -4], False)
    raise AssertionError("sort_out took it")
except t.Rejected as error:
    assert error.error == (False, [3, -4])
assert t.only_positive(1) is None
refused(t.Rejected, t.only_positive, 0)
assert t.finite(2.5) == 2.5 and t.finite(math.nan) is None
assert t.delete(1, 2, 3) == 2 and t.nothing() is None and t.must_not_be_zero(9) == 9


class Liar(bytes):
    """Says that it is longer than it is, which mustn't make the library read past its end."""

    def __bytes__(self):
        return self

    def __len__(self):
        return 1 << 33


class Text(str):
    def encode(self, *_):
        return Liar(b"abc")


class Number(int):
    def __le__(self, _):
        return True

    __ge__ = __le__


assert t.copy_u8(Liar(b"abc")) == b"abc" and t.same_text(Text("abc")) == "abc"
refused(OverflowError, t.echo_u8, Number(300))
assert t.copy_u8(bytearray(b"abc")) == t.copy_u8(memoryview(b"abc")) == t.copy_u8(memoryview(b"a-b-c")[::2]) == b"abc"
refused(TypeError, t.copy_u8, memoryview(array.array("I", [1, 2])))
part = Part(look=Look.Bright, weight=1.5, offset=-32768)
made = t.describe(part, Look.Plain, "note")
assert (made.look, made.offset, made.words, made.weights) == (Look.Plain, -32768, "note", [1.5])
refused(TypeError, t.describe, part, 1, "note")
refused(OverflowError, t.describe, part._replace(offset=32768), Look.Plain, "note")
refused(TypeError, t.describe, (Look.Plain, 1.0, 1), Look.Plain, "note")


def work(count, mistakes):
    for index in range(count):
        if t.sort_out([index, -index], True) != ([index, -index], "good") or t.same_text(f"text {index}") != f"text {index}":
            mistakes.append(index)


mistakes = []
work(5000, mistakes)
before = resident()
work(100_000, mistakes)
grown = resident() - before
assert grown < 2_000_000, f"100,000 calls left {grown} bytes"
for _ in range(100):   # threads that end give their memory back
    threads = [threading.Thread(target=work, args=(50, mistakes)) for _ in range(8)]
    [it.start() for it in threads], [it.join() for it in threads]
assert not mistakes and resident() - before < 8_000_000, resident() - before
print(f"python ok, {grown // 1024} KiB more after 100,000 loops, {(resident() - before) // 1024} KiB after 800 threads")
