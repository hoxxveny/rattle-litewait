const frames = require('sensor-frame');

console.log(frames.PROVED ? 'PROVED' : 'UNPROVED');

const wire = frames.build('Alarm', [7, 8, 9]);
console.log(Buffer.from(wire).toString('hex'));

const frame = frames.parse(Buffer.concat([wire, Buffer.from('the next frame')]));
console.log(frame.kind, `[${Array.from(frame.payload).join(', ')}]`, String(frame.size));   // a usize is a BigInt

const cut = wire.subarray(0, wire.length - 1);
for (const bad of [Buffer.from(''), Buffer.from('hello'), cut, Uint8Array.of(...cut, 0)]) {
  try {
    frames.parse(bad);
  } catch (problem) {
    if (!(problem instanceof frames.Rejected)) throw problem;
    console.log('refused:', problem.error);
  }
}
