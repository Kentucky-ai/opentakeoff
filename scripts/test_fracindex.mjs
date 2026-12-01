import assert from "node:assert/strict";
import { between, initialKeys } from "../frontend/src/lib/fracIndex.js";
let random = 7;
const next = () => {
  random = (Math.imul(random, 1664525) + 1013904223) >>> 0;
  return random / 2 ** 32;
};
const keys = [];
for (let i = 0; i < 10000; i++) {
  const index = Math.floor(next() * (keys.length + 1)),
    left = keys[index - 1] ?? null,
    right = keys[index] ?? null;
  const key = between(left, right);
  assert.ok(left == null || left < key);
  assert.ok(right == null || key < right);
  assert.ok(/^[0-9A-Za-z]+$/.test(key));
  keys.splice(index, 0, key);
}
assert.equal(new Set(keys).size, 10000);
assert.deepEqual([...keys].sort(), keys);
assert.throws(() => between("b", "a"));
assert.throws(() => between("V", "V"));
assert.throws(() => between("a!"));
const rows = [{ id: "a" }, { id: "b" }, { id: "c" }];
const initial = initialKeys(rows);
assert.ok(initial.a < initial.b && initial.b < initial.c);
console.log(
  "Fractional order: 10000 seeded arbitrary insertions remain unique and sorted; bounds/legacy keys guarded",
);

assert.ok(
  Math.max(
    ...Object.values(
      initialKeys(Array.from({ length: 10000 }, (_, id) => ({ id: String(id) }))),
    ).map((key) => key.length),
  ) < 20,
);
