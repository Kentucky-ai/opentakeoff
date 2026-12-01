// Opening a shared canvas writes nothing (three-person run, 2026-11-01: seq 554 → 955 with nobody drawing).
// Each open canvas wrote what IT derived — gids it backfilled, the PDF text/linework a commit captured, the server's
// quantity refresh, its own sheet order and open tabs, its session stamp, roll plans figured from whichever pages it
// had loaded, commit stamps — and the next canvas wrote its own back. Pins the pure rules (lib/canvasOps.js,
// lib/derivedSave.js, lib/autosend.js, lib/dirty.js); the browser proof is the three-person run in the PR notes.
import assert from "node:assert/strict";
import { diffAnnotations } from "../frontend/src/lib/canvasOps.js";
import { carryDerived, DERIVED_SETTINGS } from "../frontend/src/lib/derivedSave.js";
import { autoSendKey, ownedConditionIds, touchedConditions, loadOwnConditions, saveOwnConditions } from "../frontend/src/lib/autosend.js";
import { conditionFingerprint, stampCommitted } from "../frontend/src/lib/dirty.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const sq = (id, over = {}) => ({ id, sheet_id: "p.pdf#2", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1]], ...over });

const server = {
  units: "imperial", rev: 9,
  sheets: [{ sheet_id: "p.pdf#2", units_per_px: 0.05 }, { sheet_id: "p.pdf#5" }, { sheet_id: "p.pdf#7", scale_origin: { confirmed: true } }],
  conditions: [{ id: "c1", finish_tag: "CPT-1", committed_fp: "fp-1", committed_at: "2026-11-01T03:00:00Z" }],
  shapes: [sq("s1", { gid: "g-1", computed: { area_sf: 100 } }), sq("s2", { computed: { area_sf: 50 }, quantity_status: { state: "ok" } })],
  markups: [], approvals: [], sheet_levels: {},
  sheet_tabs: ["p.pdf#2"], sheet_group: [], last_group: [],
  roll_plans: [{ family: "CPT", rolls: 3 }], roll_seams: { c1: 22.5 },
  session: { id: "ses_dana", started_ts: "then", last_canvas_put_ts: "then" },
};

// What another person's canvas builds from that document the moment it opens a sheet: its own backfilled gid,
// commit-time enrichment, its own computed/quantity status, a different sheet order and only the sheets it knows,
// its own tabs and session, and (still waiting on a page size) no roll plans at all; a fresh commit stamp.
const opened = {
  units: "imperial", base_rev: 9,
  sheets: [{ sheet_id: "p.pdf#7" }, { sheet_id: "p.pdf#2", units_per_px: 0.05 }],
  conditions: [{ id: "c1", finish_tag: "CPT-1", committed_fp: "fp-2", committed_at: "2026-11-01T03:09:00Z" }],
  shapes: [sq("s1", { gid: "g-1", computed: { area_sf: 100 }, text_spans: [{ t: "LOBBY" }], vector_segs_norm: [[0, 0, 1, 1]] }),
    sq("s2", { gid: "random-backfill", computed: {} })],
  markups: [], approvals: [], sheet_levels: {},
  sheet_tabs: ["p.pdf#7", "p.pdf#2"], sheet_group: ["p.pdf#7"], last_group: ["p.pdf#7", "p.pdf#2"],
  session: { id: "ses_sam", started_ts: "now", client: "spline-canvas/2" },
};

t("an opened sheet diffs to no operation of any kind", () => {
  assert.deepEqual(diffAnnotations(server, opened), []);
});

t("a real edit is exactly its own operation: no session stamp, no derived field rides along", () => {
  const edited = { ...opened, shapes: [...opened.shapes, sq("s3", { gid: "g-3", computed: { area_sf: 9 }, text_spans: [{ t: "x" }], vector_segs_norm: [[0, 0, 1, 1]] })] };
  const ops = diffAnnotations(server, edited);
  assert.deepEqual(ops.map((op) => `${op.kind}:${op.id}:${op.op}`), ["shape:s3:create"]);
  assert.equal(ops[0].fields.gid, "g-3", "a new shape is born with its gid");
  assert.ok(!("text_spans" in ops[0].fields) && !("vector_segs_norm" in ops[0].fields), "commit-time enrichment is never shared state");
  const moved = { ...opened, shapes: [sq("s1", { gid: "g-1", verts_norm: [[0, 0], [2, 0], [2, 2]], computed: { area_sf: 200 } }), opened.shapes[1]] };
  assert.deepEqual(diffAnnotations(server, moved), [{ kind: "shape", id: "s1", op: "update", fields: { verts_norm: [[0, 0], [2, 0], [2, 2]], computed: { area_sf: 200 } } }],
    "an outline edit carries the quantity it moved (so the server's re-figure is no foreign echo); a re-figure alone never goes");
  const renamed = { ...opened, conditions: [{ ...opened.conditions[0], finish_tag: "CPT-2" }] };
  assert.deepEqual(diffAnnotations(server, renamed), [{ kind: "condition", id: "c1", op: "update", fields: { finish_tag: "CPT-2" } }]);
});

t("sheets: never moved, never deleted by a canvas that does not know them; a real scale change still saves", () => {
  const scaled = { ...opened, sheets: [{ sheet_id: "p.pdf#7" }, { sheet_id: "p.pdf#2", units_per_px: 0.1 }] };
  assert.deepEqual(diffAnnotations(server, scaled), [{ kind: "sheet", id: "p.pdf#2", op: "update", fields: { units_per_px: 0.1 } }]);
  const fresh = { ...opened, sheets: [...opened.sheets, { sheet_id: "p.pdf#9" }] };
  assert.deepEqual(diffAnnotations(server, fresh).map((op) => `${op.kind}:${op.id}:${op.op}`), ["sheet:p.pdf#9:create"]);
  // a server-stamped scale origin this canvas never adopted is not unset by it
  assert.deepEqual(diffAnnotations(server, { ...opened, sheets: [{ sheet_id: "p.pdf#7" }] }), []);
});

t("figured plans travel only with a send (derived: true), and only when this canvas could figure them", () => {
  const figured = { ...opened, roll_plans: [{ family: "CPT", rolls: 4 }], roll_seams: { c1: 30 } };
  assert.deepEqual(diffAnnotations(server, figured), [], "autosave never writes a figured plan");
  const sent = diffAnnotations(server, figured, { derived: true });
  assert.deepEqual(sent.map((op) => `${op.kind}:${op.id}:${op.op}`), ["annotation_setting:roll_plans:update", "annotation_setting:roll_seams:update"]);
  // still waiting on a page size: the server's plans ride along unchanged — never a delete, never a short plan
  const local = { roll_plans: undefined, roll_seams: undefined, membrane_plans: undefined, tile_plans: undefined };
  const carried = carryDerived(local, server, { roll: false, membrane: true, tile: true });
  assert.deepEqual(carried.roll_plans, server.roll_plans);
  assert.deepEqual(carried.roll_seams, server.roll_seams);
  assert.equal(carried.membrane_plans, undefined);
  assert.deepEqual(diffAnnotations(server, { ...opened, ...carried }, { derived: true }), []);
  // figured and genuinely empty (the last carpet room was deleted): omitted, so a send clears them
  const cleared = carryDerived(local, server, { roll: true, membrane: true, tile: true });
  assert.ok(!("roll_plans" in cleared) && !("roll_seams" in cleared));
  assert.deepEqual(DERIVED_SETTINGS, ["roll_plans", "roll_seams", "membrane_plans", "tile_plans"]);
});

t("auto-send: a canvas sends only conditions this person changed", () => {
  const shapes = [sq("s1", { condition_id: "c1" }), sq("s2", { condition_id: "c2" })];
  const ops = [{ kind: "shape", id: "s2", op: "update", fields: { verts_norm: [] } }, { kind: "condition", id: "c3", op: "update", fields: { finish_tag: "x" } },
    { kind: "shape", id: "s9", op: "create", fields: { id: "s9", condition_id: "c4" } }, { kind: "shape", id: "s1", op: "delete" }];
  const before = new Map([["s1", { condition_id: "c1" }]]);
  assert.deepEqual([...touchedConditions(ops, new Map(shapes.map((s) => [s.id, s])), before)].sort(), ["c1", "c2", "c3", "c4"]);
  const dirty = new Set(["c1", "c2", "c5"]);
  assert.deepEqual([...ownedConditionIds(dirty, new Set(["c2"]))], ["c2"]);
  const conds = [{ id: "c1" }, { id: "c2" }, { id: "c5" }];
  assert.equal(autoSendKey(ownedConditionIds(dirty, new Set()), conds, shapes), "", "a viewer's canvas has nothing of its own to send");
  assert.ok(autoSendKey(ownedConditionIds(dirty, new Set(["c2"])), conds, shapes).startsWith("c2:"));
});

t("this person's unsent conditions survive a reload, per project; a broken storage just forgets", () => {
  const store = new Map(); const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) };
  saveOwnConditions(storage, "p1", new Set(["c2", "c3"]));
  assert.deepEqual([...loadOwnConditions(storage, "p1")], ["c2", "c3"]);
  assert.deepEqual([...loadOwnConditions(storage, "p2")], []);
  saveOwnConditions(storage, "p1", new Set());
  assert.equal(store.size, 0, "all sent: nothing kept");
  const broken = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
  assert.deepEqual([...loadOwnConditions(broken, "p1")], []);
  saveOwnConditions(broken, "p1", new Set(["c1"]));
  store.set("otp-own-unsent:p1", "not json"); assert.deepEqual([...loadOwnConditions(storage, "p1")], []);
});

t("a send that changes nothing stamps nothing", () => {
  const shapes = [sq("s1", { computed: { area_sf: 100 } })];
  const c = { id: "c1", finish_tag: "CPT-1" };
  const fp = conditionFingerprint(c, shapes);
  const same = [{ ...c, committed_fp: fp, committed_at: "then" }];
  const out = stampCommitted(same, shapes, [{ cond_ids: ["c1"] }], "now");
  assert.equal(out[0], same[0], "identical: nothing to write");
  const moved = stampCommitted([{ ...c, committed_fp: "old", committed_at: "then" }], shapes, [{ cond_ids: ["c1"] }], "now");
  assert.equal(moved[0].committed_at, "now");
});

console.log(`collab open writes: ${pass} checks passed`);
