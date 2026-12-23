const arm = require('arm-limits');

console.log(arm.PROVED ? 'PROVED' : 'UNPROVED');
const limits = { low: 100, high: 900, maxStep: 150 };

// Whatever the target is, the joint slows down and stops at its limit.
const path = [500];
for (;;) {
  const after = arm.nextPosition(limits, path.at(-1), 4_000_000_000);
  if (after === path.at(-1)) break;
  path.push(after);
}
console.log(`[${path.join(', ')}]`);
console.log(arm.allInside(limits, path), arm.allInside(limits, [100, 901]));
console.log(arm.nextPosition(limits, 99, 500));   // it starts outside, so there is no safe step

try {
  arm.nextPosition(limits, -1, 500);
} catch (error) {
  console.log('refused:', error.message);
}
