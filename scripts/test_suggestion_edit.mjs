// lib/suggestionEdit.js — split and merge for suggested rooms (audit #26).
import assert from "node:assert/strict";
import { mergeRings, splitRing } from "../frontend/src/lib/suggestionEdit.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const area = (r) => Math.abs(r.reduce((a, p, i) => { const q = r[(i + 1) % r.length]; return a + p[0] * q[1] - q[0] * p[1]; }, 0) / 2);
const net = (s) => area(s.ring) - (s.holes || []).reduce((a, h) => a + area(h), 0);
const sq = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];

t("two rooms sharing an edge merge into one outline with the summed area", () => {
  const m = mergeRings([{ ring: sq(0.1, 0.1, 0.3, 0.2) }, { ring: sq(0.3, 0.1, 0.5, 0.2) }]);
  assert.ok(!m.error, m.error);
  assert.ok(Math.abs(net(m) - 0.04) < 1e-6, String(net(m)));
});
t("an edge drawn with extra vertices on one side still merges", () => {
  const b = [[0.3, 0.1], [0.5, 0.1], [0.5, 0.2], [0.3, 0.2], [0.3, 0.15]];
  const m = mergeRings([{ ring: sq(0.1, 0.1, 0.3, 0.2) }, { ring: b }]);
  assert.ok(!m.error); assert.ok(Math.abs(net(m) - 0.04) < 1e-6);
});
t("rooms a wall apart are never bridged", () => {
  const m = mergeRings([{ ring: sq(0.1, 0.1, 0.3, 0.2) }, { ring: sq(0.31, 0.1, 0.5, 0.2) }]);
  assert.match(m.error, /don't touch/);
  assert.match(mergeRings([{ ring: sq(0, 0, 1, 1) }]).error, /two or more/);
});
t("a line across a room splits it in two, largest first, areas adding up", () => {
  const p = splitRing({ ring: sq(0.1, 0.1, 0.5, 0.3) }, [0.2, 0.1], [0.2, 0.3]);
  assert.equal(p.length, 2);
  assert.ok(Math.abs(net(p[0]) - 0.06) < 1e-6 && Math.abs(net(p[1]) - 0.02) < 1e-6, JSON.stringify(p.map(net)));
});
t("clicks just inside the walls still cut wall to wall", () => {
  const p = splitRing({ ring: sq(0.1, 0.1, 0.5, 0.3) }, [0.3, 0.105], [0.3, 0.295]);
  assert.equal(p.length, 2);
});
t("a room with a hole keeps the hole in its piece", () => {
  const p = splitRing({ ring: sq(0.1, 0.1, 0.5, 0.3), holes: [sq(0.35, 0.15, 0.4, 0.2)] }, [0.2, 0.1], [0.2, 0.3]);
  assert.equal(p.length, 2);
  assert.ok(Math.abs(net(p[0]) - (0.06 - 0.0025)) < 1e-6, String(net(p[0])));
});
t("a line that misses the room says so", () => {
  assert.match(splitRing({ ring: sq(0.1, 0.1, 0.5, 0.3) }, [0.6, 0.1], [0.6, 0.3]).error, /doesn't cross/);
  assert.match(splitRing({ ring: sq(0.1, 0.1, 0.5, 0.3) }, [0.2, 0.2], [0.2, 0.2]).error, /two different/);
});

console.log(`\n${pass} passed`);
