// "Fill from the scope" (BidTab.jsx): each live finish as the estimator's own proposals write it — tag, manufacturer /
// product and the rooms it goes in — the same words the server prints (proposal_export.scope_text). Before 2026-11-05 it
// added bare codes ("TL1", "UNASSIGNED FLOOR", "RB1 — base"); a takeoff's holding tag is never client scope.
const TAG_KINDS = {
  CPT: "carpet", CT: "ceramic tile", TL: "tile", T: "tile", PT: "porcelain tile", PTL: "porcelain tile", WT: "wall tile",
  QT: "quarry tile", LVT: "luxury vinyl tile", LVP: "luxury vinyl plank", VCT: "vinyl composition tile", SV: "sheet vinyl",
  RF: "resilient flooring", RES: "resilient flooring", RB: "resilient base", VB: "vinyl base", TB: "tile base",
  WB: "wall base", TR: "transition", RT: "rubber tile", RS: "rubber sheet", WD: "wood flooring", EP: "epoxy flooring",
  SC: "sealed concrete",
};
const MAX_ROOMS = 10;

export const tagKey = (tag) => String(tag || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
export const isUnassigned = (tag) => tagKey(tag).startsWith("UNASSIGNED");
const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();

function words(list) {
  if (list.length <= 1) return list[0] || "";
  return `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
}

function scheduleProduct(row) {
  if (!row) return "";
  const parts = [];
  for (const f of ["manufacturer", "product", "color", "size"]) {
    const t = clean(row[f]);
    if (t && !parts.join(" ").toLowerCase().includes(t.toLowerCase())) parts.push(t);
  }
  return parts.join(" ") || clean(row.description);
}

/** The scope line for one scope item of `model`, or "" for one that is excluded, untagged or UNASSIGNED. */
export function scopeText(item, model) {
  const tag = clean(item?.finish_tag);
  if (!tag || item.excluded || isUnassigned(tag)) return "";
  const key = tagKey(tag);
  const row = (model?.finish_schedule || []).find((r) => tagKey(r.tag) === key);
  const prod = item.product_ref && (model?.products || []).find((p) => p.id === item.product_ref);
  let product = prod ? clean(`${prod.manufacturer || ""} ${prod.name || ""}`) : "";
  if (!product || tagKey(product) === key) product = scheduleProduct(row);
  let kind = item.trade || (item.flooring_type && !["unknown", "other"].includes(item.flooring_type) ? item.flooring_type.replace(/_/g, " ") : "");
  if (!kind) {
    kind = clean(row?.type).replace(/-/g, " ");
    if (!kind) { const m = key.match(/^([A-Z]+)\d/); kind = (m && TAG_KINDS[m[1]]) || ""; }
    if (["other", "unknown"].includes(kind)) kind = "";
  }
  const rooms = [];
  for (const b of item.measure_by || []) {
    const r = clean(b.room);
    if (r && r.toLowerCase() !== "unassigned" && !rooms.includes(r)) rooms.push(r);
  }
  if (!rooms.length) {
    for (const id of item.room_ids || []) {
      const r = (model?.rooms || []).find((x) => x.id === id);
      const label = r ? clean(`${r.name || ""} ${r.number || ""}`) : "";
      if (label && !rooms.includes(label)) rooms.push(label);
    }
  }
  const shown = rooms.slice(0, MAX_ROOMS);
  const areas = rooms.length ? words(rooms.length > MAX_ROOMS ? [...shown, `${rooms.length - MAX_ROOMS} more`] : shown) : clean(row?.location);
  let what = product || kind;
  if (product && kind && !product.toLowerCase().includes(kind.toLowerCase())) what = `${product} ${kind}`;
  const head = [tag, what].filter(Boolean).join(" ");
  return areas ? `${head}: ${areas}` : head;
}

/** {lines, unassigned}: the scope lines to add, and how many UNASSIGNED conditions were left out (they block the client copy). */
export function scopeLines(model) {
  const items = (model?.scope_items || []).filter((s) => !s.excluded && clean(s.finish_tag));
  return {
    lines: items.map((s) => scopeText(s, model)).filter(Boolean),
    unassigned: items.filter((s) => isUnassigned(s.finish_tag)).length,
  };
}
