// Calls every function of all_types with boundary values, bad inputs, 100,000 calls and worker threads.
const assert = require('node:assert');
const vm = require('node:vm');
const { Worker, isMainThread, workerData } = require('node:worker_threads');
const t = require('all-types');

function work(count) {
  for (let i = 0; i < count; i++) {
    const [numbers, text] = t.sortOut([i, -i], true);
    if (numbers[0] !== i || numbers[1] !== -i || text !== 'good' || t.sameText(`text ${i}`) !== `text ${i}`) throw new Error(`mistake at ${i}`);
  }
}

if (!isMainThread) {
  work(workerData);
  return;
}

assert.strictEqual(t.PROVED, process.argv[2] === 'PROVED');
const arrays = { U8: Uint8Array, I8: Int8Array, U16: Uint16Array, I16: Int16Array, U32: Uint32Array, I32: Int32Array, U64: BigUint64Array,
  I64: BigInt64Array, Usize: BigUint64Array, Isize: BigInt64Array };
for (const [name, Kind] of Object.entries(arrays)) {
  const bits = Kind.BYTES_PER_ELEMENT * 8, big = bits === 64;
  let [low, high] = name[0] === 'U' ? [0n, 2n ** BigInt(bits) - 1n] : [-(2n ** BigInt(bits - 1)), 2n ** BigInt(bits - 1) - 1n];
  const bad = [low - 1n, high + 1n];
  if (!big) [low, high] = [Number(low), Number(high)];
  const echo = t[`echo${name}`], copy = t[`copy${name}`];
  assert.strictEqual(echo(low), low);
  assert.strictEqual(echo(high), high);
  const values = Array(400).fill([low, high]).flat();   // more than the first try has room for
  assert.deepStrictEqual(copy(values), Kind.from(values));
  assert.deepStrictEqual(copy(Kind.from(values)), Kind.from(values));
  assert.deepStrictEqual(copy([]), new Kind(0));
  for (const it of bad) {
    assert.throws(() => echo(big ? it : Number(it)), RangeError);
    assert.throws(() => copy([big ? it : Number(it)]), RangeError);
  }
  for (const it of [1.5, NaN, '1', null, undefined, true, {}]) assert.throws(() => echo(it), (error) => error instanceof TypeError || error instanceof RangeError);
  assert.throws(() => copy('text'), TypeError);
  assert.throws(() => copy(new (Kind === Uint8Array ? Int8Array : Uint8Array)(2)), TypeError);
}
assert.strictEqual(t.echoU64(7), 7n);
assert.throws(() => t.echoU64(2 ** 53), TypeError);   // a Number is exact only below that
assert.throws(() => t.echoU32(5n), TypeError);

for (const it of [0, -0, 5e-324, Number.MAX_VALUE, Infinity, NaN, 0.1]) assert(Object.is(t.echoF64(it), it));
assert.strictEqual(t.echoF32(0.1), Math.fround(0.1));
assert.throws(() => t.echoF32(1e39), RangeError);
assert.deepStrictEqual(t.copyF64([0.1, Infinity]), Float64Array.of(0.1, Infinity));
assert.deepStrictEqual(t.copyF32([0.5]), Float32Array.of(0.5));
assert.strictEqual(t.echoBool(true), true);
assert.throws(() => t.echoBool(1), TypeError);

for (const it of ['', 'héllo \0 😀', 'x'.repeat(5000)]) assert.strictEqual(t.sameText(it), it);
assert.throws(() => t.sameText('\ud800'), TypeError);
assert.throws(() => t.sameText('a\udc00'), TypeError);
assert.deepStrictEqual(t.copyU8(new Uint8Array(new SharedArrayBuffer(3))), new Uint8Array(3));

// A buffer that is gone or too short isn't an empty list. A shared one is copied, also if it is from another realm.
const gone = new Uint8Array([1, 2, 3]);
structuredClone(gone.buffer, { transfer: [gone.buffer] });
assert.throws(() => t.copyU8(gone), /detached or has shrunk/);
const shorter = new ArrayBuffer(8, { maxByteLength: 16 }), view = new Uint8Array(shorter, 4);
if (shorter.resizable) {
  shorter.resize(2);
  assert.throws(() => t.copyU8(view), /detached or has shrunk/);
}
assert.throws(() => t.copyU8(Object.create(Uint8Array.prototype)), TypeError);
class Liar extends Uint8Array {
  get length() { return 1e9; }
  get buffer() { return new ArrayBuffer(8); }
}
assert.strictEqual(t.copyU8(new Liar([1, 2])).length, 2);
const foreign = new Uint8Array(vm.runInNewContext('new SharedArrayBuffer(4)'));
assert(!(foreign.buffer instanceof SharedArrayBuffer));
const addon = require('all-types/all_types.node'), real = addon.copy_u8;
let crossed;
addon.copy_u8 = (it) => real(crossed = it);
t.copyU8(foreign.fill(7));
assert(crossed.buffer instanceof ArrayBuffer && crossed.length === 4 && crossed[3] === 7);
addon.copy_u8 = real;
assert.deepStrictEqual(t.sizes('héllo', [1, 2, 3]), [6n, 3n]);
assert.throws(() => t.sortOut([3, -4], false), (error) => {
  assert(error instanceof t.Rejected);
  assert.deepStrictEqual(error.error, [false, Int32Array.of(3, -4)]);
  return true;
});
assert.strictEqual(t.onlyPositive(1), undefined);
assert.throws(() => t.onlyPositive(0), t.Rejected);
assert.strictEqual(t.finite(2.5), 2.5);
assert.strictEqual(t.finite(NaN), null);
assert.strictEqual(t.delete_(1, 2, 3), 2);
assert.strictEqual(t.nothing(), undefined);
assert.strictEqual(t.mustNotBeZero(9), 9);
const part = { look: 'Bright', weight: 1.5, offset: -32768 };
assert.deepStrictEqual(t.describe(part, 'Plain', 'note'), { look: 'Plain', offset: -32768, words: 'note', weights: Float64Array.of(1.5) });
assert.throws(() => t.describe(part, 'toString', 'note'), TypeError);
assert.throws(() => t.describe(null, 'Plain', 'note'), TypeError);

// The addon itself, without index.js, still refuses a wrong type.
const native = require('all-types/all_types.node');
for (const args of [[], [1], ['x', 'y'], [new Uint8Array(1), 5]]) assert.throws(() => native.sizes(...args), TypeError);

const rss = () => { global.gc(); return process.memoryUsage().rss; };
// V8 takes memory in steps until it has the heap that it wants, but a leak would add some in every round.
let grown = Infinity, before = rss();
for (let round = 0; round < 8; round++) {
  work(100000);
  const now = rss();
  grown = Math.min(grown, Math.max(0, now - before));
  before = now;
}
assert(grown < 1e6, `every 100,000 calls left ${grown} bytes or more`);
Promise.all(Array.from({ length: 4 }, () => new Promise((resolve, reject) => {
  new Worker(__filename, { workerData: 5000 }).on('error', reject).on('exit', (code) => (code ? reject(new Error(`exit ${code}`)) : resolve()));
}))).then(() => console.log(`node ok, ${Math.round(grown / 1024)} KiB more after 100,000 loops, and 4 workers`));
