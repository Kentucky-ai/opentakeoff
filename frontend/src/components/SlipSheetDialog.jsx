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
import { carrySummary, nameSheetsIn, numbered, withoutNumber } from "../lib/carryFit.js";
import { noteText } from "../lib/revisionText.js";
import { canCarry, markupsText, movedText, pairsText, resultNoteText, rowNumber, rowReasonText, runText, scaleNoteText, skippedText, sourceText } from "../lib/slipSheetText.js";

// numberOf(key): the sheet number the app already has for a page (the canvas's sheet index and page labels), for a row
// the plan has no number for — shown, and never called "no sheet number read" (P3)
export default function SlipSheetDialog({ projectId, files, prefer = null, labelOf = (k) => k, numberOf = null, onClose, onApplied , checking = false}) {
  const [plan, setPlan] = useState(null);
  const [pick, setPick] = useState({});           // incoming key → base key ("" = not a re-issue)
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [result, setResult] = useState(null);
  const [progress, setProgress] = useState(null);   // {done, total, current} while the server compares the pairs (B53)
  const [undone, setUndone] = useState(null);       // the carry taken back from this dialog (plan 1.8)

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
  // every sheet the plan names, with its number: the result and the server's notes read "A2.1 clinic_bid_set p.3", never
  // "clinic_bid_set.pdf#3" or a file and page with no number (verify-a H02 / verify-b H04 replays)
  const noOf = useMemo(() => Object.fromEntries([...(plan?.base_options || []).map((o) => [o.key, o.sheet_no]),
    ...(plan?.pairs || []).map((r) => [r.incoming, rowNumber(r, numberOf)])].filter(([, n]) => n)), [plan]);   // eslint-disable-line react-hooks/exhaustive-deps
  const nameOf = (k) => numbered(labelOf(k), noOf[k] || noOf[String(k || "").replace(/#1$/, "")]);
  const say = (text) => nameSheetsIn(text, [...Object.keys(noOf), ...(result?.runs || []).flatMap((r) => [r.base, r.incoming])], nameOf);
  const chosen = Object.entries(pick).filter(([, b]) => b);
  const dupes = new Set(chosen.map(([, b]) => b).filter((b, i, a) => a.indexOf(b) !== i));
  const total = chosen.reduce((n, [, b]) => n + (shapesOn[b] || 0), 0);

  async function carry() {
    setBusy(true); setErr(""); setProgress(null);
    const progressId = `slp${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
    let polling = true;
    const poll = async () => {
      while (polling) {
        await new Promise((r) => setTimeout(r, 350));
        if (!polling) break;
        try { const p = await api.slipSheetProgress(projectId, progressId); if (polling && p?.total) setProgress(p); } catch { /* progress is a courtesy */ }
      }
    };
    poll();
    try {
      const pairs = chosen.map(([incoming, base]) => {
        const p = { base, incoming };
        if (prefer?.alignment && String(prefer.incoming).replace(/#1$/, "") === incoming && prefer.base === base) p.alignment = prefer.alignment;
        return p;
      });
      const res = await api.slipSheetApply(projectId, { pairs, progress_id: progressId, ...(Number.isInteger(plan?.rev) ? { base_rev: plan.rev } : {}) });
      setResult(res);
      // the canvas folds the server's write in (the same refresh an assistant write triggers), and records one history
      // step for the carry so Ctrl+Z takes it back (B30)
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
      if (res?.carry_id) window.dispatchEvent(new CustomEvent("otp:carry-applied", { detail: { projectId, carryId: res.carry_id, pairs, summary: carrySummary(res) } }));
    } catch (e) { setErr(e.message || String(e)); }
    finally { polling = false; setBusy(false); setProgress(null); }
  }

  async function undoCarry() {
    if (!result?.carry_id) return;
    setBusy(true); setErr("");
    try {
      const r = await api.slipSheetUndo(projectId, result.carry_id);
      setUndone(r);
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
      window.dispatchEvent(new CustomEvent("otp:carry-undone", { detail: { projectId, carryId: result.carry_id } }));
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
              {!plan.indexed && (plan.free_numbers || plan.pairs.some((r) => !rowNumber(r, numberOf))) && (plan.free_numbers
                ? <p className="rvo-muted" style={{ margin: 0 }}>{tx("Sheet numbers were read on this computer. Confirm the suggested pairs in Documents › Addenda, or pick the earlier sheet for each here.")}</p>
                : plan.free
                  // free and nothing numbered (a scan has no text to read): not the Plan Indexer's doing (verify-a H03 replay)
                  ? <p className="rvo-muted" style={{ margin: 0 }}>{tx("No sheet number was read on this computer for these pages (a scan has no text to read): pick the earlier sheet for each by hand, or keep the pair the addendum record made.")}</p>
                  : <p className="rvo-muted" style={{ margin: 0 }}>{tx("The Plan Indexer has not read every page of this set, so some sheets have no number to pair by — pick the earlier sheet for each by hand.")}</p>)}
              <table className="slp-table">
                <thead><tr><th>{tx("New sheet")}</th><th>{tx("Re-issues")}</th><th>{tx("Paired by")}</th><th style={{ textAlign: "right" }}>{tx("Takeoffs")}</th></tr></thead>
                <tbody>
                  {plan.pairs.map((r) => {
                    const b = pick[r.incoming] || "";
                    const auto = b && b === r.base;
                    const no = rowNumber(r, numberOf);
                    return (
                      <tr key={r.incoming}>
                        <td><strong>{no || "—"}</strong> <span className="rvo-muted">{withoutNumber(labelOf(r.incoming), no)}</span></td>
                        <td>
                          <select value={b} onChange={(e) => setPick({ ...pick, [r.incoming]: e.target.value })} aria-label={tx("Earlier sheet for {{labelOf}}", { labelOf: labelOf(r.incoming) })} name={`pair-${r.incoming}`}>
                            <option value="">{tx("— not a re-issue —")}</option>
                            {r.candidates?.length > 0 && <optgroup label={tx("Carry {{sheet_no}}", { sheet_no: r.sheet_no })}>
                              {plan.base_options.filter((o) => r.candidates.includes(o.key)).map((o) =>
                                <option key={`c-${o.key}`} value={o.key}>{nameOf(o.key)}{o.shapes ? ` (${o.shapes})` : ""}</option>)}
                            </optgroup>}
                            <optgroup label={tx("Earlier sheets")}>
                              {plan.base_options.filter((o) => !r.candidates?.includes(o.key)).map((o) =>
                                <option key={o.key} value={o.key}>{nameOf(o.key)}{o.shapes ? ` (${o.shapes})` : ""}</option>)}
                            </optgroup>
                          </select>
                          {r.reason && !auto && <div className="rvo-muted" style={{ marginTop: 3 }}>{rowReasonText(r.reason, no)}</div>}
                          {dupes.has(b) && <div className="rvo-err" style={{ marginTop: 3 }}>{tx("picked for two new sheets")}</div>}
                        </td>
                        <td>{b ? <span className={`slp-src${auto ? "" : " is-hand"}`}>{sourceText(r.source, { auto, confirmed: r.confirmed })}</span> : null}</td>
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
              {carrySummary(result) && <p style={{ margin: "0 0 8px" }} data-testid="carry-summary">{carrySummary(result)}</p>}
              {undone && <p className="rvo-note" data-testid="carry-undone" style={{ margin: "0 0 8px" }}>{tx("Carry undone: the takeoffs are back where they were and its suggestions are gone. The addendum record and its pairing stay.")}</p>}
              <p style={{ margin: "0 0 8px" }} data-testid="carry-moved">{movedText(result.moved, result.flagged)}</p>
              {(result.markups_moved + result.markups_flagged) > 0 && <p style={{ margin: "0 0 8px" }}>{markupsText(result.markups_moved + result.markups_flagged, result.markups_flagged)}</p>}
              {result.runs.map((run) => (
                <div key={run.id} style={{ marginBottom: 8 }}>
                  <div><strong>{nameOf(run.incoming)}</strong> <span className="rvo-muted">{runText(nameOf(run.base), run.method, run.regions)}</span></div>
                  {run.scale_note && <div className="rvo-muted">{scaleNoteText(say(run.scale_note))}</div>}
                  {run.skipped?.length > 0 && <div className="rvo-muted">{skippedText(run.skipped)}</div>}
                  {run.notes?.map((n, i) => <div key={i} className="rvo-muted">{noteText(say(n))}</div>)}
                </div>
              ))}
              <p className="rvo-muted" style={{ margin: 0 }}>{resultNoteText(result.note)}</p>
            </div>
          )}
        </div>
        <footer>
          {!result ? (
            <>
              <span className="rvo-muted">{pairsText(chosen.length, total)}</span>
              <div style={{ flex: 1 }} />
              <button className="ot-btn ot-btn-sm" onClick={onClose} disabled={busy}>{tx("Cancel")}</button>
              <button className="ot-btn ot-btn-sm ot-btn-primary" onClick={carry} disabled={!canCarry({ busy, checking, pairs: chosen.length, dupes: dupes.size, takeoffs: total })}>
                {checking && !busy ? tx("Checking how the sheets line up…") : busy ? (progress?.total > 1 && progress.state === "running"
                  ? tx("Comparing {{done}} of {{total}} · {{sheet}}", { done: Math.min(progress.total, (progress.done || 0) + 1), total: progress.total, sheet: progress.current ? nameOf(progress.current) : "" })
                  : progress?.state === "reading" ? tx("Reading the sheets' text…") : tx("Comparing and carrying…")) : tx("Carry takeoffs forward")}</button>
            </>
          ) : (
            <>
              {!undone && result.carry_id && <button className="ot-btn ot-btn-sm" onClick={undoCarry} disabled={busy} data-testid="carry-undo"
                title={tx("Put the takeoffs back where they were and drop the suggestions this carry made; the addendum record stays")}>{tx("Undo carry")}</button>}
              <div style={{ flex: 1 }} /><button className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => (undone ? onClose?.() : onApplied?.(result))} disabled={busy}>{tx("Done")}</button>
            </>
          )}
        </footer>
      </div>
    </div>
  );
}
