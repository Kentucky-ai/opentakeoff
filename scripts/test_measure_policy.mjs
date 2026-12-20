// Node tests for the measurement policy (lib/measurePolicy.js) and the
// accessory-first flooring-type inference order (lib/buildup.js) behind it.
// The rules under test: base of ANY type and transitions
// are LINEAR-only; LVT is AREA-only; the accessory word beats the material
// word when a tag names both ("rubber base" is base, not rubber).
// Run: node scripts/test_measure_policy.mjs   — exits non-zero on any failure.
import { TOOL_ROLE, ROLE_TOOL, MEASURE_POLICY, policyFor, roleAllowed, toolAllowed, policyMessage, preferredTool, runConditionLike, reassignBlock } from "../frontend/src/lib/measurePolicy.js";
import { readFileSync } from "node:fs";
import { inferFlooringType } from "../frontend/src/lib/buildup.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

console.log("policy table");
ok(policyFor("base")?.roles.join() === "linear", "base is linear-only");
ok(policyFor("transition")?.roles.join() === "linear", "transition is linear-only");
ok(policyFor("lvt")?.roles.join() === "floor_area,deduct", "lvt is area-only (deduct rides area)");
ok(policyFor("ceramic") === null && policyFor("stairs") === null && policyFor(undefined) === null,
  "unlisted types are unrestricted");
// live 2026-10-21: a symbol sweep counted mechanical equipment into CPTT-1 (carpet tile, type "unknown")
for (const t of ["unknown", "carpet_tile", "carpet", "vct", "sheet_vinyl", "hardwood", "epoxy", "polished_concrete"])
  ok(!roleAllowed(t, "count") && roleAllowed(t, "floor_area") && roleAllowed(t, "linear"), `${t} is measured, never counted`);
for (const t of ["stairs", "rubber", "ceramic", "porcelain", "stone", "other"])
  ok(roleAllowed(t, "count"), `${t} keeps counts (steps, treads, accent pieces)`);

console.log("tool gating — base/transition");
for (const ft of ["base", "transition"]) {
  ok(toolAllowed(ft, "linear") && toolAllowed(ft, "curve"), `${ft}: linear + curved line allowed`);
  for (const t of ["area", "rect", "oneclick", "surface", "count"]) {
    ok(!toolAllowed(ft, t), `${ft}: ${t} refused`);
  }
  ok(toolAllowed(ft, "deduct") && toolAllowed(ft, "deduct-rect"),
    `${ft}: the eraser stays armed — it cuts what is on the sheet and mints nothing`);
  ok(toolAllowed(ft, "select") && toolAllowed(ft, "highlight") && toolAllowed(ft, "zone"),
    `${ft}: non-minting tools untouched`);
}

console.log("tool gating — lvt");
ok(toolAllowed("lvt", "area") && toolAllowed("lvt", "rect") && toolAllowed("lvt", "oneclick"), "lvt: area tools allowed");
ok(toolAllowed("lvt", "deduct") && toolAllowed("lvt", "deduct-rect"), "lvt: eraser allowed (cutouts are area work)");
ok(toolAllowed("carpet", "deduct") && toolAllowed(undefined, "deduct"), "the eraser is never policy-gated, whatever is active");
for (const t of ["linear", "curve", "surface", "count"]) ok(!toolAllowed("lvt", t), `lvt: ${t} refused`);

console.log("role guard (commit backstop)");
ok(!roleAllowed("base", "floor_area") && roleAllowed("base", "linear"), "base commit roles");
ok(!roleAllowed("lvt", "linear") && roleAllowed("lvt", "floor_area"), "lvt commit roles");
ok(roleAllowed("ceramic", "count"), "unrestricted type commits anything");
// a Flooring condition created as a count (thresholds, transitions) counts, and only counts
const th = { finish_tag: "TH-1", flooring_type: "transition", measure_kind: "count" };
ok(roleAllowed(th, "count") && !roleAllowed(th, "linear") && !roleAllowed(th, "floor_area"), "flooring count condition: counts only");
ok(!roleAllowed({ finish_tag: "CPTT-1", flooring_type: "carpet_tile" }, "count"), "a carpet finish not created as a count still refuses counts");
ok(policyMessage(th) === "TH-1 is a count condition — measured in EA only. Use Count.", "count policy message", policyMessage(th));
{ const area = { trade: "general", measure_kind: "area", finish_tag: "AR-1" };
  ok(policyMessage(area).startsWith("AR-1 is an area condition — "), "area message says 'an area'", policyMessage(area)); }
ok(roleAllowed("base", undefined), "roleless lanes never blocked");

console.log("policy messages");
ok(policyMessage({ flooring_type: "base", finish_tag: "WB-1" }).includes("LF"),
  "base message names LF", policyMessage({ flooring_type: "base", finish_tag: "WB-1" }));
ok(policyMessage({ flooring_type: "lvt", finish_tag: "LVT-1" }).includes("SF"),
  "lvt message names SF");
ok(policyMessage({ flooring_type: "ceramic" }) === "", "no message for unrestricted types");

console.log("inference — accessory word beats material word");
ok(inferFlooringType("Rubber Base RB-1") === "base", "rubber base → base", inferFlooringType("Rubber Base RB-1"));
ok(inferFlooringType("4\" cove base") === "base", "cove base → base");
ok(inferFlooringType("Tile Base TB-1") === "base", "tile base → base");
ok(inferFlooringType("marble threshold") === "transition", "marble threshold → transition");
ok(inferFlooringType("vinyl reducer") === "transition", "vinyl reducer → transition");
ok(inferFlooringType("Schluter RENO-U") === "transition", "schluter profile → transition");

console.log("inference — materials keep resolving as before");
ok(inferFlooringType("LVT-1 luxury vinyl") === "lvt", "lvt unchanged");
ok(inferFlooringType("carpet tile CPT-2") === "carpet_tile", "carpet tile unchanged");
ok(inferFlooringType("rubber athletic flooring") === "rubber", "sheet rubber still rubber");
ok(inferFlooringType("Epoxy terrazzo") === "terrazzo", "terrazzo stays separate from epoxy coatings and stone");
ok(inferFlooringType("porcelain 12x24") === "porcelain", "porcelain unchanged");
ok(inferFlooringType("baseline survey note") === "", "no false hit on 'baseline'");

console.log("TOOL_ROLE stays measure-only");
ok(!("zone" in TOOL_ROLE) && !("select" in TOOL_ROLE) && !("highlight" in TOOL_ROLE),
  "zone/select/markups absent from TOOL_ROLE");
ok(Object.keys(MEASURE_POLICY).sort().join() === "base,carpet,carpet_tile,epoxy,hardwood,lvt,polished_concrete,sheet_vinyl,terrazzo,transition,unknown,vct",
  "policy covers base/transition/lvt and the floor finishes that are never counted");

// ── which tool a condition arms on activation ────────────────────────────────
// A condition already taken off as area should come up as area next time it is clicked, and
// a linear one (e.g. CWB-1) as linear. The tool is global, so
// activating a wall base with Area still armed from the last floor is how 900 LF of base gets
// measured as 900 SF of it.
console.log("\npreferredTool — a condition remembers its own basis");
const pt = (o) => preferredTool(o);

ok(pt({ flooringType: "base" }) === "linear", "a base with no history arms Linear (policy default)");
ok(pt({ flooringType: "transition" }) === "linear", "a transition arms Linear");
ok(pt({ flooringType: "lvt" }) === "area", "LVT arms Area");
ok(pt({ flooringType: "porcelain" }) === "", "an unrestricted type with no history says nothing");
ok(pt({ flooringType: "" }) === "", "no type and no history says nothing");

ok(pt({ flooringType: "vct", recentRole: "floor_area" }) === "area",
  "a VCT taken off as area comes back as area");
ok(pt({ flooringType: "other", recentRole: "linear" }) === "linear",
  "an untyped condition taken off as linear comes back as linear");
ok(pt({ flooringType: "other", recentRole: "count" }) === "count",
  "a counted condition comes back as count");
ok(pt({ flooringType: "other", recentRole: "surface_area" }) === "surface",
  "a surface-area condition comes back as surface");

// the session tool is more specific than the role: rect and area mint the same role, and an
// estimator who chose Rectangle for this condition should get Rectangle back
ok(pt({ flooringType: "vct", recentRole: "floor_area", sessionTool: "rect" }) === "rect",
  "the tool used on THIS condition this session beats the canonical tool for its role");
ok(pt({ flooringType: "vct", recentRole: "floor_area", sessionTool: "curve" }) === "curve",
  "a curved linear on an unrestricted type is kept");

// the policy is a hard rule and outranks anything remembered
ok(pt({ flooringType: "base", recentRole: "floor_area" }) === "linear",
  "a base carrying a LEGACY area shape still arms Linear — a remembered basis cannot beat the policy");
ok(pt({ flooringType: "base", sessionTool: "area" }) === "linear",
  "a base cannot have Area armed for it even by this session's tool");
ok(pt({ flooringType: "lvt", recentRole: "linear" }) === "area",
  "LVT with a legacy linear shape still arms Area");
ok(pt({ flooringType: "lvt", sessionTool: "linear" }) === "area",
  "LVT cannot have Linear armed for it");

// junk in, nothing out — never arm a tool that doesn't mint a measure
ok(pt({ flooringType: "ceramic", sessionTool: "highlight" }) === "",
  "a markup tool is never remembered as a measure basis");
ok(pt({ flooringType: "ceramic", sessionTool: "select" }) === "", "select is not a basis");
ok(pt({ flooringType: "ceramic", recentRole: "nonsense" }) === "", "an unknown role says nothing");
ok(pt() === "", "no argument at all is safe");

// every role a shape can carry maps to a real tool, and every mapped tool mints that role back
ok(Object.entries(ROLE_TOOL).every(([role, t]) => TOOL_ROLE[t] === role),
  "ROLE_TOOL is a faithful inverse of TOOL_ROLE");

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
// Pick run by system: a system's new condition is like the active one and takes runs (regression: an untyped active
// "PIPE" minted an area-only "unknown" condition for HW, and the HW runs went into PIPE)
{
  const mint = (like) => ({ finish_tag: "HW", flooring_type: "unknown", ...(like.generic || {}), ...(like.kind || {}) });
  const pipe = runConditionLike({ finish_tag: "PIPE" });
  ok(roleAllowed(mint(pipe), "linear"), "untyped active → the new condition takes runs", JSON.stringify(mint(pipe)));
  const base = runConditionLike({ finish_tag: "WB-1", flooring_type: "base" });
  ok(roleAllowed(mint(base), "linear") && mint(base).flooring_type === "base", "a base (LF) active → a base condition");
  const trade = runConditionLike({ finish_tag: "EL", trade: "electrical", measure_kind: "linear", params: { x: 1 } });
  ok(trade.kind === null && trade.generic.trade === "electrical" && roleAllowed(mint(trade), "linear"), "a trade active → its trade, kind and params");
  ok(runConditionLike(null).generic === null && runConditionLike(null).kind === null, "no active condition → nothing to copy");
}

// W2: a takeoff never moves to a condition of another measure (an area outline under a linear condition read
// "768 SF · 175 LF" on the rail). One rule for every move: the canvas move, a merge, a bulk move of suggestions.
console.log("reassign — a takeoff moves only to a condition that measures it");
{
  const area = { id: "a", finish_tag: "GYP-A", trade: "drywall", measure_kind: "area" };
  const lin = { id: "l", finish_tag: "TRIM-1", trade: "drywall", measure_kind: "linear" };
  const cnt = { id: "c", finish_tag: "DOOR", trade: "doors", measure_kind: "count" };
  const tile = { id: "t", finish_tag: "CT-1", flooring_type: "ceramic" };
  const wb = { id: "w", finish_tag: "WB-1", flooring_type: "base" };
  const outline = { id: "s1", condition_id: "a", measure_role: "floor_area" };
  const run = { id: "s2", condition_id: "l", measure_role: "linear" };
  const why = reassignBlock(lin, [outline]);
  ok(!!why && /TRIM-1/.test(why) && /LF/.test(why) && /SF/.test(why), "an area outline cannot move under a linear condition, and the message says why", why);
  ok(!!reassignBlock(area, [run]), "a run cannot move under an area condition");
  ok(!!reassignBlock(cnt, [outline]) && !!reassignBlock(area, [{ id: "k", measure_role: "count" }]), "count ↔ measured: refused both ways");
  ok(!!reassignBlock(wb, [outline]), "a floor outline cannot move under a base (LF-only) condition");
  ok(reassignBlock({ ...area, id: "a2" }, [outline]) === "", "area → another area: allowed");
  ok(reassignBlock(area, [{ id: "w1", measure_role: "surface_area" }]) === "", "a wall area moves under an area condition");
  ok(reassignBlock(tile, [outline, run]) === "", "an unrestricted flooring type takes any measure (unchanged)");
  ok(reassignBlock(null, [outline]) === "" && reassignBlock(lin, []) === "", "no condition or nothing to move: nothing to refuse");
  ok(reassignBlock(lin, [{ id: "s3", condition_id: "a" }]) !== "", "a shape with no role is a floor outline");
  const many = reassignBlock(lin, [outline, { ...outline, id: "s4" }, run]);
  ok(/2/.test(many), "a bulk move names how many cannot go", many);
  // the canvas refuses every reassign through this one rule (pickRow, the chips, the palette, Change condition, a merge)
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  const at = canvas.indexOf("const dispatchShape = (cmd");
  ok(at > 0 && /cmd\.type === "reassign"[^\n]*reassignBlock|reassignBlock\([^\n]*cmd\.condition_id/.test(canvas.slice(at, at + 2500)), "dispatchShape refuses a reassign reassignBlock refuses");
}
if (failed) { console.error(`\n${failed} failed`); process.exit(1); }

console.log("\nall green");
