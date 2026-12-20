// Applying a company assembly to a condition: the one patch the condition panel's Apply assembly saves and the Library's
// "update the projects that use it" re-applies server side (mcp/scripts/engine_cli.mjs assembly-patch). Kept free of the
// translator: the backend's and the MCP server's closure never reaches it (scripts/test_i18n.mjs).
const key = () => `bu_${crypto.randomUUID().replaceAll("-", "").slice(0, 12)}`;

// Was this row's waste set on the condition (a hand edit, a play, a trade card), not stamped by the assembly it came
// from? Applying an assembly marks its own stated waste "condition" too (so the company default leaves it), and the
// next apply kept it as if typed: an assembly changed from 0 to 12 % waste was updated and re-applied and every
// condition stayed at 0 % (QA walk 2026-12-15). The stamp now records the assembly's waste (origin.waste_pct): a row
// still at it follows the assembly. A row stamped before that record, from the same assembly at 0 %, held no typed
// waste either.
function typedOnCondition(old, assemblyId) {
  if (old?.waste_src !== "condition") return false;
  const o = old.origin;
  if (o?.method !== "company_assembly_v1") return true;
  const pct = Number(old.waste_pct) || 0;
  if (o.waste_pct != null) return Number(o.waste_pct) !== pct;
  return !(o.assembly_id === assemblyId && pct === 0);
}

export function assemblyPatch(condition, assembly, makeKey = key, inputParams = {}) {
  if (!assembly?.components?.length) throw new Error("Choose an assembly with build-up rows.");
  const params = {};
  for (const [name, fallback] of Object.entries(assembly.params || {})) {
    const value = inputParams[name] ?? condition?.params?.[name] ?? fallback;
    if (!Number.isFinite(Number(value)) || Number(value) < 0) throw new Error(`Enter a valid ${name} before applying the assembly.`);
    params[name] = Number(value);
  }
  const metadata = {};
  for (const [name, definition] of Object.entries(assembly.parameter_definitions || {})) {
    const value = inputParams[name] ?? condition?.params?.[name] ?? assembly.params?.[name];
    if (value == null || value === "") {
      if (definition.required) throw new Error(`Enter ${definition.label || name} before applying the assembly.`);
      continue;
    }
    if (!Number.isFinite(Number(value)) || Number(value) < 0) throw new Error(`Enter a valid ${name} before applying the assembly.`);
    params[name] = Number(value);
    const previous = condition?.parameter_metadata?.[name];
    metadata[name] = Number(condition?.params?.[name]) === params[name] && previous?.dimension === definition.dimension && previous?.unit === definition.unit
      ? structuredClone(previous)
      : { dimension: definition.dimension, unit: definition.unit, origin: "user", state: "resolved" };
  }
  for (const name of Object.keys(params)) if (!metadata[name] && (condition?.parameter_metadata?.[name] || assembly.parameter_metadata?.[name])) {
    const previous = Number(condition?.params?.[name]) === params[name] ? condition?.parameter_metadata?.[name] : null;
    if (previous || assembly.parameter_metadata?.[name]) metadata[name] = structuredClone(previous || assembly.parameter_metadata[name]);
  }
  // The measurement inputs the canvas itself reads — a roof's pitch, a linear or area condition's height, a volume's
  // depth — are the condition's, not the template's: applying an assembly that does not set them keeps them (trade
  // checks 2026-10-30: a 4/12 roof dropped to its plan area, and a CMU wall's 12 ft height and a footing's depth were
  // wiped, the moment their assembly was applied).
  for (const name of ["pitch_rise", "height_ft", "depth_ft"]) {
    const own = condition?.params?.[name];
    if (params[name] != null || own == null || !Number.isFinite(Number(own)) || Number(own) < 0) continue;
    params[name] = Number(own);
    if (!metadata[name] && condition?.parameter_metadata?.[name]) metadata[name] = structuredClone(condition.parameter_metadata[name]);
  }
  // A wall's drawn height is outside template parameters and is not changed
  // by applying its assembly. Keep that input's evidence with the same trade.
  if (assembly.trade === condition.trade && condition.height_ft != null && condition.parameter_metadata?.height_ft && !metadata.height_ft)
    metadata.height_ft = structuredClone(condition.parameter_metadata.height_ft);
  const trade = assembly.trade || "";
  // rows a trade card wrote from this condition's measurements (wire, couplings, boxes, whips: source.suite) are kept:
  // applying a price replaced the build-up and dropped them silently (trade check, electrical). An assembly row of the
  // same name wins, so nothing is carried twice.
  const own = new Set(assembly.components.map((c) => String(c.item || "").trim().toLowerCase()));
  const suiteRows = (condition?.buildup || []).filter((r) => r?.source?.suite && !own.has(String(r.item || "").trim().toLowerCase()))
    .map((r) => structuredClone(r));
  const patch = {
    trade, measure_kind: assembly.measure_kind || "area", params,
    assembly_id: assembly.id, assembly_name: assembly.name,
    // the Library version applied: a later edit there reads as "assembly changed" on this condition (assemblyChanged)
    assembly_rev: Number(assembly.revision) || 1,
    ...(Object.keys(metadata).length ? { parameter_metadata: metadata } : {}),
    buildup: assembly.components.map((component) => {
      const row = structuredClone(component);
      delete row.basis_qty;
      delete row.basis_from;
      delete row.formula_inputs;
      // the waste typed on this condition stays when the assembly prices the same item, on any row (electrical: 5 % on EMT
      // went back to 0 when its own price-list item was applied; doors: the same for a glass item re-picked)
      // A component's own typed unit cost stays on the row (audit #37: applying stripped it): the picker previews it
      // and records it as this condition's price. The estimate never reads a price from the canvas row itself.
      // a waste typed for THIS condition on the same item stays (doors trade check 2026-11-21: re-picking the glass item
      // to bring in its new labor reset the glass's 5 % condition waste to the item's 0 %, with nothing said)
      const kept = (condition?.buildup || []).find((old) => typedOnCondition(old, assembly.id) && row.cost_item_ref && old.cost_item_ref === row.cost_item_ref);
      const waste = kept ? { waste_pct: kept.waste_pct, waste_src: "condition", waste_by: kept.waste_by || "" } : {};
      // A waste the assembly states — 0 % included — is this condition's own: the company default fills only a row with
      // none (drywall trade check 2026-11-21: studs and control joints stated at 0 % were re-stamped to the company 10 %).
      const stated = Number.isFinite(Number(row.waste_pct)) && row.waste_pct !== null && row.waste_pct !== "";
      if (!kept && stated && !row.waste_src) row.waste_src = "condition";
      // the waste the assembly stated, so a later apply can tell it from one typed on this condition (typedOnCondition)
      const origin = { method: "company_assembly_v1", assembly_id: assembly.id, reviewed: true, ...(stated ? { waste_pct: Number(row.waste_pct) } : {}) };
      return { ...row, ...waste, key: makeKey(), origin };
    }).concat(suiteRows),
  };
  // a flooring condition re-priced to another trade is cleared of its flooring choices; a condition that never had any
  // (an AHU, a diffuser) gets none written (HVAC pass 2 2026-11-21: every list-priced HVAC condition carried flooring_type "unknown")
  const hadFlooring = !!condition && ((condition.flooring_type && condition.flooring_type !== "unknown") || condition.labor_class || condition.roll_setup || condition.tile_setup || condition.committed_roll_setup);
  if (trade && hadFlooring) Object.assign(patch, { flooring_type: "unknown", labor_class: "", roll_setup: null, tile_setup: null });
  return patch;
}

/**
 * The project price writes applying `assembly` to `condition` makes: each component's own typed cost (a row with no
 * cost item or production rate behind it) as this condition's price, scoped to its finish — [{ target, fields }] for
 * POST /edit. A price-list item ("list:<id>") prices from the Library item itself and writes none.
 */
export function assemblyPriceWrites(condition, assembly) {
  if (!condition?.finish_tag) return [];
  return (assembly?.components || [])
    .filter((c) => c.unit_cost != null && c.unit_cost !== "" && !c.cost_item_ref && !c.productivity_ref && c.item)
    .map((c) => {
      const labor = c.role === "labor" || c.cost_category === "labor";
      return { target: labor ? "labor_override" : "finish_price",
        fields: { label: c.item, [labor ? "rate" : "price"]: Number(c.unit_cost), finish_tags: [condition.finish_tag] } };
    });
}
