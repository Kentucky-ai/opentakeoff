// Shape-mutation command layer — the ONE chokepoint for meaningful mutations of
// the canvas's `shapes` array (create / reshape / reassign / relabel / delete /
// accept / field-patch), applied by applyShapeCommand, a PURE function (no
// React, no DOM — scripts/test_shapecommands.mjs exercises it directly). The
// canvas's dispatchShape wrapper feeds the result into setShapes and records
// {cmd, inverse} on the undo stack — expressing every mutation as a command
// with an exact inverse is what yields real undo/redo.
//
// Ported from OpenTakeoff's lib and adapted to this canvas's conventions:
// Shapes carry NO created_at/updated_at and human-drawn shapes have no
// origin — so nothing here stamps timestamps; the decision-trail convention is
// the `edits[]` array, appended by exactly ONE command (reassign, matching
// reassignSelected's contract; geometry deltas are documented noise). `gid` is
// durable identity — restores carry it verbatim, never re-mint.
//
// ── COMMAND POLICY ───────────────────────────────────────────────────────────
// Every command type MUST have a row here — applyShapeCommand throws on a type
// missing from this table, so forgetting to DECIDE a new mutation's policy is
// a structural failure, not silent site-by-site drift.
import { tx } from "../i18n/index.js";
export const COMMAND_POLICY = {
  derived: "Atomic source/dependent edits: named shape upserts/removals and child commands; inverse restores only touched identities, preserving unrelated live work.",
  add: "mints id/gid only when absent; restore:true re-inserts verbatim at recorded indices",
  geom: "multi-target verts/computed swap; NO stamp, NO edits[] entry (geometry deltas are noise); inverse is the symmetric swap",
  reassign: "sets condition_id + appends the edits[] decision-trail entry (from/to/ts); restore puts condition_id + edits back presence-aware",
  label: tx("no stamp (vocabulary non-edit); assignShapeLabel semantics; restore-to-unlabeled removes the key"),
  delete: "no stamp on survivors; inverse re-adds the dead shapes verbatim at their old indices",
  replace: "whole-array non-edit escape hatch (hydrate / revision restore / reflow re-price); inverse null — never recorded, canvas resets both stacks",
  sync: "#201 live sync — the poll's reconciled array lands whole, inverse null, and the undo timeline is LEFT ALONE (reconciliation is not a user action). Separate type from `replace` so nobody reaches for the hydrate escape hatch and silently throws away the estimator's history",
  review: "the accept gate: each named shape still origin.reviewed===false gets reviewed:true + accepted_ts (+correction row, +label when unlabeled); restore un-accepts verbatim",
  patch: "whitelisted fields (height override, bid-alternate membership) + computed; presence-aware inverse",
  ruleApply: "add semantics (id/gid mint when absent, ONE undo entry per batch); caller-built rule_v1 origin carries rule_id + seed_shape_id",
  cutout: "#140 — mints the deduct shape AND patches its PARENT's verts_norm/verts_norm_holes/computed together as ONE undo entry (a real polygon boolean subtract, not a second independent overlay); inverse is the symmetric restore (unmint the deduct, revert the parent). LEGACY since eraser-v2 (existing reconciled receipts only) — the Eraser dispatches `erase`",
  erase: "eraser-v2 (the Eraser leaves NO shape behind) — patches EVERY touched parent's verts_norm/verts_norm_holes/computed and deletes fully-erased parents, ONE undo entry for the whole gesture; nothing stamps; restore reverts every patch, resurrects the deleted at their old indices and unmints the split pieces. The one thing it creates is `mint`: cutting the middle out of an OPEN run (wall tile / base) leaves the run continuing past the cut, and that continuation is its own shape — same condition, height and label. A closed area is never split this way (refused instead)",
  wall: "NO stamp: writes WALL-MODEL metadata (shape.wall — openings / niches / benches / curbs / top / bottom / ends / flip_face, lib/wallModel.js) over a Surface run, never its geometry or quantities; a row without `wall` clears the key; inverse restores the prior block verbatim (key absence included)",
  surround: "NO stamp: the shower / tub surround builder (lib/surround.js, the Tread shower wizard) rewrites ONE Surface run as a unit — verts_norm (the returns grown off the traced back wall), height_ft + height_override (top AFF − base AFF), computed, and shape.wall (niches / benches / curbs / ponies / datums / its own record) — ONE undo entry; inverse restores all five presence-aware",
  stack: "NO stamp: a WALL STACK edit (the ▥ Wall elevations stack editor / the run's \"Starts at\", lib/wallModel.js 2026-09-28) — patches each named Surface run's height_ft + height_override + wall (base_aff_ft) + computed presence-aware, and may ADD band runs (a split's upper part, a copied band) — ONE undo entry; inverse restores every patched run's prior fields and deletes the added runs",
  rollcut: "port of OpenTakeoff #136 — NO stamp: a manual roll-cut override (slide/resize/reorder/reset) writes LAYOUT metadata (shape.roll_layout) over the shape, never its geometry; a row without roll_layout clears the key; `prev` (grab-time rows) builds the inverse when a live preview already wrote the final state",
};

// Undo depth — one bounded gesture history, not an archive (revisions are).
export const UNDO_CAP = 100;

// The only fields `patch` may touch — a wider patch is a policy decision, not
// a payload option.
// Bid-alternate membership (lib/alternates.js) is on the list: it moves a shape between
// the base bid and an alternate without touching its geometry, and must undo like one.
// `stair` (lib/stairs.js — a flight / landing's counts, sides, nosing choice) rides here too: it
// is metadata the ONE quantity computer reads, so the patch always carries the recomputed
// `computed` (computed.stair) with it.
// origin: a hand-drawn line tagged afterwards with the system and size of the drawn run it follows (drawn_along)
export const PATCH_FIELDS = ["height_ft", "height_override", "rise_ft", "drop_ft", "alternate", "deduct_alternates", "stair", "drywall_openings", "origin"];

let _mintN = 0;
const mintId = () => `shp-${Date.now().toString(36)}-${(_mintN++).toString(36)}`;
const mintGid = () => (globalThis.crypto?.randomUUID ? crypto.randomUUID() : `gid-${Date.now().toString(36)}-${(_mintN++).toString(36)}`);

// Structural verts comparison — the zero-motion guard. A drag that never
// displaced the geometry (or snapped back exactly) is NOT an edit: no command.
// A length change (midpoint insert) always counts.
export function vertsEqual(a, b) {
  if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i][0] !== b[i][0] || a[i][1] !== b[i][1]) return false;
  }
  return true;
}

// The grab-time snapshot a geom target's `prev` carries: exactly the fields a
// geom apply can touch, PRESENCE-AWARE (a count shape may carry no computed —
// undo must remove the key, not leave `undefined`). verts deep-copied (the
// live ring mutates during preview); computed by reference (recompute mints
// fresh objects everywhere).
export function geomSnapshot(s) {
  return {
    verts_norm: s.verts_norm.map((v) => [...v]),
    ...("verts_norm_holes" in s ? { verts_norm_holes: s.verts_norm_holes.map(r => r.map(v => [...v])) } : {}),
    ...("computed" in s ? { computed: s.computed } : {}),
  };
}

const withGeom = (s, snap) => {
  const out = { ...s, verts_norm: snap.verts_norm };
  if ("verts_norm_holes" in snap) out.verts_norm_holes = snap.verts_norm_holes;
  else if (snap.clear_holes) delete out.verts_norm_holes;
  if ("computed" in snap) out.computed = snap.computed; else delete out.computed;
  return out;
};

// #140 — the PARENT-shape half of a cutout: verts_norm always set (the outer
// ring may itself change when the deduct touched the parent's edge), holes
// and computed presence-aware (an un-holed parent carries no
// verts_norm_holes key at all, matching every other presence-aware snapshot
// in this file).
const cutoutSnapshot = (s) => ({
  verts_norm: s.verts_norm.map((v) => [...v]),
  ...("verts_norm_holes" in s ? { verts_norm_holes: s.verts_norm_holes.map((r) => r.map((v) => [...v])) } : {}),
  ...("computed" in s ? { computed: s.computed } : {}),
});
const withCutout = (s, patch) => {
  const out = { ...s, verts_norm: patch.verts_norm };
  if ("verts_norm_holes" in patch) out.verts_norm_holes = patch.verts_norm_holes; else delete out.verts_norm_holes;
  if ("computed" in patch) out.computed = patch.computed; else delete out.computed;
  return out;
};

// condition_id + edits snapshot for reassign restore rows.
const assignSnapshot = (s) => ({
  id: s.id, condition_id: s.condition_id,
  ...("edits" in s ? { edits: s.edits } : {}),
});

// ── the pure apply ───────────────────────────────────────────────────────────
// applyShapeCommand(shapes, cmd) → { shapes, inverse }
//   shapes   the next array (input never mutated);
//   inverse  the command that exactly restores the input array (deep-equal,
//            array order included) — null for `replace`, and null when a
//            command matched nothing (the canvas skips recording those).
export function applyShapeCommand(shapes, cmd, deps = {}) {
  const result = applyUncheckedShapeCommand(shapes, cmd, deps);
  // Hydration and exact history restores preserve their original decisions.
  // New physical edits cannot reuse opening offsets on a changed wall run.
  if (!["replace", "sync"].includes(cmd.type) && !cmd.restore) {
    const previous = new Map(shapes.map(s => [s.id, s]));
    for (const shape of result.shapes) {
      const prior = previous.get(shape.id);
      if (!prior?.drywall_openings?.length || !shape.drywall_openings?.length) continue;
      if (["verts_norm", "verts_norm_holes", "sheet_id", "curved"].some(key => JSON.stringify(prior[key]) !== JSON.stringify(shape[key]))) {
        const error = Error("Remove the wall openings before changing this run, then review and reapply their offsets on the edited geometry.");
        error.code = "wall_opening_geometry";
        throw error;
      }
    }
  }
  return result;
}

function applyUncheckedShapeCommand(shapes, cmd, deps = {}) {
  if (!cmd || !(cmd.type in COMMAND_POLICY)) {
    throw new Error(`Unknown shape command type: ${cmd && cmd.type} — add it to COMMAND_POLICY (and decide its policy) first.`);
  }
  switch (cmd.type) {
    case 'derived': {
      let next=shapes, inverses=[];
      for(const command of cmd.commands||[]){const r=applyShapeCommand(next,command,deps);next=r.shapes;if(r.inverse)inverses.unshift(r.inverse);}
      const before=next, rows=new Map((cmd.upserts||[]).map(s=>[s.id,s])), drop=new Set(cmd.removeIds||[]);
      const prior=before.filter(s=>rows.has(s.id)||drop.has(s.id));
      const added=[...rows.keys()].filter(id=>!before.some(s=>s.id===id));
      next=before.filter(s=>!drop.has(s.id)).map(s=>rows.get(s.id)||s);
      for(const id of added){const at=cmd.at?.[id]??next.length;next.splice(Math.min(at,next.length),0,rows.get(id));}
      if(prior.length||added.length)inverses.unshift({type:'derived',restore:true,upserts:prior,removeIds:added,
        at:Object.fromEntries(before.map((s,i)=>[s.id,i]))});
      return {shapes:next,inverse:inverses.length?{type:'derived',restore:true,commands:inverses}:null};
    }
    // ruleApply IS an add structurally (mint id/gid, inverse = delete of the
    // batch — one undo entry); the separate type exists so COMMAND_POLICY
    // forces the policy decision (correction-rule propagation batches, #88-
    // ported: origin carries method rule_v1 + rule_id + seed_shape_id so
    // every propagated shape traces to its seed correction).
    case "ruleApply":
    case "add": {
      // restore: true = resurrection (undo of a delete) — shapes go back
      // VERBATIM (ids, gids, everything), at their original indices (`at`,
      // recorded ascending by delete), so undo restores z-order too.
      const minted = cmd.restore ? cmd.shapes : cmd.shapes.map((s) => ({
        ...(s.id ? {} : { id: mintId() }),
        ...(s.gid ? {} : { gid: mintGid() }),
        ...s,
      }));
      let next;
      if (cmd.restore && Array.isArray(cmd.at) && cmd.at.length === minted.length) {
        next = shapes.slice();
        minted.forEach((s, k) => next.splice(Math.min(cmd.at[k], next.length), 0, s));
      } else {
        next = [...shapes, ...minted];
      }
      return { shapes: next, inverse: { type: "delete", ids: minted.map((s) => s.id) } };
    }
    case "geom": {
      // Multi-target: one gesture (a selection move, a flip) is ONE command,
      // ONE undo entry. Targets whose ids are gone (cascade-deleted since) are
      // filtered; a fully-vanished command yields inverse null.
      const byId = new Map(cmd.targets.map((t) => [t.id, t]));
      const invTargets = [];
      const next = shapes.map((s) => {
        const t = byId.get(s.id);
        if (!t) return s;
        const prior = t.prev || geomSnapshot(s);
        invTargets.push({ id: s.id, ...prior,
          ...(("verts_norm_holes" in t || t.clear_holes) && !("verts_norm_holes" in prior) ? { clear_holes: true } : {}),
          prev: geomSnapshot(withGeom(s,t)) });
        return withGeom(s, t);
      });
      if (!invTargets.length) return { shapes, inverse: null };
      return { shapes: next, inverse: { type: "geom", editKind: cmd.editKind, targets: invTargets } };
    }
    case "reassign": {
      if (cmd.restore) {
        const byId = new Map(cmd.restore.map((r) => [r.id, r]));
        const inverse = { type: "reassign", restore: shapes.filter((s) => byId.has(s.id)).map(assignSnapshot) };
        const next = shapes.map((s) => {
          const r = byId.get(s.id);
          if (!r) return s;
          const out = { ...s, condition_id: r.condition_id };
          if ("edits" in r) out.edits = r.edits; else delete out.edits;
          return out;
        });
        return { shapes: next, inverse };
      }
      const idSet = new Set(cmd.ids);
      const restore = [];
      const next = shapes.map((s) => {
        if (!idSet.has(s.id)) return s;
        restore.push(assignSnapshot(s));
        // the decision-trail append — reassignSelected's exact entry shape
        const moved = { ...s, condition_id: cmd.condition_id, edits: [...(s.edits || []), { field: "condition_id", from: s.condition_id ?? null, to: cmd.condition_id, ts: cmd.ts }] };
        // a pencil proposal moved before Accept keeps what it was proposed under, so Accept banks the move as the
        // estimator's correction (acceptBinderShapes reads origin.proposed_condition_id)
        if (cmd.pencil && s.origin?.reviewed === false && !s.origin.proposed_condition_id) {
          moved.origin = { ...s.origin, proposed_condition_id: s.condition_id ?? null };
        }
        return moved;
      });
      if (!restore.length) return { shapes, inverse: null };
      return { shapes: next, inverse: { type: "reassign", restore } };
    }
    case "label": {
      // NO stamp — vocabulary non-edit, assignShapeLabel's semantics verbatim.
      // deps.assignShapeLabel is injected (shapeLabels.js) so this module stays
      // dependency-light for the node test runner.
      const assign = deps.assignShapeLabel;
      const affected = cmd.restore ? new Set(cmd.restore.map((r) => r.id)) : new Set(cmd.ids);
      const inverse = {
        type: "label",
        restore: shapes.filter((s) => affected.has(s.id))
          .map((s) => ({ id: s.id, ...("label" in s ? { label: s.label } : {}) })),
      };
      let next;
      if (cmd.restore) {
        const byId = new Map(cmd.restore.map((r) => [r.id, r]));
        next = shapes.map((s) => {
          const r = byId.get(s.id);
          if (!r) return s;
          if ("label" in r) return { ...s, label: r.label };
          if (!("label" in s)) return s;
          const { label: _label, ...rest } = s;   // unlabeled = key absent, never ""
          return rest;
        });
      } else {
        next = shapes;
        for (const id of cmd.ids) next = assign(next, id, cmd.value);
      }
      return { shapes: next, inverse };
    }
    case "delete": {
      const idSet = new Set(cmd.ids);
      const removed = [], at = [];
      shapes.forEach((s, i) => { if (idSet.has(s.id)) { removed.push(s); at.push(i); } });
      if (!removed.length) return { shapes, inverse: null };
      const next = shapes.filter((s) => !idSet.has(s.id));
      return { shapes: next, inverse: { type: "add", shapes: removed, restore: true, at } };
    }
    case "replace":
      // Whole-array non-edit (hydrate / revision restore / reflow re-price):
      // nothing lands on the undo stack — the canvas clears both stacks
      // alongside (a restored timeline starts fresh; a reflow invalidates
      // every recorded `computed`).
      return { shapes: Array.isArray(cmd.shapes) ? cmd.shapes : [], inverse: null };
    case "sync":
      // #201: the live poll's already-reconciled array. Unlike `replace` the
      // stacks are NOT reset — the estimator's history describes the estimator's
      // own commands, and an agent proposal landing in the background is not a
      // step for them to undo. A non-array is a no-op rather than a wipe: this
      // runs on a timer, and a timer must never be able to empty the canvas.
      return { shapes: Array.isArray(cmd.shapes) ? cmd.shapes : shapes, inverse: null };
    case "review": {
      if (cmd.restore) {
        // restore rows put origin + label-presence back verbatim; the inverse
        // is restore rows of the CURRENT state, so redo-of-undo re-accepts
        // (accepted_ts and corrections included) without re-stamping.
        const byId = new Map(cmd.restore.map((r) => [r.id, r]));
        const inverse = {
          type: "review",
          restore: shapes.filter((s) => byId.has(s.id))
            .map((s) => ({ id: s.id, origin: s.origin, ...("label" in s ? { label: s.label } : {}) })),
        };
        const next = shapes.map((s) => {
          const r = byId.get(s.id);
          if (!r) return s;
          const out = { ...s, origin: r.origin };
          if ("label" in r) out.label = r.label; else delete out.label;
          return out;
        });
        return { shapes: next, inverse };
      }
      // Accept = affirmation, not an edit: only shapes still pending review
      // change; the active label stamps onto unlabeled shapes (a re-label
      // during review wins and is kept); corrections ride per-id.
      const idSet = new Set(cmd.ids);
      const restore = [];
      const next = shapes.map((s) => {
        if (!idSet.has(s.id) || s.origin?.reviewed !== false) return s;
        restore.push({ id: s.id, origin: s.origin, ...("label" in s ? { label: s.label } : {}) });
        const corr = cmd.corrections && cmd.corrections[s.id];
        // labelById beats labelValue on an unlabeled shape: it is the room the proposer
        // actually traced (the binder knows its number off the plan's own text), where
        // labelValue is one active phase/area label for the whole batch. A shape the
        // estimator has already labelled is never touched by either.
        const byId = cmd.labelById && cmd.labelById[s.id];
        const label = !s.label ? (byId || cmd.labelValue) : null;
        return {
          ...s,
          ...(label ? { label } : {}),
          origin: { ...s.origin, reviewed: true, accepted_ts: cmd.ts, ...(corr ? { correction: corr } : {}) },
        };
      });
      if (!restore.length) return { shapes, inverse: null };
      return { shapes: next, inverse: { type: "review", restore } };
    }
    case "patch": {
      // Whitelisted scalar fields + computed, presence-aware both directions.
      const fields = Object.keys(cmd.set || {});
      for (const f of fields) {
        if (!PATCH_FIELDS.includes(f)) throw new Error(`patch may not touch "${f}" — whitelist it in PATCH_FIELDS (a policy decision) first.`);
      }
      let inverse = null;
      const next = shapes.map((s) => {
        if (s.id !== cmd.id) return s;
        const prior = { type: "patch", id: s.id, set: {}, ...("computed" in s ? { computed: s.computed } : { clearComputed: true }) };
        const out = { ...s };
        for (const f of fields) {
          prior.set[f] = f in s ? s[f] : undefined;   // undefined = key was absent
          if (cmd.set[f] === undefined) delete out[f]; else out[f] = cmd.set[f];
        }
        if ("computed" in cmd) out.computed = cmd.computed;
        else if (cmd.clearComputed) delete out.computed;
        inverse = prior;
        return out;
      });
      return { shapes: next, inverse };
    }
    case "wall": {
      // The Wall elevations panel's edits (an opening, a niche, the top of the tile…) as ONE
      // undo entry. Presence-aware like rollcut: a row carrying `wall` sets it, a row without
      // clears the key; the inverse carries each shape's prior block (or its absence).
      const rows = cmd.rows || [];
      const byId = new Map(rows.map((r) => [r.id, r]));
      const prevRows = shapes.filter((s) => byId.has(s.id)).map((s) => ({ id: s.id, ...("wall" in s ? { wall: s.wall } : {}),
        ...(Object.hasOwn(byId.get(s.id), 'computed') ? { computed: s.computed } : {}) }));
      const next = shapes.map((s) => {
        const r = byId.get(s.id);
        if (!r) return s;
        const out = { ...s };
        if (r.wall != null) out.wall = r.wall; else delete out.wall;
        if (Object.hasOwn(r, 'computed')) {
          if (r.computed === undefined) delete out.computed; else out.computed = r.computed;
        }
        return out;
      });
      return { shapes: next, inverse: { type: "wall", rows: prevRows } };
    }
    case "surround": {
      // The surround builder's Apply: the run's geometry, height and wall block together.
      const KEYS = ["verts_norm", "computed", "height_ft", "height_override", "wall"];
      let inverse = null;
      const next = shapes.map((s) => {
        if (s.id !== cmd.id) return s;
        inverse = { type: "surround", id: s.id, set: Object.fromEntries(KEYS.map((k) => [k, k in s ? s[k] : undefined])) };
        const out = { ...s };
        for (const k of KEYS) {
          if (!(k in (cmd.set || {}))) continue;
          if (cmd.set[k] === undefined || cmd.set[k] === null) delete out[k]; else out[k] = cmd.set[k];
        }
        return out;
      });
      return { shapes: next, inverse };
    }
    case "stack": {
      // rows: [{ id, set: { height_ft?, height_override?, wall?, computed? } }] — undefined/null deletes a key;
      // adds: [shape] appended (ids minted when absent); removeIds: ids deleted (the inverse of an add)
      const KEYS = ["height_ft", "height_override", "wall", "computed"];
      const byId = new Map((cmd.rows || []).map((r) => [r.id, r]));
      const invRows = [];
      let next = shapes.map((s) => {
        const r = byId.get(s.id);
        if (!r) return s;
        invRows.push({ id: s.id, set: Object.fromEntries(KEYS.filter((k) => k in (r.set || {})).map((k) => [k, k in s ? s[k] : undefined])) });
        const out = { ...s };
        for (const k of KEYS) {
          if (!(k in (r.set || {}))) continue;
          if (r.set[k] === undefined || r.set[k] === null) delete out[k]; else out[k] = r.set[k];
        }
        return out;
      });
      const drop = new Set(cmd.removeIds || []);
      const removed = next.map((s, i) => [s, i]).filter(([s]) => drop.has(s.id));
      if (drop.size) next = next.filter((s) => !drop.has(s.id));
      const minted = (cmd.adds || []).map((s) => ({ ...(s.id ? {} : { id: mintId() }), ...(s.gid ? {} : { gid: mintGid() }), ...s }));
      if (cmd.restore && Array.isArray(cmd.at) && cmd.at.length === minted.length) minted.forEach((s, k) => next.splice(Math.min(cmd.at[k], next.length), 0, s));
      else next = [...next, ...minted];
      if (!invRows.length && !minted.length && !removed.length) return { shapes, inverse: null };
      return { shapes: next, inverse: { type: "stack", rows: invRows, removeIds: minted.map((s) => s.id),
        ...(removed.length ? { adds: removed.map(([s]) => s), at: removed.map(([, i]) => i), restore: true } : {}) } };
    }
    case "rollcut": {
      // Port of OpenTakeoff #136 — patch shape.roll_layout across one or more
      // shapes as ONE undo entry (a drag gesture, a whole-roll reorder, a
      // reset). Rows are presence-aware like every restore in this file: a row
      // carrying roll_layout sets it; a row without clears the key (back to
      // the engine's auto layout). `prev` is the grab-time snapshot idea: the
      // caller's rows build the inverse when the live drag preview already
      // wrote the final layout into the array — without it, the inverse reads
      // the CURRENT shapes (the discrete-edit path: reorder, reset).
      const rows = cmd.rows || [];
      const byId = new Map(rows.map((r) => [r.id, r]));
      const prevRows = cmd.prev || shapes.filter((s) => byId.has(s.id))
        .map((s) => ({ id: s.id, ...("roll_layout" in s ? { roll_layout: s.roll_layout } : {}) }));
      const next = shapes.map((s) => {
        const r = byId.get(s.id);
        if (!r) return s;
        if ("roll_layout" in r && r.roll_layout != null) return { ...s, roll_layout: r.roll_layout };
        if (!("roll_layout" in s)) return s;
        const { roll_layout: _rl, ...rest } = s;   // clear = key absent, never null
        return rest;
      });
      return { shapes: next, inverse: { type: "rollcut", rows: prevRows } };
    }
    case "cutout": {
      // restore (undo of a draw, or an explicit delete of the reconciled
      // deduct — see TakeoffCanvas.deleteSelected): drop the deduct shape,
      // put the parent back exactly as it was the instant before this cut.
      if (cmd.restore) {
        const removed = shapes.find((s) => s.id === cmd.deductId);
        if (!removed) return { shapes, inverse: null };
        let redoParentNext = null;
        const next = shapes.filter((s) => s.id !== cmd.deductId).map((s) => {
          if (s.id !== cmd.parentId) return s;
          redoParentNext = cutoutSnapshot(s);
          return withCutout(s, cmd.parentPrev);
        });
        if (!redoParentNext) return { shapes, inverse: null };   // parent vanished — refuse rather than orphan the patch
        return { shapes: next, inverse: { type: "cutout", shape: removed, parentId: cmd.parentId, parentNext: redoParentNext } };
      }
      // forward: mint the deduct shape (add semantics), patch the parent in place.
      const minted = cmd.shape.id ? cmd.shape : { ...cmd.shape, id: mintId(), gid: cmd.shape.gid || mintGid() };
      let parentPrev = null;
      const next = shapes.map((s) => {
        if (s.id !== cmd.parentId) return s;
        parentPrev = cutoutSnapshot(s);
        return withCutout(s, cmd.parentNext);
      });
      if (!parentPrev) return { shapes, inverse: null };   // parent vanished mid-gesture — refuse rather than mint an orphaned deduct
      next.push(minted);
      return { shapes: next, inverse: { type: "cutout", restore: true, deductId: minted.id, parentId: cmd.parentId, parentPrev } };
    }
    case "erase": {
      // restore: resurrect the outright-erased shapes at their recorded
      // indices, then revert every patched survivor to its pre-erase
      // snapshot. Inverse-of-the-restore is the forward erase again,
      // verbatim (same patches, same deletions) — redo round-trips.
      if (cmd.restore) {
        // an erase that SPLIT open runs left minted pieces behind (see `mint`
        // below) — undo takes them back out, and hands the redo their exact
        // shapes, ids included, so a redone split is the same split
        const unmint = new Set(cmd.unmintIds || []);
        const remint = unmint.size ? shapes.filter((s) => unmint.has(s.id)) : [];
        let next = unmint.size ? shapes.filter((s) => !unmint.has(s.id)) : shapes.slice();
        const rez = cmd.resurrect || { shapes: [], at: [] };
        rez.shapes.forEach((s, k) => next.splice(Math.min(rez.at[k] ?? next.length, next.length), 0, s));
        const by = new Map((cmd.targets || []).map((t) => [t.id, t]));
        const redo = [];
        next = next.map((s) => {
          const t = by.get(s.id);
          if (!t) return s;
          redo.push({ id: s.id, next: cutoutSnapshot(s) });
          return withCutout(s, t.prev);
        });
        return { shapes: next, inverse: { type: "erase", targets: redo, deleteIds: rez.shapes.map((s) => s.id), ...(remint.length ? { mint: remint } : {}) } };
      }
      // forward: delete the fully-erased, patch the cut — one entry.
      const del = new Set(cmd.deleteIds || []);
      const removed = [], at = [];
      shapes.forEach((s, i) => { if (del.has(s.id)) { removed.push(s); at.push(i); } });
      const by = new Map((cmd.targets || []).map((t) => [t.id, t]));
      const prevs = [];
      const next = shapes.filter((s) => !del.has(s.id)).map((s) => {
        const t = by.get(s.id);
        if (!t) return s;
        prevs.push({ id: s.id, prev: cutoutSnapshot(s) });
        return withCutout(s, t.next);
      });
      // `mint`: the ONLY thing an erase creates, and it creates nothing new —
      // when the ring cuts the middle out of an open run (wall tile, base),
      // the surviving pieces past the first are the SAME run continuing, so
      // they land as their own shapes carrying the same condition/height/label
      // (TakeoffCanvas.eraseAt builds them). A closed area never mints: a
      // split polygon is refused there, not divided.
      const minted = (cmd.mint || []).map((m) => (m.id ? m : { ...m, id: mintId(), gid: m.gid || mintGid() }));
      if (!prevs.length && !removed.length && !minted.length) return { shapes, inverse: null };   // every target vanished mid-gesture — nothing to erase, nothing to record
      if (minted.length) next.push(...minted);
      return { shapes: next, inverse: { type: "erase", restore: true, targets: prevs, resurrect: { shapes: removed, at }, ...(minted.length ? { unmintIds: minted.map((m) => m.id) } : {}) } };
    }
  }
}

// ── undo-stack bookkeeping (pure — the canvas holds the arrays in refs) ──────
// A NEW command caps the undo stack at `cap` (oldest falls off) and clears the
// redo stack — the standard branch-discard: once you edit past an undo point,
// the redone future is gone.
export function recordCommand(undo, entry, cap = UNDO_CAP) {
  const next = [...undo, entry];
  return { undo: next.length > cap ? next.slice(next.length - cap) : next, redo: [] };
}
