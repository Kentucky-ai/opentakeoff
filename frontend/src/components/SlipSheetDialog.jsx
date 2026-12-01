// SlipSheetDialog — carry takeoffs onto a re-issued set (revisions P1, docs/design/REVISION_OVERLAY.md).
//
// Every page of the new file(s) is paired with the earlier page it re-issues: the addendum record's sheet link first,
// then the Plan Indexer's title-block numbers. Nothing is read here — a page the Plan Indexer has not read, an
// ambiguous number or an unread title block is paired by hand in the row's picker (or left as not a re-issue).
// Carry: untouched takeoffs move onto the new sheet; those crossing changed linework become suggestions that wait in
// "Check after revision" (the originals keep counting until each is kept). The server does the compare
// (backend/revision_api.py), and refuses an agent.
import React, { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import "./revisionOverlay.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const SOURCE = { addendum: "addendum link", plan_index: "Plan Indexer", file_revision: "same file uploaded again" };

export default function SlipSheetDialog({ projectId, files, prefer = null, labelOf = (k) => k, onClose, onApplied }) {
  const [plan, setPlan] = useState(null);
  const [pick, setPick] = useState({});           // incoming key → base key ("" = not a re-issue)
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [result, setResult] = useState(null);

  useEffect(() => {
    let live = true;
    api.slipSheetPlan(projectId, files).then((p) => {
      if (!live) return;
      setPlan(p);
      const init = {};
      for (const r of p.pairs) init[r.incoming] = r.base || "";
      if (prefer?.incoming && prefer?.base) init[String(prefer.incoming).replace(/#1$/, "")] = prefer.base;
      setPick(init);
    }).catch((e) => live && setErr(e.message || String(e)));
    return () => { live = false; };
  }, [projectId, files.join("|")]);   // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const k = (e) => { if (e.key === "Escape" && !busy) onClose?.(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [busy, onClose]);

  const shapesOn = useMemo(() => Object.fromEntries((plan?.base_options || []).map((o) => [o.key, o.shapes])), [plan]);
  const chosen = Object.entries(pick).filter(([, b]) => b);
  const dupes = new Set(chosen.map(([, b]) => b).filter((b, i, a) => a.indexOf(b) !== i));
  const total = chosen.reduce((n, [, b]) => n + (shapesOn[b] || 0), 0);

  async function carry() {
    setBusy(true); setErr("");
    try {
      const pairs = chosen.map(([incoming, base]) => {
        const p = { base, incoming };
        if (prefer?.alignment && String(prefer.incoming).replace(/#1$/, "") === incoming && prefer.base === base) p.alignment = prefer.alignment;
        return p;
      });
      const res = await api.slipSheetApply(projectId, { pairs });
      setResult(res);
      // the canvas folds the server's write in (the same refresh an assistant write triggers)
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
    } catch (e) { setErr(e.message || String(e)); }
    finally { setBusy(false); }
  }

  return (
    <div className="slp-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose?.(); }}>
      <div className="slp-dialog" role="dialog" aria-modal="true" aria-label={tx("Slip-sheet")}>
        <header>
          <strong>{tx("Slip-sheet")}</strong>
          <span className="rvo-muted">{tx("carry takeoffs from the earlier sheets onto")}{" "}{files.join(", ")}</span>
          <div style={{ flex: 1 }} />
          <button className="rvo-close" onClick={onClose} disabled={busy}>{tx("✕ Close")}</button>
        </header>
        <div className="slp-body">
          {err && <p className="rvo-err" role="alert">{err}</p>}
          {!plan && !err && <p className="rvo-muted">{tx("Pairing the sheets…")}</p>}
          {plan && !result && (
            <>
              {!plan.indexed && <p className="rvo-muted" style={{ margin: 0 }}>{tx("The Plan Indexer has not read every page of this set, so some sheets have no number to pair by — pick the earlier sheet for each by hand.")}</p>}
              <table className="slp-table">
                <thead><tr><th>{tx("New sheet")}</th><th>{tx("Re-issues")}</th><th>{tx("Paired by")}</th><th style={{ textAlign: "right" }}>{tx("Takeoffs")}</th></tr></thead>
                <tbody>
                  {plan.pairs.map((r) => {
                    const b = pick[r.incoming] || "";
                    const auto = b && b === r.base;
                    return (
                      <tr key={r.incoming}>
                        <td><strong>{r.sheet_no || "—"}</strong> <span className="rvo-muted">{labelOf(r.incoming)}</span></td>
                        <td>
                          <select value={b} onChange={(e) => setPick({ ...pick, [r.incoming]: e.target.value })} aria-label={tx("Earlier sheet for {{labelOf}}", { labelOf: labelOf(r.incoming) })} name={`pair-${r.incoming}`}>
                            <option value="">{tx("— not a re-issue —")}</option>
                            {r.candidates?.length > 0 && <optgroup label={tx("Carry {{sheet_no}}", { sheet_no: r.sheet_no })}>
                              {plan.base_options.filter((o) => r.candidates.includes(o.key)).map((o) =>
                                <option key={`c-${o.key}`} value={o.key}>{o.sheet_no || "?"} · {labelOf(o.key)}{o.shapes ? ` (${o.shapes})` : ""}</option>)}
                            </optgroup>}
                            <optgroup label={tx("Earlier sheets")}>
                              {plan.base_options.filter((o) => !r.candidates?.includes(o.key)).map((o) =>
                                <option key={o.key} value={o.key}>{o.sheet_no || "?"} · {labelOf(o.key)}{o.shapes ? ` (${o.shapes})` : ""}</option>)}
                            </optgroup>
                          </select>
                          {r.reason && !auto && <div className="rvo-muted" style={{ marginTop: 3 }}>{r.reason}</div>}
                          {dupes.has(b) && <div className="rvo-err" style={{ marginTop: 3 }}>{tx("picked for two new sheets")}</div>}
                        </td>
                        <td>{b ? <span className={`slp-src${auto ? "" : " is-hand"}`}>{auto ? SOURCE[r.source] || r.source : tx("by hand")}{auto && r.source === "addendum" && r.confirmed === false ? " · unconfirmed" : ""}</span> : null}</td>
                        <td style={{ textAlign: "right" }}>{b ? shapesOn[b] || 0 : ""}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </>
          )}
          {result && (
            <div role="status">
              <p style={{ margin: "0 0 8px" }}><strong>{result.moved}</strong> {" "}<Tx k={"takeoff<0/> moved onto the new sheets; <1/> cross changed linework and wait in <2>Check after revision</2>"} c={[result.moved === 1 ? "" : "s", <strong className="rvo-flag">{result.flagged}</strong>, <em />]} />.</p>
              {(result.markups_moved + result.markups_flagged) > 0 && <p style={{ margin: "0 0 8px" }}>{result.markups_moved + result.markups_flagged} {" "}<Tx k={"markup<0/> moved with them"} c={[result.markups_moved + result.markups_flagged === 1 ? "" : "s"]} />{result.markups_flagged ? tx("; {{markups_flagged}} on changed linework are flagged to check", { markups_flagged: result.markups_flagged }) : ""}.</p>}
              {result.runs.map((run) => (
                <div key={run.id} style={{ marginBottom: 8 }}>
                  <div><strong>{labelOf(run.incoming)}</strong> <span className="rvo-muted"><Tx k={"from <0/> · <1/> compare · <2/> changed region"} c={[labelOf(run.base), run.method, run.regions]} />{run.regions === 1 ? "" : "s"}</span></div>
                  {run.scale_note && <div className="rvo-muted">{run.scale_note}</div>}
                  {run.skipped?.length > 0 && <div className="rvo-muted">{run.skipped.length}{" "}{tx("left where they were (")}{run.skipped[0].reason})</div>}
                  {run.notes?.map((n, i) => <div key={i} className="rvo-muted">{n}</div>)}
                </div>
              ))}
              <p className="rvo-muted" style={{ margin: 0 }}>{result.note}</p>
            </div>
          )}
        </div>
        <footer>
          {!result ? (
            <>
              <span className="rvo-muted">{chosen.length} {" "}<Tx k={"pair<0/> · <1/> takeoff<2/> to carry"} c={[chosen.length === 1 ? "" : "s", total, total === 1 ? "" : "s"]} /></span>
              <div style={{ flex: 1 }} />
              <button className="ot-btn ot-btn-sm" onClick={onClose} disabled={busy}>{tx("Cancel")}</button>
              <button className="ot-btn ot-btn-sm ot-btn-primary" onClick={carry} disabled={busy || !chosen.length || dupes.size > 0}>
                {busy ? tx("Comparing and carrying…") : tx("Carry takeoffs forward")}</button>
            </>
          ) : (
            <><div style={{ flex: 1 }} /><button className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => onApplied?.(result)}>{tx("Done")}</button></>
          )}
        </footer>
      </div>
    </div>
  );
}
