import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Icon } from '../brand/icons.jsx';
import { HAZARD_CLASSES, normalizeHazardClass } from '../lib/sprinklerCoverage.js';
import './floorModelPanel.css';
import { tx } from '../i18n/index.js';

// NFPA 13 sprinkler head coverage on the canvas (free: geometry on heads already on the sheet, from the Fire
// Suppression model run or counted by hand). The chip shows only on a sheet that has sprinkler heads.
const hazardLabel = (id) => ({
  light_hazard: tx("Light Hazard"),
  ordinary_hazard: tx("Ordinary Hazard"),
  extra_hazard: tx("Extra Hazard"),
  esfr_ec_storage: tx("ESFR / Storage"),
}[id] || id);
const modeLabel = (id) => ({ both: tx("Cells and circles"), voronoi: tx("Coverage cells"), circle: tx("Reach circles") }[id] || id);
const fmt = (n) => (Number.isFinite(Number(n)) ? Math.round(Number(n)).toLocaleString() : '0');

export default function SprinklerCoverageControl({ headCount = 0, hasScale = true, state, onChange, coverage = null }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const update = (patch) => onChange && onChange({ ...state, ...patch });

  const place = useCallback(() => {
    const r = btnRef.current?.getBoundingClientRect();
    const w = Math.min(340, window.innerWidth - 24);
    if (!r) { setPos({ top: 56, left: Math.max(12, window.innerWidth - w - 16), width: w }); return; }
    setPos({ top: r.bottom + 8, left: Math.max(12, Math.min(r.right - w, window.innerWidth - w - 12)), width: w });
  }, []);

  useLayoutEffect(() => {
    if (!open) return undefined;
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); };
  }, [open, place]);

  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === 'Escape') { setOpen(false); btnRef.current?.focus(); } };
    const down = (e) => { if (!cardRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('keydown', key);
    document.addEventListener('mousedown', down);
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('mousedown', down); };
  }, [open]);

  if (!(headCount > 0) && !state.enabled) return null;
  const qa = coverage;
  const flags = qa ? [
    qa.cold_soldering_lt_6ft > 0 && tx("{{n}} closer than 6'", { n: qa.cold_soldering_lt_6ft }),
    qa.over_spaced_count > 0 && tx("{{n}} over-spaced", { n: qa.over_spaced_count }),
    qa.over_area_count > 0 && tx("{{n}} over-area", { n: qa.over_area_count }),
  ].filter(Boolean) : [];

  const card = open && pos && createPortal(
    <section ref={cardRef} className="fm-card" role="dialog" aria-label={tx("Sprinkler head coverage")} data-testid="sprinkler-coverage-card"
      style={{ top: pos.top, left: pos.left, width: pos.width }}>
      <header className="fm-head">
        <strong>{tx("Sprinkler head coverage")}</strong>
        <button type="button" className="fm-x" aria-label={tx("Close")} onClick={() => setOpen(false)}><Icon name="close" size={14} /></button>
      </header>
      <p className="fm-lede">{tx("NFPA 13 coverage for the sprinkler heads on this sheet. Included with the Fire Suppression model; also works on heads you count by hand.")}</p>
      <label className="fm-line" style={{ cursor: 'pointer', marginTop: 10 }}>
        <span className="fm-state">{tx("Show coverage on the sheet")}</span>
        <input type="checkbox" data-testid="sprinkler-coverage-toggle" checked={!!state.enabled} onChange={(e) => update({ enabled: e.target.checked })} />
      </label>
      {state.enabled && <>
        <div className="fm-actions">
          <label style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <span className="fm-fine" style={{ margin: 0 }}>{tx("Hazard class")}</span>
            <select data-testid="sprinkler-coverage-hazard" value={normalizeHazardClass(state.hazardClass)} onChange={(e) => update({ hazardClass: e.target.value })}>
              {Object.values(HAZARD_CLASSES).map((hc) => (
                <option key={hc.id} value={hc.id}>{tx("{{name}} ({{area}} SF / {{spacing}}' max)", { name: hazardLabel(hc.id), area: hc.maxAreaSf, spacing: hc.maxSpacingFt })}</option>
              ))}
            </select>
          </label>
          <label style={{ flex: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <span className="fm-fine" style={{ margin: 0 }}>{tx("Overlay")}</span>
            <select data-testid="sprinkler-coverage-mode" value={state.mode || 'both'} onChange={(e) => update({ mode: e.target.value })}>
              {['both', 'voronoi', 'circle'].map((m) => <option key={m} value={m}>{modeLabel(m)}</option>)}
            </select>
          </label>
        </div>
        <label className="fm-fine" style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
          <input type="checkbox" checked={state.showLabels !== false} onChange={(e) => update({ showLabels: e.target.checked })} />
          <span>{tx("Show SF and spacing labels")}</span>
        </label>
        {!hasScale && <p className="fm-note" role="status">{tx("Set this sheet's scale to see coverage in square feet.")}</p>}
        {qa && qa.head_count > 0 && (
          <div role="status" data-testid="sprinkler-coverage-stats">
            <p className="fm-note" style={{ marginTop: 0 }}>
              {tx("{{sf}} SF protected across {{n}} heads (median {{med}} SF/head)", { sf: fmt(qa.coverage_sf?.total_protected_sf), n: qa.head_count, med: qa.coverage_sf?.median_per_head_sf ?? 0 })}
            </p>
            <p className="fm-fine">{tx("Spacing: median {{med}}' · min {{min}}' · max {{max}}'", { med: qa.nn_spacing_ft?.median ?? 0, min: qa.nn_spacing_ft?.min ?? 0, max: qa.nn_spacing_ft?.max ?? 0 })}</p>
            {flags.length > 0 && <div className="fm-status is-bad" data-testid="sprinkler-coverage-flags"><span className="fm-state">{flags.join(' · ')}</span></div>}
          </div>
        )}
      </>}
    </section>,
    document.body,
  );

  return (
    <>
      <button ref={btnRef} type="button" className={`fm-trigger${state.enabled ? ' is-done' : ''}`} onClick={() => setOpen((o) => !o)}
        aria-expanded={open} aria-haspopup="dialog" data-testid="sprinkler-coverage-trigger" title={tx("Sprinkler head coverage")}>
        <span>{state.enabled ? tx("Coverage on") : tx("Coverage")}</span>
      </button>
      {card}
    </>
  );
}
