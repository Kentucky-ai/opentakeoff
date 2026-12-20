// Condition twins — the inheritance contract.
//
// The rule under test: a twin's build-up row FOLLOWS its parent until the estimator touches
// it, and never again after. Getting it wrong in either direction is a silently wrong bid —
//   too greedy → a parent edit overwrites the 2nd floor's own sealer and glue
//   too shy    → fixing a waste factor on the family reaches only one floor
import assert from "node:assert/strict";
import {
  baseTagOf, variantTag, uniqueTag, localCount, isTwin, mintTwin,
  propagateRowPatch, propagateRowAdd, propagateRowRemove,
  markRowLocal, dropRowLocal, followFamily, splitFromFamily, promoteOnDelete,
  rebaseChildren, familyView, familyGroups,
} from "../frontend/src/lib/variants.js";

let seq = 0;
const mint = (p) => `${p}-${String(++seq).padStart(2, "0")}`;
const reset = () => { seq = 0; };
let n = 0;
const t = (name, fn) => { reset(); fn(); n++; };

// a parent shaped like the real thing: a finish row plus the supporting materials
const parent = () => ({
  id: "cnd-p", finish_tag: "Sheet Vinyl", color: "#2f6f4f", fill: "#2f6f4f", hatch: "solid",
  flooring_type: "sheet_vinyl", substrate: "concrete", multiplier: 1,
  buildup: [
    { key: "bld-a", item: "6' roll goods", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0.08 },
    { key: "bld-b", item: "skim/patch", role: "prep", unit: "bag", basis: "area_sf", waste_pct: 0 },
    { key: "bld-c", item: "epoxy MVB", role: "moisture_barrier", unit: "gal", basis: "area_sf", waste_pct: 0.05 },
    { key: "bld-d", item: "sheet-vinyl adhesive", role: "adhesive", unit: "gal", basis: "area_sf", waste_pct: 0 },
  ],
});
const twinOf = (p, label = "2nd Floor") =>
  mintTwin(p, { label, mintId: mint, mintKey: mint, nextHatch: "diag" });
const rowFor = (c, originKey) => (c.buildup || []).find((r) => r.origin_key === originKey);
const byId = (cs, id) => cs.find((c) => c.id === id);

// --- naming ----------------------------------------------------------------------

t("a variant label composes onto the base tag, and twinning a twin does not stack suffixes", () => {
  assert.equal(variantTag("Sheet Vinyl", "2nd Floor"), "Sheet Vinyl — 2nd Floor");
  assert.equal(baseTagOf("Sheet Vinyl — 2nd Floor"), "Sheet Vinyl");
  assert.equal(variantTag("Sheet Vinyl — 2nd Floor", "3rd Floor"), "Sheet Vinyl — 3rd Floor");
  assert.equal(variantTag("Sheet Vinyl", "  "), "Sheet Vinyl");   // blank label = the base
});

t("uniqueTag walks the (2), (3) series against normalized tags", () => {
  const norm = (s) => String(s ?? "").trim().toLowerCase();
  const taken = new Set(["sheet vinyl — 2nd floor", "sheet vinyl — 2nd floor (2)"].map(norm));
  assert.equal(uniqueTag("Sheet Vinyl — 2nd Floor", taken, norm), "Sheet Vinyl — 2nd Floor (3)");
  assert.equal(uniqueTag("LVT-1", taken, norm), "LVT-1");
});

// --- mint ------------------------------------------------------------------------

t("the twin copies the build-up with FRESH keys, every row inherited and origin-linked", () => {
  const p = parent();
  const { twin, parentPatch } = twinOf(p);
  assert.equal(twin.finish_tag, "Sheet Vinyl — 2nd Floor");
  assert.equal(twin.variant_of, "cnd-p");
  assert.equal(twin.variant_label, "2nd Floor");
  assert.equal(parentPatch.family_id, twin.family_id);      // the parent joins the family it just started
  assert.equal(twin.buildup.length, 4);
  assert.ok(twin.buildup.every((r) => r.inherited === true));
  assert.deepEqual(twin.buildup.map((r) => r.origin_key), ["bld-a", "bld-b", "bld-c", "bld-d"]);
  assert.equal(new Set(twin.buildup.map((r) => r.key)).size, 4);
  assert.ok(twin.buildup.every((r) => !p.buildup.some((x) => x.key === r.key)), "keys must be fresh");
  // the spec travels; the geometry, the trail and the appearance-by-position do not
  assert.equal(twin.flooring_type, "sheet_vinyl");
  assert.equal(twin.substrate, "concrete");
  assert.equal(twin.color, p.color, "a twin keeps the family colour");
  assert.equal(twin.hatch, "diag", "and reads distinctly by hatch");
  assert.equal(twin.edits, undefined);
});

t("a second twin joins the SAME family and does not restart it", () => {
  const p = { ...parent(), family_id: "fam-01" };
  const { twin, parentPatch } = twinOf(p, "3rd Floor");
  assert.equal(twin.family_id, "fam-01");
  assert.equal(parentPatch, null);
});

t("material_groups are remapped onto the twin's new row keys", () => {
  const p = { ...parent(), material_groups: [{ id: "smg-1", name: "Adhesive", select: "one", item_ids: ["bld-c", "bld-d"], selected: "bld-d" }] };
  const { twin } = twinOf(p);
  const g = twin.material_groups[0];
  assert.notEqual(g.id, "smg-1");
  assert.deepEqual(g.item_ids, [rowFor(twin, "bld-c").key, rowFor(twin, "bld-d").key]);
  assert.equal(g.selected, rowFor(twin, "bld-d").key);
});

// --- the override contract -------------------------------------------------------

t("a parent edit reaches an untouched row and skips one the twin took over", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  // the estimator takes over the twin's adhesive (the gypcrete-deck product)
  const adh = rowFor(cs[1], "bld-d");
  cs = cs.map((c) => c.id === cs[1].id ? markRowLocal({ ...c, buildup: c.buildup.map((r) => r.key === adh.key ? { ...r, item: "gyp-deck adhesive" } : r) }, adh.key) : c);
  // now bump the family's finish waste 8% → 10%
  cs = cs.map((c) => c.id === "cnd-p" ? { ...c, buildup: c.buildup.map((r) => r.key === "bld-a" ? { ...r, waste_pct: 0.10 } : r) } : c);
  cs = propagateRowPatch(cs, "cnd-p", "bld-a", { waste_pct: 0.10 });
  const twin = cs[1];
  assert.equal(rowFor(twin, "bld-a").waste_pct, 0.10, "the untouched finish row followed");
  assert.equal(rowFor(twin, "bld-d").item, "gyp-deck adhesive", "the local adhesive held");
  assert.equal(rowFor(twin, "bld-d").inherited, false);
  // and a later parent edit to the row it took over changes nothing
  cs = propagateRowPatch(cs, "cnd-p", "bld-d", { item: "something else" });
  assert.equal(rowFor(cs[1], "bld-d").item, "gyp-deck adhesive");
});

t("propagation never rewrites the link fields", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  const before = rowFor(cs[1], "bld-a");
  cs = propagateRowPatch(cs, "cnd-p", "bld-a", { key: "hijack", origin_key: "hijack", inherited: false, waste_pct: 0.2 });
  const after = rowFor(cs[1], "bld-a");
  assert.equal(after.key, before.key);
  assert.equal(after.origin_key, "bld-a");
  assert.equal(after.inherited, true);
  assert.equal(after.waste_pct, 0.2);
});

t("a row added to the family lands on every twin", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  const row = { key: "bld-new", item: "deck primer", role: "primer", unit: "gal", basis: "area_sf", waste_pct: 0 };
  cs = cs.map((c) => c.id === "cnd-p" ? { ...c, buildup: [...c.buildup, row] } : c);
  cs = propagateRowAdd(cs, "cnd-p", row, mint);
  const got = rowFor(cs[1], "bld-new");
  assert.equal(got.item, "deck primer");
  assert.equal(got.inherited, true);
  assert.notEqual(got.key, "bld-new");
});

t("a tombstoned row stays gone — a parent re-add cannot resurrect it", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  const mvb = rowFor(cs[1], "bld-c");
  cs = cs.map((c) => c.id === cs[1].id ? dropRowLocal(c, mvb.key) : c);
  assert.deepEqual(cs[1].buildup_dropped, ["bld-c"]);
  assert.equal(localCount(cs[1]), 1, "a tombstone counts as local");
  // the parent edits, then re-adds, that row
  cs = propagateRowPatch(cs, "cnd-p", "bld-c", { waste_pct: 0.99 });
  assert.equal(rowFor(cs[1], "bld-c"), undefined);
  const re = { key: "bld-c", item: "epoxy MVB", role: "moisture_barrier", unit: "gal", basis: "area_sf", waste_pct: 0.05 };
  cs = propagateRowAdd(cs, "cnd-p", re, mint);
  assert.equal(rowFor(cs[1], "bld-c"), undefined, "the estimator said no once");
});

t("follow family restores an overridden row AND a tombstoned one", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  const adh = rowFor(cs[1], "bld-d");
  cs = cs.map((c) => c.id === cs[1].id ? markRowLocal({ ...c, buildup: c.buildup.map((r) => r.key === adh.key ? { ...r, item: "gyp-deck adhesive" } : r) }, adh.key) : c);
  cs = followFamily(cs, cs[1].id, "bld-d", mint);
  assert.equal(rowFor(cs[1], "bld-d").item, "sheet-vinyl adhesive");
  assert.equal(rowFor(cs[1], "bld-d").inherited, true);
  // now tombstone one and take it back
  const mvb = rowFor(cs[1], "bld-c");
  cs = cs.map((c) => c.id === cs[1].id ? dropRowLocal(c, mvb.key) : c);
  cs = followFamily(cs, cs[1].id, "bld-c", mint);
  assert.equal(rowFor(cs[1], "bld-c").item, "epoxy MVB");
  assert.equal(cs[1].buildup_dropped, undefined);
  assert.equal(localCount(cs[1]), 0, "back to fully following the family");
});

t("a parent row delete clears inherited copies but never a twin's own spec", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  const adh = rowFor(cs[1], "bld-d");
  cs = cs.map((c) => c.id === cs[1].id ? markRowLocal({ ...c, buildup: c.buildup.map((r) => r.key === adh.key ? { ...r, item: "gyp-deck adhesive" } : r) }, adh.key) : c);
  cs = propagateRowRemove(cs, "cnd-p", "bld-b");     // an inherited row
  assert.equal(rowFor(cs[1], "bld-b"), undefined);
  cs = propagateRowRemove(cs, "cnd-p", "bld-d");     // one the twin owns
  const kept = (cs[1].buildup || []).find((r) => r.item === "gyp-deck adhesive");
  assert.ok(kept, "the local adhesive survives its parent");
  assert.equal(kept.origin_key, undefined, "and is cut loose, not left dangling");
});

// --- split, delete, chains -------------------------------------------------------

t("split freezes every inherited row at its current values and stops the flow", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  cs = cs.map((c) => c.id === "cnd-p" ? { ...c, buildup: c.buildup.map((r) => r.key === "bld-a" ? { ...r, waste_pct: 0.10 } : r) } : c);
  cs = propagateRowPatch(cs, "cnd-p", "bld-a", { waste_pct: 0.10 });
  const famBefore = cs[1].family_id;
  cs = splitFromFamily(cs, cs[1].id);
  const twin = cs[1];
  assert.equal(twin.variant_of, undefined);
  assert.equal(twin.family_id, famBefore, "still groups and subtotals with its siblings");
  assert.equal(twin.buildup.length, 4);
  assert.equal(twin.buildup.find((r) => r.item === "6' roll goods").waste_pct, 0.10, "frozen at the current value");
  assert.ok(twin.buildup.every((r) => r.inherited === undefined && r.origin_key === undefined));
  assert.equal(isTwin(twin), false);
  // further parent edits do not reach it
  cs = propagateRowPatch(cs, "cnd-p", "bld-a", { waste_pct: 0.5 });
  assert.equal(cs[1].buildup.find((r) => r.item === "6' roll goods").waste_pct, 0.10);
});

t("inheritance runs down a chain: parent → twin → twin of the twin", () => {
  const p = parent();
  const a = twinOf(p, "2nd Floor").twin;
  const b = mintTwin(a, { label: "3rd Floor", mintId: mint, mintKey: mint }).twin;
  let cs = [p, a, b];
  cs = propagateRowPatch(cs, "cnd-p", "bld-a", { waste_pct: 0.12 });
  assert.equal(rowFor(byId(cs, a.id), "bld-a").waste_pct, 0.12);
  const mid = rowFor(byId(cs, a.id), "bld-a");
  assert.equal(byId(cs, b.id).buildup.find((r) => r.origin_key === mid.key).waste_pct, 0.12,
    "the grandchild followed through its own parent's row key");
  assert.equal(baseTagOf(b.finish_tag), "Sheet Vinyl");
  assert.equal(b.finish_tag, "Sheet Vinyl — 3rd Floor");
});

t("deleting a parent promotes the eldest twin and re-points its siblings", () => {
  const p = parent();
  const a = twinOf(p, "2nd Floor").twin;
  const b = mintTwin({ ...p, family_id: a.family_id }, { label: "3rd Floor", mintId: mint, mintKey: mint }).twin;
  let cs = promoteOnDelete([p, a, b], new Set(["cnd-p"]));
  cs = cs.filter((c) => c.id !== "cnd-p");
  const heir = byId(cs, a.id), sib = byId(cs, b.id);
  assert.equal(heir.variant_of, undefined, "the heir is a root now");
  assert.ok(heir.buildup.every((r) => r.origin_key === undefined && r.inherited === undefined));
  assert.equal(heir.buildup.length, 4, "with every row materialized");
  assert.equal(sib.variant_of, heir.id, "the sibling follows the heir");
  // and the re-pointed sibling still inherits correctly through its new parent
  const heirFinish = heir.buildup.find((r) => r.item === "6' roll goods");
  assert.equal(sib.buildup.find((r) => r.origin_key === heirFinish.key)?.item, "6' roll goods");
  cs = propagateRowPatch(cs, heir.id, heirFinish.key, { waste_pct: 0.15 });
  assert.equal(byId(cs, sib.id).buildup.find((r) => r.origin_key === heirFinish.key).waste_pct, 0.15);
});

t("deleting a parent and its only twin together leaves nothing to repair", () => {
  const p = parent();
  const a = twinOf(p).twin;
  const cs = promoteOnDelete([p, a], new Set(["cnd-p", a.id]));
  assert.equal(cs.length, 2);
  assert.equal(byId(cs, a.id).variant_of, "cnd-p", "untouched — the caller removes both");
});

t("a wholesale populate on the parent re-bases its twins and spares their local rows", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  // the twin takes over the adhesive, and throws away the moisture barrier
  const adh = rowFor(cs[1], "bld-d"), mvb = rowFor(cs[1], "bld-c");
  cs = cs.map((c) => c.id === cs[1].id ? markRowLocal({ ...c, buildup: c.buildup.map((r) => r.key === adh.key ? { ...r, item: "gyp-deck adhesive" } : r) }, adh.key) : c);
  cs = cs.map((c) => c.id === cs[1].id ? dropRowLocal(c, mvb.key) : c);
  // Populate typical replaces the PARENT's rows wholesale — every key is new
  cs = cs.map((c) => c.id !== "cnd-p" ? c : { ...c, buildup: [
    { key: "bld-n1", item: "6' roll goods", role: "finish", unit: "sf", basis: "area_sf", waste_pct: 0.10 },
    { key: "bld-n2", item: "deck primer", role: "primer", unit: "gal", basis: "area_sf", waste_pct: 0 },
  ] });
  cs = rebaseChildren(cs, "cnd-p", mint);
  const twin = cs[1];
  assert.ok(twin.buildup.find((r) => r.item === "gyp-deck adhesive"), "the local adhesive survives a re-base");
  assert.equal(rowFor(twin, "bld-a"), undefined, "orphaned inherited rows are dropped");
  assert.equal(rowFor(twin, "bld-n1").waste_pct, 0.10, "and the new family rows arrive");
  assert.equal(rowFor(twin, "bld-n2").item, "deck primer");
  // a re-base still honours the tombstone if the parent re-seeds that same row key
  cs = cs.map((c) => c.id !== "cnd-p" ? c : { ...c, buildup: [...c.buildup, { key: "bld-c", item: "epoxy MVB", role: "moisture_barrier" }] });
  cs = rebaseChildren(cs, "cnd-p", mint);
  assert.equal(rowFor(cs[1], "bld-c"), undefined);
});

// --- a lost link must never mean a second copy (2026-09-23) -------------------------

t("a re-base finds a twin's row by IDENTITY when its origin_key is gone, re-links it, and mints no copy", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  // the twin's copies lose their links (a split, a stale save, an agent add straight onto the twin)
  cs = cs.map((c) => c.id !== cs[1].id ? c : { ...c, buildup: c.buildup.map(({ origin_key, inherited, ...r }) => ({ ...r, inherited: false })) });   // eslint-disable-line no-unused-vars
  const nBefore = cs[1].buildup.length;
  cs = rebaseChildren(cs, "cnd-p", mint);
  const twin = cs[1];
  assert.equal(twin.buildup.length, nBefore, "no row was duplicated");
  assert.equal(twin.buildup.filter((r) => r.role === "adhesive").length, 1);
  assert.equal(rowFor(twin, "bld-d").inherited, false, "re-linked, still the twin's own");
  assert.ok(rowFor(twin, "bld-a") && rowFor(twin, "bld-b") && rowFor(twin, "bld-c"), "every row re-linked by identity");
});

t("propagateRowAdd does not add a row the twin already owns by identity", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  // the twin was given its own primer directly (no link); then the parent gains the same primer
  cs = cs.map((c) => c.id !== cs[1].id ? c : { ...c, buildup: [...c.buildup, { key: "bld-t1", item: "Deck Primer", role: "primer", unit: "gal", inherited: false }] });
  const prow = { key: "bld-p9", item: "deck primer", role: "primer", unit: "gal", basis: "area_sf", waste_pct: 0 };
  cs = cs.map((c) => c.id !== "cnd-p" ? c : { ...c, buildup: [...c.buildup, prow] });
  cs = propagateRowAdd(cs, "cnd-p", prow, mint);
  const primers = cs[1].buildup.filter((r) => r.role === "primer");
  assert.equal(primers.length, 1, "one primer, not two");
  assert.equal(primers[0].key, "bld-t1");
  assert.equal(primers[0].origin_key, "bld-p9", "and it now follows the parent's row by link");
  assert.equal(primers[0].inherited, false, "without surrendering the twin's own values");
});

t("identity matching still adds a genuinely new row and honours tombstones", () => {
  const p = parent();
  let cs = [p, twinOf(p).twin];
  const mvb = rowFor(cs[1], "bld-c");
  cs = cs.map((c) => c.id === cs[1].id ? dropRowLocal(c, mvb.key) : c);
  const nrow = { key: "bld-n", item: "seam sealer", role: "sundry", unit: "tube" };
  cs = cs.map((c) => c.id !== "cnd-p" ? c : { ...c, buildup: [...c.buildup, nrow] });
  cs = rebaseChildren(cs, "cnd-p", mint);
  assert.ok(rowFor(cs[1], "bld-n"), "a new family row still arrives");
  assert.equal(rowFor(cs[1], "bld-c"), undefined, "the tombstoned row stays gone");
});

// --- the agent's pencil must not ride inheritance --------------------------------

t("an unreviewed proposed ADD on the parent never reaches a twin", () => {
  const p = parent();
  const pencil = { key: "bld-pen", item: "proposed leveler", role: "self_leveler",
    origin: { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false, op: "add" } };
  const withPencil = { ...p, buildup: [...p.buildup, pencil] };
  // minting a twin while a pencil is pending
  const { twin } = twinOf(withPencil);
  assert.equal(twin.buildup.length, 4, "the pencilled row is not real yet");
  assert.equal(rowFor(twin, "bld-pen"), undefined);
  // and neither propagation nor a re-base smuggles it in
  let cs = propagateRowAdd([withPencil, twin], "cnd-p", pencil, mint);
  assert.equal(rowFor(cs[1], "bld-pen"), undefined);
  cs = rebaseChildren(cs, "cnd-p", mint);
  assert.equal(rowFor(cs[1], "bld-pen"), undefined);
});

t("a row carrying a pending remove/patch travels, but its proposal does not", () => {
  const p = parent();
  const marked = { ...p, buildup: p.buildup.map((r) => r.key === "bld-c"
    ? { ...r, origin: { method: "mcp_agent_v1", actor: "agent:mcp", reviewed: false, op: "remove" } } : r) };
  const { twin } = twinOf(marked);
  const row = rowFor(twin, "bld-c");
  assert.equal(row.item, "epoxy MVB", "the live row is real — it travels");
  assert.equal(row.origin, undefined, "the review decision stays on the parent's row");
  // a later parent patch must not carry origin across either
  const cs = propagateRowPatch([marked, twin], "cnd-p", "bld-c", marked.buildup.find((r) => r.key === "bld-c"));
  assert.equal(rowFor(cs[1], "bld-c").origin, undefined);
});

// --- views -----------------------------------------------------------------------

t("familyView nests twins under their parent and keeps root order", () => {
  const p = parent();
  const a = twinOf(p, "2nd Floor").twin;
  const other = { id: "cnd-x", finish_tag: "LVT-1", buildup: [] };
  const view = familyView([p, other, a]);
  assert.deepEqual(view.map((v) => [v.cond.id, v.depth]), [["cnd-p", 0], [a.id, 1], ["cnd-x", 0]]);
});

t("familyView renders an orphaned twin as a root instead of dropping it", () => {
  const orphan = { id: "cnd-o", finish_tag: "SV — 2nd", variant_of: "cnd-gone", buildup: [] };
  assert.deepEqual(familyView([orphan]).map((v) => [v.cond.id, v.depth]), [["cnd-o", 0]]);
});

t("familyGroups buckets a family together and gives a lone condition its own group", () => {
  const p = { ...parent(), family_id: "fam-01" };
  const a = twinOf(p, "2nd Floor").twin;
  const solo = { id: "cnd-x", finish_tag: "LVT-1", buildup: [] };
  const gs = familyGroups([p, a, solo]);
  assert.equal(gs.length, 2);
  assert.equal(gs[0].base, "Sheet Vinyl");
  assert.deepEqual(gs[0].conds.map((c) => c.finish_tag), ["Sheet Vinyl", "Sheet Vinyl — 2nd Floor"]);
  assert.equal(gs[1].family_id, null);
  assert.deepEqual(gs[1].conds.map((c) => c.id), ["cnd-x"]);
});

t("a cycle in a hand-edited payload cannot hang propagation", () => {
  const a = { id: "c1", finish_tag: "A", variant_of: "c2", buildup: [{ key: "k1", origin_key: "k2", inherited: true, item: "x" }] };
  const b = { id: "c2", finish_tag: "B", variant_of: "c1", buildup: [{ key: "k2", origin_key: "k1", inherited: true, item: "x" }] };
  const cs = propagateRowPatch([a, b], "c1", "k1", { item: "y" });
  assert.equal(cs.length, 2);
});

t("a twin has sent nothing: the parent's send stamp never travels with it", () => {
  // coordinator's check of 87dbe7050: a copy carrying its parent's committed_fp read as sent, so a floor drawn and
  // never sent could hide behind the parent's quantity on the readiness check
  const p = { ...parent(), committed_fp: "fp-parent", committed_at: "2026-12-16T10:00:00Z" };
  const { twin } = twinOf(p);
  assert.equal(twin.committed_fp, undefined);
  assert.equal(twin.committed_at, undefined);
  assert.equal(p.committed_fp, "fp-parent", "the parent keeps its own");
});

console.log(`variants: ${n} tests passed`);
