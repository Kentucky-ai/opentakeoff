// Symbol-sweep tag HINTS — pure, node-testable. A suggestion the estimator
// confirms, never a decision.
//
// The sweep engine itself is geometry only, on purpose: a tag that merely sits
// close is how an AHU got presented as a VAV (TakeoffCanvas sweepOnWorker).
// The owner's verdict on automatic naming/grouping is blunter still. So this
// module only ever PROPOSES a name, from the sheet's own text layer (the
// spans ensureTextSpans already banks for the sweep — no new reader), and it
// prefers saying nothing over a wrong guess:
//   - the text must be a short equipment/fixture code (SD-3, RG-1, EF-2, SD3A),
//   - it must sit within a tight radius of the placement (about one symbol
//     size beyond its edge), and
//   - exactly ONE distinct such code may be in that radius. Two competing
//     codes, or none, is "no clear tag" — the caller shows nothing.
// Everything here is advisory: the panel marks it "from drawing — edit if
// wrong", grouping is opt-in, and every group's name and target stay editable.
import { normRect } from "./sweepThumb.js";
import { normTag } from "./tags.js";
import { resolveTarget, countableConditions } from "./sweepCommitTarget.js";
import { commitRows } from "./sweepReview.js";
import { tx } from "../i18n/index.js";

/** Signed out there is no text read, so a split by tag cannot run: say why instead of offering a checkbox that finds "No clear
 *  tag" everywhere (one symbol often serves several types: S1-S4 diffusers). null when the split is available. */
export function splitByTagNote(locked) {
  return locked ? tx("Same symbol, several types: split by tag needs the Plan Indexer.") : null;
}

/** The "no clear tag" group key (no code in range, or more than one). */
export const NO_TAG = "";

// 1-4 letters, optional separator, 1-3 digits, optional trailing letter — or
// a numbers-only type tag: 1-2 digits, optional trailing letter (fixture
// types "3", "12", "3A" drawn beside the symbol; "3" and "3A" are two types).
// Deliberately narrow: room numbers (101), dimensions (12x12, 4'-0"), CFM
// values and sheet refs with dots (A1.01) are all out.
const TAG_RE = /^(?:[A-Z]{1,4}[-.]?[0-9]{1,3}[A-Z]?|[0-9]{1,2}[A-Z]?)$/;

/** A text token as a tag, or null. Brackets/punctuation around it (a
 * "(SD-3)" callout, a trailing comma) are tolerated; anything else isn't. */
export function asTag(token) {
  const t = String(token || "").trim().toUpperCase().replace(/^[([{<"']+|[)\]}>"',;:]+$/g, "");
  if (!t || t.length > 9 || !TAG_RE.test(t)) return null;
  if (/^[A-Z]{1,4}[.][0-9]/.test(t)) return null;   // A.1 reads as a grid/detail ref, not a tag
  return t;
}

/** Bucket text spans once per sheet so each placement's lookup touches a few
 * cells, not the whole text layer. Spans are {str, x0, y0, x1, y1} in the
 * same image px the sweep reports. */
export function indexSpans(spans, cell = 64) {
  const grid = new Map();
  const items = [];
  for (const sp of spans || []) {
    if (!sp || ![sp.x0, sp.y0, sp.x1, sp.y1].every(Number.isFinite)) continue;
    const tags = String(sp.str || "").split(/\s+/).map(asTag).filter(Boolean);
    if (!tags.length) continue;
    const it = { ...sp, tags };
    items.push(it);
    const k = items.length - 1;
    for (let gx = Math.floor(sp.x0 / cell); gx <= Math.floor(sp.x1 / cell); gx++)
      for (let gy = Math.floor(sp.y0 / cell); gy <= Math.floor(sp.y1 / cell); gy++) {
        const key = `${gx},${gy}`;
        if (!grid.has(key)) grid.set(key, []);
        grid.get(key).push(k);
      }
  }
  return { grid, items, cell };
}

/** The single tag near one placement, or null.
 * `at` is the placement centre, `seedRect` the seed's box (its size is the
 * symbol's size). Radius: half the symbol's larger side plus `reach` × that
 * side, measured to the nearest point of each text box. */
export function tagNear(index, at, seedRect, { reach = 1 } = {}) {
  const r = normRect(seedRect);
  if (!index || !r || !Array.isArray(at) || !at.every(Number.isFinite)) return null;
  const side = Math.max(r.w, r.h);
  const rad = side / 2 + reach * side;
  const { grid, items, cell } = index;
  const seen = new Set(), found = new Set();
  for (let gx = Math.floor((at[0] - rad) / cell); gx <= Math.floor((at[0] + rad) / cell); gx++)
    for (let gy = Math.floor((at[1] - rad) / cell); gy <= Math.floor((at[1] + rad) / cell); gy++) {
      for (const k of grid.get(`${gx},${gy}`) || []) {
        if (seen.has(k)) continue;
        seen.add(k);
        const it = items[k];
        const dx = Math.max(it.x0 - at[0], 0, at[0] - it.x1);
        const dy = Math.max(it.y0 - at[1], 0, at[1] - it.y1);
        if (Math.hypot(dx, dy) > rad) continue;
        for (const t of it.tags) found.add(normTag(t) + "\u0000" + t);
      }
    }
  // distinct by tag identity: "SD-3" twice is one tag; SD-3 beside SD-4 is none
  const byKey = new Map();
  for (const f of found) { const [k, t] = f.split("\u0000"); if (!byKey.has(k)) byKey.set(k, t); }
  return byKey.size === 1 ? [...byKey.values()][0] : null;
}

/** Stamp a fresh sweep with its hints: seedTagHint, and tagHint on every
 * match and question (null where there is no clear tag). Computed once when
 * the review opens; the rows keep their own fields untouched otherwise. */
export function annotateTagHints(sweep, spans) {
  if (!sweep) return sweep;
  const r = normRect(sweep.seedRect);
  if (!r || !spans?.length) return { ...sweep, seedTagHint: null };
  const index = indexSpans(spans, Math.max(32, Math.min(256, Math.max(r.w, r.h) * 2)));
  const hint = (at) => tagNear(index, at, sweep.seedRect);
  return {
    ...sweep,
    seedTagHint: hint(sweep.seed?.center),
    matches: sweep.matches.map((m) => ({ ...m, tagHint: hint(m.at) })),
    withheld: sweep.withheld.map((q) => ({ ...q, tagHint: hint(q.at) })),
  };
}

/** The panel's opening target from the seed's hint, used only when the
 * estimator hasn't picked one. An existing count condition whose tag IS the
 * hint (tag identity) is preselected; otherwise the active condition's
 * default stands; otherwise "New count…" prefilled with the hint, marked
 * `suggested` so the panel can say where the name came from. No hint, no
 * guess: the caller's default (possibly null) is returned untouched. */
export function hintedTarget(hint, conditions, fallback, packageId = "") {
  if (!hint) return fallback;
  const same = countableConditions(conditions, packageId).find((c) => normTag(c.finish_tag) === normTag(hint));
  if (same) return { kind: "existing", id: same.id, suggested: hint };
  if (fallback) return fallback;
  return { kind: "new", name: hint, suggested: hint };
}

/** Exactly what Commit writes (sweepReview.commitRows), one entry per
 * marker in batch order — seed first — each with the hint grouping reads. */
export function commitEntries(s) {
  const r = commitRows(s);
  return [
    ...(r.seed ? [{ row: null, seed: true, tagHint: s.seedTagHint || null }] : []),
    ...r.matches.map((m) => ({ row: m, seed: false, tagHint: m.tagHint || null })),
    ...r.accepted.map((m) => ({ row: m, seed: false, tagHint: m.tagHint || null })),
  ];
}

/** The rows Commit writes, grouped by their tag hint — {key, tag, rows}
 * with every row {row, seed}. Largest group first; the "no clear tag" group
 * always last. `rows` is the commit set (seed first, then matches, then
 * accepted questions), so grouping can never add or drop a marker. */
export function groupByTag(entries) {
  const groups = new Map();
  for (const e of entries) {
    const tag = e.tagHint || null;
    const key = tag ? normTag(tag) : NO_TAG;
    if (!groups.has(key)) groups.set(key, { key, tag, rows: [] });
    groups.get(key).rows.push(e);
  }
  const all = [...groups.values()];
  return [...all.filter((g) => g.key !== NO_TAG).sort((a, b) => b.rows.length - a.rows.length || a.key.localeCompare(b.key)),
    ...all.filter((g) => g.key === NO_TAG)];
}

/** A group's opening state: included; a tagged group targets the existing
 * count condition of that tag when one exists, else a new count named by the
 * hint (editable); the no-clear-tag group follows the main "Count as". */
export function defaultGroupState(group, conditions, packageId = "") {
  if (group.key === NO_TAG) return { include: true, target: null };
  return { include: true, target: hintedTarget(group.tag, conditions, null, packageId) };
}

/** Resolve a grouped commit, validation only (no minting):
 *   {ok: true, plan: [{group, resolved}]}   every included group resolves
 *   {ok: false, hint}                        the first group that doesn't
 * A group's null target means the main target. Nothing included is refused. */
export function planGroupedCommit(groups, groupState, mainTarget, conditions, packageId = "") {
  const plan = [];
  for (const g of groups) {
    const st = groupState?.[g.key] || defaultGroupState(g, conditions, packageId);
    if (!st.include || !g.rows.length) continue;
    const resolved = resolveTarget(st.target || mainTarget, conditions, packageId);
    const label = g.key === NO_TAG ? tx("No clear tag") : g.tag;
    if (!resolved.ok) return { ok: false, hint: `${label}: ${resolved.hint}` };
    plan.push({ group: g, resolved });
  }
  if (!plan.length) return { ok: false, hint: tx("Every group is unticked — tick one to commit.") };
  return { ok: true, plan };
}
