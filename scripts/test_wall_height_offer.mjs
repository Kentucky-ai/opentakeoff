// Changing a condition's H offers to re-height the walls already drawn at another height (trade check 2026-11-21).
import { readFileSync } from 'node:fs';
import { wallsAtOtherHeight, heightOfferLabel } from '../frontend/src/lib/wallHeight.js';
let failed = 0;
const assert = (ok, msg) => { if (!ok) { failed++; console.error('FAIL', msg); } };
const shapes = [
  { id: 'a', condition_id: 'c1', measure_role: 'surface_area', height_ft: 8 },
  { id: 'b', condition_id: 'c1', measure_role: 'surface_area', height_ft: 8 },
  { id: 'w', condition_id: 'c1', measure_role: 'surface_area', height_ft: 4, height_override: true },
  { id: 'n', condition_id: 'c1', measure_role: 'surface_area', height_ft: 9 },
  { id: 'f', condition_id: 'c1', measure_role: 'floor_area' },
  { id: 'o', condition_id: 'c2', measure_role: 'surface_area', height_ft: 8 },
];
assert(wallsAtOtherHeight(shapes, 'c1', 9).map((s) => s.id).join() === 'a,b', 'only this condition\'s walls at another height, not its own-height ones');
assert(wallsAtOtherHeight(shapes, 'c1', 0).length === 0, 'no offer for a blank H');
assert(wallsAtOtherHeight(shapes, 'c1', null).length === 0, 'no offer for a cleared H');
assert(heightOfferLabel(2, "9'-0\"") === "Apply 9'-0\" to the 2 walls already drawn", 'label plural');
assert(heightOfferLabel(1, "9'") === "Apply 9' to the 1 wall already drawn", 'label singular');
const src = readFileSync(new URL('../frontend/src/pages/TakeoffCanvas.jsx', import.meta.url), 'utf8');
assert((src.match(/wallsAtOtherHeight\(shapes, activeCond, v\)/g) || []).length === 2, 'both H fields (own and assembly conditions) ask which walls to offer');
assert(/dispatchShape\(\{ type: "stack", rows \}\)/.test(src), 'applying is one undoable stack command');
assert(/data-height-offer/.test(src) && /aria-label=\{tx\("Keep walls at their drawn height"\)\}/.test(src), 'the offer and Keep render beside H');
if (failed) process.exit(1);
console.log('wall height offer: ok');
