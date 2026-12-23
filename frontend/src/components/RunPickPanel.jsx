import React from "react";
import { Z } from "../lib/ui.js";
import { runSizeWords, tickedTotals, fittingWords, tickedFittings, systemConditions, systemWords } from "../lib/runSizes.js";
import { lenVal, lenUnit } from "../lib/units.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export { runSizeWords, fittingWords };

// Pick a run's review list: every run picked (or found by All like this), ticked or not, with LF by size over the
// ticked ones; ⏎ / Accept commits the ticked runs to the active condition. Nothing is written until then.
export default function RunPickPanel({ pick, onToggle, onFocus, onLike, onAccept, onAcceptBySystem, onClear, liking, condTag, conditions = [], activeCond, units = "imperial" }) {
  if (!pick || !pick.items.length) return null;
  const len = (lf) => `${+lenVal(lf, units).toFixed(1)} ${lenUnit(units)}`;
  const on = pick.items.filter((it) => it.on);
  const total = on.reduce((s, it) => s + it.total_lf, 0);
  const totals = tickedTotals(pick.items);
  const fits = fittingWords(tickedFittings(pick.items));
  // Accept by system
  const route = systemConditions(pick.items, conditions, activeCond);
  const words = systemWords(pick.items);
  const routed = Object.entries(route).filter(([sys]) => sys).map(([sys, cid]) => [words[sys] || sys, cid ? conditions.find((c) => c.id === cid)?.finish_tag || "?" : `new ${words[sys] || sys}`]);
  // offered when the ticked runs' systems go to more than one condition, or (with none active) to new ones
  const split = new Set(Object.entries(route).map(([sys, cid]) => cid || `new:${sys}`)).size > 1 || (!activeCond && Object.values(route).includes(null));
  return (
    <section className="run-pick" aria-label={tx("Picked runs")} data-run-pick
      style={{ position: "absolute", left: 12, bottom: 12, zIndex: Z.drawer, width: 300, maxHeight: "48vh", display: "flex", flexDirection: "column",
               background: "var(--paper-bright)", border: "1px solid var(--ink-faint)", boxShadow: "0 6px 24px rgba(0,0,0,.14)", fontSize: 12.5 }}
      onPointerDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()}>
      <header style={{ padding: "8px 10px", borderBottom: "1px solid var(--ink-faint)" }}>
        <strong>{on.length} {" "}<Tx k={"of <0/> runs ·"} c={[pick.items.length]} />{" "} {len(total)}</strong>
        {pick.penStyle && <div style={{ color: "var(--ink-muted)", marginTop: 2 }}>{pick.penStyle}</div>}
        <div data-run-pick-totals style={{ marginTop: 4, display: "flex", flexWrap: "wrap", gap: "2px 10px" }}>
          {totals.map(([k, v]) => <span key={k}>{runSizeWords(k)}: <strong>{len(v)}</strong></span>)}
        </div>
        {fits && <div data-run-pick-fittings style={{ marginTop: 2 }}>{tx("Fittings:")}{" "}<strong>{fits}</strong></div>}
        {pick.more > 0 && <div style={{ color: "var(--ink-muted)", marginTop: 2 }}>{pick.more}{" "}{tx("shorter runs in this pen not listed")}</div>}
      </header>
      <ol style={{ listStyle: "none", margin: 0, padding: 0, overflow: "auto", flex: 1 }}>
        {pick.items.map((it) => (
          <li key={it.id} onMouseEnter={() => onFocus(it.id)} onMouseLeave={() => onFocus(null)}
            style={{ display: "flex", alignItems: "center", gap: 8, padding: "4px 10px", borderBottom: "1px solid var(--ink-faint)" }}>
            <input type="checkbox" checked={it.on} onChange={() => onToggle(it.id)} aria-label={tx("Include run {{id}}, {{length}}", { id: it.id, length: len(it.total_lf) })} />
            <span style={{ flex: 1 }}>{len(it.total_lf)}{it.system ? ` · ${it.system}` : ""}
              {Object.keys(it.lf_by_size || {}).filter((k) => k !== "unsized").map((k) => ` · ${runSizeWords(k)}`).join("")}
              {fittingWords(it.fittings) && <span style={{ color: "var(--ink-muted)" }}>{` · ${fittingWords(it.fittings)}`}</span>}
              {it.taken && <span data-run-taken style={{ color: "var(--c-warning)" }}>{" " + tx("· taken ({{taken}})", { taken: it.taken })}</span>}</span>
          </li>
        ))}
      </ol>
      <footer style={{ display: "flex", gap: 6, padding: 8, borderTop: "1px solid var(--ink-faint)" }}>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onLike} disabled={liking}
          title={tx("Every run on this sheet drawn in the same pen (width, colour, dash and layer) as the last one picked (A)")}>
          {liking ? tx("Finding…") : tx("All like this")}</button>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={onAccept} disabled={!on.length}
          title={tx("Commit the ticked runs{{v1}} (⏎)", { v1: condTag ? ` as ${condTag}` : "" })}>{tx("Accept")}{" "}{on.length}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onClear} title={tx("Clear the picked runs (Esc)")}>{tx("Clear")}</button>
      </footer>
      {split && onAcceptBySystem && (
        <div data-run-pick-systems style={{ display: "flex", alignItems: "center", gap: 6, padding: "0 8px 8px", flexWrap: "wrap" }}>
          <span style={{ color: "var(--ink-muted)", flex: 1 }}>{routed.map(([sys, tag]) => `${sys} → ${tag}`).join(" · ")}</span>
          <button type="button" className="ot-btn ot-btn-sm" onClick={onAcceptBySystem}
            title={tx("Commit each ticked run to the condition its system names; a system no condition names gets a new condition like the active one (⇧⏎)")}>{tx("Accept by system")}</button>
        </div>
      )}
    </section>
  );
}
