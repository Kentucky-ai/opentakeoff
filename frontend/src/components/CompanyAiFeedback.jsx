// The company's AI use (/api/ai-spend: by model and by project, 7 or 30 days) and the product feedback people sent from
// the per-page widget (/api/feedback, with its status button). Both are manager-only on the server. Shown on Company
// overview (pages/OwnerDashboard.jsx); the hosted version's Team rollup (pages/ManagerDashboard.jsx, /dashboard) shows
// the same two sections. Moved here unchanged from ManagerDashboard (owner 2026-12-08: Team left the desktop app, its
// AI use and feedback stay useful to a single company).
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import ListMore from "./ListMore.jsx";
import { Icon } from "../brand/icons.jsx";
import { formatMoney } from "../lib/displayFormat.js";
import { toast } from "../lib/toast.js";
import { StatusMark } from "./set/index.js";
import { ViewTabs } from "./set-states/index.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// A demo visitor's seat id is internal; people see who it is, not the id.
export const personName = (n) => (/^visitor-/.test(n || "") ? tx("Demo visitor {{slice}}", { slice: String(n).slice(8, 12) }) : n);
const FEEDBACK_KIND = { bug: "Bug", recommend: "Idea", question: tx("Question") };
const FEEDBACK_ORDER = ["open", "triaged", "planned", "done"];
const FEEDBACK_STATUS = { open: "Open", triaged: "Triaged", planned: "Planned", done: "Done", wontfix: "Won't fix" };
const FEEDBACK_ROWS = 10;

/** The company's AI use over the last `days` (7 or 30); null until it answers, or when this seat may not see it. */
export function useAiSpend() {
  const [spend, setSpend] = useState(null);
  const [spendDays, setSpendDays] = useState(7);
  useEffect(() => {
    let active = true;
    api.aiSpend(spendDays).then((value) => { if (active) setSpend(value); }).catch(() => { if (active) setSpend(null); });
    return () => { active = false; };
  }, [spendDays]);
  return { spend, spendDays, setSpendDays };
}

/** AI use by model and by project, with the 7 / 30-day switch. `projectNames` maps a project id to its name. */
export function AiUseSection({ spend, spendDays, setSpendDays, projectNames = {}, headingId = "team-ai" }) {
  if (!spend) return null;
  const amount = (v) => Number.isFinite(v?.cost_usd) ? formatMoney(v.cost_usd) : `${v?.calls ?? 0} calls`;
  const top = Object.entries(spend.by_project || {}).filter(([k]) => k && k !== "—")
    .sort((a, b) => (b[1].cost_usd ?? b[1].calls ?? 0) - (a[1].cost_usd ?? a[1].calls ?? 0)).slice(0, 5);
  return (
    <section className="pf-section" aria-labelledby={headingId}>
      <div className="pf-bar">
        <h2 className="set-h" id={headingId} style={{ flex: 1 }}>{tx("AI use")}</h2>
        <ViewTabs label={tx("Usage window")} value={spendDays} onChange={setSpendDays} views={[{ id: 7, label: tx("{{n}} days", { n: 7 }) }, { id: 30, label: tx("{{n}} days", { n: 30 }) }]} />
      </div>
      <div className="pf-cols">
        {Object.keys(spend.by_model || {}).length > 0 && (
          <div className="set-table-wrap">
            <table className="set-table" data-density="compact" aria-label={tx("AI use by model")}>
              <thead><tr><th>{tx("Model")}</th><th data-num="">{tx("Tokens in · out")}</th><th data-num="">{tx("Calls")}</th><th data-num="">{tx("Cost")}</th></tr></thead>
              <tbody>
                {Object.entries(spend.by_model || {}).sort((a, b) => (b[1].cost_usd ?? b[1].calls ?? 0) - (a[1].cost_usd ?? a[1].calls ?? 0)).map(([m, s]) => (
                  <tr key={m}><td data-code="">{m.replace("claude-", "").replace("-20251001", "")}</td>
                    <td data-num="">{((s.input_tokens || 0) / 1000).toFixed(1)}<Tx k={"k · <0/>k"} c={[((s.output_tokens || 0) / 1000).toFixed(1)]} /></td>
                    <td data-num="">{s.calls}</td><td data-num="">{Number.isFinite(s.cost_usd) ? formatMoney(s.cost_usd) : "—"}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {top.length ? (
          <div className="set-table-wrap">
            <table className="set-table" data-density="compact" aria-label={tx("AI use by project")}>
              <thead><tr><th>{tx("Top projects")}</th><th data-num="">{tx("Used")}</th></tr></thead>
              <tbody>{top.map(([pid, s]) => <tr key={pid}><td>{projectNames[pid] || pid}</td><td data-num="">{amount(s)}</td></tr>)}</tbody>
            </table>
          </div>
        ) : <p className="pf-note"><Tx k={"No AI use in the last <0/> days."} c={[spendDays]} /></p>}
      </div>
    </section>
  );
}

/** Product feedback from the per-page widget, company-wide; each row's status button moves it to the next status. */
export function FeedbackSection({ projectNames = {}, headingId = "team-fb" }) {
  const [feedback, setFeedback] = useState(null);
  const [fbLimit, setFbLimit] = useState(FEEDBACK_ROWS);
  const [fbShowDone, setFbShowDone] = useState(false);
  const [feedbackBusy, setFeedbackBusy] = useState(new Set());
  const feedbackPending = useRef(new Set());
  useEffect(() => { api.listFeedback().then((d) => setFeedback(d.items || [])).catch(() => setFeedback([])); }, []);

  async function cycleFeedback(item) {
    if (feedbackPending.current.has(item.id)) return;
    feedbackPending.current.add(item.id); setFeedbackBusy(new Set(feedbackPending.current));
    const next = FEEDBACK_ORDER[(FEEDBACK_ORDER.indexOf(item.status) + 1) % FEEDBACK_ORDER.length];
    try {
      await api.setFeedbackStatus(item.id, next);
      setFeedback((fs) => fs.map((f) => (f.id === item.id ? { ...f, status: next } : f)));
    } catch (e) { toast.error(e.message, { key: "feedback" }); }
    finally { feedbackPending.current.delete(item.id); setFeedbackBusy(new Set(feedbackPending.current)); }
  }

  if (!feedback || feedback.length === 0) return null;
  const feedbackDay = (ts) => { const d = ts ? new Date(ts) : null; return d && !Number.isNaN(+d) ? d.toLocaleDateString(appLocale(), { month: "short", day: "numeric" }) : ""; };
  const fbShown = feedback.filter((f) => fbShowDone || (f.status !== "done" && f.status !== "wontfix"));
  const fbOpen = feedback.filter((f) => f.status === "open").length;
  return (
    <section className="pf-section" aria-labelledby={headingId}>
      <div className="pf-bar">
        <h2 className="set-h" id={headingId} style={{ flex: 1 }}><Tx k={"Product feedback<0><1/> open · <2/> total</0>"} c={[<span className="set-h-n" />, fbOpen, feedback.length]} /></h2>
        <button type="button" className="ot-btn ot-btn-ghost ot-btn-sm" aria-pressed={fbShowDone} onClick={() => setFbShowDone((v) => !v)}>{fbShowDone ? tx("Hide done") : tx("Show done")}</button>
      </div>
      <div className="set-table-wrap">
        <table className="set-table" data-fixed="" aria-label={tx("Product feedback")}>
          <colgroup><col style={{ width: 90 }} /><col /><col style={{ width: 120 }} /></colgroup>
          <thead><tr><th>{tx("Kind")}</th><th>{tx("Message")}</th><th>{tx("Status")}</th></tr></thead>
          <tbody>
            {fbShown.slice(0, fbLimit).map((f) => (
              <tr key={f.id} className="pf-feedback-row">
                <td data-muted="">{FEEDBACK_KIND[f.kind] || tx("Question")}</td>
                <td data-wrap="">
                  <div>{f.message}</div>
                  {f.attachments?.length > 0 && (
                    <div className="pf-thumbs">
                      {f.attachments.map((a, i) => {
                        const href = `/api/feedback/${f.id}/attachments/${a.file}`;
                        return a.kind === "pdf"
                          ? <a key={i} className="pf-chip" href={href} target="_blank" rel="noreferrer"><Icon name="document" size={12} />{a.name?.slice(0, 24)}</a>
                          : <a key={i} href={href} target="_blank" rel="noreferrer" title={a.name}><img src={href} alt={a.name} /></a>;
                      })}
                    </div>
                  )}
                  <div className="pf-muted" style={{ font: "400 13px/1.4 var(--f-body)", marginTop: 4 }}>{[personName(f.by || "anon"), f.page, f.project_id && (projectNames[f.project_id] || "a project"), feedbackDay(f.ts)].filter(Boolean).join(" · ")}</div>
                </td>
                <td>
                  <button type="button" className="ot-btn ot-btn-sm" onClick={() => cycleFeedback(f)} disabled={feedbackBusy.has(f.id)} title={tx("Move it to the next status")}>
                    <StatusMark status={f.status === "done" ? "done" : f.status === "open" ? "none" : "progress"} decorative size="sm" />{FEEDBACK_STATUS[f.status] || tx("Open")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ListMore shown={Math.min(fbLimit, fbShown.length)} total={fbShown.length} page={FEEDBACK_ROWS} onLimit={setFbLimit} noun="messages" />
    </section>
  );
}
