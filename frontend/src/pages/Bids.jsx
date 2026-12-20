// Bids — the bid pipeline by due date, stage and result (Projects is every job as a file: its files, progress and
// activity, opened and archived there; fix round F3, P1-17, and H1 2026-10-31: no column or action repeats the other
// page's — the plan thumbnail and the job's dates are Projects', the due date, value, stage, next bid action, result
// and the bid-date calendar are here): every bid the company is working, every invitation to bid not started yet, and the results
// (won / lost). One summary only (owner legibility rules): the stages are the page's filter tabs, with their counts; the
// title block carries what the tabs don't — the next bid due, the priced pipeline, what is sent and waiting and the win
// rate, in words when there
// is nothing to say. Each row leads with its due date and urgency, tells same-named jobs apart (tag, trades, who,
// when), and ends with its next action as a visible button ("Price 5 lines", "Send proposal", "Record result"). A row
// opens the inspector with the details and the result buttons. Invitations come from the Inbox (a bid_invite read by
// the assistant); several GCs inviting the same project are one card. Nothing here is a new record. The stage and the
// open row live in the URL, so Back and a return from the project land on the same view.
import ListMore, { useListLimit } from "../components/ListMore.jsx";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { bidBoard, boardTotals, cardValue, OPEN_STAGES, STAGES } from "../lib/bidBoard.js";
import { bidNumbers, nextAction, stageWord, totalWords, tradeNames } from "../lib/projectNext.js";
import { documentsSettled, useDocumentsReady } from "../components/DocumentsReady.jsx";
import { projectPath } from "../lib/projectNav.js";
import { formatMoney } from "../lib/displayFormat.js";
import { plural } from "../lib/vocabulary.js";
import { toast } from "../lib/toast.js";
import { promptDialog } from "../lib/dialogs.js";
import { emailPossible } from "../components/CompanySetup.jsx";
import { awardProblem, lostReasonProblem, parseAward } from "../lib/bidResult.js";
import { DateCell, Inspector, ListFill, PageFrame, Stamp, StatusMark, countdownWords } from "../components/set/index.js";
import { EmptyState, ErrorState, LoadingTable, ViewTabs, loadingCells } from "../components/set-states/index.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const SAMPLE_WHY = tx("This is the fictional sample: it can't be recorded as sent, won or lost");
const RECENT_MS = 14 * 86400000;

const STAGE_META = {
  invite: { label: tx("Invitations"), one: "Invitation" },
  working: { label: tx("In progress"), one: "In progress" },
  submitted: { label: tx("Sent"), one: "Sent" },
  won: { label: tx("Won"), one: "Won" },
  lost: { label: tx("Lost"), one: "Lost" },
};

const dateOf = (isoDate) => { if (!isoDate) return null; const [y, m, d] = isoDate.split("-").map(Number); return new Date(y, m - 1, d); };
const shortDate = (d) => d.toLocaleDateString(appLocale(), { month: "short", day: "numeric" });
const person = (n) => (/^visitor-/.test(n || "") ? tx("Demo visitor {{slice}}", { slice: String(n).slice(8, 12) }) : n);

/** When a bid is due and how urgent: error (late, or today and not sent), needs (this week), "" otherwise. */
function dueOf(c) {
  if (!c.due) return { date: tx("No bid date"), when: "", tone: "muted" };
  const d = dateOf(c.due);
  const decided = c.stage === "won" || c.stage === "lost";
  const unsent = c.stage === "invite" || c.stage === "working";
  const tone = decided ? "" : unsent && c.daysLeft <= 0 ? "error" : unsent && c.daysLeft <= 7 ? "needs" : "";
  // a sent bid no longer counts down to its due date (e2e4): it says it went out
  const when = decided ? "" : c.stage === "submitted" ? tx("sent") : countdownWords(c.daysLeft);
  return { date: `${shortDate(d)}${c.dueTime ? ` · ${c.dueTime}` : ""}`, when, tone };
}

/** The stage: a status mark while it moves, a stamp once it is decisive (Sent · Won · Lost). */
// The word is the shared stageWord() (lib/projectNext.js), so a job reads the same here, on Projects and on the
// dashboards (fix round H1: it read "Bidding · in review" here and "Estimate" on Projects).
function StageCell({ c, p }) {
  if (c.stage === "submitted") return <Stamp kind="sent" size="sm">{tx("Sent")}</Stamp>;
  if (c.stage === "won") return <Stamp kind="won" size="sm">{tx("Won")}</Stamp>;
  if (c.stage === "lost") return <Stamp kind="lost" size="sm">{tx("Lost")}</Stamp>;
  if (c.stage === "invite") return <span className="pf-state"><StatusMark status="none" decorative size="sm" />{tx("Invitation")}</span>;
  const word = stageWord(p || c);
  const mark = c.status === "error" ? "needs" : "progress";
  return <span className="pf-state"><StatusMark status={mark} decorative size="sm" />{word}</span>;
}

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

// The bids on a month calendar by due date — "what's due when"; a click opens that bid's details (moved here from
// Projects in fix round H1: due dates are the pipeline's).
function BidCalendar({ cards, onOpen }) {
  const now = new Date();
  // it opens on the month of the next bid due (this month when nothing is ahead), never on an empty month by default
  const [cur, setCur] = useState(() => {
    const next = cards.map((c) => dateOf(c.due)).filter((d) => d && d >= new Date(now.getFullYear(), now.getMonth(), now.getDate())).sort((a, b) => a - b)[0];
    const at = next || now;
    return { y: at.getFullYear(), m: at.getMonth() };
  });
  const shift = (delta) => setCur((c) => { const t = c.m + delta; return { y: c.y + Math.floor(t / 12), m: ((t % 12) + 12) % 12 }; });
  const byDay = {};
  for (const c of cards) {
    const d = dateOf(c.due);
    if (!d || d.getFullYear() !== cur.y || d.getMonth() !== cur.m) continue;
    (byDay[d.getDate()] ||= []).push(c);
  }
  const first = new Date(cur.y, cur.m, 1);
  const daysInMonth = new Date(cur.y, cur.m + 1, 0).getDate();
  const cells = [...Array(first.getDay()).fill(null), ...Array.from({ length: daysInMonth }, (_, i) => i + 1)];
  while (cells.length % 7) cells.push(null);
  const isToday = (day) => day && cur.y === now.getFullYear() && cur.m === now.getMonth() && day === now.getDate();
  const dueCount = Object.values(byDay).reduce((n, a) => n + a.length, 0);
  return (
    <section className="pf-cal" aria-label={tx("Bid due dates")}>
      <div className="pf-cal-head">
        <b>{first.toLocaleDateString(appLocale(), { month: "long", year: "numeric" })}</b>
        <span className="pf-muted pf-cal-count">{dueCount ? `${dueCount} due` : tx("Nothing due")}</span>
        <span className="pf-cal-nav">
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => shift(-1)} aria-label={tx("Previous month")}><Icon name="chevronLeft" size={15} /></button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setCur({ y: now.getFullYear(), m: now.getMonth() })}>{tx("Today")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => shift(1)} aria-label={tx("Next month")}><Icon name="chevronRight" size={15} /></button>
        </span>
      </div>
      <div className="pf-cal-grid">
        {DOW.map((d) => <div key={d} className="pf-cal-dow set-label">{d}</div>)}
        {cells.map((day, i) => (
          <div key={i} className="pf-cal-day" data-out={day ? undefined : ""} data-today={isToday(day) ? "" : undefined}>
            {day && <span className="pf-cal-num">{day}</span>}
            {(byDay[day] || []).map((c) => (
              <button type="button" key={c.key} className="pf-cal-ev" onClick={() => onOpen(c.key)} title={tx("{{name}}{{v1}} — bid due", { name: c.name, v1: c.gcs.length ? ` · ${c.gcs.join(", ")}` : "" })}>{c.name}</button>
            ))}
          </div>
        ))}
      </div>
    </section>
  );
}

// A job that came in by email: where its plans and specs reading stands.
function EmailState({ projectId, fromEmail }) {
  const [state] = useDocumentsReady(projectId);
  const how = fromEmail.auto ? "Imported from email" : "From email";
  if (!state) return <>{how}</>;
  return state.ready ? <>{how}{" "}{tx("· plans and specs read")}</> : documentsSettled(state) ? <>{how}{" "}{tx("· not read (needs the Plan Indexer)")}</> : <>{how}{" "}{tx("· still reading plans and specs")}</>;
}

export default function Bids() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const stage = STAGES.includes(params.get("stage")) ? params.get("stage") : "open";
  const selKey = params.get("bid") || "";
  const [projects, setProjects] = useState(null);
  const [messages, setMessages] = useState([]);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [inboxErr, setInboxErr] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // Whether mail can come in on this copy at all (a mailbox connected, or one can be): with mail off, the board never
  // points to forwarding invitations or to the Inbox (QA 2026-11-30)
  const [mail, setMail] = useState(undefined);
  useEffect(() => { api.mailboxes().then(setMail, () => setMail(null)); }, []);
  const mailOn = !!mail && (emailPossible(mail) || (mail.mine || []).length > 0 || (mail.shared || []).length > 0);
  const tableRef = useRef(null);
  const [layout, setLayout] = useState(() => { try { return localStorage.getItem("ot.bids.layout") === "calendar" ? "calendar" : "list"; } catch { return "list"; } });
  useEffect(() => { try { localStorage.setItem("ot.bids.layout", layout); } catch { /* private mode */ } }, [layout]);

  const load = useCallback(() => {
    let live = true;
    api.listProjects(false).then((ps) => { if (live) { setProjects(ps || []); setErr(""); } }).catch((e) => { if (live) { setErr(e.message); setProjects((p) => p || []); } });
    api.inbox().then((r) => { if (live) { setMessages(r?.messages || []); setInboxErr(false); } }).catch(() => { if (live) { setMessages([]); setInboxErr(true); } });
    return () => { live = false; };
  }, []);
  useEffect(() => load(), [load, attempt]);

  const cards = useMemo(() => bidBoard({ projects: projects || [], messages, today: new Date(), decided: true }), [projects, messages]);
  const byId = useMemo(() => new Map((projects || []).map((p) => [p.id, p])), [projects]);
  const totals = useMemo(() => boardTotals(cards), [cards]);
  const shown = useMemo(() => cards.filter((c) => (stage === "open" ? OPEN_STAGES.includes(c.stage) : c.stage === stage)), [cards, stage]);
  const sel = cards.find((c) => c.key === selKey) || null;
  const numbers = useMemo(() => bidNumbers(projects || []), [projects]);
  // The one row whose action is the page's primary: the most urgent bid not yet sent (soonest date, late first).
  // (never the fictional sample's)
  const urgentKey = useMemo(() => { const real = shown.filter((c) => !c.sample); return (real.find((c) => (c.stage === "invite" || c.stage === "working") && c.due) || real.find((c) => c.stage === "invite" || c.stage === "working") || {}).key; }, [shown]);
  const money = (v) => formatMoney(v, totals.currency);

  const setView = (next) => setParams((p) => { const q = new URLSearchParams(p); if (next === "open") q.delete("stage"); else q.set("stage", next); q.delete("bid"); return q; }, { replace: true });
  const select = (key) => setParams((p) => { const q = new URLSearchParams(p); if (key) q.set("bid", key); else q.delete("bid"); return q; }, { replace: true });
  const openProject = (c) => nav(projectPath(c.projectId));

  async function start(c) {
    setBusy(c.key);
    try {
      const out = await api.runInboxAction(c.inviteIds[0], { kind: "start_project" });
      const pid = out?.result?.project_id;
      window.dispatchEvent(new Event("otp-inbox-changed"));
      if (pid) nav(`/projects/${pid}`);
      else { toast.info(tx("The project was started. It is on the board now."), { key: "bid-start" }); setAttempt((n) => n + 1); }
    } catch (e) { toast.error(e.message, { key: "bid-start" }); }
    setBusy("");
  }

  // Results: the same award path as the project page (the bid is frozen as awarded), and Lost through the status.
  async function markWon(c) {
    const raw = await promptDialog({ title: tx("Mark {{name}} won", { name: c.name }), label: tx("Awarded contract total, from the signed contract or letter of intent"),
      body: tx("The bid is frozen as awarded. Leave the amount blank to record the win now and add it later."), placeholder: "e.g. 48,250", confirmLabel: tx("Mark won"),
      validate: awardProblem, inputMode: "decimal" });
    if (raw === null) return;
    const { value: award, error } = parseAward(raw);
    if (error) return;   // the dialog refused it already
    setBusy(c.key);
    try {
      await api.acceptBid(c.projectId, award);
      toast.success(tx("{{name}} is marked won.", { name: c.name }), { key: "bid-result" });
      setAttempt((n) => n + 1);
    } catch (e) { toast.error(e.message, { key: "bid-result" }); }
    setBusy("");
  }
  // Lost asks why, like the project's Track › Mark lost, and offers Undo (back to sent: no second freeze, main.py).
  async function markLost(c) {
    const reason = await promptDialog({ title: tx("Mark {{name}} lost", { name: c.name }), label: tx("Why (price, scope, schedule, went to another sub…)"),
      body: tx("It leaves the open bids and counts in the win rate. The estimate and the bid as sent are kept, and Track › Back to sent on the project undoes it."),
      placeholder: tx("e.g. Price — 6% over the low bid"), confirmLabel: tx("Mark lost"), validate: lostReasonProblem });
    if (reason === null) return;
    setBusy(c.key);
    try {
      await api.setProjectStatus(c.projectId, "lost", { reason: reason.trim() });
      setAttempt((n) => n + 1);
      toast.info(tx("{{name}} is marked lost.", { name: c.name }), { key: "bid-result", action: { label: tx("Undo"), onClick: () => backToSent(c) } });
    } catch (e) { toast.error(e.message, { key: "bid-result" }); }
    setBusy("");
  }
  async function backToSent(c) {
    try {
      await api.setProjectStatus(c.projectId, "submitted");
      toast.info(tx("{{name}} is back to sent.", { name: c.name }), { key: "bid-result" });
      setAttempt((n) => n + 1);
    } catch (e) { toast.error(e.message, { key: "bid-result" }); }
  }

  // J/K or ↑/↓ move through the rows; Enter opens the inspector; O opens the project.
  // bounded list (owner: pages must not grow without end): soonest-due 20 first, "Show more" for the rest
  const [limit, setLimit] = useListLimit(20, stage);
  function onRowKey(e, i) {
    if (e.target !== e.currentTarget) return;   // keys on the row's own buttons are theirs
    const rows = [...(tableRef.current?.querySelectorAll("tr[data-row]") || [])];
    const go = (j) => { const k = (j + rows.length) % rows.length; rows[k]?.focus(); if (sel) select(shown[k]?.key); };
    if (e.key === "ArrowDown" || e.key === "j") { e.preventDefault(); go(i + 1); }
    else if (e.key === "ArrowUp" || e.key === "k") { e.preventDefault(); go(i - 1); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(shown[i].key); }
    else if (e.key === "o" && shown[i].projectId) { e.preventDefault(); openProject(shown[i]); }
  }

  // The row's one next action, visible at the end of the row.
  function nextButton(c) {
    const stop = (e) => e.stopPropagation();
    // the fictional sample: a quiet way in, never the page's next action
    if (c.sample) return <Link className="ot-btn ot-btn-sm ot-btn-ghost pf-next" to={`/projects/${c.projectId}`} title={tx("The sample project, built from your own conditions")} onClick={stop}>{tx("Open sample")}</Link>;
    const a = nextAction(c, c.stage);
    const cls = `ot-btn ot-btn-sm pf-next${c.key === urgentKey ? " ot-btn-primary" : ""}`;
    if (a.kind === "start") return <button type="button" className={cls} disabled={!!busy} title={a.why} onClick={(e) => { stop(e); start(c); }}>{busy === c.key ? tx("Starting…") : a.label}</button>;
    if (a.kind === "result") return <button type="button" className={cls} title={a.why} onClick={(e) => { stop(e); select(c.key); }}>{a.label}</button>;
    return <Link className={cls} to={a.href} title={a.why} onClick={stop}>{a.label}</Link>;
  }

  const loading = projects === null;
  const nextDue = cards.filter((c) => !c.sample && (c.stage === "invite" || c.stage === "working") && c.due && c.daysLeft >= 0)[0] || null;
  const cells = loading ? loadingCells(["Next due", "Pipeline", "Awaiting a result", "Win rate"]) : [
    nextDue
      ? { label: tx("Next due"), value: nextDue.name, lead: true, note: `${dueOf(nextDue).date} · ${countdownWords(nextDue.daysLeft)}`, status: nextDue.daysLeft <= 7 ? "needs" : undefined,
        onClick: () => { setView("open"); select(nextDue.key); }, title: tx("Open this bid's details") }
      : { label: tx("Next due"), value: totals.overdue ? tx("{{plural}} past due", { plural: plural(totals.overdue, "bid") }) : tx("Nothing due"), lead: true, status: totals.overdue ? "needs" : undefined, tone: totals.overdue ? "default" : "muted",
        note: totals.overdue ? tx("not sent, date passed") : tx("no open bid has a date ahead") },
    totals.pipeline > 0
      ? { label: tx("Pipeline"), value: money(totals.pipeline), mono: true, note: totals.pipelineUnpriced ? tx("{{v1}} of {{open}} open bids priced", { v1: totals.open - totals.pipelineUnpriced, open: totals.open }) : totals.open === 1 ? tx("the 1 open bid is priced") : tx("all {{open}} open bids priced", { open: totals.open }),
        title: tx("Priced totals of open bids. A total still carrying placeholder prices is not counted.") }
      : { label: tx("Pipeline"), value: tx("No priced bids yet"), tone: "muted", note: totals.open ? tx("{{plural}} to price", { plural: plural(totals.open, "open bid") }) : "" },
    (() => {
      const sent = cards.filter((c) => !c.sample && c.stage === "submitted");
      const value = sent.reduce((n, c) => n + (cardValue(c) || 0), 0);
      return sent.length
        ? { label: tx("Awaiting a result"), value: plural(sent.length, "bid"), note: value ? tx("{{amount}} sent", { amount: money(value) }) : tx("sent, no answer yet"), onClick: () => setView("submitted"), title: tx("Show the sent bids") }
        : { label: tx("Awaiting a result"), value: tx("None"), tone: "muted", note: tx("nothing sent and waiting") };
    })(),
    totals.winRate == null
      ? { label: tx("Win rate"), value: tx("No decided bids yet"), tone: "muted", note: tx("record won or lost on a sent bid") }
      : { label: tx("Win rate"), value: `${Math.round(totals.winRate * 100)}%`, mono: true, note: tx("{{won}} won of {{decided}} decided", { won: totals.counts.won, decided: totals.decided }) },
  ];

  const views = [
    // the tabs count the company's own bids, like the title block: the sample is listed (last, labelled), never counted
    { id: "open", label: tx("Open"), count: loading ? null : cards.filter((c) => !c.sample && OPEN_STAGES.includes(c.stage)).length },
    ...STAGES.map((s) => ({ id: s, label: STAGE_META[s].label, count: loading ? null : cards.filter((c) => !c.sample && c.stage === s).length })),
  ];

  const inspector = sel && (() => {
    const due = dueOf(sel);
    const v = cardValue(sel);
    const p = byId.get(sel.projectId);
    const a = nextAction(sel, sel.stage);
    return (
      <Inspector placement="inline" open onClose={() => select("")} eyebrow={STAGE_META[sel.stage].one}
        title={sel.name} subtitle={sel.gcs.length ? sel.gcs.join(", ") : tx("No GC yet")}
        footer={sel.projectId ? <>
          {sel.stage === "submitted" && <>
            <button type="button" className="ot-btn" disabled={!!busy || sel.sample} title={sel.sample ? SAMPLE_WHY : undefined} onClick={() => markLost(sel)}>{tx("Mark lost")}</button>
            <button type="button" className="ot-btn ot-btn-primary" disabled={!!busy || sel.sample} title={sel.sample ? SAMPLE_WHY : undefined} onClick={() => markWon(sel)}>{tx("Mark won")}</button>
          </>}
          <button type="button" className={`ot-btn${sel.stage === "submitted" ? "" : " ot-btn-primary"}`} onClick={() => openProject(sel)}>{tx("Open project")}<Icon name="arrowRight" size={15} /></button>
        </> : <button type="button" className="ot-btn ot-btn-primary" disabled={!!busy} onClick={() => start(sel)}>{busy === sel.key ? tx("Starting…") : tx("Start the project")}</button>}>
        {(sel.stage === "won" || sel.stage === "lost") && <div className="pf-insp-stamp"><Stamp kind={sel.stage}>{sel.stage === "won" ? tx("Won") : tx("Lost")}</Stamp></div>}
        <dl className="set-fields">
          {sel.stage !== "won" && sel.stage !== "lost" && <><dt>{tx("Stage")}</dt><dd><StageCell c={sel} p={byId.get(sel.projectId)} /></dd></>}
          <dt>{tx("Bid due")}</dt><dd>{due.date}{due.when && <span className="pf-muted"> · {due.when}</span>}</dd>
          {sel.projectId && <><dt>{sel.stage === "won" ? tx("Awarded") : tx("Bid total")}</dt><dd>{v == null ? totalWords(sel.summary).text : money(v)}</dd></>}
          {sel.projectId && sel.stage === "working" && <><dt>{tx("Next")}</dt><dd><Link className="ot-link" to={a.href}>{a.label}</Link></dd></>}
          {sel.owner && <><dt>{tx("Estimator")}</dt><dd>{person(sel.owner)}</dd></>}
          {p && tradeNames(p).length > 0 && <><dt>{tx("Trades")}</dt><dd>{tradeNames(p).join(", ")}</dd></>}
          <dt>{sel.gcs.length > 1 ? tx("Invited by") : "GC"}</dt><dd>{sel.gcs.join(", ") || tx("No GC yet")}</dd>
          {sel.projectId && sel.fromEmail && Date.now() - (sel.fromEmail.at || 0) * 1000 < RECENT_MS && <><dt>{tx("Came in")}</dt><dd><EmailState projectId={sel.projectId} fromEmail={sel.fromEmail} /></dd></>}
        </dl>
        {sel.stage === "invite" && <p className="pf-insp-note"><Tx k={"Starting makes it a project with the invitation's plans and specs; they start reading as soon as you click. <0>Read the invitation</0>"} c={[<Link className="ot-link" to={`/inbox?m=${encodeURIComponent(sel.inviteIds[0])}`} />]} /></p>}
        {sel.stage === "working" && a.kind === "price" && <p className="pf-insp-note">{a.why}{tx(". A total with placeholder prices is never a bid.")}</p>}
        {sel.stage === "submitted" && <p className="pf-insp-note">{tx("When the GC answers, record the result. Won freezes the bid as awarded and counts in the win rate.")}</p>}
      </Inspector>
    );
  })();

  const emptyFor = {
    open: mailOn
      ? { title: tx("No open bids"), body: tx("A bid starts as a project with a due date — or an invitation to bid from your connected mailbox lands here to start."), action: { label: tx("New project"), to: "/projects/start", icon: "plus" }, secondary: { label: tx("Open the Inbox"), to: "/inbox" } }
      : { title: tx("No open bids"), body: tx("A bid starts as a project: upload its plans and set the due date on New project."), action: { label: tx("New project"), to: "/projects/start", icon: "plus" } },
    invite: mailOn
      ? { title: tx("No invitations waiting"), body: tx("Invitations the Inbox reads and nobody has started yet show here."), action: { label: tx("Open the Inbox"), to: "/inbox", icon: "inbox" }, secondary: { label: tx("Show open bids"), onClick: () => setView("open") } }
      : { title: tx("No invitations waiting"), body: tx("Mail is off in this copy, so no invitations come in. Start a bid from New project with its plans."), action: { label: tx("New project"), to: "/projects/start", icon: "plus" }, secondary: { label: tx("Show open bids"), onClick: () => setView("open") } },
    working: { title: tx("Nothing in progress"), body: tx("Projects being taken off and priced show here until they're sent."), action: { label: tx("New project"), to: "/projects/start", icon: "plus" }, secondary: { label: tx("Show open bids"), onClick: () => setView("open") } },
    submitted: { title: tx("Nothing sent and waiting"), body: tx("Bids you've sent wait here for the GC's answer. Record won or lost from the bid."), action: { label: tx("Show open bids"), onClick: () => setView("open") } },
    won: { title: tx("No wins recorded yet"), body: tx("Record a sent bid won from its row; the award total counts in the win rate."), action: { label: tx("Show sent bids"), onClick: () => setView("submitted") } },
    lost: { title: tx("No losses recorded"), body: tx("Bids you mark lost show here and count in the win rate."), action: { label: tx("Show sent bids"), onClick: () => setView("submitted") } },
  };

  return (
    <PageFrame className="pf" mainLabel={tx("Bid board")} inspector={inspector}
      titleBlock={{ cells, label: tx("Bid board summary"), actions: <Link className="ot-btn" to="/projects/start" title={tx("A bid starts as a project with a due date")}><Icon name="plus" size={16} />{tx("New bid")}</Link> }}>
      <div className="pf-body" data-fill="">
        <div className="pf-bar">
          <ViewTabs label={tx("Bid stage")} views={views} value={stage} onChange={setView} />
          <span className="pf-spacer" />
          {inboxErr && <p className="pf-note" role="status"><Icon name="warning" size={15} />{tx("Invitations from the Inbox didn't load; your projects are all shown.")}</p>}
          <div className="ps-views" role="group" aria-label={tx("Layout")}>
            <button type="button" className="ps-view" aria-pressed={layout === "list"} onClick={() => setLayout("list")} aria-label={tx("List")} title={tx("List, soonest due first")}><Icon name="list" size={16} /></button>
            <button type="button" className="ps-view" aria-pressed={layout === "calendar"} onClick={() => setLayout("calendar")} aria-label={tx("Calendar")} title={tx("Calendar by bid due date")}><Icon name="calendar" size={16} /></button>
          </div>
        </div>

        {loading ? <LoadingTable rows={5} cols={[14, 36, 14, 14, 18]} label={tx("Loading bids")} />
          : err && !projects.length ? <ErrorState title={tx("The bid board didn't load")} error={err} onRetry={() => setAttempt((n) => n + 1)} />
          : layout === "calendar" ? <BidCalendar cards={shown} onOpen={select} />
          : shown.length === 0 ? <EmptyState drawing={({ open: "bids", invite: "inbox", working: "plan", submitted: "sheet", won: "done", lost: "sheet" })[stage]} {...emptyFor[stage]} />
          : (
            // Bids' own columns: the pipeline (Projects has the work's progress, files and activity) — the due date and
            // its urgency, the bid, its pipeline stage (Invitation → In progress → Sent → Won / Lost), its value, and
            // the one next action in the pipeline
            <div className="set-table-wrap pf-sheet pf-list" style={{ "--set-table-min": "820px" }}>
              <table className="set-table" data-fixed="" ref={tableRef} aria-label={stage === "open" ? tx("Open bids") : STAGE_META[stage].label}>
                <colgroup><col style={{ width: 132 }} /><col /><col data-hide-sm="" style={{ width: 168 }} /><col data-hide-sm="" style={{ width: "14%" }} /><col style={{ width: 168 }} /></colgroup>
                <thead><tr><th>{tx("Due")}</th><th>{tx("Bid")}</th><th data-hide-sm="">{tx("Stage")}</th><th data-num="" data-hide-sm="">{stage === "won" ? tx("Awarded") : tx("Bid value")}</th><th><span className="set-sr">{tx("Next action")}</span></th></tr></thead>
                <tbody className="set-enter">
                  {shown.slice(0, limit).map((c, i) => {
                    const due = dueOf(c);
                    const p = byId.get(c.projectId);
                    const v = cardValue(c);
                    const tot = c.projectId ? (v != null ? { text: money(v), money: true } : totalWords(c.summary, c.stage === "won" ? c.award : null)) : { text: tx("Not started"), money: false };
                    const no = numbers.get(c.projectId);
                    const sub = [c.gcs.length ? c.gcs.join(", ") : tx("No GC yet"), c.owner && person(c.owner), p && tradeNames(p).join(", ")].filter(Boolean).join(" · ");
                    return (
                      <tr key={c.key} data-row="" tabIndex={0} aria-selected={c.key === selKey} onClick={() => select(c.key)}
                        onDoubleClick={() => c.projectId && openProject(c)} onKeyDown={(e) => onRowKey(e, i)}>
                        <td className="pf-tall"><DateCell date={c.due ? dateOf(c.due) : null} urgency={due.when} tone={due.tone} /></td>
                        <td><span className="pf-bid">
                          <span className="pf-cell-main">
                            <b><span className="pf-ellipsis" title={c.name}>{c.name}</span>{c.sample ? <span className="pf-sample">{tx("Sample")}</span> : no && <span className="pf-bidno">{tx("Bid")}{" "}{no}</span>}</b>
                            <span title={sub}>{sub}</span>
                          </span>
                        </span></td>
                        <td data-hide-sm=""><StageCell c={c} p={p} /></td>
                        <td data-num="" data-hide-sm="" className={tot.money ? undefined : "pf-words"} title={tot.title}>{tot.text}</td>
                        <td className="pf-next-cell">{nextButton(c)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <ListMore shown={Math.min(limit, shown.length)} total={shown.length} page={20} onLimit={setLimit} noun="bids" className="pf-listmore" />
              <div className="pf-table-foot">
                <span>{tx("Soonest due first")}{stage === "open" ? tx(". Won and lost bids are under their tabs.") : "."}</span>
                <span className="pf-kbd-hint"><Tx k={"<0>J</0><1>K</1> move · <2/> details · <3>O</3> open"} c={[<kbd />, <kbd />, <kbd>↵</kbd>, <kbd />]} /></span>
              </div>
            </div>
          )}
        {!loading && layout === "list" && shown.length > 0 && shown.length < 8 && (
          <ListFill>{stage === "open" ? (mailOn ? tx("{{plural}} · start another from New project, or connect your mailbox so invitations come in on their own", { plural: plural(totals.open, "open bid") }) : tx("{{plural}} · start another from New project", { plural: plural(totals.open, "open bid") })) : `${plural(shown.length, "bid")} ${STAGE_META[stage].label.toLowerCase()}`}</ListFill>
        )}
      </div>
    </PageFrame>
  );
}
