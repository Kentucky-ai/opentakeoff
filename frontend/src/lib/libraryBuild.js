// "Build from your prices": assemblies and conditions proposed from the Library's items (backend/library_assemblies.py).
// Pure helpers for the builder (components/library/LibraryBuild.jsx); scripts/test_library_build.mjs pins them.

/** A proposal is chosen by default when every part is bound and priced. */
export const proposalDefault = (p) => !!p?.complete && p.cost_per_unit != null;
/** A single-item condition is chosen by default when it is priced and not already a condition. */
export const conditionDefault = (c) => !!c && !c.existing_id && c.price_status === "priced";

/** The starting choices: { assemblies: Set<id>, conditions: Set<item_id>, names: {}, params: {} }. */
export function initialChoices(build) {
  return {
    assemblies: new Set((build?.assemblies || []).filter(proposalDefault).map((p) => p.id)),
    conditions: new Set((build?.conditions || []).filter(conditionDefault).map((c) => c.item_id)),
    names: {}, params: {},
  };
}

/** What the builder offers: assemblies, and conditions that are not conditions yet. */
export const offered = (build) => ({ assemblies: (build?.assemblies || []).length, conditions: (build?.conditions || []).filter((c) => !c.existing_id).length });

/** Proposals grouped by trade: the server's trade order first, then any other. [{ trade, label, items }] */
export function byTrade(build) {
  const labels = new Map((build?.trades || []).map((t) => [t.trade, t.label || t.trade]));
  const groups = new Map([...labels.keys()].map((t) => [t, []]));
  for (const p of build?.assemblies || []) { if (!groups.has(p.trade)) groups.set(p.trade, []); groups.get(p.trade).push(p); }
  return [...groups].filter(([, items]) => items.length).map(([trade, items]) => ({ trade, label: labels.get(trade) || trade || "Other", items }));
}

/** The picks the save sends: chosen assemblies (with a changed name and changed parameters only), then chosen conditions. */
export function buildPicks(build, choices) {
  const picks = [];
  for (const p of build?.assemblies || []) {
    if (!choices.assemblies.has(p.id)) continue;
    const pick = { assembly_id: p.id };
    const name = String(choices.names[p.id] ?? "").trim();
    if (name && name !== p.name) pick.name = name;
    const changed = {};
    for (const [key, raw] of Object.entries(choices.params[p.id] || {})) {
      const v = Number(raw);
      if (raw !== "" && Number.isFinite(v) && v !== Number(p.params?.[key]?.value)) changed[key] = v;
    }
    if (Object.keys(changed).length) pick.params = changed;
    picks.push(pick);
  }
  for (const c of build?.conditions || []) if (choices.conditions.has(c.item_id)) picks.push({ item_id: c.item_id });
  return picks;
}

/** How many of each the save will make. */
export const chosenCounts = (choices) => ({ assemblies: choices.assemblies.size, conditions: choices.conditions.size });

/** The bid-versus-parts line: { bid, unit, pct, dir } with dir "under" when the bid is below the parts' cost. */
export function bidNote(p) {
  const b = p?.from_bid;
  if (!b || b.unit_cost == null) return null;
  const parts = Number(p.cost_per_unit), bid = Number(b.unit_cost);
  let pct = b.difference_pct == null ? NaN : Number(b.difference_pct);
  if (Number.isFinite(parts) && parts > 0 && Number.isFinite(bid)) pct = ((parts - bid) / parts) * 100;
  if (!Number.isFinite(pct)) return { bid, unit: b.unit || p.unit, pct: null, dir: "" };
  return { bid, unit: b.unit || p.unit, pct: Math.round(Math.abs(pct)), dir: pct >= 0 ? "under" : "over" };
}

/** The line under a result: what was saved. */
export const savedCounts = (result) => ({
  assemblies: (result?.saved || []).filter((s) => s.kind === "assembly").length,
  conditions: Number(result?.conditions?.created || 0) + Number(result?.conditions?.updated || 0),
});
