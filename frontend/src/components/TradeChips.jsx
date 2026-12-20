import { useState } from 'react';
import { typedTradeChoice } from '../lib/projectPackages.js';
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// "Trades in this bid" (2026-10-21, one Scope): the project's work packages as chips. The Scope tab saves each change;
// New Project keeps them in the form until the project is created. Defaults come from the company's "Trades you bid".
export default function TradeChips({ packages, activeId, choices, catalog, canEdit = true, busy = false, error = '',
  onAdd, onRemove, onActive, removeNote = '' }) {
  const [confirming, setConfirming] = useState('');
  const [adding, setAdding] = useState(false);
  const [other, setOther] = useState('');
  const inBid = new Set((packages || []).map(p => p.trade));
  const addable = (choices || []).filter(c => !inBid.has(c.trade));

  // Not a <form>: New Project renders these chips inside its own form, and a nested form's submit reloaded the page
  // and lost everything typed (e2e mvp-setup). Enter in the field and the Add button both call this.
  function addOther(event) {
    event?.preventDefault();
    const trade = other.trim().toLowerCase();
    if (!trade) return;
    const known = typedTradeChoice(trade, catalog, choices);
    if (known) {
      if (!inBid.has(known.trade)) onAdd(known);
      setOther(''); setAdding(false);
      return;
    }
    const id = trade.replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 70) || 'trade';
    onAdd({ id, label: other.trim().slice(0, 120), trade: trade.slice(0, 80), suite_id: null });
    setOther(''); setAdding(false);
  }

  return <div className="ot-trades" data-trade-chips>
    <div className="ot-trades-row" role="group" aria-label={tx("Trades in this bid")}>
      {(packages || []).map(p => <span key={p.id} className={`ot-trade-chip${p.id === activeId ? ' is-active' : ''}`}>
        <span>{p.trade === 'general' ? tx("General takeoff") : p.label}</span>
        {canEdit && (packages.length > 1) && <button type="button" className="ot-trade-x" disabled={busy}
          aria-label={tx("Remove {{label}} from this bid", { label: p.label })} onClick={() => setConfirming(p.id)}>×</button>}
      </span>)}
      {canEdit && !adding && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => setAdding(true)}>{tx("+ Add trade")}</button>}
    </div>
    {confirming && (() => { const p = packages.find(x => x.id === confirming); return p && <div className="ot-trade-confirm" role="alertdialog" aria-label={tx("Remove {{label}}", { label: p.label })}>
      <span><Tx k={"Remove <0/> from this bid?"} c={[p.trade === 'general' ? tx("General takeoff") : p.label]} />{" "} {removeNote || tx("Its takeoff tools are hidden. A trade that still holds takeoff or estimate lines stays in this bid until they are removed.")}</span>
      <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => { setConfirming(''); onRemove(p.id); }}>{tx("Remove")}</button>
      <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setConfirming('')}>{tx("Keep it")}</button>
    </div>; })()}
    {adding && <div className="ot-trade-add">
      {addable.map(c => <button key={c.id} type="button" className="ot-btn ot-btn-sm" disabled={busy}
        onClick={() => { setAdding(false); onAdd(c); }}>{c.trade === 'general' ? tx("General takeoff") : c.label}</button>)}
      <div role="group" aria-label={tx("Add another trade")} style={{ display: 'flex', gap: 6 }}>
        <input className="ot-input ot-input-sm" aria-label={tx("Another trade")} placeholder={tx("Another trade, e.g. concrete")} maxLength={80}
          value={other} onChange={e => setOther(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') addOther(e); }} />
        <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !other.trim()} onClick={addOther}>{tx("Add")}</button>
      </div>
      <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setAdding(false)}>{tx("Cancel")}</button>
    </div>}
    {onActive && packages.length > 1 && <label className="ot-trade-active">
      {tx("New takeoff goes to")}
      <select className="ot-input ot-input-sm" aria-label={tx("Trade for new takeoff")} value={activeId || ''} disabled={busy || !canEdit}
        onChange={e => onActive(e.target.value)}>
        {packages.map(p => <option key={p.id} value={p.id}>{p.trade === 'general' ? tx("General takeoff") : p.label}</option>)}
      </select>
    </label>}
    {error && <p role="alert" className="ot-trade-error">{error}</p>}
  </div>;
}
