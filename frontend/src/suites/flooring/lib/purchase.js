// Supplier inputs only. The engine validates this record independently at commit.
export function purchaseCoverage(c) {
  const positive = (key) => typeof c[key] === 'number' && Number.isFinite(c[key]) && c[key] > 0;
  if (!c || !String(c.source_ref || '').trim() || !String(c.unit || '').trim()) throw Error('Enter a purchase unit and supplier/source reference.');
  if (!['area_sf', 'wall_sf', 'perimeter_lf', 'seam_lf', 'manual'].includes(c.basis)) throw Error('Choose a measured quantity for this purchase.');
  const fraction = c.area_fraction ?? 1;
  if (!(typeof fraction === 'number' && fraction > 0 && fraction <= 1) || (fraction !== 1 && !['area_sf', 'wall_sf'].includes(c.basis))) throw Error('Area to treat must be greater than 0 and at most 100% of a measured area.');
  if (c.tile_sku_id && (!['measure', 'coverage'].includes(c.mode) || fraction !== 1 || !['area_sf', 'wall_sf'].includes(c.basis))) throw Error('A tile SKU uses its whole current layout, in measured units or quoted packs.');
  if (c.basis === 'manual' && !['sf', 'lf'].includes(c.manual_measure_unit)) throw Error('State whether the manual quantity is SF or LF.');
  if (c.mode === 'measure') {
    const allowed = { area_sf: ['sf', 'sy', 'm2'], wall_sf: ['sf', 'sy', 'm2'], perimeter_lf: ['lf', 'm'], seam_lf: ['lf', 'm'] };
    const basis = c.basis === 'manual' ? (c.manual_measure_unit === 'sf' ? 'area_sf' : 'perimeter_lf') : c.basis;
    if (!allowed[basis]?.includes(c.unit.trim().toLowerCase())) throw Error('Choose a purchase unit that matches the measured area or length.');
    return null;
  }
  let result;
  if (c.mode === 'yield') {
    if (!['area_sf', 'wall_sf'].includes(c.basis) || !['depth_in', 'yield_cf', 'units_per_batch'].every(positive)) throw Error('Enter thickness, batch yield and purchase units per batch for an area.');
    result = c.yield_cf * 12 / c.depth_in / c.units_per_batch / fraction;
  } else {
    if (!['coverage', 'cove'].includes(c.mode) || !['coverage_per_unit', 'coats'].every(positive)) throw Error('Enter coverage and the number of coats.');
    result = c.coverage_per_unit / c.coats / fraction;
    if (c.mode === 'cove') {
      if (!['perimeter_lf', 'manual'].includes(c.basis) || (c.basis === 'manual' && c.manual_measure_unit !== 'lf') || !positive('height_in')) throw Error('Cove needs its own measured or stated LF and a height.');
      result *= 12 / c.height_in;
    }
  }
  if (!Number.isFinite(result) || result <= 0) throw Error('The inputs do not produce usable coverage.');
  return result;
}

export { purchaseCeil } from "../../../lib/totals.js";
import { purchaseCeil } from "../../../lib/totals.js";
import { tx } from "../../../i18n/index.js";

export function purchasePatch(row, input, name) {
  const coverage = purchaseCoverage(input);
  return { item: name.trim(), unit: input.unit.trim(), basis: input.basis,
    coverage: coverage ?? undefined, purchase_calculation: input, src: 'manual', needs_product: false,
    // Coverage replaces conversion. Old formulas/roll profiles cannot silently compete with it.
    qty_formula: '', formula_dimension: null, formula_unit: null, roll_profile: undefined,
    product_key: '', trowel: '', coverage_min: undefined, coverage_max: undefined,
    grout: undefined, sealant: undefined };
}

// A primary finish orders from its current layout; labor and supporting materials stay on net.
export function layoutPurchase(row, { tile = null, roll = null, patternBase = null } = {}) {
  if (row.role !== 'finish' || !['area_sf', 'wall_sf'].includes(row.basis || 'area_sf')) return null;
  const unit = String(row.unit || 'sf').trim().toLowerCase();
  const cartons = ['box', 'carton', 'ctn', 'case', 'cs'];
  if (tile) {
    if (tile.errors?.length) return {unavailable:true, note:tx("Resolve the tile layout errors before ordering."), kind:'tile layout'};
    const id = row.purchase_calculation?.tile_sku_id;
    if (!id && Object.keys(tile.skus || {}).length > 1) return {unavailable:true, note:tx("Select the tile SKU for this material in Purchase setup."), kind:'tile layout'};
    const selected = id ? tile.skus?.[id] : tile.primary || tile;
    if (!selected) return {unavailable:true, note:tx("The selected tile SKU has no current layout order."), kind:'tile layout'};
    const sf = selected.orderSf;
    if (!(sf >= 0)) return null;
    if (row.purchase_calculation?.mode === 'coverage' && row.coverage > 0)
      return { qty: purchaseCeil(sf / row.coverage), unit, orderSf: sf, kind: 'tile layout' };
    if (cartons.includes(unit)) return { qty: sf, unit: 'sf', orderSf: sf, kind: 'tile layout', note: tx("Cartons wait for a stated supplier pack size.") };
    if (['ea', 'pc', 'piece', 'tile'].includes(unit)) return { qty: selected.whole, unit, orderSf: sf, kind: 'tile layout' };
    if (['sf', 'sy', 'm2'].includes(unit)) return { qty: Math.round(sf / (unit === 'sy' ? 9 : unit === 'm2' ? 10.763910416709722 : 1) * 100) / 100, unit, orderSf: sf, kind: 'tile layout' };
    return null;
  }
  if (!roll) return null;
  const orderSf = roll.orderSf ?? roll.orderLf * roll.rollWidthFt;
  if (roll.incomplete || roll.oversize || roll.offColumnLanes > 0 || !(orderSf > 0)) return { unavailable: true, kind: 'roll cut plan', note: roll.offColumnLanes > 0 ? tx("Seamed cuts are off the pattern columns. Correct their placement before ordering.") : roll.oversize ? tx("A cut exceeds the stock roll length. Add a cross-seam or select suitable stock.") : tx("Finish the roll layout before using its order quantity.") };
  const sf = orderSf + (patternBase === 'cut_plan' ? orderSf * .1 : patternBase === 'net' ? roll.netSf * .1 : 0);
  const lf = sf / roll.rollWidthFt;
  if (row.coverage > 0) return { qty: purchaseCeil(sf / row.coverage), unit, orderSf: sf, kind: 'roll cut plan' };
  if (!['sf', 'sy', 'lf', 'm2', 'm'].includes(unit)) return null;
  return { qty: Math.round((unit === 'lf' ? lf : unit === 'm' ? lf / 3.280839895013123 : sf / (unit === 'sy' ? 9 : unit === 'm2' ? 10.763910416709722 : 1)) * 100) / 100, unit, orderSf: sf, kind: 'roll cut plan' };
}
