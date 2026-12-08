// "Trades you bid": the whole trade catalog (backend/trade_catalog.py, lib/tradeCatalog.js) as toggle chips, all trades
// equal, none preselected, plus a typed "Other trades" box. The setup sheets (G-002) and Settings › Company use it, so a
// company picks any and all of its trades and nothing else shows up in its projects (owner 2026-10-31).
//
// Drawn in the set's language (styles: pages/Setup/setup.css .trade-chip): hairline chips, a teal pressed face with a
// check, a count of what is picked. Each chip is a toggle button (aria-pressed); the group is labelled.
import { Icon } from "../brand/icons.jsx";
import "../pages/Setup/setup.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function TradePicker({ trades, picked, onPicked, other, onOther, idPrefix = "tp", label, loaded = true, error = "" }) {
  const labelId = `${idPrefix}-trades-label`;
  const n = picked.length + String(other || "").split(",").filter((x) => x.trim()).length;
  return <div className="trade-picker">
    <div className="setup-field">
      <div className="trade-picker-head">
        <span className="setup-label" id={labelId}>{label ?? tx("Trades you bid")}</span>
        <span className="trade-picker-count" aria-live="polite">{n ? tx("{{count}} picked", { count: n }) : tx("None picked yet")}</span>
      </div>
      <div role="group" aria-labelledby={labelId} aria-describedby={error ? `${idPrefix}-trades-err` : undefined} data-trade-picker data-guide="trade-picker" className="trade-chips">
        {!loaded && Array.from({ length: 12 }, (_, i) => <span key={i} className="trade-chip skeleton" aria-hidden="true" style={{ width: 96 + (i % 3) * 22 }} />)}
        {/* General is on every project already (project_scope.packages_for_company_trades): shown, always on, so nobody
            goes looking for it (owner 2026-10-31: "I didn't even see general in the trade picker") */}
        {loaded && <span className="trade-chip trade-chip-fixed" role="img" aria-label={tx("General — on every project, works across all trades")}
          title={tx("On every project. General takeoff works across all your trades.")}>
          <span className="trade-chip-box" aria-hidden="true"><Icon name="check" size={12} /></span><Tx k={"General<0>always on</0>"} c={[<small />]} /></span>}
        {(trades || []).map((t) => {
          const on = picked.includes(t.id);
          return <button key={t.id} type="button" aria-pressed={on} className="trade-chip"
            onClick={() => onPicked(on ? picked.filter((x) => x !== t.id) : [...picked, t.id])}>
            <span className="trade-chip-box" aria-hidden="true">{on && <Icon name="check" size={12} />}</span>{tx(t.label)}</button>;
        })}
      </div>
      {error && <p className="setup-error" id={`${idPrefix}-trades-err`} role="alert">{error}</p>}
    </div>
    {/* No typed "Other trades" (owner 2026-10-31: "Why would we allow people to type in their own things if they then
        can't do anything with it"): trades come from the catalog only. Trades a company typed before stay saved and
        book like General (agent_runtime/candidates.py). */}
  </div>;
}
