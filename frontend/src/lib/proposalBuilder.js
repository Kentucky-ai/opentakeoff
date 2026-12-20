// The proposal's section builder (UI rewrite 2026-10-30, audit #74): a proposal template is a list of sections with
// on/off toggles and a price detail level, instead of raw template code. The server renders it
// (backend/proposal_export.py builder_body — same keys, same order; scripts/test_proposal_builder.mjs pins that);
// the raw code editor stays reachable as "Advanced".
//
//   layout = { mode: "builder" | "advanced", detail: "itemized" | "itemized_units" | "summary" | "lump_sum", sections: { key: bool } }
//
// "itemized" prints each line's quantity and amount; "itemized_units" adds unit prices rounded to the cent, the cents
// that rounding moves shown on one "Rounding of unit prices" line per section (the bid total never changes).
import { tx } from "../i18n/index.js";

export const PROPOSAL_SECTIONS = Object.freeze([
  { key: "project_info", label: tx("Project information") },
  { key: "scope", label: tx("Scope of work") },
  { key: "warranty", label: tx("Warranty") },
  { key: "price", label: tx("Bid price"), fixed: true },
  { key: "alternates", label: tx("Alternates") },
  { key: "addenda", label: tx("Addenda acknowledged") },
  { key: "inclusions", label: tx("Inclusions") },
  { key: "exclusions", label: tx("Exclusions") },
  { key: "qualifications", label: tx("Qualifications (RFI assumptions)") },
  { key: "quantities", label: tx("Materials & quantities") },
  { key: "terms", label: tx("Terms and conditions") },
  { key: "signature", label: tx("Acceptance and signature") },
]);

export const DETAIL_LEVELS = Object.freeze({
  itemized: tx("Itemized — each line's quantity and amount, by labor, materials and equipment"),
  itemized_units: tx("Itemized with unit prices — unit prices to the cent, their rounding on its own line"),
  summary: tx("Summary — cost breakdown and quantities, no line items"),
  lump_sum: tx("Lump sum — the bid amount only"),
});

export function defaultLayout() {
  return { mode: "builder", detail: "itemized", sections: Object.fromEntries(PROPOSAL_SECTIONS.map((s) => [s.key, true])) };
}

/** A template's layout as the builder shows it; null when the template is raw code (advanced). */
export function layoutOf(template) {
  const lay = template?.layout;
  if (!lay) return template?.body ? null : defaultLayout();
  if (lay.mode === "advanced") return null;
  const base = defaultLayout();
  return { ...base, detail: DETAIL_LEVELS[lay.detail] ? lay.detail : base.detail,
    sections: { ...base.sections, ...Object.fromEntries(Object.entries(lay.sections || {}).filter(([k]) => k in base.sections)), price: true } };
}

/** The template with one section switched (the price never switches off). */
export function withSection(template, key, on) {
  const lay = layoutOf(template) || defaultLayout();
  if (PROPOSAL_SECTIONS.find((s) => s.key === key)?.fixed) return template;
  return { ...template, layout: { ...lay, sections: { ...lay.sections, [key]: !!on } } };
}

export function withDetail(template, detail) {
  const lay = layoutOf(template) || defaultLayout();
  return DETAIL_LEVELS[detail] ? { ...template, layout: { ...lay, detail } } : template;
}

/** "Edit as code": the builder's own body becomes the raw template, and the builder steps aside for this template. */
export function asAdvanced(template, body) {
  return { ...template, body: body || template.body || "", layout: { ...(layoutOf(template) || defaultLayout()), mode: "advanced" } };
}
