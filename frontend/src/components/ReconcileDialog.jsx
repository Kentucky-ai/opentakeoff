// Send to Scope — "is this the same finish as one already in the scope?"
//
// The commit reconciles label drift on its own (`wt-1` lands on `WT-1`, silently,
// because tag identity ignores case and separators). What it cannot decide is a
// condition named something no rule can resolve — `lvt` against a model holding
// LVT-1, LVT-2 and LVT-3. Guessing there silently moves real quantities onto the
// wrong line, so the estimator is asked. ONCE: the answer is written to the
// condition as scope_item_id and every later send goes straight through.
//
// Only conditions that (a) would create a new scope item, (b) have shapes drawn on
// them, and (c) have a plausible existing match reach this dialog. A genuinely new
// finish never raises it.
import { useEffect, useState } from "react";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function ReconcileDialog({ rows = [], onConfirm, onCancel }) {
  // condition id → scope_item_id, or "" for "this really is a new finish"
  const [picks, setPicks] = useState({});
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); onCancel(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onCancel]);

  const answered = rows.filter((r) => picks[r.condition_id] !== undefined).length;

  return (
    <div className="ot-overlay" style={{ zIndex: 60 }}>
      <div role="dialog" aria-label={tx("Reconcile conditions with the scope")}
        className="ot-dialog" style={{ width: 560, maxHeight: "82vh", display: "flex", flexDirection: "column" }}>
        <div style={{ padding: "16px 18px 14px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-body)", fontSize: 15, fontWeight: 600 }}>{tx("Same item, different name?")}</strong>
          <div style={{ marginTop: 4, fontSize: 12, color: "var(--ink-muted)", lineHeight: 1.5 }}>
            {rows.length === 1 ? tx("This condition doesn't") : tx("These {{length}} conditions don't", { length: rows.length })} {" "}<Tx k={"match anything in the scope by name, but <0/> already there. Link<1/> to the right one so the quantities land on the existing line instead of creating a duplicate — you'll only be asked once."} c={[rows.length === 1 ? tx("a similar item is") : tx("similar items are"), rows.length === 1 ? "" : " each"]} />
          </div>
        </div>

        <div style={{ flex: 1, overflowY: "auto", minHeight: 0 }}>
          {rows.map((r) => {
            const pick = picks[r.condition_id];
            return (
              <div key={r.condition_id} style={{ padding: "11px 16px", borderBottom: "1px solid var(--ink-faint)" }}>
                <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 7 }}>
                  <b style={{ fontSize: 13, fontWeight: 600 }}>{r.finish_tag}</b>
                  <span style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>
                    {r.shapes} {" "}<Tx k={"takeoff<0/> drawn"} c={[r.shapes === 1 ? "" : "s"]} />
                  </span>
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {r.candidates.map((c) => {
                    const on = pick === c.id;
                    return (
                      <button key={c.id} onClick={() => setPicks((p) => ({ ...p, [r.condition_id]: c.id }))}
                        title={tx("Commit {{finish_tag}}'s quantities onto {{finish_tag2}}{{v1}}", { finish_tag: r.finish_tag, finish_tag2: c.finish_tag, v1: c.area_sf ? " " + tx("(currently {{area_sf22}} SF)", { area_sf22: Math.round(c.area_sf).toLocaleString(appLocale()) }) : "" })}
                        className="ot-chip" aria-pressed={on}>
                        <b style={{ fontSize: 12, fontWeight: 600 }}>{c.finish_tag}</b>
                        <span style={{ color: "var(--ink-muted)", fontSize: 11 }}>{(c.flooring_type || "").replace(/_/g, " ")}</span>
                      </button>
                    );
                  })}
                  <button onClick={() => setPicks((p) => ({ ...p, [r.condition_id]: "" }))}
                    title={tx("Keep {{finish_tag}} as its own scope item — this is an item the plans didn't carry", { finish_tag: r.finish_tag })}
                    className="ot-chip" aria-pressed={pick === ""} style={{ borderStyle: pick === "" ? "solid" : "dashed" }}>
                    {tx("It's a new item")}
                  </button>
                </div>
              </div>
            );
          })}
        </div>

        <div className="ot-dialog-foot" style={{ alignItems: "center" }}>
          <span style={{ flex: 1, fontSize: 12, color: "var(--ink-muted)" }}>
            {answered}/{rows.length}{" "}{tx("answered")}{answered < rows.length ? " " + tx("— the rest send as new scope items") : ""}
          </span>
          <button type="button" className="ot-btn" onClick={onCancel}>{tx("Cancel")}</button>
          <button type="button" className="ot-btn ot-btn-primary" onClick={() => onConfirm(picks)}>{tx("Save to estimate")}</button>
        </div>
      </div>
    </div>
  );
}
