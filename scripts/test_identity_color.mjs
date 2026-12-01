import assert from "node:assert/strict";
import { PALETTE, AGENT_COLOR, UNATTRIBUTED_COLOR, assignColor, colorOf, contrast, distance, fallbackColor, generated, initials, memberColor, readable } from "../frontend/src/lib/identityColor.js";
import { readFileSync } from "node:fs";

// the condition palette, read from its canonical home (a .jsx file node cannot import)
const hatches = readFileSync(new URL("../frontend/src/components/hatches.jsx", import.meta.url), "utf8");
const CONDITION_COLORS = hatches.slice(hatches.indexOf("export const PALETTE"), hatches.indexOf("];", hatches.indexOf("export const PALETTE"))).match(/#[0-9a-f]{6}/gi);
assert.ok(CONDITION_COLORS.length >= 20);

// the curated twelve: readable, distinct, and clear of every condition / trade colour
assert.equal(new Set(PALETTE).size, 12);
for (const color of PALETTE) {
  assert.ok(contrast(color, "#ffffff") >= 4.6, `${color}: white 12px text`);
  assert.ok(contrast(color, "#14171c") >= 3.1, `${color}: visible on graphite`);
  assert.ok(Math.min(...CONDITION_COLORS.map((c) => distance(color, c))) >= 13.5, `${color}: not a condition colour`);
}
let closest = Infinity;
PALETTE.forEach((a, i) => PALETTE.slice(i + 1).forEach((b) => { closest = Math.min(closest, distance(a, b)); }));
assert.ok(closest >= 22, `pairwise distance ${closest}`);
assert.ok(readable(AGENT_COLOR));

// assignment: curated first, in order; collision-free far past twelve; a freed curated colour comes back first
const used = [];
for (let i = 0; i < 60; i++) {
  const next = assignColor(used);
  assert.ok(!used.includes(next) && readable(next), `assignment ${i}`);
  used.push(next);
}
assert.deepEqual(used.slice(0, 12), PALETTE);
assert.equal(assignColor(used.filter((c) => c !== PALETTE[5])), PALETTE[5]);
assert.equal(assignColor(["#3B6AB0"]), PALETTE[1], "case-insensitive");

// parity with backend/collab/team/identity_colors.py (tests/test_collab_awareness.py pins the same values)
assert.deepEqual([0, 1, 2, 3].map(generated), ["#c34b4b", "#2b8245", "#9d4dd5", "#7e742a"]);
assert.equal(fallbackColor("dana"), "#7f751a");
assert.equal(fallbackColor("dana@example.invalid"), "#826035");

// the colour shown: the stored/stamped one, the assistant's, else the stable fallback
const members = new Map([["sam@x", { color: "#765ed4" }]]);
assert.equal(colorOf({ user_id: "sam@x" }, members), "#765ed4");
assert.equal(colorOf({ user_id: "dana@x", color: "#c2477e" }), "#c2477e");
assert.equal(colorOf({ user_id: "dana@x", color: "red; background:url(x)" }), fallbackColor("dana@x"), "never a raw value");
assert.equal(colorOf({ user_id: "agent:mcp:x", actor_kind: "agent" }), AGENT_COLOR);
assert.equal(colorOf({ id: "agent", kind: "agent" }), AGENT_COLOR);
assert.equal(initials("Dana Estimator"), "DE");
assert.equal(initials("  lee "), "L");
assert.equal(initials(""), "?");
// One colour source (three-user run 2026-11-01): catch-up dots, canvas tints and the inspector's "Measured by" used a
// hash of the id while avatars and cursors used the member's ASSIGNED colour. By id they now read the member record.
const team = new Map([["u-dana", { user_id: "u-dana", color: "#c2477e" }], ["u-sam", { user_id: "u-sam", color: "#2e7d32" }]]);
assert.equal(memberColor("u-dana", team), "#c2477e");
assert.equal(memberColor("u-sam", team), colorOf({ user_id: "u-sam", color: "#2e7d32" }), "a dot by id matches the avatar");
assert.equal(memberColor("u-new", team), fallbackColor("u-new"), "no member record: the avatar's own fallback");
assert.equal(memberColor("", team), UNATTRIBUTED_COLOR);
for (const [file, call] of [["components/ChangeTints.jsx", "identityColor(r.user_id, team)"], ["components/CatchUpPanel.jsx", "identityColor(item.user_id, team)"],
  ["components/LineProvenance.jsx", "identityColor(p.user_id, team)"]]) {
  const src = readFileSync(new URL(`../frontend/src/${file}`, import.meta.url), "utf8");
  assert.ok(src.includes(call), `${file} colours a person by their member record`);
  assert.match(src, /useTeamColors\(projectId/, `${file} reads the project's member colours`);
}
const lp = readFileSync(new URL("../frontend/src/components/LineProvenance.jsx", import.meta.url), "utf8");
assert.ok(!/presenceColor\(String\(userId\)\)/.test(lp), "no hashed colour by id alone");
console.log("Identity colours: curated palette readable and distinct from conditions, collision-free assignment, backend parity, safe colour choice passed");
