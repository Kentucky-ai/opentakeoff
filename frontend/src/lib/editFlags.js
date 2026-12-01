// Concurrent-edit review flags (backend collab/edit_flags.py): a stale edit to a number saved, and the flag says
// so with both values and both people — "Dana changed quantity 4,210 → 4,480 while you edited · yours, 4,500, was
// saved". Pure wording and ordering (scripts/test_edit_flags.mjs).
import { tx } from "../i18n/index.js";

const FIELD_WORDS = { qty: "quantity", quantity: "quantity", unit_cost: "unit cost", labor_rate: "labor rate", waste_pct: "waste",
  area_sf: "area", perimeter_lf: "length", verts_norm: "outline", points: "outline", units_per_px: "scale", price: "price",
  multiplier: "multiplier", height_ft: "height" };

export function fieldWord(field) {
  const leaf = String(field || "").split(".").pop();
  return FIELD_WORDS[leaf] || leaf.replace(/_pct$/, "").replace(/_/g, " ") || "value";
}

export function flagValue(value, field = "") {
  if (value === null || value === undefined || value === "") return "blank";
  if (Array.isArray(value)) return tx("a different outline");
  if (typeof value === "object") return tx("a different value");
  const n = Number(value);
  if (Number.isFinite(n) && String(value).trim() !== "") {
    const leaf = String(field).split(".").pop();
    if (leaf === "waste_pct" && Math.abs(n) <= 1) return `${(n * 100).toLocaleString("en-US", { maximumFractionDigits: 2 })}%`;
    if (/(cost|price|rate)$/.test(leaf)) return `$${n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    return n.toLocaleString("en-US", { maximumFractionDigits: 3 });
  }
  return String(value);
}

const first = (name) => String(name || "").trim().split(/\s+/)[0] || "A teammate";
// Geometry is a field, not a value shape: a condition's materials (buildup rows) are arrays too, and a waste edit on
// them is not "reshaped … check the outline".
const GEOMETRY = new Set(["verts_norm", "points"]);
const leafOf = (field) => String(field || "").split(".").pop();
const geometry = (flag) => GEOMETRY.has(leafOf(flag.field)) && (Array.isArray(flag.theirs) || Array.isArray(flag.yours));
const isRows = (flag) => leafOf(flag.field) === "buildup" && Array.isArray(flag.theirs) && Array.isArray(flag.yours);

// The one row field the two material lists disagree on ({ key, item, leaf }), or null when they differ in more ways.
export function rowsDiff(theirs = [], yours = []) {
  const byKey = (rows) => new Map((rows || []).map((r, i) => [r?.key ?? i, r || {}]));
  const a = byKey(theirs), b = byKey(yours);
  if (a.size !== b.size || [...a.keys()].some((k) => !b.has(k))) return null;
  const diffs = [];
  for (const [k, ra] of a) {
    const rb = b.get(k);
    for (const leaf of new Set([...Object.keys(ra), ...Object.keys(rb)])) {
      if (JSON.stringify(ra[leaf]) !== JSON.stringify(rb[leaf])) diffs.push({ key: k, item: ra.item || rb.item || "", leaf });
    }
  }
  return diffs.length === 1 ? diffs[0] : null;
}
const rowValue = (rows, key, leaf) => (rows || []).find((r, i) => (r?.key ?? i) === key)?.[leaf];

// { headline, detail, mine } — `mine`: this person made the stale edit (or theirs was the value overwritten).
export function flagText(flag, me = "") {
  // A count's points ARE its quantity: "Dana changed the count on EL-1 receptacles 12 → 14", never "reshaped".
  if (flag.measure_role === "count" && Array.isArray(flag.theirs) && Array.isArray(flag.yours)) {
    const n = (v) => (Array.isArray(v) ? v.length : v);
    return flagText({ ...flag, measure_role: "", field: "count", theirs: n(flag.theirs), yours: n(flag.yours), base_value: Array.isArray(flag.base_value) ? n(flag.base_value) : null }, me);
  }
  const target = flag.target_label || flag.target_id || "";
  if (isRows(flag)) {
    // materials: name the one row field that differs ("waste on LVT-1 (Synthetic finish) 14% → 30%"), else the materials
    const d = rowsDiff(flag.theirs, flag.yours);
    if (d) return flagText({ ...flag, field: `buildup.${d.leaf}`, target_label: d.item ? `${target} (${d.item})` : target,
      theirs: rowValue(flag.theirs, d.key, d.leaf), yours: rowValue(flag.yours, d.key, d.leaf),
      base_value: Array.isArray(flag.base_value) ? rowValue(flag.base_value, d.key, d.leaf) ?? null : null }, me);
    const yoursMine = flag.yours_by_id && flag.yours_by_id === me, theirsMine = flag.theirs_by_id && flag.theirs_by_id === me;
    const headline = yoursMine ? tx("{{first}} changed the materials on {{target}} while you edited them", { first: first(flag.theirs_by), target })
      : theirsMine ? tx("{{first}} saved the materials on {{target}} over your change", { first: first(flag.yours_by), target }) : tx("{{first}} and {{first2}} both edited the materials on {{target}}", { first: first(flag.yours_by), first2: first(flag.theirs_by), target });
    return { headline, detail: tx("The later edit ({{first}}'s) was saved. Check the materials.", { first: first(flag.yours_by) }), mine: !!(yoursMine || theirsMine) };
  }
  const field = fieldWord(flag.field);
  const yoursMine = flag.yours_by_id && flag.yours_by_id === me;
  const theirsMine = flag.theirs_by_id && flag.theirs_by_id === me;
  const before = flag.base_value !== null && flag.base_value !== undefined && !geometry(flag) ? `${flagValue(flag.base_value, flag.field)} → ` : "";
  const theirs = flagValue(flag.theirs, flag.field), yours = flagValue(flag.yours, flag.field);
  if (geometry(flag)) {
    const headline = yoursMine ? tx("{{first}} reshaped {{target}} while you edited it", { first: first(flag.theirs_by), target })
      : theirsMine ? tx("{{first}} edited {{target}} over your change", { first: first(flag.yours_by), target }) : tx("{{first}} and {{first2}} both edited {{target}}", { first: first(flag.yours_by), first2: first(flag.theirs_by), target });
    return { headline, detail: tx("The later edit ({{first}}'s) was saved. Check the outline.", { first: first(flag.yours_by) }), mine: !!(yoursMine || theirsMine) };
  }
  if (yoursMine) return { headline: tx("{{first}} changed {{field}} on {{target}} {{before}}{{theirs}} while you edited", { first: first(flag.theirs_by), field, target, before, theirs }),
    detail: tx("Yours, {{yours}}, was saved.", { yours }), mine: true };
  if (theirsMine) return { headline: tx("{{first}} saved {{field}} on {{target}} as {{yours}} over your {{theirs}}", { first: first(flag.yours_by), field, target, yours, theirs }),
    detail: tx("They were editing from {{v1}}.", { v1: before ? before.replace(/ → $/, "") : tx("an older value") }), mine: true };
  return { headline: tx("{{first}} saved {{field}} on {{target}} as {{yours}} while {{first2}} changed it {{before}}{{theirs}}", { first: first(flag.yours_by), field, target, yours, first2: first(flag.theirs_by), before, theirs }),
    detail: tx("Both changes are in the history."), mine: false };
}

// The tray's "keep the saved value" button: "Keep 4,500", "Keep 14" for a count, "Keep the saved outline" for geometry.
export function keepLabel(flag) {
  if (flag?.measure_role === "count" && Array.isArray(flag.yours)) return tx("Keep {{length}}", { length: flag.yours.length });
  if (flag && isRows(flag)) {
    const d = rowsDiff(flag.theirs, flag.yours);
    return d ? tx("Keep {{flagValue}}", { flagValue: flagValue(rowValue(flag.yours, d.key, d.leaf), d.leaf) }) : tx("Keep the saved materials");
  }
  if (Array.isArray(flag?.yours) || (flag?.yours && typeof flag.yours === "object")) return tx("Keep the saved outline");
  return tx("Keep {{flagValue}}", { flagValue: flagValue(flag?.yours, flag?.field) });
}

// Open flags, the ones involving this person first, newest first within each.
export function orderFlags(flags = [], me = "") {
  const open = (flags || []).filter((flag) => flag && flag.state === "open");
  const involves = (flag) => flag.yours_by_id === me || flag.theirs_by_id === me;
  return open.slice().sort((a, b) => (involves(b) - involves(a)) || String(b.created_at || "").localeCompare(String(a.created_at || "")));
}

// Fold live operations (kind edit_flag) into the list the page holds.
export function foldFlagOps(flags = [], ops = []) {
  const byId = new Map((flags || []).map((flag) => [flag.id, flag]));
  for (const op of ops || []) {
    if (op?.kind !== "edit_flag") continue;
    if (op.op === "delete") { byId.delete(op.id); continue; }
    const after = { ...(op.after || {}) }; delete after.__unset_fields;
    byId.set(op.id, { ...(op.op === "create" ? {} : byId.get(op.id) || {}), ...after, id: op.id });
  }
  return [...byId.values()];
}

// The estimate edit that puts the other value back, when the page knows how to make it (an add-on's number).
export function putBackEdit(flag) {
  if (!flag || geometry(flag) || flag.theirs === undefined) return null;
  if (flag.target_kind === "addon" && /^[a-z_]+$/.test(flag.field || "")) return { target: "addon_update", id: flag.target_id, fields: { [flag.field]: flag.theirs } };
  // a condition's own field (waste and materials rows, multiplier, height…) — the canvas puts it back in its condition
  // state, which syncs like any edit (TakeoffCanvas onPutBack); the project page does not show condition flags
  if (flag.target_kind === "condition" && /^[a-z_]+$/.test(flag.field || "")) return { target: "condition_update", id: flag.target_id, fields: { [flag.field]: flag.theirs } };
  // a hand-typed scope quantity (Estimate › Bid settings › Typed quantities): back through /scope-measure, which takes
  // the measure's own fields (e2e estimate-live: "Robin changed area on LVT-1 30 … Yours, 25" offered only Keep 25)
  const measure = /^(?:measure\.)?(area_sf|perimeter_lf|joint_lf)$/.exec(flag.field || "");
  if (flag.target_kind === "scope_item" && measure && typeof flag.theirs === "number") return { target: "scope_measure", id: flag.target_id, fields: { [measure[1]]: flag.theirs } };
  return null;
}

// What "Put back <name>'s …" names: the one differing material value ("30%"), else "materials", else the value.
export function putBackLabel(flag) {
  if (flag && isRows(flag)) {
    const d = rowsDiff(flag.theirs, flag.yours);
    return d ? flagValue(rowValue(flag.theirs, d.key, d.leaf), d.leaf) : "materials";
  }
  return flagValue(flag?.theirs, flag?.field);
}
