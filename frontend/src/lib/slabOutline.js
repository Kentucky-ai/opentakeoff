// A perimeter-basis row on an AREA condition (a slab's edge forms) asks for LF of run; none was traced. The area shapes' own
// outline is a real measure, so it is OFFERED (named the slab outline, with the shapes it came from) and written only when the
// person clicks: a manual row citing those shapes. Pure.
const r2 = (n) => Math.round(n * 100) / 100;

/** { lf, ids } of the condition's area shapes' perimeters (x its multiplier), or null when it has a traced run or no area. */
export function slabOutlineOf(cond, shapes) {
  if (!cond) return null;
  const mine = (shapes || []).filter((s) => s.condition_id === cond.id);
  if (mine.some((s) => s.measure_role === "linear")) return null;            // a traced run is the measure
  const areas = mine.filter((s) => (s.measure_role || "floor_area") === "floor_area" && Number(s.computed?.perimeter_lf) > 0);
  if (!areas.length) return null;
  const mult = Number(cond.multiplier) > 0 ? Number(cond.multiplier) : 1;   // a decimal multiplier is kept (×1.5)
  return { lf: r2(areas.reduce((n, s) => n + Number(s.computed.perimeter_lf), 0) * mult), ids: areas.map((s) => s.id) };
}

/** The row patch that states the outline as the row's quantity, citing the shapes. */
export const slabOutlinePatch = (outline, unit) => ({
  basis: "manual", manual_qty: outline.lf, unit: unit || "lf",
  spec: `Slab outline: perimeter of area shape(s) ${outline.ids.join(", ")} = ${outline.lf} LF`,
  source: { kind: "slab_outline", shape_ids: outline.ids, lf: outline.lf },
});
