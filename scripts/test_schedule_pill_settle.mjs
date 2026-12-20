// The Schedules pane's "Add N to conditions?" pill (live test 2026-12-15): after Yes the pane scrolls the next schedule
// up and its pill lands under the resting pointer, so a quick second click added a schedule nobody read. A pointer click
// on a pill that appeared or moved within 400 ms is ignored; a keyboard activation goes through.
// Run: node scripts/test_schedule_pill_settle.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const { settleGuard, SETTLE_MS } = await import(pathToFileURL(path.join(root, "frontend/src/lib/settleGuard.js")).href);

{
  let t = 1000;
  const g = settleGuard(() => t);
  t += 120;
  assert.equal(g.allows({ detail: 1 }), false, "a click 120 ms after the pill appeared is ignored");
  t += SETTLE_MS;
  assert.equal(g.allows({ detail: 1 }), true, "a click once it has sat still goes through");
  g.moved();                // the pane scrolled it
  t += 50;
  assert.equal(g.allows({ detail: 1 }), false, "a click on a pill that just scrolled under the pointer is ignored");
  assert.equal(g.allows({ detail: 0 }), true, "Enter / Space on the focused button always goes through");
  t += SETTLE_MS;
  assert.equal(g.allows({ detail: 2 }), true);
  console.log("  ✓ the guard ignores clicks on a pill that just appeared or moved");
}

{
  const src = fs.readFileSync(path.join(root, "frontend/src/components/CanvasScopePanel.jsx"), "utf8");
  const i = src.indexOf("export function AddToConditionsPill(");
  const pill = src.slice(i, src.indexOf("export default function", i));
  assert.match(pill, /settleGuard\(\)/, "the pill holds a guard");
  assert.match(pill, /addEventListener\("scroll", moved, true\)/, "any scroll that moves it re-arms the guard");
  assert.match(pill, /className="sp-add-yes"[^>]*onClick=\{aimed\(onYes\)\}/, "Yes is guarded");
  assert.match(pill, /className="sp-add-no"[^>]*onClick=\{aimed\(onNo\)\}/, "No is guarded");
  console.log("  ✓ Yes and No on the pill go through the guard");
}
