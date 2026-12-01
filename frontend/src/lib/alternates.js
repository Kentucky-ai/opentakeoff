// Bid alternates on the client — the ONE place the Estimate tab and the canvas turn an
// item's membership into a picker value and back. The rule itself lives server-side
// (backend/modules/estimator_guide/alternates.py); this mirrors its vocabulary exactly:
//
//   alternate = "<id>"              the item exists ONLY in that alternate (out of the base)
//   deduct_alternates = ["<id>"…]   a BASE item those alternates take out
//
// One <select> covers both: "" = base bid, "add:<id>" = only in <id>, "ded:<id>" = base,
// <id> deducts it. An item deducted by SEVERAL alternates (the spec LVP both VE
// alternates replace) reads as "ded:<id>+<id>" — shown as its own option so the picker
// never silently drops one of them. Pure: no React, scripts/test_alternates.mjs.
import { tx } from "../i18n/index.js";

const ids = (v) => {
  if (!v) return [];
  if (typeof v === "string") return v.split(",").map((x) => x.trim()).filter(Boolean);
  return v.map((x) => String(x || "").trim()).filter(Boolean);
};

/** The picker value for an item's membership. */
export function altValue(item) {
  const alt = String(item?.alternate || "").trim();
  if (alt) return `add:${alt}`;
  const ded = ids(item?.deduct_alternates);
  return ded.length ? `ded:${ded.join("+")}` : "";
}

/** The membership patch for a picker value — both fields always written, so switching
 *  from "only in ALT 1" to "base" clears the old one instead of leaving it behind. */
export function altPatch(value) {
  const v = String(value || "");
  if (v.startsWith("add:")) return { alternate: v.slice(4), deduct_alternates: [] };
  if (v.startsWith("ded:")) return { alternate: "", deduct_alternates: ids(v.slice(4).split("+")) };
  return { alternate: "", deduct_alternates: [] };
}

const labelOf = (alternates, id) => (alternates || []).find((a) => a.id === id)?.label || id;

/** [{value, label}] for the picker: base, then per alternate "only in" and "deducts",
 *  plus the item's own current value when it is one the list can't otherwise show
 *  (several deducts, or an alternate that has since been deleted). */
export function altOptions(alternates, current = "") {
  const out = [{ value: "", label: tx("Base bid") }];
  for (const a of alternates || []) {
    out.push({ value: `add:${a.id}`, label: tx("Only in {{v1}}", { v1: a.label || a.id }) });
    out.push({ value: `ded:${a.id}`, label: tx("Base · {{v1}} deducts it", { v1: a.label || a.id }) });
  }
  if (current && !out.some((o) => o.value === current)) {
    out.push({ value: current, label: altDescribe(alternates, current) });
  }
  return out;
}

/** Plain-words reading of a picker value ("Only in ALT 1", "Base · ALT 1 + ALT 2 deduct it"). */
export function altDescribe(alternates, value) {
  const v = String(value || "");
  if (v.startsWith("add:")) return tx("Only in {{labelOf}}", { labelOf: labelOf(alternates, v.slice(4)) });
  if (v.startsWith("ded:")) {
    const names = v.slice(4).split("+").filter(Boolean).map((x) => labelOf(alternates, x));
    return tx("Base · {{names2}} deduct{{v1}} it", { names2: names.join(" + "), v1: names.length === 1 ? "s" : "" });
  }
  return tx("Base bid");
}

/** A compact badge for rows/conditions that belong to an alternate ("ALT 1" / "−ALT 2"),
 *  or "" for a base item. */
export function altBadge(alternates, item) {
  const v = altValue(item);
  if (!v) return "";
  if (v.startsWith("add:")) return `+${labelOf(alternates, v.slice(4))}`;
  return v.slice(4).split("+").map((x) => `−${labelOf(alternates, x)}`).join(" ");
}

/** "ALT 1" → "alt-1": the same slug the server mints (alternates.mint_alternate_id), so a
 *  client can predict the id a label will get. The SERVER mints; this is display only. */
export function altSlug(label) {
  const slug = String(label || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "alt";
  return slug.startsWith("alt") ? slug : `alt-${slug}`;
}

/** Signed money for an alternate amount the way the GC form reads it. */
export function altAmount(total) {
  const n = Number(total) || 0;
  const abs = Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return n < 0 ? tx("DEDUCT (${{abs}})", { abs }) : tx("ADD ${{abs}}", { abs });
}
