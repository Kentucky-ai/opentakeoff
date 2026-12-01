// The quantity QA review queue's pieces, shared by the canvas (review panel, pins) and the Overview: one flag's row
// with its next step, the form that raises a flag, and the Overview's compact "Quantity checks" section.
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { api, errorMessage } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { toast } from "../lib/toast.js";
import { bounded, defaultDue, dueText, localInput, overlapRow, overlapSummary, qaSort, qaStatus } from "../lib/quantityQa.js";
import "../styles/quantityQa.css";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const SEVERITY = [["low", "Low"], ["medium", "Medium"], ["high", "High"]];
const tone = (item) => (item.status === "approved" ? "ok" : item.overdue ? "danger" : item.status === "resolved" || item.status === "open" ? "needs" : undefined);
const firstName = (name) => String(name || "").trim().split(/\s+/)[0] || "";

/** One flag: what, who, when, its state, and the one step the reader can take next. */
export function QaRow({ item, projectId, onChanged, onShow, focused = false }) {
  const [mode, setMode] = useState(null);   // "resolve" | "reopen"
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const step = async (action, body = {}) => {
    setBusy(true); setError("");
    try {
      const r = await api.qaStep(projectId, item.id, action, body);
      setMode(null); setNote("");
      const it = r.item;
      toast(action === "approve" ? (it.status === "approved" ? tx("Approved {{v1}}.", { v1: it.target?.label || tx("the flag") }) : tx("Signed off. A teammate who didn't change it still has to approve."))
        : action === "resolve" ? tx("Resolved. {{v1}} is asked to approve.", { v1: firstName(it.created_by_name) || tx("The flagger") }) : action === "reopen" ? tx("Sent back to the assignee.") : tx("Withdrawn."),
      { tone: action === "approve" && it.status === "approved" ? "positive" : "info", key: `qa-${item.id}` });
      onChanged?.(r);
    } catch (e) { setError(errorMessage(e?.detail ?? e?.message, tx("That didn't go through."))); }
    finally { setBusy(false); }
  };
  const can = item.can || {};
  const who = item.status === "open" ? `For ${item.mine ? "you" : item.assignee_name || "a teammate"}` : "";
  const last = (item.thread || []).slice(-1)[0];
  return (
    <li className="qq-row" data-focus={focused || undefined} id={`qa-${item.id}`}>
      <div className="qq-row-top">
        <span className="qq-sev" data-sev={item.severity}>{SEVERITY.find(([k]) => k === item.severity)?.[1] || tx("Medium")}</span>
        <span className="qq-row-title" title={item.target?.label}>{item.target?.label || tx("Measurement")}</span>
        <span className="qq-status" data-tone={tone(item)}>{qaStatus(item)}</span>
      </div>
      <div className="qq-row-note">“{item.note}” — {item.created_by_name || "a teammate"}</div>
      {item.status === "open" && <div className="qq-row-meta">{[who, dueText(item.due_at)].join(" · ")}</div>}
      {last && last.action !== "flagged" && last.note && <div className="qq-row-note">{last.by_name}, {last.action}: {last.note}</div>}
      {item.target?.gone && <div className="qq-row-meta">{tx("The measurement was removed.")}</div>}
      {mode ? (
        <div className="qq-card-note" style={{ margin: "8px 0 0" }}>
          <label htmlFor={`qq-n-${item.id}`}>{mode === "resolve" ? tx("What you checked or changed") : tx("What still needs a look")}</label>
          <input id={`qq-n-${item.id}`} className="qq-input" value={note} autoFocus maxLength={1000} onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && note.trim().length >= 3) step(mode, { note }); if (e.key === "Escape") setMode(null); }}
            placeholder={mode === "resolve" ? tx("Retraced to the drawn run — 12 more") : tx("Still short of what the sheet shows")} />
          <div className="qq-row-actions" style={{ marginTop: 0 }}>
            <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || note.trim().length < 3} onClick={() => step(mode, { note })}>
              {mode === "resolve" ? tx("Resolve") : tx("Send back")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => setMode(null)}>{tx("Cancel")}</button>
          </div>
        </div>
      ) : (
        <div className="qq-row-actions">
          {onShow && item.target?.kind === "shape" && !item.target?.gone && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onShow(item)}>{tx("Show")}</button>}
          {!onShow && item.target?.href && !item.target?.gone && <Link className="ot-btn ot-btn-sm" to={item.target.href}>{item.target.kind === "shape" ? tx("Open on the canvas") : tx("Open the estimate")}</Link>}
          {can.resolve && <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setMode("resolve"); setNote(""); }}>{tx("Resolve")}</button>}
          {can.approve && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} title={item.approve_note || undefined}
            onClick={() => step("approve", {})}>{item.approve_note ? tx("Sign off") : tx("Approve")}</button>}
          {can.reopen && item.status !== "open" && <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setMode("reopen"); setNote(""); }}>{tx("Send back")}</button>}
        </div>
      )}
      {can.approve && item.approve_note && !mode && <div className="qq-row-meta">{item.approve_note}</div>}
      {error && <div className="qq-err" role="alert">{error}</div>}
    </li>
  );
}

/** Raise a flag: the note, who checks it, how serious, by when. `target` {kind, id, label}; `suggest` a user id. */
export function FlagForm({ projectId, target, team = [], me, suggest, onDone, onCancel }) {
  const others = team.filter((m) => m.user_id !== me);
  const [assignee, setAssignee] = useState(suggest && suggest !== me && team.some((m) => m.user_id === suggest) ? suggest : others[0]?.user_id || team[0]?.user_id || "");
  const [note, setNote] = useState("");
  const [severity, setSeverity] = useState("medium");
  const [due, setDue] = useState(() => localInput(defaultDue()));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e) => {
    e?.preventDefault();
    if (note.trim().length < 3 || !assignee) return;
    setBusy(true); setError("");
    try {
      const r = await api.qaCreate(projectId, { target: { kind: target.kind, id: target.id }, note: note.trim(), assignee, severity,
        due_at: due ? new Date(due).toISOString() : null });
      toast(tx("Flagged for {{v1}}. They'll see it in their notifications.", { v1: team.find((m) => m.user_id === assignee)?.name || "review" }), { tone: "positive", key: "qa-flag" });
      onDone?.(r);
    } catch (err) { setError(errorMessage(err?.detail ?? err?.message, tx("The flag wasn't saved."))); }
    finally { setBusy(false); }
  };
  return (
    <form className="qq-form" onSubmit={submit}>
      <label className="qq-form-row"><span>{tx("Check")}</span>
        <textarea className="qq-input" value={note} autoFocus maxLength={1000} onChange={(e) => setNote(e.target.value)}
          placeholder={tx("Check this — looks short against the sheet")} /></label>
      <label className="qq-form-row"><span>{tx("Assign to")}</span>
        <select className="qq-input" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
          {team.map((m) => <option key={m.user_id} value={m.user_id}>{m.user_id === me ? tx("{{name}} (you)", { name: m.name }) : m.name}</option>)}
        </select></label>
      <div className="qq-form-row"><span id="qq-sev-l">{tx("Severity")}</span>
        <div className="qq-seg" role="group" aria-labelledby="qq-sev-l">
          {SEVERITY.map(([k, label]) => <button key={k} type="button" aria-pressed={severity === k} onClick={() => setSeverity(k)}>{label}</button>)}
        </div></div>
      <label className="qq-form-row"><span>{tx("Due")}</span>
        <input className="qq-input" type="datetime-local" value={due} onChange={(e) => setDue(e.target.value)} /></label>
      {severity === "high" && <div className="qq-row-meta">{tx("High severity: whoever changes it can't be the only one to approve it.")}</div>}
      {error && <div className="qq-err" role="alert">{error}</div>}
      <div className="qq-row-actions" style={{ marginTop: 2 }}>
        <button type="submit" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || note.trim().length < 3 || !assignee}>{tx("Flag for review")}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onCancel}>{tx("Cancel")}</button>
      </div>
    </form>
  );
}

/** Overview › Quantity checks: possible double counts in one line, and the QA queue — five rows, then "Show all". */
export function QualityReview({ projectId, collaboration, lines = [], currency = "USD", money, sync }) {
  const [dc, setDc] = useState(null);
  const [qa, setQa] = useState(null);
  const [all, setAll] = useState(false);
  const [flagging, setFlagging] = useState(false);
  const [line, setLine] = useState("");
  const [tick, setTick] = useState(0);
  const focusId = useMemo(() => { try { return new URLSearchParams(window.location.search).get("qa") || ""; } catch { return ""; } }, []);
  useEffect(() => {
    let live = true;
    api.overlaps(projectId).then((r) => { if (live) setDc(r); }).catch(() => { if (live) setDc(null); });
    if (collaboration) api.qaList(projectId).then((r) => { if (live) setQa(r); }).catch(() => { if (live) setQa(null); });
    return () => { live = false; };
  }, [projectId, collaboration, tick]);
  // a teammate's flag, resolution or approval arrives over the project's live channel
  useEffect(() => {
    if (!sync?.subscribe) return undefined;
    let timer = 0;
    const later = () => { clearTimeout(timer); timer = setTimeout(() => setTick((t) => t + 1), 600); };
    const offs = ["qa_item", "overlap_review", "shape"].map((kind) => sync.subscribe(kind, later));
    return () => { clearTimeout(timer); offs.forEach((off) => off?.()); };
  }, [sync]);
  const items = useMemo(() => qaSort(qa?.items || [], qa?.me), [qa]);
  const live = items.filter((i) => i.status === "open" || i.status === "resolved");
  const closed = items.filter((i) => i.status === "approved");
  const { shown, more } = bounded(live, all ? 200 : 5);
  const summary = dc?.summary;
  const fmt = money || ((v) => new Intl.NumberFormat(appLocale(), { style: "currency", currency, maximumFractionDigits: 0 }).format(v));
  const lineOptions = (lines || []).filter((l) => l.line_key && l.qty != null);
  const top = (dc?.overlaps || []).find((p) => p.status === "open");
  const reviewHref = `/projects/${encodeURIComponent(projectId)}/canvas?quantity_review=overlaps${top?.region?.sheet_id ? `&sheet=${encodeURIComponent(top.region.sheet_id)}` : ""}`;
  return (
    <div className="qq-ov">
      {summary && (summary.open > 0 ? (
        <div className="qq-ov-dc">
          <Icon name="warning" size={18} />
          <div className="qq-ov-dc-text">{overlapSummary(summary, fmt)}
            <small>{top ? `${overlapRow(top, qa?.me).title} on ${overlapRow(top, qa?.me).sheet}${summary.open > 1 ? " " + tx("and {{v1}} more", { v1: summary.open - 1 }) : ""} ${summary.sure === 0 ? " " + tx("· a warning: check each is not one opening counted twice") : " " + tx("· a warning: trim one of each pair, or mark it intentional")}` : ""}</small></div>
          <Link className="ot-btn ot-btn-sm" to={reviewHref}>{tx("Review")}</Link>
        </div>
      ) : (
        <div className="qq-ov-dc" data-clear="">
          <Icon name="check" size={18} />
          <div className="qq-ov-dc-text">{tx("No double counts found")}
            <small>{summary.intentional ? tx("{{intentional}} overlap{{v1}} marked intentional", { intentional: summary.intentional, v1: summary.intentional === 1 ? "" : "s" }) : tx("Every measurement covers its own ground")}</small></div>
        </div>
      ))}
      {collaboration && qa?.enabled && <>
        <div className="qq-ov-head">
          <h3>{tx("QA flags")}{live.length ? " " + tx("· {{length}} open", { length: live.length }) : ""}</h3>
          {qa.can_flag && lineOptions.length > 0 && !flagging && <button type="button" className="ot-btn ot-btn-sm" onClick={() => setFlagging(true)}>{tx("Flag a line")}</button>}
        </div>
        {flagging && <div className="qq-ov-dc" style={{ display: "block", borderLeftColor: "var(--cobalt)" }}>
          <label className="qq-form-row"><span>{tx("Line")}</span>
            <select className="qq-input" value={line} onChange={(e) => setLine(e.target.value)}>
              <option value="">{tx("Choose an estimate line…")}</option>
              {lineOptions.map((l) => <option key={l.line_key} value={l.line_key}>{[l.finish_tag, l.item].filter(Boolean).join(" · ")} — {Number(l.qty).toLocaleString(appLocale())} {String(l.unit || "").toUpperCase()}</option>)}
            </select></label>
          {line && <FlagForm projectId={projectId} target={{ kind: "estimate_line", id: line }} team={qa.team || []} me={qa.me}
            onDone={() => { setFlagging(false); setLine(""); setTick((t) => t + 1); }} onCancel={() => { setFlagging(false); setLine(""); }} />}
          {!line && <div className="qq-row-actions"><button type="button" className="ot-btn ot-btn-sm" onClick={() => setFlagging(false)}>{tx("Cancel")}</button></div>}
        </div>}
        {live.length ? <ul className="qq-list" aria-label={tx("Open QA flags")}>
          {shown.map((i) => <QaRow key={i.id} item={i} projectId={projectId} focused={i.id === focusId} onChanged={() => setTick((t) => t + 1)} />)}
          {more > 0 && <li><button type="button" className="qq-more" onClick={() => setAll(true)}><Tx k={"Show <0/> more"} c={[more]} /></button></li>}
          {all && live.length > 5 && <li><button type="button" className="qq-more" onClick={() => setAll(false)}>{tx("Show fewer")}</button></li>}
        </ul> : <p className="qq-empty" style={{ padding: 0 }}>{closed.length ? tx("Nothing open · {{length}} approved", { length: closed.length }) : tx("No flags. Right-click a measurement on the canvas to flag it for a teammate.")}</p>}
      </>}
    </div>
  );
}
