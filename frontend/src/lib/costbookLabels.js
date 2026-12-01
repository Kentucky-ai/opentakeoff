// Singular noun for the "Add <thing>" button of a costbook table.
const SINGULAR = { items: "cost item", labor_classes: "labor class", crews: "crew", productivity: "productivity entry",
  equipment: "equipment rate", cost_codes: "cost code", taxes: "tax jurisdiction" };
export const singularLabel = (kind) => SINGULAR[kind] || String(kind).replaceAll("_", " ").replace(/s$/, "");

// A cost item as a picker lists it: its name, then what tells same-named rows apart — the material and the labor item
// one price-list row imports as (backend costbook SPLIT_COSTS) share a name, code and unit. Equipment shows its period.
export const costItemLabel = (item) => [item?.name || "(unnamed)", item?.category || (item?.period ? "equipment" : ""),
  item?.unit ? String(item.unit).toUpperCase() : item?.period ? `per ${item.period}` : ""].filter(Boolean).join(" · ");
