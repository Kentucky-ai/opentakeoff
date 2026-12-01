// dedupeRooms — one region per room number, with the enlarged-detail guard
// : a room drawn AGAIN as a 2x detail traces at 4x the
// plan area, and keep-the-largest used to hand back the detail's ring with a
// confident wrong quantity. Two scales for one number = WITHHELD, not a pick.
import assert from "node:assert/strict";
import { dedupeRooms } from "../mcp/detect.js";

const ring = (x, y, w, h) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
const t = (room, x, y, w, h) => ({ room, seed_norm: [x + w / 2, y + h / 2], verts_norm: ring(x, y, w, h) });
const PAGE = [1000, 800];
let n = 0;
const T = (name, fn) => { fn(); n++; };

T("a number traced once keeps its region", () => {
  const { kept, ambiguous } = dedupeRooms([t("101", 0.1, 0.1, 0.1, 0.1)], PAGE);
  assert.equal(kept.length, 1);
  assert.deepEqual(ambiguous, []);
});

T("a keynote repeat at similar size keeps the largest (unchanged rule)", () => {
  const { kept, ambiguous } = dedupeRooms(
    [t("101", 0.1, 0.1, 0.10, 0.10), t("101", 0.5, 0.5, 0.11, 0.11)], PAGE);
  assert.equal(kept.length, 1);
  assert.equal(kept[0].seed_norm[0] > 0.5, true, "the larger of two same-scale rings");
  assert.deepEqual(ambiguous, []);
});

T("a 2x enlarged detail (4x area) withholds the number entirely", () => {
  const { kept, ambiguous } = dedupeRooms(
    [t("012", 0.1, 0.1, 0.1, 0.1), t("012", 0.6, 0.6, 0.2, 0.2)], PAGE);
  assert.equal(kept.length, 0, "never pick a size when the sheet speaks two scales");
  assert.equal(ambiguous.length, 1);
  assert.equal(ambiguous[0].room, "012");
  assert.match(ambiguous[0].reason, /enlarged detail/);
});

T("other rooms are untouched by one number's ambiguity", () => {
  const { kept, ambiguous } = dedupeRooms(
    [t("012", 0.1, 0.1, 0.1, 0.1), t("012", 0.6, 0.6, 0.2, 0.2), t("013", 0.3, 0.3, 0.1, 0.1)], PAGE);
  assert.deepEqual(kept.map((k) => k.room), ["013"]);
  assert.equal(ambiguous.length, 1);
});

console.log(`detect dedupe: ${n} tests passed`);
