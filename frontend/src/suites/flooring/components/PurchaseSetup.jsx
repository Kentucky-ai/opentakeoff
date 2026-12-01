import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { purchaseCoverage, purchasePatch, purchaseCeil } from '../lib/purchase.js';
import { tx, appLocale } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

// The quote is entered explicitly and applied as one existing build-up edit.
// Prices remain in the Estimate; this form never invents a supplier yield or rate.
export default function PurchaseSetup({ row, condition, measurements = [], onApply, onClose }) {
  const previous = row.purchase_calculation;
  const [name, setName] = useState(row.item.replace(/ — not named in reviewed condition evidence$/, ''));
  const [fields, setFields] = useState(() => ({ mode: previous?.mode || (!row.coverage && ['sf', 'sy', 'lf', 'm2', 'm'].includes(row.unit) && row.basis !== 'manual' ? 'measure' : 'coverage'),
    basis: previous?.basis || (row.basis === 'manual' && !['trim', 'transition', 'base', 'sealant', 'weld_rod'].includes(row.role) ? measurements.find(m => ['area_sf', 'wall_sf'].includes(m.basis))?.basis || 'manual' : row.basis || 'area_sf'),
    manual_qty: row.manual_qty, unit: row.unit || '', source_ref: previous?.source_ref || '',
    area_fraction: 1, tile_sku_id: condition?.tile_setup?.skus?.length === 1 ? condition.tile_setup.skus[0].id : '', ...previous }));
  const [error, setError] = useState('');
  const box = useRef(null);
  useEffect(() => {
    const opener = document.activeElement;
    box.current?.querySelector('input')?.focus();
    return () => opener?.focus?.();
  }, []);
  const set = (key, value) => { setFields(f => ({ ...f, [key]: value })); setError(''); };
  const input = (key, label, help) => <label className="ps-field"><span>{label}</span>
    <input className="ot-input" type="number" min="0" step="any" value={fields[key] ?? ''}
      onChange={e => set(key, e.target.value === '' ? undefined : Number(e.target.value))} />{help && <small>{help}</small>}</label>;
  const value = { mode: fields.mode, basis: fields.basis, unit: fields.unit,
    area_fraction: fields.area_fraction, ...(fields.tile_sku_id ? {tile_sku_id:fields.tile_sku_id} : {}), ...(fields.terrazzo_part ? {terrazzo_part:fields.terrazzo_part} : {}),
    ...(fields.basis === 'manual' ? { manual_measure_unit: fields.manual_measure_unit } : {}),
    original_unit: previous?.original_unit || row.unit || '', source_ref: fields.source_ref,
    ...(fields.mode === 'measure' ? {} : fields.mode === 'yield' ? { depth_in: fields.depth_in, yield_cf: fields.yield_cf, units_per_batch: fields.units_per_batch }
      : { coverage_per_unit: fields.coverage_per_unit, coats: fields.coats,
        ...(fields.mode === 'cove' ? { height_in: fields.height_in } : {}) }) };
  let coverage = null, issue = '';
  try { coverage = purchaseCoverage(value); } catch (e) { issue = e.message; }
  if (row.role === 'finish' && ['carton', 'box', 'ctn', 'case', 'cs'].includes(fields.unit.trim().toLowerCase()) && fields.mode === 'coverage' && fields.coats !== 1) issue = 'Use 1 application for finish cartons; enter coating counts on supporting materials.';
  if (row.role === 'finish' && condition?.tile_setup?.skus?.length > 1 && !fields.tile_sku_id) issue = 'Select the layout SKU this material buys.';
  if (row.role === 'finish' && condition?.flooring_type === 'terrazzo' && fields.mode === 'yield' && !fields.terrazzo_part) issue = 'State whether this buys a complete system, binder, aggregate or another component.';
  const canYield = ['area_sf', 'wall_sf'].includes(fields.basis);
  const canCove = condition?.flooring_type === 'base' && ['perimeter_lf', 'manual'].includes(fields.basis);
  const baseQty = fields.basis === 'manual' ? Number(fields.manual_qty) || 0 : measurements.find(m => m.basis === fields.basis)?.qty || 0;
  const baseLabel = fields.basis === 'manual' ? (fields.manual_measure_unit || 'basis units').toUpperCase() : ['perimeter_lf', 'seam_lf'].includes(fields.basis) ? 'LF' : 'SF';
  const apply = () => {
    if (!name.trim() || issue || (fields.basis === 'manual' && !(baseQty > 0)) || (fields.mode === 'cove' && !canCove)) { setError(issue || (!name.trim() ? tx("Name the supplier product.") : fields.basis === 'manual' && !(baseQty > 0) ? tx("Enter the explicit manual SF or LF quantity for this row.") : tx("Use cove calculations on a separately measured cove/base condition."))); return; }
    onApply({ ...purchasePatch(row, value, name), ...(fields.basis === 'manual' ? { manual_qty: fields.manual_qty } : {}) }); onClose();
  };
  const keyDown = e => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onClose(); }
    if (e.key === 'Tab') {
      const items = [...box.current.querySelectorAll('button,input,select')].filter(n => !n.disabled);
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  };
  return createPortal(<div className="ot-dialog-scrim" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}>
    <div ref={box} className="ot-dialog ps-dialog" role="dialog" aria-modal="true" aria-labelledby="purchase-setup-title" onKeyDown={keyDown}>
      <h2 id="purchase-setup-title">{tx("Purchase setup ·")}{" "}{condition?.finish_tag}</h2>
      <p>{tx("Use the supplier product/SKU and its stated package or yield. Apply updates this material only; enter its cost per purchase unit in the Estimate.")}</p>
      <label className="ps-field">{tx("Product / SKU")}<input className="ot-input" value={name} onChange={e => setName(e.target.value)} /></label>
      {row.role === 'finish' && condition?.tile_setup?.skus?.length > 0 && <label className="ps-field">{tx("Tile layout SKU")}<select className="ot-input" value={fields.tile_sku_id || ''} onChange={e=>set('tile_sku_id',e.target.value)}><option value="">{tx("Choose the layout SKU…")}</option>{condition.tile_setup.skus.map(s=><option key={s.id} value={s.id}>{s.name || s.id} · {s.w_in} × {s.h_in} in</option>)}</select></label>}
      {row.role === 'finish' && condition?.flooring_type === 'terrazzo' && condition?.labor_class !== 'precast' && <label className="ps-field">{tx("Terrazzo material scope")}<select className="ot-input" value={fields.terrazzo_part || ''} onChange={e=>set('terrazzo_part',e.target.value)}><option value="">{tx("Choose complete system or component…")}</option><option value="complete_system">{tx("Complete system / kit")}</option><option value="binder">{tx("Separate binder")}</option><option value="aggregate">{tx("Separate aggregate")}</option><option value="other_component">{tx("Other separate system component")}</option></select></label>}
      <label className="ps-field">{tx("Purchase unit")}<input className="ot-input" maxLength={24} value={fields.unit} onChange={e => set('unit', e.target.value)} placeholder={tx("carton, bag, kit, gal, lb…")} /></label>
      <label className="ps-field">{tx("Measured quantity")}<select className="ot-input" value={fields.basis} onChange={e => set('basis', e.target.value)}>
        {[...new Set([fields.basis, ...measurements.map(m => m.basis), 'manual'])].filter(b => ['area_sf', 'wall_sf', 'perimeter_lf', 'seam_lf', 'manual'].includes(b)).map(b => <option key={b} value={b}>{b === 'manual' ? tx("Explicit manual quantity on this row") : measurements.find(m => m.basis === b)?.text || b.replace(/_/g, ' ')}</option>)}
      </select></label>
      {fields.basis === 'manual' && <>
        {input('manual_qty', tx("Measured run or explicit quantity allowance"))}
        <label className="ps-field">{tx("Allowance measure unit")}<select className="ot-input" value={fields.manual_measure_unit || ''} onChange={e => set('manual_measure_unit', e.target.value)}>
          <option value="">{tx("Choose SF or LF…")}</option><option value="sf">SF</option><option value="lf">LF</option>
        </select></label>
      </>}
      <label className="ps-field">{tx("Calculate from")}<select className="ot-input" value={fields.mode} onChange={e => set('mode', e.target.value)}>
        <option value="measure">{tx("Measured units — no packages")}</option>
        <option value="coverage">{tx("Coverage / pack size")}</option>
        <option value="yield" disabled={!canYield}>{tx("Thickness & batch yield")}</option>
        <option value="cove" disabled={!canCove}>{tx("Measured cove LF & height")}</option>
      </select></label>
      {fields.mode === 'measure' ? <p>{tx("Order in the stated area or length unit. A current finish layout supplies the order quantity; other materials use their measured quantity.")}</p> : fields.mode === 'yield' ? <div className="ps-grid">
        {input('depth_in', tx("Installed thickness (in)"))}
        {input('yield_cf', tx("Batch yield (cubic feet)"), tx("Use the supplier yield at the stated mix. No density is assumed."))}
        {input('units_per_batch', tx("Purchase units per batch"), tx("For complete kits, enter 1. For loose binder/aggregate, enter the stated component amount per batch. Price the kit OR its separate components."))}
      </div> : <div className="ps-grid">
        {fields.mode === 'cove' && input('height_in', tx("Cove face height (in)"), tx("Uses this base condition’s actual LF, never the perimeter of a floor area."))}
        {input('coverage_per_unit', tx("{{v1}} per purchase unit", { v1: fields.mode === 'cove' ? 'SF' : baseLabel }), tx("For tile cartons or carpet pad rolls, enter their stated square-foot size."))}
        {input('coats', tx("Coats / applications"), tx("Enter 1 for packs, tile or a single application; enter the actual coating count otherwise."))}
      </div>}
      {canYield && !fields.tile_sku_id && <label className="ps-field">{tx("Area to treat (%)")}<input className="ot-input" type="number" min="0" max="100" step="any" value={(fields.area_fraction ?? 1) * 100} onChange={e=>set('area_fraction',Number(e.target.value)/100)} /><small>{tx("For partial patching or moisture treatment, state the measured share. A changed area updates the order; labor is a separate row.")}</small></label>}
      <label className="ps-field">{tx("Supplier / source reference")}<input className="ot-input" maxLength={500} value={fields.source_ref} onChange={e => set('source_ref', e.target.value)} placeholder={tx("Quote, technical data sheet or explicit estimating assumption")} /></label>
      <div className="ps-preview" role="status">{!issue && fields.mode === 'measure' ? <b><Tx k={"Order priced per <0/>; no package size or extra package rounding."} c={[fields.unit]} /></b> : coverage
        ? <><b>{coverage.toLocaleString(appLocale(), { maximumFractionDigits: 6 })} {baseLabel}/{fields.unit}</b>
          {baseQty > 0 ? <p><Tx k={"At <0/> <1/>: <2/> <3/> before job-wide pack allocation. A finish with a current cut/tile layout orders from the layout instead of the net."} c={[baseQty.toLocaleString(appLocale()), baseLabel, purchaseCeil(baseQty * (1 + (row.waste_pct || 0)) / coverage), fields.unit]} /></p> : <p>{tx("Measure this condition to see its order quantity.")}</p>}</>
        : <span>{issue}</span>}</div>
      <p className="ps-note">{tx("Inputs remain recorded with this material and follow new measurements. Changing the purchase unit requires reviewing its price. Waste is entered separately; layout waste is applied once.")}</p>
      {error && <p role="alert">{error}</p>}
      <div className="ps-actions"><button type="button" className="ot-btn" onClick={onClose}>{tx("Cancel")}</button>
        <button type="button" className="ot-btn ot-btn-primary" disabled={!!issue || !name.trim()} onClick={apply}>{tx("Apply purchase setup")}</button></div>
    </div>
  </div>, document.body);
}
