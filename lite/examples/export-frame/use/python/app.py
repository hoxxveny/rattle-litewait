import sensor_frame
from sensor_frame import Kind

print("PROVED" if sensor_frame.PROVED else "UNPROVED")

wire = sensor_frame.build(Kind.Alarm, bytes([7, 8, 9]))
print(wire.hex())

frame = sensor_frame.parse(wire + b"the next frame")
print(frame.kind.name, list(frame.payload), frame.size)

for bad in (b"", b"hello", wire[:-1], wire[:-1] + b"\x00"):
    try:
        sensor_frame.parse(bad)
    except sensor_frame.Rejected as problem:
        print("refused:", problem.error.name)
