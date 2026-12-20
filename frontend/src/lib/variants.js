// Condition twins — a duplicate that stays in the family.
//
// Sheet vinyl on the 1st floor and sheet vinyl on the 2nd floor are the same finish with
// different sealers and glues (on-grade wants a moisture barrier; a gypcrete deck wants a
// primer and a different adhesive). A plain copy makes a stranger: fix a waste factor on one
// and the other keeps the old number. A twin keeps the tie — its build-up rows FOLLOW the
// parent's until the estimator edits them, and the ones edited stop following.
//
// Three fields carry it, and they are deliberately separate:
//   family_id     grouping. Survives a parent delete, survives a split. What subtotals on the
//                 takeoff report and what joins tags in the bid sheet's tag column.
//   variant_of    inheritance. The condition whose rows this one follows. Absent = owns its
//                 build-up (a root, or a twin that was split out).
//   variant_label the suffix the estimator typed ("2nd Floor"). Display only — it is baked
//                 into finish_tag at mint because TAG is what the commit resolves on.
// and two on each build-up row:
//   inherited     this row still follows the family
//   origin_key    the parent row's `key` this row mirrors (rows always get FRESH keys, because
//                 annReconcile keys build-up by `key` and material_groups.item_ids are foreign
//                 keys into them — origin_key is the only link)
// plus `buildup_dropped: [origin_key]` on the condition: rows the twin deleted locally. It is
// what renders the struck-through "removed (local)" line, and what stops a later parent edit
// or re-add from resurrecting a row the estimator deliberately threw away.
//
// PROPAGATE-ON-WRITE, not resolve-on-read. A parent edit writes into its descendants, so every
// twin always carries a FULLY POPULATED build-up. That is the point: commit, run_takeoff,
// bidsheet_export, totals, xlsx, rollgoods, takeoff_capture, the marked set and
// the MCP server all read `condition.buildup` directly. Resolving inheritance at read time
// would mean teaching every one of them; this way the rule lives here and is called from the
// edit chokepoints only.
//
// Pure — no React, no fetch, no id generator of its own. Every mint takes an injected
// `mintKey`/`mintId` so scripts/test_variants.mjs can drive it deterministically.

// The join between a base tag and a variant label. An em dash with spaces, so
// baseTagOf can split it back off and twinning a twin never stacks suffixes.
const SEP = " — ";

// Row bookkeeping that must never be copied from a patch or a parent row.
const ROW_LINK_FIELDS = ["key", "origin_key", "inherited"];

/**
 * An agent's unreviewed proposal on the parent's row (#91 pencil). A pencilled ADD is a row
 * that does not exist yet, so it must not reach a twin at all; a pencilled remove/patch sits on
 * a row whose live fields ARE real, so the row travels but the proposal does not — a review
 * decision belongs to the row it was made on, and a twin inheriting somebody's pending pencil
 * would put an unreviewed change into a bid through the back door.
 */
const pendingAdd = (row) => !!row?.origin && row.origin.reviewed === false && row.origin.op === "add";

/**
 * What makes two build-up rows THE SAME row across a family: role + the material's name,
 * both normalized — the identity the commit's build-up merge already keys on
 * (backend `_row_identity`). A twin is minted by copying, so `key`s always differ and
 * `origin_key` is the link — but a link can be lost (a split, a re-import, a row the agent
 * proposed straight onto the twin, a stale tab's save) and a lost link must never mean a
 * second copy. A blank row (no role, no item) is its own identity.
 */
export function rowIdentity(row) {
  const norm = (v) => String(v ?? "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
  const role = norm(row?.role), item = norm(row?.item);
  if (!role && !item) return `__blank__:${row?.key ?? ""}`;
  return `${role}|${item}`;
}

/**
 * The twin's row that already IS the parent's row: linked by origin_key, or — when the link
 * is missing — the same identity. Every accept on a family parent
 * re-based its floor twins and minted a second labor row, a second pad, a second adhesive,
 * a second attic-stock line on each, because the twins' own copies had lost their
 * origin_key and the match was by link alone. Identity is the backstop, and finding a row
 * by identity re-attaches the link so the next patch or remove tracks it.
 */
function matchingRow(child, parentRow) {
  const rows = child.buildup || [];
  const linked = rows.find((r) => r.origin_key === parentRow.key);
  if (linked) return linked;
  const id = rowIdentity(parentRow);
  if (id.startsWith("__blank__")) return null;
  return rows.find((r) => !r.origin_key && rowIdentity(r) === id) || null;
}

/** Copy a parent row onto a twin: fresh key, origin link, and no inherited proposal/trail. */
function copyRow(row, key, originKey) {
  const { origin, ...rest } = row;
  return { ...rest, key, origin_key: originKey, inherited: true };
}

/** "Sheet Vinyl — 2nd Floor" → "Sheet Vinyl". A tag with no suffix is its own base. */
export function baseTagOf(tag) {
  const s = String(tag ?? "");
  const i = s.indexOf(SEP);
  return i === -1 ? s.trim() : s.slice(0, i).trim();
}

/** Compose the twin's tag. Falls back to the base when the label is blank. */
export function variantTag(baseOrTag, label) {
  const base = baseTagOf(baseOrTag);
  const l = String(label ?? "").trim();
  return l ? `${base}${SEP}${l}` : base;
}

/**
 * First tag in the `candidate, candidate (2), candidate (3)…` series that `taken` does not
 * already hold. `taken` is a Set of NORMALIZED tags and `norm` the normalizer that filled it
 * (tags.js normTag) — identity is normalized, display is the estimator's spelling, so this
 * never writes a normalized tag back out. The " (2)" idiom matches xlsx.js's sheet-name
 * uniquifier; the dialog blocks a collision outright, this is for the programmatic paths.
 */
export function uniqueTag(candidate, taken, norm = (s) => String(s ?? "").trim().toLowerCase()) {
  const has = (t) => taken instanceof Set ? taken.has(norm(t)) : false;
  if (!has(candidate)) return candidate;
  for (let n = 2; n < 500; n++) {
    const t = `${candidate} (${n})`;
    if (!has(t)) return t;
  }
  return `${candidate} (${Date.now().toString(36)})`;   // unreachable in practice
}

/** Rows on this condition that no longer follow the family (what the "n local" badge counts). */
export function localCount(cond) {
  const rows = cond?.buildup || [];
  const dropped = (cond?.buildup_dropped || []).length;
  if (!cond?.variant_of) return 0;                       // a root owns everything; "local" is meaningless
  return rows.filter((r) => !r.inherited).length + dropped;
}

/** Is this condition following another one's build-up? */
export function isTwin(cond) { return !!cond?.variant_of; }

/**
 * Build the twin. Returns `{ twin, parentPatch }` — parentPatch is the family_id the parent
 * needs when it is being twinned for the first time (a lone condition has no family yet), or
 * null when it already belongs to one.
 *
 * The twin carries the parent's finish type, substrate, params and build-up; it does NOT carry
 * geometry, palette pins, the decision trail, or the reconciliation link — that last one is
 * load-bearing and enforced by the caller (see TakeoffCanvas.duplicateCondition).
 *
 * Appearance: the twin KEEPS the parent's color and advances only the hatch, so variants of one
 * finish read as related on the sheet instead of looking like unrelated scopes.
 */
export function mintTwin(parent, { label, tag, mintId, mintKey, nextHatch }) {
  const family_id = parent.family_id || mintId("fam");
  const idMap = new Map();
  const buildup = (parent.buildup || []).filter((r) => !pendingAdd(r)).map((r) => {
    const key = mintKey("bld");
    idMap.set(r.key, key);
    return copyRow(r, key, r.key);
  });
  const material_groups = (parent.material_groups || []).map((g) => ({
    ...g, id: mintId("smg"),
    item_ids: (g.item_ids || []).map((k) => idMap.get(k)).filter(Boolean),
    selected: g.selected != null && idMap.get(g.selected) ? idMap.get(g.selected) : null,
  })).filter((g) => g.item_ids.length);

  const twin = {
    ...parent,
    id: mintId("cnd"),
    finish_tag: tag || variantTag(parent.finish_tag, label),
    family_id,
    variant_of: parent.id,
    variant_label: String(label ?? "").trim() || undefined,
    buildup,
    ...(nextHatch ? { hatch: nextHatch } : {}),
    material_groups: material_groups.length ? material_groups : undefined,
  };
  delete twin.buildup_dropped;   // tombstones are per-condition history, never inherited
  delete twin.edits;             // the parent's decision trail is not the twin's
  // the twin has sent nothing: the parent's send stamp would read it as sent (readiness, lib/dirty.js)
  delete twin.committed_fp;
  delete twin.committed_at;
  return { twin, parentPatch: parent.family_id ? null : { family_id } };
}

// --- propagation ------------------------------------------------------------------
// Each of these walks DOWN the tree: direct children first, then their children with the
// child's own row key as the new origin. Depth is an estimator's floor count, so recursion is
// free; the visited guard is only there so a hand-edited payload with a cycle can't hang the
// canvas.

function childrenOf(conds, parentId) { return conds.filter((c) => c.variant_of === parentId); }

function stripLinks(patch) {
  const out = { ...patch };
  for (const f of ROW_LINK_FIELDS) delete out[f];
  delete out.origin;   // a review decision never propagates — see pendingAdd
  return out;
}

/**
 * The parent's row changed → write the same fields into every descendant row still following
 * it. A row the twin has taken over (`inherited: false`) and a row it tombstoned are both left
 * alone: that is the whole override contract.
 */
export function propagateRowPatch(conds, parentId, originKey, patch, seen = new Set()) {
  if (seen.has(parentId)) return conds;
  seen.add(parentId);
  const clean = stripLinks(patch);
  let out = conds;
  for (const child of childrenOf(conds, parentId)) {
    if ((child.buildup_dropped || []).includes(originKey)) continue;
    const row = (child.buildup || []).find((r) => r.origin_key === originKey && r.inherited);
    if (!row) continue;
    out = out.map((c) => c.id !== child.id ? c : {
      ...c,
      buildup: c.buildup.map((r) => r.key !== row.key ? r
        : { ...r, ...clean, key: r.key, origin_key: r.origin_key, inherited: true }),
    });
    out = propagateRowPatch(out, child.id, row.key, clean, seen);
  }
  return out;
}

/**
 * The parent gained a row → every twin gains an inherited copy, so adding a primer to the
 * family reaches all its floors. Skipped where the twin tombstoned that row (it said no once)
 * or somehow already carries it.
 */
export function propagateRowAdd(conds, parentId, parentRow, mintKey, seen = new Set()) {
  if (seen.has(parentId) || pendingAdd(parentRow)) return conds;
  seen.add(parentId);
  let out = conds;
  for (const child of childrenOf(conds, parentId)) {
    if ((child.buildup_dropped || []).includes(parentRow.key)) continue;
    const already = matchingRow(child, parentRow);
    if (already) {
      // the twin owns this row already (by link, or by identity with the link lost):
      // never a second copy — re-attach the link and leave its values alone
      if (!already.origin_key) {
        out = out.map((c) => c.id !== child.id ? c : {
          ...c, buildup: c.buildup.map((r) => r.key !== already.key ? r : { ...r, origin_key: parentRow.key, inherited: false }),
        });
      }
      continue;
    }
    const row = copyRow(parentRow, mintKey("bld"), parentRow.key);
    out = out.map((c) => c.id !== child.id ? c : { ...c, buildup: [...(c.buildup || []), row] });
    out = propagateRowAdd(out, child.id, row, mintKey, seen);
  }
  return out;
}

/**
 * The parent lost a row → twins lose their inherited copies. A copy the twin had taken over
 * SURVIVES: once the estimator edits a row it is theirs, and the parent deleting its own row
 * is not a reason to throw away someone's local spec. The survivor is cut loose (origin
 * dropped) so nothing dangles.
 */
export function propagateRowRemove(conds, parentId, originKey, seen = new Set()) {
  if (seen.has(parentId)) return conds;
  seen.add(parentId);
  let out = conds;
  for (const child of childrenOf(conds, parentId)) {
    const row = (child.buildup || []).find((r) => r.origin_key === originKey);
    if (!row) continue;
    if (row.inherited) {
      out = out.map((c) => c.id !== child.id ? c
        : { ...c, buildup: c.buildup.filter((r) => r.key !== row.key) });
      out = propagateRowRemove(out, child.id, row.key, seen);
    } else {
      out = out.map((c) => c.id !== child.id ? c : {
        ...c,
        buildup: c.buildup.map((r) => {
          if (r.key !== row.key) return r;
          const { origin_key, inherited, ...rest } = r;
          return rest;
        }),
      });
    }
  }
  return out;
}

/**
 * The parent's build-up was replaced wholesale (Populate typical, a play applied onto it, a
 * schedule re-seed) rather than edited row by row — so the twins' origin_keys now point at rows
 * that no longer exist. Re-base them: inherited rows whose origin is gone are dropped, rows the
 * parent now has are added, and every LOCAL row survives untouched. Without this a populate
 * would leave twins silently inert — still labelled as following a family they can no longer
 * hear.
 */
export function rebaseChildren(conds, parentId, mintKey, seen = new Set()) {
  if (seen.has(parentId)) return conds;
  seen.add(parentId);
  const parent = conds.find((c) => c.id === parentId);
  if (!parent) return conds;
  const live = new Set((parent.buildup || []).map((r) => r.key));
  let out = conds;
  for (const child of childrenOf(conds, parentId)) {
    let kept = (child.buildup || []).filter((r) => !(r.inherited && r.origin_key && !live.has(r.origin_key)));
    const dropped = new Set(child.buildup_dropped || []);
    const added = [];
    for (const r of parent.buildup || []) {
      if (dropped.has(r.key) || pendingAdd(r)) continue;
      const already = matchingRow({ buildup: kept }, r);
      if (already) {
        // present by link, or by identity with the link lost → re-attach, never duplicate
        if (!already.origin_key) kept = kept.map((k) => k.key !== already.key ? k : { ...k, origin_key: r.key, inherited: false });
        continue;
      }
      added.push(copyRow(r, mintKey("bld"), r.key));
    }
    out = out.map((c) => c.id !== child.id ? c : { ...c, buildup: [...kept, ...added] });
    out = rebaseChildren(out, child.id, mintKey, seen);
  }
  return out;
}

/** Edit on a TWIN's own row: it stops following the family from here on. */
export function markRowLocal(cond, key) {
  return {
    ...cond,
    buildup: (cond.buildup || []).map((r) => r.key === key ? { ...r, inherited: false } : r),
  };
}

/**
 * Delete a row ON a twin. An inherited row leaves a tombstone (so the panel can show it, and
 * so a parent edit can't bring it back); a local row just goes.
 */
export function dropRowLocal(cond, key) {
  const row = (cond.buildup || []).find((r) => r.key === key);
  const buildup = (cond.buildup || []).filter((r) => r.key !== key);
  if (!row?.inherited || !row.origin_key) return { ...cond, buildup };
  const dropped = [...(cond.buildup_dropped || [])];
  if (!dropped.includes(row.origin_key)) dropped.push(row.origin_key);
  return { ...cond, buildup, buildup_dropped: dropped };
}

/**
 * The per-row undo: this row goes back to following the family. Works from either state — an
 * overridden row is overwritten from the parent's current values, a tombstoned one is re-added.
 * Returns conds unchanged when there is nothing to follow (no parent, or the parent no longer
 * carries that row).
 */
export function followFamily(conds, condId, originKey, mintKey) {
  const cond = conds.find((c) => c.id === condId);
  if (!cond?.variant_of) return conds;
  const parent = conds.find((c) => c.id === cond.variant_of);
  const src = (parent?.buildup || []).find((r) => r.key === originKey);
  if (!src) return conds;
  const dropped = (cond.buildup_dropped || []).filter((k) => k !== originKey);
  const existing = (cond.buildup || []).find((r) => r.origin_key === originKey);
  const buildup = existing
    ? cond.buildup.map((r) => r.key !== existing.key ? r : copyRow(src, r.key, originKey))
    : [...(cond.buildup || []), copyRow(src, mintKey("bld"), originKey)];
  return conds.map((c) => c.id !== condId ? c : (() => {
    const next = { ...c, buildup };
    if (dropped.length) next.buildup_dropped = dropped; else delete next.buildup_dropped;
    return next;
  })());
}

/**
 * Split out. Every inherited row freezes at its current values and the link is cut, so parent
 * edits stop arriving. The condition STAYS in the family: it still groups and subtotals with
 * its siblings, and still joins them in the bid sheet's tag column — what ends is the
 * inheritance, which is what "these two need different materials now" actually means.
 */
export function splitFromFamily(conds, condId) {
  return conds.map((c) => {
    if (c.id !== condId) return c;
    const next = {
      ...c,
      buildup: (c.buildup || []).map((r) => {
        const { origin_key, inherited, ...rest } = r;
        return rest;
      }),
    };
    delete next.variant_of;
    delete next.buildup_dropped;
    return next;
  });
}

/**
 * A parent is being deleted → promote its eldest surviving twin instead of orphaning the rest.
 * The promoted twin owns its rows outright (they are already materialized, propagate-on-write
 * guaranteed that) and the remaining siblings re-point at it, with their origin_keys remapped
 * through the promoted twin's rows. Same keeper shape as the scope-item merge: never sum,
 * never drop, re-link to the survivor.
 *
 * `del` is the id Set about to be removed. Returns the conditions with lineage repaired; the
 * caller still does the actual removal.
 */
export function promoteOnDelete(conds, del) {
  let out = conds;
  for (const dead of conds.filter((c) => del.has(c.id))) {
    const kids = out.filter((c) => c.variant_of === dead.id && !del.has(c.id));
    if (!kids.length) continue;
    const heir = kids[0];
    // dead row key → the heir's row that mirrors it, so siblings can be re-pointed
    const remap = new Map();
    for (const r of heir.buildup || []) if (r.origin_key) remap.set(r.origin_key, r.key);
    out = out.map((c) => {
      if (c.id === heir.id) {
        const next = {
          ...c,
          buildup: (c.buildup || []).map((r) => {
            const { origin_key, inherited, ...rest } = r;
            return rest;
          }),
        };
        delete next.variant_of;        // the heir is a root now
        delete next.buildup_dropped;   // its tombstones referenced the dead parent's keys
        return next;
      }
      if (c.variant_of !== dead.id) return c;
      return {
        ...c,
        variant_of: heir.id,
        buildup: (c.buildup || []).map((r) => (
          r.origin_key && remap.has(r.origin_key) ? { ...r, origin_key: remap.get(r.origin_key) } : r
        )),
        ...((c.buildup_dropped || []).length ? {
          buildup_dropped: c.buildup_dropped.map((k) => remap.get(k) || k),
        } : {}),
      };
    });
  }
  return out;
}

/**
 * Rail/panel order: each root followed by its twins, depth-first, roots keeping the array's
 * own order (which is canonical — the 1–9 hotkeys are positional and the payload serializes
 * it, so nothing here ever reorders `conditions` itself). Orphans — a variant_of pointing at
 * a condition that isn't there — render as roots rather than vanishing.
 */
export function familyView(conds = []) {
  const byId = new Map(conds.map((c) => [c.id, c]));
  const kids = new Map();
  for (const c of conds) {
    if (c.variant_of && byId.has(c.variant_of)) {
      if (!kids.has(c.variant_of)) kids.set(c.variant_of, []);
      kids.get(c.variant_of).push(c);
    }
  }
  const out = [];
  const walk = (c, depth) => {
    out.push({ cond: c, depth });
    for (const k of kids.get(c.id) || []) walk(k, depth + 1);
  };
  for (const c of conds) if (!(c.variant_of && byId.has(c.variant_of))) walk(c, 0);
  return out;
}

/**
 * Conditions grouped by family, for subtotal rows and for the bid sheet's joined tag column.
 * Family-less conditions are their own group of one, so a caller can treat every condition
 * uniformly. Group order follows first appearance in `conds`.
 */
export function familyGroups(conds = []) {
  const groups = new Map();
  for (const c of conds) {
    const key = c.family_id || `solo:${c.id}`;
    if (!groups.has(key)) groups.set(key, { family_id: c.family_id || null, base: baseTagOf(c.finish_tag), conds: [] });
    groups.get(key).conds.push(c);
  }
  return [...groups.values()];
}
