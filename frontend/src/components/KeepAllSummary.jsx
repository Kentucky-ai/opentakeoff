// The confirmation body for a job-wide Keep (audit #2): what would be kept on every sheet, per condition and its
// quantity, and the flagged suggestions — which stay suggested unless the estimator ticks them in. Rendered inside
// lib/dialogs.confirmDialog; the tick is reported through `choice` (read when the dialog resolves).
//
// It reads the same shapes and conditions the Keep runs on (TakeoffCanvas keepAllSuggestions), and each row says how
// many of its suggestions are flagged and stay (live 2026-11-05: door counts and TL3 were listed, were flagged, and
// came back as suggestions after the Keep, so the list read as a Keep that did not keep them).
import React, { useState } from "react";
import { keepAllPlan, qtyText } from "../lib/suggestions.js";
import { REVIEW, plural } from "../lib/vocabulary.js";
import "../styles/review.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function KeepAllSummary({ shapes, conditions, sheetLabel = (k) => k, choice }) {
  const [withFlagged, setWithFlagged] = useState(!!choice.includeFlagged);
  const plan = keepAllPlan(shapes, conditions, { includeFlagged: withFlagged });
  const n = plan.keepIds.length;
  return (
    <div className="rv-summary" data-keep-all-summary>
      <p style={{ margin: 0 }}>
        {n ? <><b>{REVIEW.keep} {plural(n, "suggestion")}</b>{" "}{tx("on")}{" "}{plural(plan.keepSheets, "sheet")}</> : <b>{tx("No takeoff suggestions to keep")}</b>}
        {plan.rows ? <>{" "}{tx("and")}{" "}<b>{plural(plan.rows, "suggested material")}</b></> : null}{tx(". They become yours and their quantities go to the estimate. Undo takes them back in one step.")}
      </p>
      <div className="rv-summary-scroll">
        <table>
          <thead><tr><th scope="col">{tx("Sheet")}</th><th scope="col">{tx("Condition")}</th><th scope="col" className="num">{tx("Kept")}</th><th scope="col" className="num">{tx("Quantity")}</th></tr></thead>
          <tbody>
            {plan.sheets.flatMap((s) => s.conds.map((c, i) => {
              const stays = withFlagged ? 0 : c.flagged;
              return (
                <tr key={`${s.key}|${c.id}`} data-stays={stays || undefined}>
                  <td>{i === 0 ? <><b>{sheetLabel(s.key)}</b>{s.flagged ? <small style={{ color: "var(--c-warning)", display: "block" }}>{s.flagged}{" "}{tx("flagged")}</small> : null}</> : ""}</td>
                  <td>{c.tag}{stays ? <small style={{ color: "var(--c-warning)", display: "block" }}>{stays === c.n ? tx("flagged: stays suggested") : tx("{{stays}} flagged stay{{v1}} suggested", { stays, v1: stays === 1 ? "s" : "" })}</small> : null}</td>
                  <td className="num">{c.n - stays}{stays ? ` of ${c.n}` : ""}</td>
                  <td className="num">{qtyText(c.qty) || "—"}</td>
                </tr>
              );
            }))}
          </tbody>
        </table>
      </div>
      {plan.flagged > 0 && (
        <div className="rv-summary-flag">
          <label>
            <input type="checkbox" checked={withFlagged} onChange={(e) => { choice.includeFlagged = e.target.checked; setWithFlagged(e.target.checked); }} />
            <span>
              <Tx k={"<0><1/> <2/> flagged</0> — traced from the image, a weak match, or a match that was first held back. <3/> Tick to keep them as well."} c={[<b />, plural(plan.flagged, "suggestion"), plan.flagged === 1 ? "is" : "are", withFlagged ? tx("They will be kept too.") : tx("They stay suggested for a look.")]} />
            </span>
          </label>
        </div>
      )}
    </div>
  );
}
