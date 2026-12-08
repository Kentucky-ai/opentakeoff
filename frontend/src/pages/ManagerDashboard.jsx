// Team — the precon manager's rollup (redesign v2, R4): every active project grouped by estimator, with stage, bid
// due date and scope / RFI / risk counts, the company's AI use and the product feedback the team sent. A title block
// sums it; one ruled table holds the projects (a group row per estimator); the estimator filter lives in the URL so
// Back from a project returns to the same view. Manager-only (see the route guard).
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import ListMore from "../components/ListMore.jsx";
import { Icon } from "../brand/icons.jsx";
import { isSample, stageWord } from "../lib/projectNext.js";
import { formatMoney } from "../lib/displayFormat.js";
import { plural } from "../lib/vocabulary.js";
import { toast } from "../lib/toast.js";
import { lastTabHash } from "../lib/projectNav.js";
import { PageFrame, StatusMark, countdownWords } from "../components/set/index.js";
import { EmptyState, ErrorState, LoadingTable, ViewTabs, loadingCells } from "../components/set-states/index.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

function parseDate(s) {
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s));
  const d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(s);
  return isNaN(d.getTime()) ? null : d;
}
function daysTo(iso) {
  const d = parseDate(iso);
  if (!d) return null;
  const n = new Date();
  return Math.round((d - new Date(n.getFullYear(), n.getMonth(), n.getDate())) / 86400000);
}
// A demo visitor's seat id is internal; people see who it is, not the id.
const personName = (n) => (/^visitor-/.test(n || "") ? tx("Demo visitor {{slice}}", { slice: String(n).slice(8, 12) }) : n);
const FEEDBACK_KIND = { bug: "Bug", recommend: "Idea", question: tx("Question") };
const FEEDBACK_ORDER = ["open", "triaged", "planned", "done"];
const FEEDBACK_STATUS = { open: "Open", triaged: "Triaged", planned: "Planned", done: "Done", wontfix: "Won't fix" };
const GROUP_ROWS = 8;     // each estimator's first projects; the rest open on request (bounded page)
const FEEDBACK_ROWS = 10;

export default function ManagerDashboard() {
  const [params, setParams] = useSearchParams();
  const filter = params.get("who") || "all";
  const [rows, setRows] = useState(null);
  const [dues, setDues] = useState({});
  const [full, setFull] = useState({});   // each project as the lists read it, for the one shared stage word
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [spend, setSpend] = useState(null);
  const [spendDays, setSpendDays] = useState(7);
  const [feedback, setFeedback] = useState(null);
  const [openGroups, setOpenGroups] = useState(() => new Set());
  const [fbLimit, setFbLimit] = useState(FEEDBACK_ROWS);
  const [fbShowDone, setFbShowDone] = useState(false);
  const [feedbackBusy, setFeedbackBusy] = useState(new Set());
  const feedbackPending = useRef(new Set());

  useEffect(() => {
    let t, live = true;
    const load = () => api.dashboard().then((d) => {
      if (!live) return;
      setRows((d.projects || []).filter((p) => !isSample(p))); setErr("");   // the fictional sample is not team work
      if ((d.projects || []).some((p) => p.status === "generating")) t = setTimeout(load, 5000);
    }).catch((e) => { if (live) { setErr(e.message); setRows((r) => r || []); } });
    load();
    // the rollup's own bid date can lag the project's; the project list is the source of truth for the due date
    api.listProjects(false).then((ps) => { if (live) setDues(Object.fromEntries((ps || []).map((p) => [p.id, p.bid_due_date || p.bid?.bid_due_date || ""]))); setFull(Object.fromEntries((ps || []).map((p) => [p.id, p]))); }).catch(() => {});
    return () => { live = false; clearTimeout(t); };
  }, [attempt]);

  useEffect(() => {
    let active = true;
    api.aiSpend(spendDays).then((value) => { if (active) setSpend(value); }).catch(() => { if (active) setSpend(null); });
    return () => { active = false; };
  }, [spendDays]);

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

  const list = useMemo(() => (rows || []).map((p) => ({ ...p, due: dues[p.id] || p.bid_due_date || "" })), [rows, dues]);
  const groups = useMemo(() => {
    const g = {};
    for (const p of list) { const k = p.estimator || "Unassigned"; (g[k] = g[k] || []).push(p); }
    const byDue = (a, b) => { const da = daysTo(a.due), db = daysTo(b.due); return da == null && db == null ? 0 : da == null ? 1 : db == null ? -1 : da - db; };
    for (const k of Object.keys(g)) g[k].sort(byDue);
    return g;
  }, [list]);
  const names = Object.keys(groups).sort((a, b) => (a === "Unassigned" ? 1 : b === "Unassigned" ? -1 : a.localeCompare(b)));
  const shownNames = filter === "all" ? names : names.filter((n) => n === filter);
  const DONE = ["exported", "submitted", "won", "lost"];   // sent or decided: a date no longer urges anything
  const dueSoonOf = (ps) => ps.filter((p) => { const d = daysTo(p.due); return !DONE.includes(p.status) && d != null && d >= 0 && d <= 7; }).length;
  const dueSoon = dueSoonOf(list);
  const openRfis = list.reduce((a, p) => a + (p.counts?.open_rfis || 0), 0);
  const highRisk = list.reduce((a, p) => a + (p.counts?.high_risks || 0), 0);
  const setWho = (n) => setParams((p) => { const q = new URLSearchParams(p); if (n === "all") q.delete("who"); else q.set("who", n); return q; }, { replace: true });

  const spendValue = !spend ? "—" : Number.isFinite(spend.total_cost_usd) ? formatMoney(spend.total_cost_usd) : `${spend.calls ?? 0} calls`;
  const amount = (v) => Number.isFinite(v?.cost_usd) ? formatMoney(v.cost_usd) : `${v?.calls ?? 0} calls`;

  const loading = rows === null;
  const cells = loading ? loadingCells(["Team", "Due this week", "RFIs out", "High risk", "AI use"]) : [
    { label: tx("Team"), value: plural(list.length, "active project"), lead: true, note: `${plural(names.filter((n) => n !== "Unassigned").length, "estimator")}${groups.Unassigned ? " " + tx("· {{length}} unassigned", { length: groups.Unassigned.length }) : ""}` },
    { label: tx("Due this week"), value: dueSoon ? plural(dueSoon, "bid") : tx("None"), status: dueSoon ? "needs" : undefined, tone: dueSoon ? "default" : "muted", note: tx("bid deadlines, next 7 days") },
    { label: tx("RFIs out"), value: openRfis ? plural(openRfis, "RFI") : tx("None"), tone: openRfis ? "default" : "muted", note: tx("awaiting an answer") },
    { label: tx("High risk"), value: highRisk ? plural(highRisk, "item") : tx("None"), status: highRisk ? "needs" : undefined, tone: highRisk ? "default" : "muted", note: tx("flagged on projects") },
    { label: tx("AI use"), value: spend && !(spend.total_cost_usd > 0 || spend.calls > 0) ? tx("No AI use") : spendValue, mono: true, note: tx("last {{spendDays}} days", { spendDays }) },
  ];

  const projectNames = Object.fromEntries(list.map((p) => [p.id, p.name]));
  const feedbackDay = (ts) => { const d = ts ? new Date(ts) : null; return d && !Number.isNaN(+d) ? d.toLocaleDateString(appLocale(), { month: "short", day: "numeric" }) : ""; };
  const fbShown = (feedback || []).filter((f) => fbShowDone || (f.status !== "done" && f.status !== "wontfix"));
  const fbOpen = (feedback || []).filter((f) => f.status === "open").length;

  return (
    <PageFrame className="pf" mainLabel={tx("Team")} titleBlock={{ cells, label: tx("Team summary") }}>
      <div className="pf-body">
        {err && !list.length ? <ErrorState title={tx("The team rollup didn't load")} error={err} onRetry={() => setAttempt((n) => n + 1)} /> : (<>
          <div className="pf-bar">
            <h2 className="set-h" style={{ flex: 1 }}>{tx("Projects by estimator")}<span className="set-h-n">{loading ? "" : list.length}</span></h2>
            {names.length > 1 && (
              <select className="ot-input pf-select" aria-label={tx("Estimator")} value={filter} onChange={(e) => setWho(e.target.value)}>
                <option value="all">{tx("Everyone (")}{list.length})</option>
                {names.map((n) => <option key={n} value={n}>{personName(n)} ({groups[n].length})</option>)}
              </select>
            )}
          </div>
          {loading ? <LoadingTable rows={6} cols={[40, 16, 14, 22, 8]} label={tx("Loading the team")} />
            : list.length === 0 ? <EmptyState icon="team" title={tx("No active projects")} body={tx("Projects your team creates show up here, grouped by estimator, with their due dates and open RFIs.")} action={{ label: tx("New project"), to: "/projects/new", icon: "plus" }} />
            : (
              <div className="set-table-wrap" style={{ "--set-table-min": "720px" }}>
                <table className="set-table" data-fixed="" aria-label={tx("Projects by estimator")}>
                  <colgroup><col style={{ width: "40%" }} /><col style={{ width: "15%" }} /><col style={{ width: "15%" }} /><col style={{ width: "22%" }} /><col style={{ width: "8%" }} /></colgroup>
                  <thead><tr><th>{tx("Project")}</th><th>{tx("Stage")}</th><th>{tx("Bid due")}</th><th>{tx("Scope · RFIs · risk")}</th><th data-num="">{tx("Docs")}</th></tr></thead>
                  <tbody>
                    {shownNames.map((name) => (
                      [<tr key={`g-${name}`} data-group="">
                        <td colSpan={5}>
                          <span className="set-cell-flex"><span className="pf-avatar" aria-hidden="true">{personName(name)[0]}</span>{personName(name)}
                            <span className="pf-muted" style={{ fontWeight: 400 }}>{plural(groups[name].length, "project")}</span>
                            {dueSoonOf(groups[name]) > 0 && <span className="pf-due" data-tone="needs"><StatusMark status="needs" decorative size="sm" />{dueSoonOf(groups[name])}{" "}{tx("due this week")}</span>}
                          </span>
                        </td>
                      </tr>,
                      ...groups[name].slice(0, openGroups.has(name) ? undefined : GROUP_ROWS).map((p) => {
                        const d = DONE.includes(p.status) ? null : daysTo(p.due);
                        const c = p.counts || {};
                        const word = stageWord(full[p.id] || p);   // the same word as Projects and Bids
                        return (
                          <tr key={p.id}>
                            <td><Link className="pf-row-link" to={`/projects/${p.id}${lastTabHash(p.id)}`}><b style={{ fontWeight: 600 }}>{p.name}</b></Link><span className="pf-muted"> · {p.gc || tx("no GC")}</span></td>
                            <td><span className="pf-state"><StatusMark status={p.status === "error" ? "needs" : ["intake", "lost"].includes(p.status) ? "none" : ["exported", "submitted", "won"].includes(p.status) ? "done" : "progress"} decorative size="sm" />{word}</span></td>
                            <td><span className="pf-due" data-tone={d != null && d <= 0 ? "error" : d != null && d <= 7 ? "needs" : undefined}><b style={{ fontWeight: 600 }}>{p.due ? parseDate(p.due).toLocaleDateString(appLocale(), { month: "short", day: "numeric" }) : tx("No bid date")}</b>{d != null && <span>{countdownWords(d)}</span>}</span></td>
                            <td data-muted="">{c.scope || 0} {" "}<Tx k={"scope · <0/> <1/> · <2/> high-risk"} c={[c.open_rfis || 0, c.open_rfis === 1 ? "RFI" : tx("RFIs"), c.high_risks || 0]} /></td>
                            <td data-num="">{p.docs}</td>
                          </tr>
                        );
                      }),
                      groups[name].length > GROUP_ROWS && <tr key={`more-${name}`} data-group-more="">
                        <td colSpan={5}><button type="button" className="ot-link" aria-expanded={openGroups.has(name)}
                          onClick={() => setOpenGroups((s0) => { const s1 = new Set(s0); if (s1.has(name)) s1.delete(name); else s1.add(name); return s1; })}>
                          {openGroups.has(name) ? tx("Show {{personName}}'s first {{GROUP_ROWS}}", { personName: personName(name), GROUP_ROWS }) : tx("Show {{v1}} more of {{personName}}'s projects", { v1: groups[name].length - GROUP_ROWS, personName: personName(name) })}</button></td>
                      </tr>,
                    ]))}
                  </tbody>
                </table>
              </div>
            )}
        </>)}

        {/* AI use (/api/ai-spend): by model and by project. */}
        {spend && (
          <section className="pf-section" aria-labelledby="team-ai">
            <div className="pf-bar">
              <h2 className="set-h" id="team-ai" style={{ flex: 1 }}>{tx("AI use")}</h2>
              <ViewTabs label={tx("Usage window")} value={spendDays} onChange={setSpendDays} views={[{ id: 7, label: tx("{{count}} days", { count: 7 }) }, { id: 30, label: tx("{{count}} days", { count: 30 }) }]} />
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
              {(() => {
                const pnames = Object.fromEntries(list.map((p) => [p.id, p.name]));
                const top = Object.entries(spend.by_project || {}).filter(([k]) => k && k !== "—")
                  .sort((a, b) => (b[1].cost_usd ?? b[1].calls ?? 0) - (a[1].cost_usd ?? a[1].calls ?? 0)).slice(0, 5);
                return top.length ? (
                  <div className="set-table-wrap">
                    <table className="set-table" data-density="compact" aria-label={tx("AI use by project")}>
                      <thead><tr><th>{tx("Top projects")}</th><th data-num="">{tx("Used")}</th></tr></thead>
                      <tbody>{top.map(([pid, s]) => <tr key={pid}><td>{pnames[pid] || pid}</td><td data-num="">{amount(s)}</td></tr>)}</tbody>
                    </table>
                  </div>
                ) : <p className="pf-note"><Tx k={"No AI use in the last <0/> days."} c={[spendDays]} /></p>;
              })()}
            </div>
          </section>
        )}

        {/* Product feedback — submissions from the per-page widget, team-wide */}
        {feedback && feedback.length > 0 && (
          <section className="pf-section" aria-labelledby="team-fb">
            <div className="pf-bar">
              <h2 className="set-h" id="team-fb" style={{ flex: 1 }}><Tx k={"Product feedback<0><1/> open · <2/> total</0>"} c={[<span className="set-h-n" />, fbOpen, feedback.length]} /></h2>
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
        )}
      </div>
    </PageFrame>
  );
}
