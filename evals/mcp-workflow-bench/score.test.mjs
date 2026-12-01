import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { answerSf, frameOf, scoreSet, shoelace, toNorm } from "./score.mjs";

const ref = JSON.parse(readFileSync(new URL("./plan-set/control/reference.json", import.meta.url), "utf8"));
const frame = frameOf(ref);
const upp = ref.scale.feet_per_image_px;
const exact = () => ref.rooms.map((r) => ({ label: r.label, area_sf: Math.round(answerSf(r, ref) * 100) / 100, verts_norm: toNorm(r.verts_px, frame), straightened_sf: 0 }));

test("the control's answer is the analytic wall-face rectangle", () => {
  assert.deepEqual(frame, { w: 2448, h: 1584 });
  assert.equal(shoelace([[0, 0], [2, 0], [2, 3], [0, 3]]), 6);
  assert.ok(Math.abs(answerSf(ref.rooms[0], ref) - 974 * 574 / 1296) < 1e-9);
});

test("exact rings pass, and are accurate", () => {
  const s = scoreSet(ref, exact(), frame, upp);
  assert.equal(s.pass, true, s.failures.join("; "));
  assert.equal(s.accuracy_pass, true);
});

test("a ring the app moved and disclosed passes conformance and is reported against the reference", () => {
  const rows = exact();
  const grown = [[240, 1364], [1220, 1364], [1220, 784], [240, 784]];
  rows[0] = { ...rows[0], verts_norm: toNorm(grown, frame), area_sf: 438.58, straightened_sf: 7.2 };
  const s = scoreSet(ref, rows, frame, upp);
  assert.equal(s.pass, true, s.failures.join("; "));
  assert.equal(s.accuracy_pass, false);
  assert.match(s.accuracy[0], /OFFICE 101/);
});

test("an undisclosed change, a ruler that disagrees, a wrong frame or a missing room fails", () => {
  const moved = exact();
  moved[0] = { ...moved[0], area_sf: 438.58 };
  assert.match(scoreSet(ref, moved, frame, upp).failures.join(), /disclosed change/);
  const ruler = exact();
  ruler[1] = { ...ruler[1], straightened_sf: 5, area_sf: ruler[1].area_sf + 5 };
  assert.match(scoreSet(ref, ruler, frame, upp).failures.join(), /ruler/);
  assert.match(scoreSet(ref, exact(), { w: 1584, h: 2448 }, upp).failures.join(), /frame/);
  assert.match(scoreSet(ref, exact().slice(0, 3), frame, upp).failures.join(), /3 rooms committed/);
});
