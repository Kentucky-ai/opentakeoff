// The result of one AI takeoff run, as a card instead of recited prose (audit #20): a quantity table per condition
// with what is kept and what is still suggested on the canvas now, every open item with "Show on sheet" and a way to
// resolve it in place, the questions the run raised (one counter, the Decisions tab's), and the next steps as buttons
// that act in the app. The numbers are the run's own (backend/procedures/receipt.py view); nothing here re-derives one.
//
// Used under a chat answer (link kind takeoff_result) and in the canvas launcher (AiTakeoffLauncher.jsx).
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { api } from "../../api.js";
import { assistantApi } from "./assistantApi.js";
import { conditionRows, fmtQty, nextAction, openItems, openLauncher, plainError, questionTally, sheetName } from "../../lib/assistantRun.js";
const SUITES_OPENED = new Set();   // runs whose suite already opened by itself in this window
import { evidenceWalk } from "../../lib/planEvidence.js";
import { encodeFocus } from "../../lib/decisionFocus.js";
import { canvasScales, pushCanvasScales, requestCalibrate, requestOpenEvidence, requestOpenSheet } from "../../lib/assistantContext.js";
import { keepAllTarget, requestProposals } from "../../lib/proposalReview.js";
import { keepSuggestions } from "./keepSuggestions.js";
import { answeredChoice, browserStore, rememberAnswer } from "../../lib/assistantMemory.js";
import { REVIEW } from "../../lib/vocabulary.js";
import { toast } from "../../lib/toast.js";
import { Ico } from "./icons.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const STATUS = { done: "Finished", none_proposed: "Finished", needs_scale: "Needs a scale", still_running: "Still reading",
                 stopped: "Stopped", failed: "Didn't finish", interrupted: "Interrupted", needs_model_ok: "Waiting for your OK" };
const TONE = { done: "ok", none_proposed: "ok", needs_scale: "warn", needs_model_ok: "warn", still_running: "run", stopped: "bad", failed: "bad", interrupted: "bad" };
const SHOWN = 6;

export default function RunResultCard({ card, projectId, runId = "", who = "", onRunAgain = null, live = true }) {
  const nav = useNavigate();
  const sheets = useMemo(() => (card?.sheets || []).map((s) => s.sheet_id).filter(Boolean), [card]);
  const [tally, setTally] = useState(null);
  const [questions, setQuestions] = useState(null);
  const [busy, setBusy] = useState("");
  const [allOpen, setAllOpen] = useState(false);
  const [hidden, setHidden] = useState(() => new Set());
  const memKey = runId || `${card?.trade}:${sheets.join(",")}`;
  const store = browserStore();

  const refresh = useCallback(() => {
    if (!projectId || !sheets.length) return;
    assistantApi.aiTakeoffTally(projectId, sheets).then(setTally).catch(() => setTally(null));
    if (card?.questions?.ids?.length) api.listQuestions(projectId).then((d) => setQuestions(d.questions || [])).catch(() => {});
  }, [projectId, sheets, card]);
  useEffect(() => {
    refresh();
    // Keep / Dismiss on the canvas, or the assistant writing, changes kept vs suggested: follow it
    const again = (e) => { if (!e.detail?.projectId || e.detail.projectId === projectId) setTimeout(refresh, 400); };
    window.addEventListener("otp:assistant-wrote", again);
    window.addEventListener("otp:canvas-saved", again);
    window.addEventListener("focus", again);
    return () => { window.removeEventListener("otp:assistant-wrote", again); window.removeEventListener("otp:canvas-saved", again); window.removeEventListener("focus", again); };
  }, [refresh, projectId]);

  // no early return before the hooks below (React error #300 blanked the page when a card had none)
  const rows = card ? conditionRows(card, tally) : [];
  const qs = questionTally(questions, card?.questions?.ids || []);
  const items = (card ? openItems(card) : []).filter((i) => !hidden.has(i.id) && !answeredChoice(store, who, memKey, i.id));
  const shown = allOpen ? items : items.slice(0, SHOWN);
  const actions = (card?.next_actions || []).map(nextAction).filter(Boolean);
  const status = card?.status || "done";
  const anySuggested = rows.some((r) => r.suggested > 0);

  // a takeoff read with the company's model: its suite (Walls / Windows) opens on the sheet, the legend / schedule below
  const openSuite = (a) => {
    if (a.sheet_id) openSheet(a.sheet_id);
    const ev = new CustomEvent("otp:open-suite", { detail: { projectId, kind: a.suite, sheetId: a.sheet_id }, cancelable: true });
    if (window.dispatchEvent(ev)) nav(`/projects/${encodeURIComponent(projectId)}/canvas${a.sheet_id ? `?sheet=${encodeURIComponent(a.sheet_id)}` : ""}`);
  };
  useEffect(() => {   // it opens by itself when the result arrives (once per run in this window: an old card never reopens it)
    if (!card || !live) return;   // a card reloaded with an old Assistant conversation (live=false) only offers its buttons
    const want = actions.find((x) => x.kind === "open_suite");
    const key = `${projectId}|${card.run_id || ""}|${card.label}|${card.elapsed_s || ""}|${want?.suite || ""}`;
    if (want && !SUITES_OPENED.has(key)) { SUITES_OPENED.add(key); openSuite(want); }
  }); // eslint-disable-line react-hooks/exhaustive-deps
  if (!card) return null;
  const openSheet = (sheetId) => {
    if (!sheetId) return;
    if (requestOpenSheet(projectId, sheetId)) return;
    nav(`/projects/${encodeURIComponent(projectId)}/canvas?sheet=${encodeURIComponent(sheetId)}`);
  };
  // every place the item sits, in one walk (◀ ▶ on the canvas evidence bar step through them)
  const showOnSheet = (item) => {
    const spots = item.spots?.length ? item.spots : item.at ? [{ sheet_id: item.sheet_id, sheet_label: item.sheet_label, at: item.at }] : [];
    const focus = evidenceWalk(spots.map((s, k) => ({ title: spots.length > 1 ? tx("{{text}} ({{v1}} of {{length}})", { text: item.text, v1: k + 1, length: spots.length }) : item.text,
      citations: [{ sheet_id: s.sheet_id, sheet_label: s.sheet_label, bbox_norm: s.at, text: item.text }] })));
    if (!focus) { openSheet(item.sheet_id); return; }
    if (!requestOpenEvidence(projectId, focus)) nav(`/projects/${encodeURIComponent(projectId)}/canvas?focus=${encodeFocus(focus)}`);
  };
  const runAgain = (approve = null) => {
    if (onRunAgain) { onRunAgain(card.trade, sheets, approve); return; }
    const href = openLauncher({ projectId, trade: card.trade, sheets, autostart: true, approve });
    if (href) nav(href);
  };
  const resolved = (item, label, note) => {
    rememberAnswer(store, who, memKey, item.id, label);
    setHidden((h) => new Set([...h, item.id]));
    if (note) toast.success(note);
  };
  const answer = async (item, key, label) => {
    setBusy(item.id);
    try {
      const out = await api.answerQuestion(projectId, item.question_id, { choice: key });
      setQuestions(out.questions || questions);
      const q = (out.questions || []).find((x) => x.id === item.question_id);
      resolved(item, label, q && q.choice !== q.carried
        ? tx("Answered: {{label}}. It differs from what the estimate carries — apply it from Questions.", { label }) : `Answered: ${label}.`);
      if (q && q.choice !== q.carried) toast.info(tx("Apply the answer to the estimate?"), { key: `apply:${q.id}`,
        action: { label: tx("Open Questions"), onClick: () => nav(`/projects/${encodeURIComponent(projectId)}#questions`) } });
    } catch (e) {
      toast.error(tx("Couldn't save the answer: {{plainError}}", { plainError: plainError(e, tx("the server didn't take it")) }), { action: { label: tx("Retry"), onClick: () => answer(item, key, label) } });
    } finally { setBusy(""); }
  };
  // Keep all: this run's sheets' suggestions, through the canvas's own Keep when it is open (else the same Keep on the
  // server); flagged ones stay for a look, as on the canvas
  const keepAll = async () => {
    setBusy("keep_all");
    try { if (await keepSuggestions(projectId, (list) => keepAllTarget(list, sheets), "Keep all (run result)")) refresh(); }
    finally { setBusy(""); }
  };
  const dismissShape = (item) => {
    const r = requestProposals(projectId, "reject", { ids: item.shape_ids || [item.shape_id] });
    if (!r) { showOnSheet(item); toast.info(tx("Open on the sheet: select it and press Dismiss.")); return; }
    if (r.refused) { toast.warn(r.refused); return; }
    resolved(item, REVIEW.dismiss, tx("Dismissed the suggestion. Undo is on the canvas."));
  };
  const act = async (a) => {
    if (a.kind === "confirm_scale") {
      setBusy(a.kind);
      try {
        await api.confirmScale(projectId, a.sheet_id, a.scale);
        window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
        toast.success(tx("Scale set on {{sheetName}}: {{scale}}. Running the takeoff again.", { sheetName: sheetName(card.sheets.find((s) => s.sheet_id === a.sheet_id) || { sheet_id: a.sheet_id }), scale: a.scale }));
        runAgain();
      } catch (e) {
        toast.error(tx("Couldn't set the scale: {{plainError}}", { plainError: plainError(e) }), { action: { label: tx("Open the sheet"), onClick: () => openSheet(a.sheet_id) } });
      } finally { setBusy(""); }
      return;
    }
    if (a.kind === "calibrate") {
      const sid = a.sheet_id || sheets[0];
      // the canvas already holds a scale the person picked for it: that is the scale; run again with it
      const held = Object.keys(canvasScales(projectId)).some((k) => k.replace(/#1$/, "") === String(sid || "").replace(/#1$/, ""));
      if (held) {
        setBusy(a.kind);
        try {
          const pushed = await pushCanvasScales(projectId, [sid], api.confirmScale);
          if (pushed.length) { toast.success(tx("Using the scale set on the sheet. Running the takeoff again.")); runAgain(); return; }
        } finally { setBusy(""); }
      }
      if (!requestCalibrate(projectId, sid)) nav(`/projects/${encodeURIComponent(projectId)}/canvas${sid ? `?sheet=${encodeURIComponent(sid)}&calibrate=1` : ""}`);
      else toast.info(tx("Click two ends of a known dimension on the sheet to set its scale."), { key: "calibrate" });
      return;
    }
    if (a.kind === "review_suggestions") { openSheet(a.sheet_id || sheets[0]); return; }
    if (a.kind === "run_again") { runAgain(); return; }
    if (a.kind === "approve_model") {
      // the button is the confirm and shows the price: the server never charges past it (max_usd)
      runAgain({ models_ok: true, ...(a.estimate_usd != null ? { max_usd: a.estimate_usd } : {}) });
      return;
    }
    if (a.kind === "open_suite") { openSuite(a); return; }
    if (a.kind === "open_decisions") nav(`/projects/${encodeURIComponent(projectId)}#decisions`);
  };

  return (
    <section className={`as-run as-run-${TONE[status] || "ok"}`} aria-label={`${card.label} result`} data-testid="run-result">
      <header className="as-run-head">
        <span className="as-run-ico" aria-hidden="true">{TONE[status] === "ok" ? Ico.check(14) : Ico.warn(14)}</span>
        <span className="as-run-title">
          <strong>{card.label}</strong>
          <span>{(card.sheets || []).map(sheetName).join(", ")}{card.elapsed_s ? " " + tx("· {{elapsed_s2}} s", { elapsed_s2: Math.round(card.elapsed_s) }) : ""}</span>
        </span>
        <span className="as-run-status">{STATUS[status] || status}</span>
      </header>
      <p className="as-run-summary">{card.summary}</p>
      {card.rejected_sheets?.length > 0 && (
        <p className="as-run-note">{card.rejected_sheets.map((s) => tx("{{label}} was not used: {{why}}.", { label: s.label, why: s.why })).join(" ")}</p>
      )}

      {rows.length > 0 && (
        <div className="as-run-table-wrap">
          <table className="as-run-table">
            <caption className="ot-sr">{tx("Quantities by condition")}</caption>
            <thead><tr><th scope="col">{tx("Condition")}</th><th scope="col">{tx("This run")}</th><th scope="col">{REVIEW.kept}</th><th scope="col">{REVIEW.pending}</th></tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.code}:${r.unit}:${i}`}>
                  <th scope="row" title={r.notes.join("; ") || undefined}>{r.code}</th>
                  <td title={r.order_qty != null ? tx("Order {{qty}} {{unit}} with {{v1}}% waste", { qty: fmtQty(r.order_qty, r.unit), unit: r.unit, v1: r.waste_pct || 0 }) : undefined}>
                    {fmtQty(r.qty, r.unit)} {r.unit}</td>
                  <td>{r.kept == null ? "—" : `${fmtQty(r.kept, r.unit)} ${r.unit}`}</td>
                  <td className={r.suggested > 0 ? "is-pending" : undefined}>{r.suggested == null ? "—" : `${fmtQty(r.suggested, r.unit)} ${r.unit}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {anySuggested && <small className="as-run-fine">{tx("Only kept quantities reach the estimate.")}{" "}
            <button type="button" className="as-mini" disabled={busy === "keep_all"} onClick={keepAll}
              title={tx("Keep this run's suggestions, as Keep on the canvas does; flagged ones stay for a look")}>{busy === "keep_all" ? tx("Working…") : tx("Keep all")}</button></small>}
        </div>
      )}
      {card.measured_without_shapes?.map((m) => <p key={m.kind} className="as-run-note">{m.kind}: {fmtQty(m.sf, "SF")}{" "}{tx("SF measured, not drawn.")}</p>)}

      {qs.total > 0 && (
        <button type="button" className="as-run-questions" onClick={() => nav(`/projects/${encodeURIComponent(projectId)}#decisions`)}>
          {qs.open > 0 ? tx("Review {{open}} {{v1}}", { open: qs.open, v1: qs.open === 1 ? REVIEW.question.toLowerCase() : REVIEW.questions.toLowerCase() }) : tx("All {{total}} questions answered", { total: qs.total })}
          <span aria-hidden="true"> →</span>
        </button>
      )}

      {items.length > 0 && (
        <div className="as-run-open">
          <h4>{tx("Still open")}{" "}<span>({items.length})</span></h4>
          <ul>
            {shown.map((item) => (
              <li key={item.id} data-kind={item.kind}>
                <span className="as-run-open-text">{item.text}{item.sheet_label ? <small> · {item.sheet_label}</small> : null}</span>
                <span className="as-run-open-acts">
                  {item.sheet_id && <button type="button" className="as-mini" onClick={() => showOnSheet(item)}>{tx("Show on sheet")}</button>}
                  {item.kind === "question" && item.question_id && item.options?.slice(0, 4).map((label, k) => (
                    <button key={label} type="button" className="as-mini as-mini-choice" disabled={busy === item.id}
                      onClick={() => answer(item, String.fromCharCode(65 + k), label)}>{label}</button>
                  ))}
                  {item.shape_ids?.length > 0 && item.kind === "excluded_still_on_canvas" && (
                    <button type="button" className="as-mini" onClick={() => dismissShape(item)}>{REVIEW.dismiss}</button>
                  )}
                  {item.kind !== "question" && !(item.shape_ids?.length > 0 && item.kind === "excluded_still_on_canvas") && (
                    <button type="button" className="as-mini" onClick={() => resolved(item, "seen")} title={tx("Hide this item; it stays in the run's history")}>{tx("Got it")}</button>
                  )}
                </span>
              </li>
            ))}
          </ul>
          {items.length > SHOWN && <button type="button" className="as-link-btn" onClick={() => setAllOpen(!allOpen)}>{allOpen ? tx("Show fewer") : tx("Show all {{length}}", { length: items.length })}</button>}
        </div>
      )}

      {card.not_saved?.count > 0 && (
        <div className="as-run-unsaved" role="status">
          <strong>{card.not_saved.count} {" "}<Tx k={"item<0/> not saved"} c={[card.not_saved.count === 1 ? " was" : "s were"]} /></strong>
          <span>{" "}{tx("— a save problem, not something missing from the drawings:")}{" "}{card.not_saved.reasons.map((r) => r.why).join("; ")}.</span>
        </div>
      )}

      {card.checks?.length > 0 && (
        <details className="as-run-checks">
          <summary>{tx("Checked against the documents (")}{card.checks.reduce((n, c) => n + c.count, 0)})</summary>
          <ul>{card.checks.map((c) => <li key={c.kind}>{c.text}: {c.count} ({c.names.join(", ")}{c.count > c.names.length ? ", …" : ""})</li>)}</ul>
        </details>
      )}

      {actions.length > 0 && (
        <div className="as-run-next" role="group" aria-label={tx("Next steps")}>
          {actions.map((a, i) => (
            <button key={`${a.kind}:${i}`} type="button" className={`as-btn${i === 0 ? " as-btn-primary" : " as-btn-quiet"}`}
              disabled={busy === a.kind} onClick={() => act(a)}>{busy === a.kind ? tx("Working…") : a.label}</button>
          ))}
        </div>
      )}
    </section>
  );
}
