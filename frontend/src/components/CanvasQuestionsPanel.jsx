// The canvas's Questions panel: what the documents leave open, beside the plan it is about. One card per question —
// what the plans say, what the estimate carries meanwhile, the options — with Show on plan (frames the cited box),
// Send as RFI (backend/questions_api.py send_as_rfi: an RFI draft on the estimate) and the answer itself. Tabs: Open,
// Sent as RFI (asked, waiting), Answered. Reads and writes the same /questions route the Questions page uses, so the
// two never disagree. Never a gate: an open question only says what the estimate carries until it is answered.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";
import { questionSpots } from "../lib/decisionFocus.js";
import { questionPanelTab, questionRfiLabel } from "../lib/projectNav.js";
import { Icon } from "../brand/icons.jsx";

const TABS = [["open", "Open"], ["rfi", "Sent as RFI"], ["answered", "Answered"]];
const tabOf = questionPanelTab;
const sheetRef = (q) => { const s = questionSpots(q)[0]; return s ? (s.label || s.sheet_id || "").replace(/\.pdf#\d+$/i, "") : ""; };

export function useProjectQuestions(projectId, { poll = 0 } = {}) {
  const [data, setData] = useState(null);
  const load = useCallback(async () => {
    if (!projectId) return;
    try { setData(await api.listQuestions(projectId)); } catch { /* the panel says it could not read them */ setData((d) => d || { questions: [], error: true }); }
  }, [projectId]);
  useEffect(() => { load(); if (!poll) return undefined; const t = setInterval(load, poll); return () => clearInterval(t); }, [load, poll]);
  return { data, reload: load, setData };
}

function Card({ q, n, on, expanded, onToggle, busy, onShow, onSend, onAnswer, refEl, sheetLabel }) {
  const [pick, setPick] = useState(q.choice || "");
  const carried = (q.options || []).find((o) => o.key === q.carried);
  const answered = (q.options || []).find((o) => o.key === q.choice);
  const spot = questionSpots(q)[0];
  const where = (spot && sheetLabel?.(spot.sheet_id)) || sheetRef(q);
  const canShow = questionSpots(q).length > 0;
  const state = q.status === "decided" ? tx("Answered: {{a}}", { a: answered ? answered.label : q.note || tx("yes") })
    : q.rfi_id ? questionRfiLabel(q.rfi_stage) : carried ? tx("Carrying: {{c}}", { c: carried.label }) : "";
  return (
    <article className={`qp-q${on ? " is-on" : ""}${expanded ? " is-open" : ""}`} data-q={q.id} ref={refEl}>
      <button type="button" className="qp-q-row" aria-expanded={expanded} onClick={onToggle}>
        <span className={`qp-num${q.rfi_id ? " is-rfi" : ""}${q.status === "decided" ? " is-done" : ""}`} aria-hidden><span>{n}</span></span>
        <span className="qp-q-t">
          <b>{q.title}</b>
          <span className="qp-q-meta">
            {where && <span className="qp-where">{where}</span>}
            {q.rank > 0 && q.status !== "decided" && <span className="qp-blk">{tx("Blocks the bid")}</span>}
            {!expanded && state && <span className="qp-state">{state}</span>}
          </span>
        </span>
        <Icon name={expanded ? "chevronDown" : "chevronRight"} size={14} />
      </button>
      {expanded && (
        <div className="qp-q-body">
          {q.context && <p className="qp-says">{q.context}</p>}
          {q.status === "decided" ? (
            <div className="qp-answer"><span className="qp-lab">{tx("Answer")}</span>{answered ? answered.label : q.note || tx("Answered")}{q.note && answered ? ` — ${q.note}` : ""}</div>
          ) : (q.options || []).length > 0 && (
            <div className="qp-opts" role="radiogroup" aria-label={tx("Answer")}>
              {q.options.map((o) => (
                <label key={o.key} className={`qp-opt${o.key === q.carried ? " is-carried" : ""}`} title={o.detail || undefined}>
                  <input type="radio" name={`qp-${q.id}`} value={o.key} checked={pick === o.key} onChange={() => setPick(o.key)} />
                  <span>{o.label}{o.key === q.carried && <b>{tx("carried for now")}</b>}</span>
                </label>
              ))}
            </div>
          )}
          <div className="qp-acts">
            {q.status !== "decided" && (q.options || []).length > 0 && (
              <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!pick || busy} onClick={() => onAnswer(pick)}>{tx("Answer")}</button>
            )}
            {q.status !== "decided" && !q.rfi_id && (
              <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={onSend}>{tx("Send as RFI")}</button>
            )}
            {q.status !== "decided" && q.rfi_id && <span className="qp-wait"><Icon name="calendar" size={12} />{questionRfiLabel(q.rfi_stage)}</span>}
            {q.status === "decided" && <button type="button" className="qp-link" disabled={busy} onClick={() => onAnswer("")}>{tx("Reopen")}</button>}
            {canShow && <button type="button" className="qp-icon" onClick={onShow} title={tx("Show on plan")} aria-label={tx("Show on plan")}><Icon name="pin" size={14} /></button>}
          </div>
        </div>
      )}
    </article>
  );
}

// Questions and Scope drop down from their toggle in the sheet row like a menu: right edge on the button's, never over
// the Conditions column, only as tall as its rows. A click outside it or Escape closes it.
export function useDropAnchor(selector, open, onClose) {
  const [pos, setPos] = useState(null);
  useLayoutEffect(() => {
    if (!open) return undefined;
    const place = () => {
      const b = document.querySelector(selector)?.getBoundingClientRect();
      if (!b) { setPos(null); return; }
      const col = document.querySelector(".cv-cond-col");
      const c = col && col.offsetParent ? col.getBoundingClientRect() : null;
      const right = Math.min(b.right, (c ? c.left : window.innerWidth) - 8);
      const w = Math.max(300, Math.min(380, right - 12));
      setPos({ top: b.bottom + 6, left: Math.max(12, right - w), width: w });
    };
    place();
    // the Conditions column widens when Scope docks in it: keep the dropdown off it
    const col = document.querySelector(".cv-cond-col");
    const ro = col && typeof ResizeObserver !== "undefined" ? new ResizeObserver(place) : null;
    ro?.observe(col);
    window.addEventListener("resize", place);
    return () => { ro?.disconnect(); window.removeEventListener("resize", place); };
  }, [selector, open]);
  // registered once per opening, reading onClose through a ref (retest G9: Esc did nothing). The canvas re-renders while a
  // key is dispatched, and onClose is a new function each render: a listener keyed on it was removed and added again in the
  // middle of the Escape's dispatch, and a listener added during dispatch is not called for that event.
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === "Escape" && !e.target.closest?.("input, textarea, select")) closeRef.current?.(); };
    const down = (e) => {
      const t = e.target;
      if (!t.closest?.(".qp:not(.sp-docked), [data-questions-toggle], .cv-popover, [role=dialog]")) closeRef.current?.();
    };
    window.addEventListener("keydown", key);
    window.addEventListener("pointerdown", down, true);
    return () => { window.removeEventListener("keydown", key); window.removeEventListener("pointerdown", down, true); };
  }, [open]);
  return pos ? { top: pos.top, left: pos.left, width: pos.width, maxHeight: `min(540px, calc(100vh - ${Math.round(pos.top) + 96}px))` } : undefined;
}

export default function CanvasQuestionsPanel({ projectId, questions, open, onClose, onFocus, focusId = "", onEstimateRfis, sheetLabel }) {
  const { data, reload, setData } = questions;
  const list = useMemo(() => data?.questions || [], [data]);
  const [tab, setTab] = useState("open");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const refs = useRef(new Map());
  const counts = useMemo(() => Object.fromEntries(TABS.map(([k]) => [k, list.filter((q) => tabOf(q) === k).length])), [list]);
  const number = useMemo(() => new Map(list.map((q, i) => [q.id, i + 1])), [list]);
  const drop = useDropAnchor("[data-questions-toggle]", open, onClose);
  const [openId, setOpenId] = useState("");
  // a pin or a Scope row opens the panel on the tab that holds its question, the card framed
  useEffect(() => {
    if (!open || !focusId) return;
    const q = list.find((x) => x.id === focusId);
    if (q) setTab(tabOf(q));
    requestAnimationFrame(() => refs.current.get(focusId)?.scrollIntoView({ block: "nearest", behavior: "smooth" }));
  }, [open, focusId, list]);
  if (!open) return null;
  const shown = list.filter((q) => tabOf(q) === tab);
  // one question open at a time: the one a pin or Scope row pointed at, else the first; a click on its row folds it
  const openOne = openId === "-" ? "" : openId && shown.some((q) => q.id === openId) ? openId : focusId && shown.some((q) => q.id === focusId) ? focusId : shown[0]?.id || "";
  const show = (q) => { const spots = questionSpots(q); if (spots.length) onFocus?.({ q: q.id, n: number.get(q.id) || 0, title: q.title || "", spots, i: 0 }); };
  const act = async (q, fn) => {
    setBusy(q.id); setErr("");
    try { const out = await fn(); if (out?.questions) setData(out); else await reload(); }
    catch (e) { setErr(e?.message || tx("That did not save.")); }
    finally { setBusy(""); }
  };
  const send = (q) => act(q, async () => { const out = await api.sendQuestionAsRfi(projectId, q.id, { base_rev: data?.rev }); onEstimateRfis?.(); return out; });
  const answer = (q, choice) => act(q, () => api.answerQuestion(projectId, q.id, { choice }, data?.rev));
  return (
    <aside className="qp" data-canvas-questions aria-label={tx("Questions")} style={drop}>
      <div className="qp-top">
        <b title={tx("What the documents leave open. The estimate keeps moving on what it carries.")}>{tx("Questions")}</b>
        <button type="button" className="qp-x" onClick={onClose} aria-label={tx("Close")}><Icon name="close" size={16} /></button>
      </div>
      <div className="qp-tabs" role="tablist">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" role="tab" className="qp-tab" aria-selected={tab === k} onClick={() => setTab(k)}>{tx(label)}<i>{counts[k]}</i></button>
        ))}
      </div>
      <div className="qp-body">
        {err && <p className="sp-where" role="alert" style={{ color: "var(--c-danger)" }}>{err}</p>}
        {data == null ? <div className="qp-empty">{tx("Reading the questions…")}</div>
          : data.error ? <div className="qp-empty"><b>{tx("Could not read the questions")}</b><button type="button" className="qp-link" onClick={reload}>{tx("Try again")}</button></div>
          : shown.length === 0 ? (
            <div className="qp-empty"><b>{tab === "open" ? tx("Nothing open") : tab === "rfi" ? tx("No RFIs out") : tx("Nothing answered yet")}</b>
              {tab === "open" && <span>{tx("Questions appear here when the plans, schedules or specs leave something to decide.")}</span>}</div>
          ) : (
            <div className="qp-list">
              {shown.map((q) => (
                <Card key={q.id} q={q} sheetLabel={sheetLabel} n={number.get(q.id)} on={q.id === focusId} busy={busy === q.id}
                  expanded={q.id === openOne} onToggle={() => setOpenId(q.id === openOne ? "-" : q.id)}
                  refEl={(el) => { if (el) refs.current.set(q.id, el); else refs.current.delete(q.id); }}
                  onShow={() => show(q)} onSend={() => send(q)} onAnswer={(c) => answer(q, c)} />
              ))}
            </div>
          )}
      </div>
      <div className="qp-foot">
        <a className="qp-link" href={`#questions`} onClick={onClose}>{tx("All questions")}</a>
      </div>
    </aside>
  );
}
