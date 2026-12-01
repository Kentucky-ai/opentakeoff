// Annotations reconciliation contract (#93) — what a 409'd canvas adopts.
//
// The rule under test: adopt what this session has NEVER SEEN, and nothing
// else. Getting it wrong in either direction is a data-loss bug —
//   too greedy  → deleted shapes resurrect on the next concurrent write
//   too shy     → a concurrent agent's pencils get dropped, which is #93 itself
import assert from "node:assert/strict";
import {
  adoptedShapes, learnIds, learnDocIds, mergeForFlush,
  isAgentPencil, reconcileList, reconcileConditions, mergeServerDoc,
  snapshotDoc, serializeRec, adoptServerScales } from "../frontend/src/lib/annReconcile.js";

const S = (id, extra = {}) => ({ id, sheet_id: "A1", condition_id: "c1", verts_norm: [], ...extra });
let n = 0;
const t = (name, fn) => { fn(); n++; };

t("adopts a shape the session has never seen (the agent proposal case)", () => {
  const known = new Set(["shp-mine"]);
  const adopted = adoptedShapes([S("shp-mine"), S("shp-agent")], known);
  assert.deepEqual(adopted.map((s) => s.id), ["shp-agent"]);
});

t("does NOT resurrect a shape this session deliberately deleted", () => {
  // hydrated with shp-old, user deleted it; it is still on the server because
  // our delete has not landed yet — it must not come back
  const known = learnIds(new Set(), [S("shp-old")]);
  assert.deepEqual(adoptedShapes([S("shp-old")], known), []);
});

t("adopts nothing when the server has nothing new", () => {
  const known = learnIds(new Set(), [S("a"), S("b")]);
  assert.deepEqual(adoptedShapes([S("a"), S("b")], known), []);
});

t("adopted shapes are the SERVER objects, verbatim", () => {
  // an adopted agent pencil must stay a pencil: origin, gid and the frozen
  // proposal ride along untouched, or Accept has nothing to grade against
  const origin = { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false,
                   proposed_verts_norm: [[0.1, 0.1]] };
  const [got] = adoptedShapes([S("shp-agent", { gid: "g-1", origin })], new Set());
  assert.equal(got.gid, "g-1");
  assert.deepEqual(got.origin, origin);
  assert.equal(got.origin.reviewed, false);
});

t("shapes without ids are never adopted", () => {
  assert.deepEqual(adoptedShapes([{ verts_norm: [] }, null, undefined], new Set()), []);
});

t("empty / missing server shape list is safe", () => {
  assert.deepEqual(adoptedShapes(undefined, new Set()), []);
  assert.deepEqual(adoptedShapes([], new Set()), []);
});

t("learnIds folds in every list it is given", () => {
  const known = learnIds(new Set(["x"]), [S("a")], [S("b"), { no: "id" }]);
  assert.deepEqual([...known].sort(), ["a", "b", "x"]);
});

t("mergeForFlush keeps our edits, appends the unseen, takes the fresh rev", () => {
  const payload = { shapes: [S("mine-1"), S("mine-2")], conditions: [{ id: "c1" }], base_rev: 4 };
  const server = { rev: 9, shapes: [S("mine-1"), S("agent-1")] };
  const known = new Set(["mine-1", "mine-2"]);
  const out = mergeForFlush(payload, server, known);
  assert.deepEqual(out.shapes.map((s) => s.id), ["mine-1", "mine-2", "agent-1"]);
  assert.equal(out.base_rev, 9);
  assert.deepEqual(out.conditions, [{ id: "c1" }]);   // untouched
});

t("mergeForFlush falls back to rev 0 when the server doc has no rev", () => {
  const out = mergeForFlush({ shapes: [] }, { shapes: [] }, new Set());
  assert.equal(out.base_rev, 0);
});

t("the 2026-07-21 incident, client side", () => {
  // canvas hydrated at rev 4 with two shapes; an agent proposed 3 pencils
  // while the estimator kept tracing; the canvas save 409s
  const known = learnIds(new Set(), [S("h-1"), S("h-2")]);
  const canvasPayload = { shapes: [S("h-1"), S("h-2"), S("drawn-3")], base_rev: 4 };
  learnIds(known, canvasPayload.shapes);
  const server = { rev: 5, shapes: [S("h-1"), S("h-2"), S("p-1"), S("p-2"), S("p-3")] };
  const merged = mergeForFlush(canvasPayload, server, known);
  // every pencil survives AND the estimator's new trace survives
  assert.deepEqual(merged.shapes.map((s) => s.id).sort(),
    ["drawn-3", "h-1", "h-2", "p-1", "p-2", "p-3"]);
});

// ── #201: the live poll's rule ───────────────────────────────────────────────
// Polling turns the 409's rare race into a constant one, so "adopt the unseen"
// is no longer enough: agent-shapes/revise and propose-condition-edit both
// mutate records the session ALREADY KNOWS. The rule under test is that an
// unreviewed agent record is server-authoritative, and nothing else is.
const pencil = (extra = {}) => ({ method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false, ...extra });
const ink = { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: true, accepted_ts: "t" };
const C = (id, buildup) => ({ id, finish_tag: id.toUpperCase(), ...(buildup ? { buildup } : {}) });
const R = (key, extra = {}) => ({ key, item: "adhesive", ...extra });

t("isAgentPencil: unreviewed agent origin only", () => {
  assert.equal(isAgentPencil({ origin: pencil() }), true);
  assert.equal(isAgentPencil({ origin: ink }), false, "accepted is ink, not pencil");
  assert.equal(isAgentPencil({ origin: { reviewed: false, actor: "pat" } }), false, "a human's unreviewed row is not the agent's");
  assert.equal(isAgentPencil({}), false);
  assert.equal(isAgentPencil(null), false);
});

t("a REVISED agent pencil replaces our stale copy (agent-shapes/revise)", () => {
  // we hold the proposal as first drawn; the agent moved two vertices since
  const mine = S("shp-a", { verts_norm: [[0, 0]], origin: pencil() });
  const revised = S("shp-a", { verts_norm: [[0.5, 0.5]], origin: pencil({ agent_edits: 1 }) });
  const known = learnIds(new Set(), [mine]);
  const { list, changed } = reconcileList([mine], [revised], known);
  assert.equal(changed, true);
  assert.deepEqual(list[0].verts_norm, [[0.5, 0.5]]);
  assert.equal(list.length, 1, "a revision is not a second shape");
});

t("an ACCEPTED shape is ours — the server copy never overwrites ink", () => {
  // the estimator accepted it here; a slower server copy still reads pencil
  const mine = S("shp-a", { verts_norm: [[9, 9]], origin: ink });
  const stale = S("shp-a", { verts_norm: [[0, 0]], origin: pencil() });
  const known = learnIds(new Set(), [mine]);
  const { list, changed } = reconcileList([mine], [stale], known);
  assert.equal(changed, false);
  assert.deepEqual(list[0].verts_norm, [[9, 9]]);
});

t("the estimator's own edits are never touched by a poll", () => {
  const mine = S("shp-mine", { verts_norm: [[1, 1]] });          // no origin: a human's trace
  const server = S("shp-mine", { verts_norm: [[0, 0]] });        // the server's older copy
  const known = learnIds(new Set(), [mine]);
  const { list, changed } = reconcileList([mine], [server], known);
  assert.equal(changed, false, "session-authoritative — a poll is not a reload");
  assert.deepEqual(list[0].verts_norm, [[1, 1]]);
});

t("nothing changed → the ORIGINAL array reference comes back (no render)", () => {
  const local = [S("a"), S("b")];
  const known = learnIds(new Set(), local);
  const { list, changed } = reconcileList(local, [S("a"), S("b")], known);
  assert.equal(changed, false);
  assert.equal(list, local, "identity is what lets the caller skip a setState");
});

t("a build-up row marked proposed-for-remove survives the merge", () => {
  // propose_condition_edit stamps origin on an EXISTING row: the key is known,
  // only its origin moved. Id-based adoption alone drops this entirely.
  const local = [C("cond-1", [R("bld-1"), R("bld-2")])];
  const server = [C("cond-1", [R("bld-1"), R("bld-2", { origin: pencil({ op: "remove" }) })])];
  const known = learnDocIds(new Set(), { conditions: local });
  const { list, changed } = reconcileConditions(local, server, known);
  assert.equal(changed, true);
  assert.equal(list[0].buildup[1].origin.op, "remove");
  assert.equal(list[0].buildup.length, 2, "a patch mark is not a new row");
});

t("a proposed ADD row is adopted; a row we deleted is not resurrected", () => {
  const local = [C("cond-1", [R("bld-1")])];
  // bld-9 was learned then deleted here; bld-new the agent just proposed
  const known = learnDocIds(new Set(), { conditions: [C("cond-1", [R("bld-1"), R("bld-9")])] });
  const server = [C("cond-1", [R("bld-1"), R("bld-9"), R("bld-new", { origin: pencil({ op: "add" }) })])];
  const { list, rows } = reconcileConditions(local, server, known);
  assert.deepEqual(list[0].buildup.map((r) => r.key), ["bld-1", "bld-new"]);
  assert.equal(rows, 1);
});

t("learnDocIds walks shapes, conditions, build-up rows, markups, approvals", () => {
  const known = learnDocIds(new Set(), {
    shapes: [S("shp-1")],
    conditions: [C("cond-1", [R("bld-1")])],
    markups: [{ id: "mk-1" }],
    approvals: [{ id: "apr-1", actor: "agent" }],
  });
  assert.deepEqual([...known].sort(), ["apr-1", "bld-1", "cond-1", "mk-1", "shp-1"]);
});

t("mergeServerDoc counts what arrived, per kind", () => {
  const local = { shapes: [S("shp-1")], conditions: [C("cond-1", [R("bld-1")])], markups: [], approvals: [] };
  const known = learnDocIds(new Set(), local);
  const server = {
    rev: 7,
    shapes: [S("shp-1"), S("shp-2", { origin: pencil() }), S("shp-3", { origin: pencil() })],
    conditions: [C("cond-1", [R("bld-1"), R("bld-2", { origin: pencil({ op: "add" }) })])],
    markups: [{ id: "mk-9" }],
    approvals: [{ id: "apr-9", actor: "agent" }],
  };
  const m = mergeServerDoc(local, server, known);
  assert.equal(m.changed, true);
  assert.deepEqual(m.arrived, { shapes: 2, conditions: 0, buildup: 1, markups: 1, approvals: 1 });
  assert.deepEqual(m.shapes.map((s) => s.id), ["shp-1", "shp-2", "shp-3"]);
});

t("a REFRESHED record is announced, not just an adopted one", () => {
  // the counter's job is that nothing lands in silence. A revision to a
  // proposal already on the sheet, and a build-up row newly marked
  // proposed-for-remove, both change what the estimator is looking at while
  // adding no new ids — the exact case a naive count misses.
  const mine = S("shp-a", { verts_norm: [[0, 0]], origin: pencil() });
  const local = { shapes: [mine], conditions: [C("cond-1", [R("bld-1")])], markups: [], approvals: [] };
  const known = learnDocIds(new Set(), local);
  const server = {
    rev: 5,
    shapes: [S("shp-a", { verts_norm: [[0.5, 0.5]], origin: pencil({ agent_edits: 1 }) })],
    conditions: [C("cond-1", [R("bld-1", { origin: pencil({ op: "remove" }) })])],
  };
  const m = mergeServerDoc(local, server, known);
  assert.equal(m.arrived.shapes, 1, "the revision is news");
  assert.equal(m.arrived.buildup, 1, "so is the pending remove mark");
});

t("every arrived count is a NUMBER, even when a list is absent entirely", () => {
  // a doc with no markups/approvals keys must not produce NaN counts: the
  // caller sums them to decide whether to say anything at all, and NaN is
  // falsy — the notice would go quiet exactly when work HAD landed
  const local = { shapes: [], conditions: [], markups: [], approvals: [] };
  const m = mergeServerDoc(local, { rev: 2, shapes: [S("shp-new")] }, new Set());
  for (const [kind, v] of Object.entries(m.arrived)) {
    assert.equal(Number.isFinite(v), true, `${kind} count is finite`);
  }
  assert.equal(Object.values(m.arrived).reduce((a, b) => a + b, 0), 1);
});

t("a poll that finds nothing new reports changed:false", () => {
  const local = { shapes: [S("shp-1")], conditions: [C("cond-1", [R("bld-1")])], markups: [], approvals: [] };
  const known = learnDocIds(new Set(), local);
  const m = mergeServerDoc(local, { rev: 3, ...local }, known);
  assert.equal(m.changed, false);
  assert.equal(m.shapes, local.shapes, "same reference — the canvas does not re-render");
});

t("mergeForFlush now carries the pencil rule too", () => {
  // the unmount flush is the LEAST supervised write the canvas makes; a stale
  // copy of a revised proposal must not ride out with it
  const mine = S("shp-a", { verts_norm: [[0, 0]], origin: pencil() });
  const revised = S("shp-a", { verts_norm: [[0.5, 0.5]], origin: pencil({ agent_edits: 1 }) });
  const known = learnIds(new Set(), [mine]);
  const out = mergeForFlush({ shapes: [mine] }, { rev: 4, shapes: [revised] }, known);
  assert.deepEqual(out.shapes[0].verts_norm, [[0.5, 0.5]]);
  assert.equal(out.base_rev, 4);
});

t("mergeForFlush leaves an unsealed project without an approvals key", () => {
  // the omit-when-empty contract: a project that has never been sealed must
  // still round-trip byte-identical
  const out = mergeForFlush({ shapes: [] }, { rev: 1, shapes: [] }, new Set());
  assert.equal("approvals" in out, false);
});

t("the live-poll incident that would have been", () => {
  // estimator on A-101 with two traced rooms and an accepted proposal; the
  // agent meanwhile revises a pending pencil, proposes two more, and marks a
  // build-up row for removal. One poll, and every one of those survives — with
  // the estimator's own in-flight trace untouched.
  const accepted = S("shp-acc", { origin: ink, verts_norm: [[1, 1]] });
  const pendingOld = S("shp-pend", { origin: pencil(), verts_norm: [[0, 0]] });
  const local = {
    shapes: [S("shp-h1"), S("shp-h2"), accepted, pendingOld, S("shp-drawing")],
    conditions: [C("cond-1", [R("bld-1")])], markups: [], approvals: [],
  };
  const known = learnDocIds(new Set(), local);
  const server = {
    rev: 12,
    shapes: [S("shp-h1"), S("shp-h2"),
      S("shp-acc", { origin: pencil(), verts_norm: [[0, 0]] }),          // server hasn't seen the accept
      S("shp-pend", { origin: pencil({ agent_edits: 1 }), verts_norm: [[0.4, 0.4]] }),
      S("shp-p1", { origin: pencil() }), S("shp-p2", { origin: pencil() })],
    conditions: [C("cond-1", [R("bld-1", { origin: pencil({ op: "remove" }) })])],
  };
  const m = mergeServerDoc(local, server, known);
  const byId = new Map(m.shapes.map((s) => [s.id, s]));
  assert.deepEqual(byId.get("shp-acc").origin, ink, "the accept is ink and stays");
  assert.deepEqual(byId.get("shp-pend").verts_norm, [[0.4, 0.4]], "the revision lands");
  assert.ok(byId.has("shp-p1") && byId.has("shp-p2"), "new proposals adopted");
  assert.ok(byId.has("shp-drawing"), "the estimator's in-flight trace is never dropped");
  assert.equal(m.conditions[0].buildup[0].origin.op, "remove", "the pending row mark survives");
});

// ── the stale-tab clobber class ─────────────────────────────
// Four observed failures, one seam. A stale canvas tab held (a) withdrawn
// pencils, (b) pre-accept copies of accepted rows, (c) conditions without the
// roll_setup an agent had configured — and PUTting the whole doc back made all
// of it true again, 200 OK.

t("a WITHDRAWN pencil is dropped when the server tombstoned it", () => {
  const mine = S("shp-w", { origin: pencil() });
  const known = learnIds(new Set(), [mine]);
  const server = {
    rev: 8, shapes: [S("shp-keep")],
    rejected_proposals: [{ shape_id: "shp-w", reject_mode: "withdrawn_by_agent", rejected_ts: "t1" }],
  };
  const m = mergeServerDoc({ shapes: [mine, S("shp-keep")], conditions: [], markups: [], approvals: [] },
    server, learnIds(known, [S("shp-keep")]));
  assert.equal(m.changed, true);
  assert.deepEqual(m.shapes.map((s) => s.id), ["shp-keep"], "the withdrawn pencil does not ride back");
});

t("a deliberately deleted HUMAN shape still does not resurrect, and is not confused with withdrawal", () => {
  // human shape deleted here, still on server → stays deleted (unchanged rule);
  // no tombstone involvement
  const known = learnIds(new Set(), [S("shp-human")]);
  const m = mergeServerDoc({ shapes: [], conditions: [], markups: [], approvals: [] },
    { rev: 3, shapes: [S("shp-human")] }, known);
  assert.equal(m.changed, false);
  assert.deepEqual(m.shapes, []);
});

t("an estimator-rejected tombstone does NOT drop a live local pencil", () => {
  // only withdrawn_by_agent means the agent took it back; an estimator "deleted"
  // tombstone with the shape still local is this session's own in-flight state
  const mine = S("shp-r", { origin: pencil() });
  const known = learnIds(new Set(), [mine]);
  const m = mergeServerDoc({ shapes: [mine], conditions: [], markups: [], approvals: [] },
    { rev: 5, shapes: [], rejected_proposals: [{ shape_id: "shp-r", reject_mode: "deleted", rejected_ts: "t" }] },
    known);
  assert.deepEqual(m.shapes.map((s) => s.id), ["shp-r"]);
});

t("a pencil ACCEPTED ELSEWHERE stops being our pencil (shape)", () => {
  // the browser accept flow ran in another session: server copy is ink; ours is
  // the stale pencil. Keeping ours and saving would UN-accept the work.
  const mine = S("shp-a", { verts_norm: [[0, 0]], origin: pencil() });
  const acceptedElsewhere = S("shp-a", { verts_norm: [[0, 0]], origin: ink });
  const known = learnIds(new Set(), [mine]);
  const { list } = reconcileList([mine], [acceptedElsewhere], known);
  assert.equal(list[0].origin.reviewed, true, "the accept wins over our stale pencil");
});

t("a build-up row accepted elsewhere (origin stripped) replaces our stale pencil copy", () => {
  // propose-condition-edit stamped origin on bld-2; the accept applied the patch
  // and STRIPPED origin. Our stale copy still carries the pencil mark and the
  // pre-patch values — the reverted product fixes an estimator saw.
  const local = [C("cond-1", [R("bld-1"), R("bld-2", { item: "Restart-3MM", origin: pencil({ op: "patch", patch: { item: "Retreat-V5057" } }) })])];
  const server = [C("cond-1", [R("bld-1"), R("bld-2", { item: "Retreat-V5057" })])];
  const known = learnDocIds(new Set(), { conditions: local });
  const { list, changed } = reconcileConditions(local, server, known);
  assert.equal(changed, true);
  assert.equal(list[0].buildup[1].item, "Retreat-V5057", "the accepted patch stands");
  assert.equal(list[0].buildup[1].origin, undefined, "and it is no longer a pencil");
});

t("our OWN accept still beats the server's slower pencil copy (unchanged)", () => {
  const mine = S("shp-a", { verts_norm: [[9, 9]], origin: ink });
  const stale = S("shp-a", { verts_norm: [[0, 0]], origin: pencil() });
  const { list, changed } = reconcileList([mine], [stale], learnIds(new Set(), [mine]));
  assert.equal(changed, false);
  assert.deepEqual(list[0].verts_norm, [[9, 9]]);
});

t("a roll_setup this session never saw is adopted, never wiped", () => {
  const rs = { roll_width_ft: 6, roll_length_ft: 100, seam_allowance_in: 3,
               wall_overage_in: 2, doorway_overage_in: 2, direction: "auto", price_unit: "sy" };
  const local = [C("cond-rf")];                       // hydrated before the agent configured it
  const server = [{ ...C("cond-rf"), roll_setup: rs }];
  const known = learnDocIds(new Set(), { conditions: local });
  const { list, changed } = reconcileConditions(local, server, known);
  assert.equal(changed, true);
  assert.deepEqual(list[0].roll_setup, rs);
});

t("a roll_setup this session EDITED is kept (session-authoritative)", () => {
  const mine = { ...C("cond-rf"), roll_setup: { roll_width_ft: 12 } };
  const server = [{ ...C("cond-rf"), roll_setup: { roll_width_ft: 6 } }];
  const { list, changed } = reconcileConditions([mine], server, learnDocIds(new Set(), { conditions: [mine] }));
  assert.equal(changed, false);
  assert.equal(list[0].roll_setup.roll_width_ft, 12);
});

t("accepted geometry adopts a newly authorized correction without dropping local labels", () => {
  const mine = S("corrected", { label: "local label", verts_norm: [[1, 1]],
    origin: { reviewed: true, accepted_ts: "original" } });
  const server = { ...mine, label: "older label", verts_norm: [[2, 2]], computed: { area_sf: 20 },
    origin: { ...mine.origin, agent_correction: { id: "correction-1", reviewed: false } } };
  const doc = mergeForFlush({ shapes: [mine], conditions: [], base_rev: 1 },
    { shapes: [server], conditions: [], rev: 2 }, new Set([mine.id]));
  assert.deepEqual(doc.shapes[0].verts_norm, [[2, 2]]);
  assert.equal(doc.shapes[0].computed.area_sf, 20);
  assert.equal(doc.shapes[0].label, "local label");
  assert.equal(doc.shapes[0].origin.accepted_ts, "original");
  assert.equal(doc.base_rev, 2);
  const edited = { ...doc.shapes[0], verts_norm: [[3, 3]] };
  const next = reconcileList([edited], [server], new Set([mine.id]));
  assert.equal(next.changed, false);
  assert.deepEqual(next.list[0].verts_norm, [[3, 3]]);
});

t("new roll versions refresh existing settings and propagate clears", () => {
  const mine = { ...C("roll"), roll_setup: { seam_allowance_in: 6 }, roll_setup_revision: "old" };
  const server = { ...mine, roll_setup: { seam_allowance_in: 3 }, roll_setup_revision: "new" };
  const known = learnDocIds(new Set(), { conditions: [mine] });
  const updated = reconcileConditions([mine], [server], known);
  assert.equal(updated.list[0].roll_setup.seam_allowance_in, 3);
  const edited = { ...updated.list[0], roll_setup: { seam_allowance_in: 4 } };
  assert.equal(reconcileConditions([edited], [server], known).list[0].roll_setup.seam_allowance_in, 4);
  const cleared = { ...server, roll_setup_revision: "cleared" };
  delete cleared.roll_setup;
  assert.equal(reconcileConditions([edited], [cleared], known).list[0].roll_setup, undefined);
});

// ── two human sessions ──────────────────────────
// Tab A holds the doc. Tab B (same estimator, or an agent driving the UI for
// them) reassigns ink, accepts a row, answers the Send-to-Scope question. Tab A
// never touched any of those records. Its next merge must take B's work, not
// overwrite it with the copy it hydrated an hour ago.
const twoTabs = () => {
  const row = { key: "bld-t", item: "profile selection pending", role: "transition" };
  const doc = {
    shapes: [S("bath", { condition_id: "ct01" }), S("bed", { condition_id: "cpt01" })],
    conditions: [{ id: "lvp02-2", finish_tag: "LVP-02 — 2nd Floor", buildup: [row] }],
  };
  const known = learnDocIds(new Set(), doc);
  const base = snapshotDoc(new Map(), doc);
  return { doc, known, base, row };
};

t("an ink shape another session reassigned is taken, when ours is untouched", () => {
  const { doc, known, base } = twoTabs();
  const server = { ...doc, shapes: [S("bath", { condition_id: "lvp01" }), doc.shapes[1]] };
  const m = mergeServerDoc(doc, server, known, base);
  assert.equal(m.shapes.find((s) => s.id === "bath").condition_id, "lvp01");
  assert.equal(m.shapes.find((s) => s.id === "bed").condition_id, "cpt01");
  assert.equal(m.changed, true);
});

t("WITHOUT a base the old rule holds: ours wins (no behaviour change for old callers)", () => {
  const { doc, known } = twoTabs();
  const server = { ...doc, shapes: [S("bath", { condition_id: "lvp01" }), doc.shapes[1]] };
  const m = mergeServerDoc(doc, server, known);
  assert.equal(m.shapes.find((s) => s.id === "bath").condition_id, "ct01");
});

// FIX5 (2026-11-01): this used to assert the whole-record rule — our relabel kept OUR stale condition_id over the
// other session's reassign, which the next save then sent back in our name. Shapes now merge field by field: our edit
// stays ours AND the field only the other session changed is theirs; the same field on both sides stays ours.
t("a shape WE edited keeps our edit, and the other session's change to another field survives", () => {
  const { doc, known, base } = twoTabs();
  const local = { ...doc, shapes: [S("bath", { condition_id: "ct01", label: "mine" }), doc.shapes[1]] };
  const server = { ...doc, shapes: [S("bath", { condition_id: "lvp01" }), doc.shapes[1]] };
  const m = mergeServerDoc(local, server, known, base);
  const bath = m.shapes.find((s) => s.id === "bath");
  assert.equal(bath.label, "mine"); assert.equal(bath.condition_id, "lvp01");
  const both = mergeServerDoc({ ...doc, shapes: [S("bath", { condition_id: "cpt01", label: "mine" }), doc.shapes[1]] }, server, known, base);
  assert.equal(both.shapes.find((s) => s.id === "bath").condition_id, "cpt01", "the same field on both sides: ours, the later writer");
});

t("a Send-to-Scope link written by another session survives (the question is asked ONCE)", () => {
  const { doc, known, base } = twoTabs();
  const server = { ...doc, conditions: [{ ...doc.conditions[0], scope_item_id: "SI-lvp02" }] };
  const m = mergeServerDoc(doc, server, known, base);
  assert.equal(m.conditions[0].scope_item_id, "SI-lvp02");
});

t("a build-up row another session accepted is taken; a row we edited is not", () => {
  const { doc, known, base, row } = twoTabs();
  const accepted = { ...row, item: "Johnsonite CTA-167-A" };
  const server = { ...doc, conditions: [{ ...doc.conditions[0], buildup: [accepted] }] };
  assert.equal(mergeServerDoc(doc, server, known, base).conditions[0].buildup[0].item, "Johnsonite CTA-167-A");
  const mine = { ...doc, conditions: [{ ...doc.conditions[0], buildup: [{ ...row, item: "my own edit" }] }] };
  assert.equal(mergeServerDoc(mine, server, known, base).conditions[0].buildup[0].item, "my own edit");
});

t("taking the server's condition fields never swaps out rows we edited", () => {
  const { doc, known, base, row } = twoTabs();
  const mine = { ...doc, conditions: [{ ...doc.conditions[0], buildup: [{ ...row, item: "my own edit" }] }] };
  const server = { ...doc, conditions: [{ ...doc.conditions[0], scope_item_id: "SI-lvp02" }] };
  // our ROW changed but the condition's own fields did not → link adopted, row kept
  const c = mergeServerDoc(mine, server, known, base).conditions[0];
  assert.equal(c.scope_item_id, "SI-lvp02"); assert.equal(c.buildup[0].item, "my own edit");
});

t("after our own save lands, the payload is the base: a later foreign edit is still taken", () => {
  const { doc, known, base } = twoTabs();
  const saved = { ...doc, shapes: [S("bath", { condition_id: "ct01", label: "saved" }), doc.shapes[1]] };
  snapshotDoc(base, saved);                       // what saveAnnotations does on "saved"
  const server = { ...saved, shapes: [S("bath", { condition_id: "lvp01", label: "saved" }), saved.shapes[1]] };
  assert.equal(mergeServerDoc(saved, server, known, base).shapes[0].condition_id, "lvp01");
});

t("a record missing from the server is still KEPT — deletions never spread through this rule", () => {
  const { doc, known, base } = twoTabs();
  const server = { ...doc, shapes: [doc.shapes[1]] };
  assert.equal(mergeServerDoc(doc, server, known, base).shapes.length, 2);
});

t("key order and undefined fields do not read as an edit", () => {
  assert.equal(serializeRec({ a: 1, b: { d: 2, c: 3 }, z: undefined }), serializeRec({ b: { c: 3, d: 2 }, a: 1 }));
});

t("the pencil rule still outranks it: an accepted-HERE pencil is not un-accepted", () => {
  const pencil = S("p", { origin: { actor: "agent:mcp", method: "mcp_agent_v1", reviewed: false } });
  const known = learnIds(new Set(), [pencil]);
  const base = snapshotDoc(new Map(), { shapes: [pencil] });
  const acceptedHere = { ...pencil, origin: { ...pencil.origin, reviewed: true } };
  const got = reconcileList([acceptedHere], [pencil], known, "id", null, { base, ns: "s:" });
  assert.equal(got.list[0].origin.reviewed, true);
});



t("a build-up row accepted HERE (origin.reviewed:true) survives the poll and the 409 merge", () => {
  // the failure this pins: Accept stripped the origin, so the merge
  // saw a known key, a server pencil and no accepted-here mark, and put the pencil back
  const pencil = { key: "bld-1", item: "ECO 399", origin: { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false, op: "patch", patch: { item: "Shaw 4200" } } };
  const accepted = { key: "bld-1", item: "Shaw 4200", origin: { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: true, op: "patch", accepted_ts: "t" } };
  const local = [C("c1", [accepted])];
  const server = [C("c1", [pencil])];
  const known = learnDocIds(new Set(), { conditions: local });
  const { list, changed } = reconcileConditions(local, server, known);
  assert.equal(list[0].buildup[0].item, "Shaw 4200", "the accepted row keeps its accepted fields");
  assert.equal(list[0].buildup[0].origin.reviewed, true, "and its accepted-here mark");
  assert.equal(changed, false, "nothing to adopt or refresh");
  // and the flush/409 path goes through the same rule
  const m = mergeServerDoc({ shapes: [], conditions: local, markups: [], approvals: [] }, { shapes: [], conditions: server, markups: [], approvals: [] }, known);
  assert.equal(m.conditions[0].buildup[0].item, "Shaw 4200");
});

// ── removed build-up rows: tombstones (2026-09-22) ──────────────────────────
import { unionRowTombstones, rowTombstoneKeys, tombstonesForRemoval } from "../frontend/src/lib/annReconcile.js";

t("a tombstoned row is dropped from a stale copy even though this session still holds it as plain ink", () => {
  const mine = C("c9", [R("r1"), R("r2", { item: "primer" })]);       // stale tab: never saw the removal
  const server = C("c9", [R("r1")]);                                  // the removal landed server-side
  const known = learnDocIds(new Set(), { conditions: [mine] });
  const tombs = [{ cond_id: "c9", key: "r2", removed_ts: "t", actor: "human:accept" }];
  const { list, changed } = reconcileConditions([mine], [server], known, null, rowTombstoneKeys(tombs));
  assert.equal(changed, true);
  assert.deepEqual(list[0].buildup.map((r) => r.key), ["r1"]);
});

t("without a tombstone the stale copy still keeps its row (the shape-delete rule, unchanged)", () => {
  const mine = C("c9", [R("r1"), R("r2")]);
  const server = C("c9", [R("r1")]);
  const known = learnDocIds(new Set(), { conditions: [mine] });
  const { list } = reconcileConditions([mine], [server], known);
  assert.deepEqual(list[0].buildup.map((r) => r.key), ["r1", "r2"]);
});

t("mergeServerDoc reads the server's removed_buildup and drops the row, pencil or not", () => {
  const mine = { shapes: [], markups: [], approvals: [],
                 conditions: [C("c9", [R("r1"), R("r2", { origin: pencil({ op: "remove" }) })])] };
  const server = { shapes: [], conditions: [C("c9", [R("r1")])],
                   removed_buildup: [{ cond_id: "c9", key: "r2", removed_ts: "t", actor: "human:accept" }] };
  const known = learnDocIds(new Set(), mine);
  const merged = mergeServerDoc(mine, server, known);
  assert.equal(merged.changed, true);
  assert.deepEqual(merged.conditions[0].buildup.map((r) => r.key), ["r1"]);
});

t("mergeForFlush carries the union of both sides' tombstones so the tail-of-session PUT cannot erase one", () => {
  const payload = { shapes: [], conditions: [C("c9", [R("r1")])], removed_buildup: [{ cond_id: "c9", key: "r2", removed_ts: "t1" }] };
  const server = { rev: 7, shapes: [], conditions: [C("c9", [R("r1")])], removed_buildup: [{ cond_id: "c9", key: "r3", removed_ts: "t2" }] };
  const out = mergeForFlush(payload, server, learnDocIds(new Set(), payload));
  assert.deepEqual(out.removed_buildup.map((x) => x.key), ["r2", "r3"]);
  assert.equal(out.base_rev, 7);
});

t("unionRowTombstones de-dupes on cond_id + key and keeps first-seen order", () => {
  const u = unionRowTombstones([{ cond_id: "a", key: "k1" }, { cond_id: "a", key: "k2" }],
                               [{ cond_id: "a", key: "k1" }, { cond_id: "b", key: "k1" }]);
  assert.deepEqual(u.map((x) => `${x.cond_id}|${x.key}`), ["a|k1", "a|k2", "b|k1"]);
});

t("tombstonesForRemoval covers the twin rows that follow the removed parent row", () => {
  const conds = [
    C("p", [R("pk")]),
    { ...C("t1", [R("t1k", { origin_key: "pk", inherited: true }), R("own")]), variant_of: "p" },
    { ...C("t2", [R("t2k", { origin_key: "pk", inherited: true })]), variant_of: "p" },
    { ...C("other", [R("ok", { origin_key: "pk" })]), variant_of: "someone-else" },
  ];
  const tombs = tombstonesForRemoval(conds, "p", "pk", "human");
  assert.deepEqual(tombs.map((x) => `${x.cond_id}|${x.key}`), ["p|pk", "t1|t1k", "t2|t2k"]);
  assert.ok(tombs.every((x) => x.actor === "human" && x.removed_ts));
});

t("a kept shape the person removed through the assistant's card (removed_shapes) leaves every open tab", () => {
  const local = { shapes: [S("run", { origin: { reviewed: true } }), S("keep")], conditions: [] };
  const server = { shapes: [S("keep")], conditions: [], removed_shapes: [{ shape_id: "run" }] };
  const merged = mergeServerDoc(local, server, new Set(["run", "keep"]));
  assert.deepEqual(merged.shapes.map((s) => s.id), ["keep"]);
  // an Undo puts it back on the server: the tombstone is gone and the restored copy stays
  const undone = mergeServerDoc(local, { shapes: [S("run"), S("keep")], conditions: [], removed_shapes: [] }, new Set(["run", "keep"]));
  assert.deepEqual(undone.shapes.map((s) => s.id).sort(), ["keep", "run"]);
});

t("a server-set scale on a sheet the canvas has none on is adopted; the person's own scale never moves", () => {
  const server = [{ sheet_id: "new.pdf#5", units_per_px: 0.0556, scale_origin: { actor: "Dana", confirmed: false, method: "slip_sheet" } },
    { sheet_id: "old.pdf#5", units_per_px: 0.1 }, { sheet_id: "blank.pdf" }];
  const { scales, origins } = adoptServerScales({ "old.pdf#5": 0.0556 }, server);
  assert.deepEqual(scales, { "new.pdf#5": 0.0556 });
  assert.equal(origins["new.pdf#5"].confirmed, false);
  assert.deepEqual(adoptServerScales({}, null), { scales: {}, origins: {} });
});

console.log(`annReconcile: ${n} tests passed`);
