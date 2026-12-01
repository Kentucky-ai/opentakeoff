// FIX5 (2026-11-01): shapes merge field by field. Two people editing DIFFERENT fields of one shape at once (Sam drags
// it while Dana relabels it, changes its multiplier, note or condition) both keep their edit; the same field on both
// sides goes to the later writer; the geometry is one unit and the numbers figured from it travel with it.
import assert from "node:assert/strict";
import { diffAnnotations, applyCanvasOps } from "../frontend/src/lib/canvasOps.js";
import { mergeServerDoc, mergeShape, snapshotDoc, learnDocIds, liveOpsHints, ownEchoIds, ownWriteBase } from "../frontend/src/lib/annReconcile.js";

let n = 0;
const t = (name, fn) => { fn(); n++; console.log(`ok - ${name}`); };
const cond = (id) => ({ id, finish_tag: id.toUpperCase(), color: "#c96442" });
const V0 = [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], V1 = [[0.2, 0.2], [0.5, 0.2], [0.5, 0.5], [0.2, 0.5]];
const V2 = [[0.6, 0.6], [0.7, 0.6], [0.7, 0.7], [0.6, 0.7]];
const C0 = { area_sf: 400, perimeter_lf: 80 }, C1 = { area_sf: 900, perimeter_lf: 120 }, C2 = { area_sf: 100, perimeter_lf: 40 };
const room = { id: "s1", gid: "g-s1", sheet_id: "A101", condition_id: "c1", measure_role: "floor_area", label: "Room 101", multiplier: 1,
  verts_norm: V0, computed: C0, quantity_status: { state: "ok" }, text_spans: ["ROOM 101"] };
// a toy ruler: area from the bounding box × the condition's factor, so a re-figure is visibly "outline + condition"
const factor = { c1: 1, c2: 2 };
const ruler = (s) => {
  const xs = s.verts_norm.map((v) => v[0]), ys = s.verts_norm.map((v) => v[1]);
  return { area_sf: +((Math.max(...xs) - Math.min(...xs)) * (Math.max(...ys) - Math.min(...ys)) * 10000 * factor[s.condition_id]).toFixed(2) };
};
function setup(extra = {}) {
  const server0 = { conditions: [cond("c1"), cond("c2")], shapes: [{ ...room, ...extra }] };
  return { server0, base: snapshotDoc(new Map(), server0), known: learnDocIds(new Set(), server0) };
}
const doc = (server0, shape) => ({ ...server0, shapes: [shape] });
const merge = (local, server, ctx, opts) => mergeServerDoc(local, server, ctx.known, ctx.base, null, null, opts);
const sends = (from, to, opts) => diffAnnotations(from, to, opts).map((op) => [op.kind, op.op, Object.keys(op.fields || {}).sort()]);

t("move vs relabel: Dana's label and Sam's outline both survive; Dana's next save sends only her label", () => {
  const ctx = setup(), { server0 } = ctx;
  const sam = doc(server0, { ...room, verts_norm: V1, computed: C1 });                 // landed first
  const dana = doc(server0, { ...room, label: "Kitchen", computed: { area_sf: 401 } }); // her canvas re-figured locally too
  const m = merge(dana, sam, ctx);
  const s = m.shapes[0];
  assert.deepEqual([s.verts_norm, s.computed, s.label], [V1, C1, "Kitchen"], "outline AND numbers are Sam's; the label is Dana's");
  assert.deepEqual(s.quantity_status, room.quantity_status);
  assert.deepEqual(sends(sam, doc(server0, s)), [["shape", "update", ["label"]]], "never the old outline, never her numbers");
  // Sam's canvas, the mirror image: his outline stands, Dana's label arrives
  const sm = merge(sam, doc(server0, { ...room, label: "Kitchen" }), ctx).shapes[0];
  assert.deepEqual([sm.verts_norm, sm.computed, sm.label], [V1, C1, "Kitchen"]);
  // the result applied on the server is the same record both canvases now hold
  const onServer = applyCanvasOps(sam, diffAnnotations(sam, doc(server0, s)).map((op) => ({ ...op, after: op.fields })));
  assert.deepEqual([onServer.shapes[0].verts_norm, onServer.shapes[0].computed, onServer.shapes[0].label], [V1, C1, "Kitchen"]);
});

t("the save side: a relabel never carries this canvas's copy of the numbers (the race before any merge)", () => {
  const { server0 } = setup();
  // Dana relabels from the old base while her canvas holds a local re-figure; Sam's move lands on the server first
  const ops = diffAnnotations(server0, doc(server0, { ...room, label: "Kitchen", computed: { area_sf: 401 } }));
  assert.deepEqual(ops.map((op) => Object.keys(op.fields)), [["label"]]);
  const sam = doc(server0, { ...room, verts_norm: V1, computed: C1 });
  const after = applyCanvasOps(sam, ops.map((op) => ({ ...op, after: op.fields }))).shapes[0];
  assert.deepEqual([after.verts_norm, after.computed, after.label], [V1, C1, "Kitchen"], "the server never pairs Sam's outline with Dana's numbers");
  // an outline / quantity-input edit still carries its numbers
  assert.deepEqual(sends(server0, doc(server0, { ...room, verts_norm: V1, computed: C1 })), [["shape", "update", ["computed", "verts_norm"]]]);
  assert.deepEqual(sends(server0, doc(server0, { ...room, height_ft: 9, computed: C2 })), [["shape", "update", ["computed", "height_ft"]]]);
  assert.deepEqual(sends(server0, doc(server0, { ...room, origin: { derived: { openings_lf: 3 } }, computed: C2 })), [["shape", "update", ["computed", "origin"]]]);
  // a re-figure on its own is still never sent … unless a merge re-figured it (the one re-figure that is shared state)
  assert.deepEqual(sends(server0, doc(server0, { ...room, computed: C2 })), []);
  assert.deepEqual(sends(server0, doc(server0, { ...room, computed: C2 }), { refigured: new Set(["s1"]) }), [["shape", "update", ["computed"]]]);
  assert.deepEqual(sends(server0, doc(server0, { ...room, label: "x", gid: "legacy-s1", quantity_status: { state: "unavailable" } })), [["shape", "update", ["label"]]]);
});

t("move vs multiplier (and note): every field only one side changed is that side's", () => {
  const ctx = setup(), { server0 } = ctx;
  const sam = doc(server0, { ...room, verts_norm: V1, computed: C1 });
  const dana = doc(server0, { ...room, multiplier: 4, note: "same as 102–105" });
  const s = merge(dana, sam, ctx).shapes[0];
  assert.deepEqual([s.verts_norm, s.computed, s.multiplier, s.note], [V1, C1, 4, "same as 102–105"]);
  assert.deepEqual(sends(sam, doc(server0, s)), [["shape", "update", ["multiplier", "note"]]]);
  const sm = merge(sam, dana, ctx).shapes[0];
  assert.deepEqual([sm.verts_norm, sm.computed, sm.multiplier], [V1, C1, 4]);
});

t("relabel vs relabel: the later writer wins", () => {
  const ctx = setup(), { server0 } = ctx;
  // Sam's relabel landed; Dana's is still unsent, so hers is the later write
  const s = merge(doc(server0, { ...room, label: "Dana's" }), doc(server0, { ...room, label: "Sam's" }), ctx).shapes[0];
  assert.equal(s.label, "Dana's");
  // both in one live packet, Dana's op first and Sam's after it: Sam's is the later write and stands on Dana's canvas
  const ops = [{ kind: "shape", id: "s1", entity_id: "s1", op: "update", after: { label: "Dana's" }, client_op_id: "dana-1" },
    { kind: "shape", id: "s1", entity_id: "s1", op: "update", after: { label: "Sam's" }, client_op_id: "sam-1" }];
  const isOwn = (id) => id.startsWith("dana");
  const next = applyCanvasOps(server0, ops);
  const base = snapshotDoc(new Map(), server0);
  ownWriteBase(base, server0, ops, isOwn);
  const m = mergeServerDoc(doc(server0, { ...room, label: "Dana's" }), next, ctx.known, base, ownEchoIds(ops, isOwn), liveOpsHints(ops, isOwn));
  assert.equal(m.shapes[0].label, "Sam's", "her sent label is the base now; Sam's later label is news");
  assert.deepEqual(diffAnnotations(next, { ...next, shapes: m.shapes }), [], "and she sends nothing back");
  // the same packet in the other order: Dana's is the later write and her canvas keeps it
  const flipped = [ops[1], ops[0]], after = applyCanvasOps(server0, flipped), base2 = snapshotDoc(new Map(), server0);
  ownWriteBase(base2, server0, flipped, isOwn);
  assert.equal(mergeServerDoc(doc(server0, { ...room, label: "Dana's" }), after, ctx.known, base2, ownEchoIds(flipped, isOwn), liveOpsHints(flipped, isOwn)).shapes[0].label, "Dana's");
});

t("move vs move: the later writer's WHOLE geometry wins and its numbers follow it", () => {
  const ctx = setup({ verts_norm_holes: [[[0.15, 0.15], [0.2, 0.15], [0.2, 0.2]]] }), { server0 } = ctx;
  const r0 = server0.shapes[0];
  const sam = doc(server0, { ...r0, verts_norm: V1, computed: C1, quantity_status: { state: "sam" }, text_spans: ["SAM"] });
  const dana = doc(server0, { ...r0, verts_norm: V2, verts_norm_holes: undefined, computed: C2, quantity_status: { state: "dana" }, text_spans: ["DANA"] });
  delete dana.shapes[0].verts_norm_holes;
  const s = merge(dana, sam, ctx).shapes[0];
  assert.deepEqual([s.verts_norm, "verts_norm_holes" in s, s.computed, s.quantity_status.state, s.text_spans], [V2, false, C2, "dana", ["DANA"]],
    "Dana's (later) outline whole — her removed hole stays removed — with her own numbers, never a mix");
  const sm = merge(sam, dana, ctx).shapes[0];
  assert.deepEqual([sm.verts_norm, sm.computed, sm.quantity_status.state], [V1, C1, "sam"]);
  // in one packet, Dana's drag then Sam's: Sam's whole geometry and numbers stand on Dana's canvas and she sends nothing
  const ops = [{ kind: "shape", id: "s1", entity_id: "s1", op: "update", after: { verts_norm: V2, computed: C2 }, client_op_id: "dana-1" },
    { kind: "shape", id: "s1", entity_id: "s1", op: "update", after: { verts_norm: V1, computed: C1 }, client_op_id: "sam-1" }];
  const isOwn = (id) => id.startsWith("dana"), next = applyCanvasOps(server0, ops), base = snapshotDoc(new Map(), server0);
  ownWriteBase(base, server0, ops, isOwn);
  const m = mergeServerDoc(doc(server0, { ...r0, verts_norm: V2, computed: C2 }), next, ctx.known, base, ownEchoIds(ops, isOwn), liveOpsHints(ops, isOwn));
  assert.deepEqual([m.shapes[0].verts_norm, m.shapes[0].computed], [V1, C1]);
  assert.deepEqual(diffAnnotations(next, { ...next, shapes: m.shapes }), []);
});

t("a reshape crossing a condition change: Sam's outline, Dana's condition, numbers figured from both", () => {
  const ctx = setup(), { server0 } = ctx;
  const sam = doc(server0, { ...room, verts_norm: V1, computed: ruler({ ...room, verts_norm: V1 }) });          // 900 on c1
  const dana = doc(server0, { ...room, condition_id: "c2", edits: [{ field: "condition_id", from: "c1", to: "c2", ts: 1 }],
    computed: ruler({ ...room, condition_id: "c2" }) });                                                         // 800 on c2, old outline
  const m = merge(dana, sam, ctx, { refigure: ruler });
  const s = m.shapes[0];
  assert.deepEqual([s.verts_norm, s.condition_id, s.computed], [V1, "c2", { area_sf: 1800 }], "neither person's numbers: the merged record's");
  assert.deepEqual([...m.refigured], ["s1"]);
  // Dana's save sends her condition with the re-figured numbers — never the old outline
  const ops = diffAnnotations(sam, doc(server0, s), { refigured: m.refigured });
  assert.deepEqual(ops.map((op) => Object.keys(op.fields).sort()), [["computed", "condition_id", "edits"]]);
  assert.deepEqual(ops[0].fields.computed, { area_sf: 1800 });
  // Sam's canvas, the mirror image, figures the same numbers
  const sm = merge(sam, dana, ctx, { refigure: ruler });
  assert.deepEqual([sm.shapes[0].verts_norm, sm.shapes[0].condition_id, sm.shapes[0].computed], [V1, "c2", { area_sf: 1800 }]);
  // without a ruler (or one that cannot figure: no page size yet) the outline's own numbers stand, nothing is reported
  const plain = merge(dana, sam, ctx);
  assert.deepEqual([plain.shapes[0].computed, plain.refigured.size], [sam.shapes[0].computed, 0]);
  const blind = merge(dana, sam, ctx, { refigure: () => { throw new TypeError("no page size"); } });
  assert.deepEqual([blind.shapes[0].computed, blind.refigured.size], [sam.shapes[0].computed, 0]);
  assert.equal(merge(dana, sam, ctx, { refigure: () => ({}) }).refigured.size, 0, "an empty figure is not a figure");
  // committed back to back in one packet (Dana's reassign, then Sam's drag): the server's copy has Sam's numbers on
  // Dana's condition; the packet's mixed hint re-figures it on Dana's canvas and her save repairs it
  const pkt = [{ kind: "shape", id: "s1", entity_id: "s1", op: "update", after: { condition_id: "c2" }, client_op_id: "dana-1" },
    { kind: "shape", id: "s1", entity_id: "s1", op: "update", after: { verts_norm: V1, computed: sam.shapes[0].computed }, client_op_id: "sam-1" }];
  const isOwn = (id) => id.startsWith("dana"), next = applyCanvasOps(server0, pkt), base = snapshotDoc(new Map(), server0);
  assert.deepEqual([...liveOpsHints(pkt, isOwn).mixed.shapes], ["s1"]);
  assert.equal(liveOpsHints(pkt, () => false).mixed.shapes.size, 0, "a third person (no own op) is not the one to repair it");
  ownWriteBase(base, server0, pkt, isOwn);
  const pm = mergeServerDoc(doc(server0, { ...room, condition_id: "c2" }), next, ctx.known, base, ownEchoIds(pkt, isOwn), liveOpsHints(pkt, isOwn), { refigure: ruler });
  assert.deepEqual([pm.shapes[0].verts_norm, pm.shapes[0].condition_id, pm.shapes[0].computed], [V1, "c2", { area_sf: 1800 }]);
  assert.deepEqual(diffAnnotations(next, { ...next, shapes: pm.shapes }, { refigured: pm.refigured }).map((op) => op.fields), [{ computed: { area_sf: 1800 } }]);
});

t("derived numbers are never taken from ours over a teammate's newer outline", () => {
  const ctx = setup(), { server0 } = ctx;
  // Dana's canvas has no page size for the sheet and re-figured `computed: {}`; she changes the label only
  const s = merge(doc(server0, { ...room, label: "Hall", computed: {}, quantity_status: { state: "local" } }),
    doc(server0, { ...room, verts_norm: V1, computed: C1, quantity_status: { state: "ok", by: "sam" } }), ctx, { refigure: ruler }).shapes[0];
  assert.deepEqual([s.verts_norm, s.computed, s.quantity_status], [V1, C1, { state: "ok", by: "sam" }]);
  // Dana's height edit with Sam's move: inputs from both → re-figured, never Dana's numbers on Sam's outline
  const h = merge(doc(server0, { ...room, height_ft: 9, computed: C2 }), doc(server0, { ...room, verts_norm: V1, computed: C1 }), ctx, { refigure: ruler });
  assert.deepEqual([h.shapes[0].verts_norm, h.shapes[0].height_ft, h.shapes[0].computed], [V1, 9, ruler({ ...room, verts_norm: V1 })]);
});

t("earlier guarantees hold: a teammate's delete stays deleted, own echo of an undone record is not adopted, gid backfill is not an edit", () => {
  const ctx = setup(), { server0 } = ctx;
  // Dana relabels; Sam deletes the shape — the delete is the last word
  const del = [{ kind: "shape", id: "s1", entity_id: "s1", op: "delete", client_op_id: "sam-1" }];
  const gone = mergeServerDoc(doc(server0, { ...room, label: "Hall" }), applyCanvasOps(server0, del), ctx.known, ctx.base, ownEchoIds(del, () => false), liveOpsHints(del, () => false));
  assert.deepEqual(gone.shapes, []);
  // own echo of a record undone before the echo came back is never adopted
  const s9 = { ...room, id: "s9" };
  const echo = [{ kind: "shape", id: "s9", entity_id: "s9", op: "create", after: s9, client_op_id: "dana-9" }];
  const isOwn = (id) => id.startsWith("dana");
  assert.deepEqual(mergeServerDoc(server0, applyCanvasOps(server0, echo), ctx.known, ctx.base, ownEchoIds(echo, isOwn), liveOpsHints(echo, isOwn)).shapes.map((s) => s.id), ["s1"]);
  // a legacy shape whose gid this canvas backfilled has not been edited: the teammate's move is taken whole
  const legacy = setup({ gid: undefined }); delete legacy.server0.shapes[0].gid;
  const lb = snapshotDoc(new Map(), legacy.server0);
  const moved = { ...legacy.server0.shapes[0], verts_norm: V1, computed: C1 };
  const lm = mergeServerDoc({ ...legacy.server0, shapes: [{ ...legacy.server0.shapes[0], gid: "legacy-s1" }] }, { ...legacy.server0, shapes: [moved] }, legacy.known, lb);
  assert.deepEqual([lm.shapes[0].verts_norm, lm.shapes[0].computed, lm.shapes[0].gid], [V1, C1, "legacy-s1"]);
  assert.deepEqual(diffAnnotations({ ...legacy.server0, shapes: [moved] }, { ...legacy.server0, shapes: lm.shapes }), [], "and the backfill is never sent");
  // with a real edit too, the backfilled gid stays local and only the edit goes
  const lr = mergeServerDoc({ ...legacy.server0, shapes: [{ ...legacy.server0.shapes[0], gid: "legacy-s1", label: "Hall" }] }, { ...legacy.server0, shapes: [moved] }, legacy.known, lb);
  assert.deepEqual([lr.shapes[0].verts_norm, lr.shapes[0].label, lr.shapes[0].gid], [V1, "Hall", "legacy-s1"]);
  assert.deepEqual(sends({ ...legacy.server0, shapes: [moved] }, { ...legacy.server0, shapes: lr.shapes }), [["shape", "update", ["label"]]]);
  // nothing changed anywhere: no merge, no write (opening the plans writes nothing)
  const idle = mergeServerDoc(server0, server0, ctx.known, ctx.base, null, null, { refigure: ruler });
  assert.equal(idle.changed, false); assert.equal(idle.refigured.size, 0);
  assert.deepEqual(diffAnnotations(server0, { ...server0, shapes: idle.shapes }), []);
});

t("mergeShape on its own: nested fields merge, a field removed on one side stays removed", () => {
  const base = { id: "s", verts_norm: V0, label: "A", origin: { reviewed: true, note: "x" }, alternate: "alt-1" };
  const ours = { ...base, origin: { reviewed: true, note: "y" }, computed: C0 };
  const theirs = { ...base, verts_norm: V1, computed: C1, origin: { reviewed: true, note: "x", by: "sam" } };
  delete theirs.alternate;
  const { shape, refigured } = mergeShape(base, ours, theirs);
  assert.deepEqual(shape, { id: "s", verts_norm: V1, label: "A", origin: { reviewed: true, note: "y", by: "sam" }, computed: C1 });
  assert.equal(refigured, false);
});

console.log(`Collab shape merge: ${n} checks — shapes merge by field, geometry is one unit, its numbers travel with it`);
