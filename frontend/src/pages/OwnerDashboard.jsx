// Company overview — the owner's read-only picture of the estimating work: what's active,
// what's due next, where projects sit by stage and by estimator, and what the AI cost the
// company this month (its own key, billed to its own account). Built from the project list
// every seat can read; the AI figure comes from /api/owner/summary when the seat may see it. Below the projects, the
// company's AI use (7 / 30 days, by model and by project) and the product feedback people sent, both manager-only on the
// server (components/CompanyAiFeedback.jsx; they were on the Team rollup, /dashboard, which the desktop app no longer
// offers: owner 2026-12-08).
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { formatMoney } from "../lib/displayFormat.js";
import { isSample } from "../lib/projectNext.js";
import { PageFrame, StatusMark, countdownWords } from "../components/set/index.js";
import { EmptyState, ErrorState, LoadingTable, loadingCells } from "../components/set-states/index.jsx";
import { useCompanyName } from "../lib/companyName.js";
import { AiUseSection, FeedbackSection, useAiSpend } from "../components/CompanyAiFeedback.jsx";
import { tx, appLocale } from "../i18n/index.js";

const STAGES = [["intake", tx("New")], ["generating", tx("Reading plans")], ["parsed", tx("Ready")], ["in_review", tx("In review")], ["exported", tx("Exported")], ["submitted", tx("Submitted")], ["won", tx("Won")], ["lost", tx("Lost")], ["error", tx("Needs attention")]];

function parseDate(s) {
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s));
  const d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(s);
  return isNaN(d.getTime()) ? null : d;
}
const dueOf = (p) => parseDate(p.bid_due_date || (p.bid && p.bid.bid_due_date));
const daysTo = (d) => { if (!d) return null; const n = new Date(); return Math.round((d - new Date(n.getFullYear(), n.getMonth(), n.getDate())) / 86400000); };

function Bar({ label, n, max }) {
  return (
    <div className="pf-bar-row">
      <span>{label}</span>
      <span className="pf-bar-track"><span className="pf-bar-fill" style={{ width: `${max ? Math.max(3, (n / max) * 100) : 0}%` }} /></span>
      <span>{n}</span>
    </div>
  );
}

export default function OwnerDashboard() {
  const companyName = useCompanyName();
  const [projects, setProjects] = useState(null);
  const [ai, setAi] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const { spend, spendDays, setSpendDays } = useAiSpend();
  useEffect(() => {
    api.listProjects().then((ps) => { setProjects((ps || []).filter((p) => !isSample(p))); setErr(""); }).catch((e) => { setErr(e.message); setProjects([]); });
    api.ownerSummary().then((d) => setAi(d?.ai || null)).catch(() => setAi(null));
  }, [attempt]);

  const list = projects || [];
  const byStage = Object.fromEntries(STAGES.map(([k]) => [k, list.filter((p) => p.status === k).length]));
  const maxStage = Math.max(1, ...Object.values(byStage));
  const dueSoon = list.filter((p) => { const n = daysTo(dueOf(p)); return n != null && n >= 0 && n <= 7; }).length;
  const upcoming = list.filter((p) => { const n = daysTo(dueOf(p)); return n != null && n >= 0; }).sort((a, b) => dueOf(a) - dueOf(b)).slice(0, 8);
  const byEstimator = {};
  for (const p of list) { const k = p.owner || (p.bid && p.bid.claimed_by) || tx("Unassigned"); byEstimator[k] = (byEstimator[k] || 0) + 1; }
  const est = Object.entries(byEstimator).sort((a, b) => b[1] - a[1]);
  const maxEst = Math.max(1, ...est.map(([, n]) => n));
  const who = (n) => n;
  const projectNames = Object.fromEntries(list.map((p) => [p.id, p.name]));

  const cells = projects === null ? loadingCells(["Company overview", "Due this week", "Sent", "AI"]) : [
    { label: tx("Company overview"), value: tx("{{n}} active", { n: list.length }), lead: true, note: tx("{{v1}} · {{in_review}} in review", { v1: companyName || tx("Your company"), in_review: byStage.in_review }) },
    { label: tx("Due this week"), value: dueSoon ? tx("{{n}} due", { n: dueSoon }) : tx("None"), status: dueSoon ? "needs" : undefined, tone: dueSoon ? "default" : "muted", note: tx("by bid due date") },
    { label: tx("Sent"), value: (byStage.exported + byStage.submitted + byStage.won + byStage.lost) ? String(byStage.exported + byStage.submitted + byStage.won + byStage.lost) : tx("None yet"), mono: true, note: tx("{{won}} won · {{lost}} lost", { won: byStage.won, lost: byStage.lost }) },
    { label: tx("AI usage, 30 days"), value: !ai ? tx("Not available") : (ai.total_cost_usd ?? 0) > 0 ? formatMoney(ai.total_cost_usd) : tx("No AI use"), mono: true, note: tx("billed to your company") },
  ];

  return (
    <PageFrame className="pf" mainLabel={tx("Company overview")} titleBlock={{ cells, label: tx("Company overview") }}>
      <div className="pf-body">
        {err && !list.length ? <ErrorState title={tx("The overview didn't load")} error={err} onRetry={() => setAttempt((n) => n + 1)} />
          : projects === null ? <LoadingTable rows={5} cols={[50, 50]} label={tx("Loading the overview")} />
          : (<>
            <div className="pf-cols">
              <section className="pf-section" aria-labelledby="ow-stage">
                <h2 className="set-h" id="ow-stage">{tx("Projects by stage")}</h2>
                <div className="pf-bars">
                  {STAGES.filter(([k]) => byStage[k] || ["intake", "in_review", "submitted"].includes(k)).map(([k, label]) => <Bar key={k} label={label} n={byStage[k]} max={maxStage} />)}
                </div>
              </section>
              <section className="pf-section" aria-labelledby="ow-est">
                <h2 className="set-h" id="ow-est">{tx("By estimator")}</h2>
                <div className="pf-bars">
                  {est.length ? est.slice(0, 8).map(([k, n]) => <Bar key={k} label={who(k)} n={n} max={maxEst} />) : <p className="pf-note">{tx("No active projects yet.")}</p>}
                </div>
              </section>
            </div>
            <section className="pf-section" aria-labelledby="ow-due">
              <h2 className="set-h" id="ow-due">{tx("Due next")}<span className="set-h-n">{upcoming.length}</span></h2>
              {upcoming.length === 0 ? <EmptyState size="inline" mark="none" title={tx("Nothing with an upcoming bid date")} body={tx("Projects with a bid due date show here, soonest first.")} action={{ label: tx("Open the bid board"), to: "/bids" }} />
                : (
                  <div className="set-table-wrap">
                    <table className="set-table" data-fixed="" aria-label={tx("Due next")}>
                      <colgroup><col /><col style={{ width: "28%" }} /><col style={{ width: "18%" }} /></colgroup>
                      <thead><tr><th>{tx("Project")}</th><th>GC</th><th>{tx("Bid due")}</th></tr></thead>
                      <tbody>
                        {upcoming.map((p) => {
                          const n = daysTo(dueOf(p));
                          return (
                            <tr key={p.id}>
                              <td><Link className="pf-row-link" to={`/projects/${p.id}`}><b style={{ fontWeight: 600 }}>{p.name}</b></Link></td>
                              <td data-muted="">{p.gc || "—"}</td>
                              <td><span className="pf-due" data-tone={n <= 7 ? "needs" : undefined}>{n <= 7 && <StatusMark status="needs" decorative size="sm" />}{dueOf(p).toLocaleDateString(appLocale(), { month: "short", day: "numeric" })}<span>{countdownWords(n)}</span></span></td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
            </section>
          </>)}
        <AiUseSection spend={spend} spendDays={spendDays} setSpendDays={setSpendDays} projectNames={projectNames} headingId="ow-ai" />
        <FeedbackSection projectNames={projectNames} headingId="ow-fb" />
      </div>
    </PageFrame>
  );
}
