// One exchange in the Assistant panel: the ask (with any screenshots), the live
// step trace in plain words, the answer as Markdown, the links the tools made
// (an AI takeoff's result card, suggestions to review on the canvas, a download), and copy / retry.
//
// Structured buttons act in the app (audit #22): a takeoff's next steps, "Take off rooms", the scale offer, and a
// question's "Show them on the plan" / "Skip them" never send a chat message. Only free text — and a choice only
// the assistant can carry out — goes to the model. Developer telemetry (which model, the trace, the saved run) shows
// only with the panel's developer details on (audit #59).
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { errorView, parseView, turnLinks, routeNote, groupSteps, currentActivity, modelStarting, OPEN_SHEET_CHIP, workCard, workSummary, plainSummary, sheetLine, scaleChipOffers } from "../../lib/assistantTurns.js";
import { openLauncher, plainError } from "../../lib/assistantRun.js";
import { answeredChoice, browserStore, rememberAnswer } from "../../lib/assistantMemory.js";
import { evidenceWalk } from "../../lib/planEvidence.js";
import { encodeFocus } from "../../lib/decisionFocus.js";
import { requestOpenEvidence } from "../../lib/assistantContext.js";
import { keepChipTarget, requestProposals, proposalItems, docSheetLabel } from "../../lib/proposalReview.js";
import { assistantApi } from "./assistantApi.js";
import { toast } from "../../lib/toast.js";
import { Ico } from "./icons.jsx";
import { ScanStar } from "../../brand/marks.jsx";
import Markdown from "./Markdown.jsx";
import ApprovalCard, { approveAndApply, APPROVALS_CHANGED, carryOnTarget } from "./ApprovalCard.jsx";
import RunEvidence from "./RunEvidence.jsx";
import QuantityArtifact from "./QuantityArtifact.jsx";
import RunResultCard from "./RunResultCard.jsx";
import OpenSuiteCard from "./OpenSuiteCard.jsx";
import SpecInstructionCard from "./SpecInstructionCard.jsx";
import { LibraryImportCard, LibraryAssembliesCard } from "./LibraryIntakeCard.jsx";
import { api } from "../../api.js";
import { turnCitations, sameCitationRow } from "../../lib/planEvidence.js";
import SourcePeek, { usePeek } from "../SourcePeek.jsx";
import { ChangeSetCard, QuestionCard } from "./ReviewCards.jsx";
import { AddFeatureAction, SIGNED_OUT_AI } from "../PaidFeatureLocked.jsx";
import AddCardCard from "../AddCardCard.jsx";
import { useBilling } from "../../lib/billing.js";
import { usePaidFeatures } from "../../hooks/useKentuckyExtensions.js";
import { marketplacePath } from "../../lib/kaAccess.js";
import { marketplaceOpenNow } from "../../lib/marketplace.js";
import EstimateChangesCard from "../EstimateChangesCard.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const MARK = { ok: () => Ico.check(12), waiting: () => "○", stopped: () => "–", deferred: () => "↻", unknown: () => "?" };
const WORD = { ok: "done", waiting: "waiting for you", stopped: "stopped", deferred: "tried again later", unknown: "not confirmed", fail: "didn't finish" };

function StepLine({ s, details }) {
  if (s.said != null) return <div className="as-step-said">{s.said}</div>;
  const mark = s.state === "run" ? <ScanStar size={12} working title={tx("running")} /> : (MARK[s.state] || (() => "!"))();
  const summary = details ? s.summary : plainSummary(s.summary);
  return (
    <div className={`as-step as-step-${s.state}`}>
      <span className="as-step-mark">{mark}</span>
      <span className="as-step-text">
        {details ? <code>{s.tool}</code> : s.label}
        {s.state === "run" && s.elapsed_s > 0 && <span> · {s.elapsed_s}{" "}{tx("s")}</span>}
        {s.state === "deferred" && details && <span className="as-step-sum">{" "}{tx("— deferred to the next round")}</span>}
        {s.state === "unknown" && !details && <span className="as-step-sum">{" "}{tx("— not confirmed")}</span>}
        {summary && s.state !== "deferred" && (details || s.state === "fail" || s.state === "waiting") && <span className="as-step-sum"> — {summary}</span>}
        {!details && WORD[s.state] && <span className="ot-sr"> ({WORD[s.state]})</span>}
      </span>
    </div>
  );
}

// A run of the same step (30 x "Revising a suggestion"): one line with the count, the lines behind a click.
// Only genuine failures turn it red; calls tried again in a later round read as done once they ran.
function GroupLine({ g, details }) {
  const [open, setOpen] = useState(false);
  const mark = g.state === "run" ? <ScanStar size={12} working title={tx("running")} /> : (MARK[g.state] || (() => "!"))();
  return (
    <div className={`as-step-group as-step-${g.state}`}>
      <button type="button" className="as-step as-step-groupbtn" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="as-step-mark">{mark}</span>
        <span className="as-step-text">{g.label}
          {g.failed > 0 && <span className="as-step-sum"> · {g.failed}{" "}{tx("didn't finish")}</span>}
          {g.deferred > 0 && details && <span className="as-step-deferred"> · {g.deferred}{" "}{tx("deferred to the next round")}</span>}
          <span className="as-step-sum"> {open ? "▾" : "▸"}</span>
        </span>
      </button>
      {open && <div className="as-step-members">{g.steps.map((s, j) => <StepLine key={j} s={s} details={details} />)}</div>}
    </div>
  );
}

// The work card: what the run is doing, as a checklist of real steps (a server plan when the steps were known up front,
// otherwise the steps that ran), the current activity with elapsed time, the sheets it has worked on, and a visible
// "Reconnecting…" when the stream dropped (audit #21).
const PLAN_MARK = { pending: "○", active: null, done: "✓", skipped: "–", failed: "!", waiting: "○", unknown: "?" };
const PLAN_WORD = { pending: "not started", active: "in progress", done: "done", skipped: "skipped", failed: "failed", waiting: "waiting for you", unknown: "not confirmed" };
function WorkCard({ turn, ask }) {
  const card = workCard(turn);
  const activity = currentActivity(turn.steps, turn.setup);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const elapsed = turn.startedAt ? Math.max(0, Math.round((now - turn.startedAt) / 1000)) : null;
  const items = card.items.slice(-6), hidden = card.items.length - items.length;
  const sheets = sheetLine(turn);
  return (
    <section className="as-work" aria-label={tx("Work in progress")} data-testid="work-card">
      <header className="as-work-head">
        <ScanStar size={14} reach={1.6} working />
        <strong>{card.goal || (ask ? ask.slice(0, 90) + (ask.length > 90 ? "…" : "") : tx("Working"))}</strong>
        {elapsed != null && <span className="as-work-time">{elapsed < 60 ? `${elapsed} s` : tx("{{v12}} min {{v2}} s", { v12: Math.floor(elapsed / 60), v2: elapsed % 60 })}</span>}
      </header>
      {items.length > 0 && (
        <ol className="as-work-list">
          {hidden > 0 && <li className="as-work-more">{hidden}{" "}{tx("earlier step")}{hidden === 1 ? "" : "s"}</li>}
          {items.map((it, k) => (
            <li key={k} data-state={it.state}>
              <span className="as-work-mark" aria-hidden="true">{it.state === "active" ? <ScanStar size={12} working /> : PLAN_MARK[it.state]}</span>
              <span>{it.label}</span><span className="ot-sr"> — {PLAN_WORD[it.state]}</span>
            </li>
          ))}
        </ol>
      )}
      <footer className="as-work-foot">
        {turn.reconnecting
          ? <span className="as-work-reconnect" role="status">{tx("Reconnecting…")}</span>
          : <span>{activity ? activity.label : turn.draft ? tx("Writing the answer") : tx("Thinking")}{activity?.elapsed_s > 0 ? " " + tx("· {{elapsed_s}} s", { elapsed_s: activity.elapsed_s }) : ""}</span>}
        {!turn.reconnecting && modelStarting(activity) && <span className="as-work-note" role="status" data-testid="model-starting">{tx("The model is starting up. The first run after a quiet spell can take 2 to 4 minutes; runs after that take seconds.")}</span>}
        {(sheets || card.proposed > 0) && <span>{[sheets, !sheets && card.proposed ? `${card.proposed} suggested` : ""].filter(Boolean).join(" · ")}</span>}
      </footer>
    </section>
  );
}

// The reading job a start_parse kicked off: live state comes from the panel's poller.
function ParseCard({ link, job, onOpenProject }) {
  const v = parseView(job);
  return (
    <div className={`as-job as-job-${v.tone}`} role="status">
      <span className="as-job-ico">{v.tone === "run" ? <ScanStar size={12} working title={tx("running")} /> : v.tone === "ok" ? Ico.check(16) : v.tone === "bad" ? Ico.warn(16) : Ico.spark(16)}</span>
      <div className="as-job-body">
        <strong>{v.title}</strong>
        <small>{v.detail}</small>
        {v.tone === "run" && <div className="as-job-bar" aria-hidden="true"><span /></div>}
      </div>
      <button type="button" className="as-btn as-btn-quiet" onClick={() => onOpenProject(link.project_id)}>{tx("Open project")}</button>
    </div>
  );
}

// The hosted floor model runs for minutes after the assistant starts it: follow the job here so the person sees it
// working. No fixed estimate (it stayed "usually under a minute" for minutes): the time so far and the queue. Done
// takes the rooms off through the AI takeoff launcher (no chat message); failed offers Retry.
const FLOOR_ACTIVE = new Set(["queued", "running"]);
const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
function FloorJobCard({ link, onOpenCanvas }) {
  const nav = useNavigate();
  const [job, setJob] = useState(null);
  const [err, setErr] = useState("");
  const [tick, setTick] = useState(0);
  const [again, setAgain] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const status = job?.status || "queued";
  const active = FLOOR_ACTIVE.has(status) && !err;
  useEffect(() => {
    let live = true, timer = null, tries = 0;
    const poll = async () => {
      try {
        const j = await api.floorJobProgress(link.project_id, link.job_id);
        if (!live) return;
        setJob(j); setErr(""); setTick(0);
        if (FLOOR_ACTIVE.has(j.status) && ++tries < 400) timer = setTimeout(poll, 2500);
      } catch (e) {
        if (!live) return;
        setErr(plainError(e, tx("Couldn't check on the rooms")));
        if (++tries < 400) timer = setTimeout(poll, 15000);
      }
    };
    poll();
    return () => { live = false; clearTimeout(timer); };
  }, [link.project_id, link.job_id, again]);
  useEffect(() => {
    if (!active) return undefined;
    const t = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, [active]);
  const elapsed = job?.elapsed_s != null ? job.elapsed_s + tick : null;
  const sheet = (link.sheet_id || "").replace(/\.pdf(#|$)/i, "$1");
  const done = status === "done", failed = status === "failed" || status === "unavailable";
  const tone = err ? "bad" : done ? "ok" : failed ? "bad" : "run";
  const pct = typeof job?.progress_pct === "number" && Number.isFinite(job.progress_pct)
    ? Math.max(2, Math.min(100, Math.round(job.progress_pct)))
    : null;
  const stageLabel = job?.stage_label || "";
  const title = err ? tx("Checking on the rooms again shortly") : done ? tx("Rooms found{{v1}}", { v1: job.rooms_found != null ? `: ${job.rooms_found}` : "" })
    : failed ? tx("Couldn't find the rooms on this sheet")
    : status === "queued" ? tx("Finding rooms: waiting for a slot")
    : stageLabel ? `${tx("Finding rooms")} · ${stageLabel}${pct != null ? ` (${pct}%)` : ""}`
    : tx("Finding rooms");
  const detail = err ? err : done ? "Take them off, then review each outline before you keep it."
    : failed ? "Retry, or take the sheet off from its own lines in AI takeoff."
    : [sheet, elapsed != null ? `${mmss(elapsed)} so far` : "", job?.queue_position ? `${job.queue_position} ahead` : ""].filter(Boolean).join(" · ");
  const takeOff = () => {
    const href = openLauncher({ projectId: link.project_id, trade: "floors", sheets: link.sheet_id ? [link.sheet_id] : [], autostart: true });
    if (href) nav(href);
  };
  const retry = async () => {
    setRetrying(true);
    try { await api.processFloorSheet(link.project_id, link.sheet_id); setAgain((n) => n + 1); }
    catch (e) {
      if (e?.paidFeature && !marketplaceOpenNow()) toast.warn(tx("That isn't available yet. Connect your own AI agent under Settings › Account & AI."), { key: "floor-locked" });
      else if (e?.paidFeature) toast.warn(`${e.paidFeature.title || tx("This needs a Kentucky AI feature")}: ${e.paidFeature.message || tx("see it in the Marketplace.")}`,
        { key: "floor-locked", action: { label: tx("Open the Marketplace"), onClick: () => { window.location.assign(marketplacePath(e.paidFeature.feature || "hosted_models")); } } });
      else toast.error(tx("Couldn't start it again: {{plainError}}", { plainError: plainError(e) }), { action: { label: tx("Open the sheet"), onClick: () => onOpenCanvas(link.sheet_id) } });
    }
    finally { setRetrying(false); }
  };
  return (
    <div className={`as-job as-job-${tone}`} role="status" aria-live="polite" data-testid="floor-job">
      <span className="as-job-ico">{tone === "run" ? <ScanStar size={12} working title={tx("running")} /> : tone === "ok" ? Ico.check(16) : Ico.warn(16)}</span>
      <div className="as-job-body">
        <strong>{title}</strong>
        <small>{detail}</small>
        {tone === "run" && (
          <div
            className={`as-job-bar${pct != null ? " as-job-bar-det" : ""}`}
            role="progressbar"
            aria-label={tx("Room finding progress")}
            aria-valuenow={pct != null ? pct : undefined}
            aria-valuemin={pct != null ? 0 : undefined}
            aria-valuemax={pct != null ? 100 : undefined}
            aria-valuetext={stageLabel ? `${stageLabel}${pct != null ? ` (${pct}%)` : ""}` : (elapsed != null ? `${mmss(elapsed)} elapsed` : "running")}
          >
            <span style={pct != null ? { width: `${pct}%` } : undefined} />
          </div>
        )}
      </div>
      {done ? <button type="button" className="as-btn as-btn-quiet" onClick={takeOff}>{tx("Take off rooms")}</button>
        : failed && link.sheet_id ? <button type="button" className="as-btn as-btn-quiet" disabled={retrying} onClick={retry}>{retrying ? tx("Starting…") : tx("Retry")}</button>
        : link.sheet_id ? <button type="button" className="as-btn as-btn-quiet" onClick={() => onOpenCanvas(link.sheet_id)}>{tx("Open sheet")}</button> : null}
    </div>
  );
}

// The sheet's printed plan scale, set with one click (the person's confirmation). Sheets that print the same scale
// share one button. With the scale set, the takeoff the answer was about runs again through the launcher — no
// "go ahead" chat message (audit #22).
function ScaleOffer({ offers, projectId, onOpenCanvas, takeoff }) {
  const nav = useNavigate();
  const [state, setState] = useState("");
  const first = offers[0];
  const names = offers.map((o) => o.sheet).join(", ");
  const use = async () => {
    setState("setting");
    try {
      for (const o of offers) await api.confirmScale(projectId, o.sheet_id, o.label);
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
      setState("set");
      const sheets = takeoff?.sheets?.length ? takeoff.sheets.map((s) => s.sheet_id) : offers.map((o) => o.sheet_id);
      const launch = () => { const href = openLauncher({ projectId, trade: takeoff?.trade || "", sheets, autostart: !!takeoff?.trade }); if (href) nav(href); };
      if (takeoff?.trade) { toast.success(tx("Scale set on {{names}} ({{label}}). Running the takeoff again.", { names, label: first.label })); launch(); }
      else toast.success(tx("Scale set on {{names}} ({{label}}).", { names, label: first.label }), { action: { label: tx("Run AI takeoff"), onClick: launch } });
    } catch (e) {
      setState(tx("Couldn't set the scale: {{plainError}}", { plainError: plainError(e) }));
    }
  };
  return (
    <div className="as-scale-offer">
      <button type="button" className="as-btn" onClick={use} disabled={state === "setting" || state === "set"}
              title={first.why}>
        {state === "set" ? tx("Scale set: {{label}}", { label: first.label }) : tx("Use {{label}} on {{v1}}", { label: first.label, v1: offers.length > 1 ? tx("all {{length}} sheets ({{names}})", { length: offers.length, names }) : first.sheet })}
      </button>
      <small>{first.why ? `${first.why}. ` : ""}{offers.map((o) => (
        <button key={o.sheet_id} type="button" className="as-mini" onClick={() => onOpenCanvas(o.sheet_id)}>
          {offers.length > 1 ? tx("Open {{sheet}}", { sheet: o.sheet }) : tx("Open the sheet")}
        </button>
      ))}</small>
      {state && state !== "setting" && state !== "set" && <small role="alert">{state}</small>}
    </div>
  );
}

const ASKED_LABEL = { requested: "asked", implied: "follows", unrequested: tx("not asked") };
const STATUS_LABEL = { done: "done", awaiting_approval: tx("waiting for approval"), not_done: tx("not done") };

// What the turn changed, from the server's ledger (not the model's words): every quantity / estimate line it moved,
// duplicates it added, and each thing asked for, done or not.
function ChangeList({ ledger }) {
  const unasked = ledger.changes.filter((c) => c.asked === "unrequested").length;
  const missed = ledger.requested.filter((r) => r.status === "not_done").length;
  const flagged = unasked || missed || ledger.duplicates.length;
  return (
    <details className={`as-changes${flagged ? " as-changes-flag" : ""}`} open={!!flagged}>
      <summary>
        {tx("Changed this turn:")}{" "}{ledger.changes.length}
        {unasked ? " " + tx("· {{unasked}} not asked for", { unasked }) : ""}{ledger.duplicates.length ? " " + tx("· {{length}} duplicate", { length: ledger.duplicates.length }) : ""}
        {missed ? " " + tx("· {{missed}} not done", { missed }) : ""}
      </summary>
      {ledger.changes.length > 0 && (
        <ul>{ledger.changes.map((c, i) => (
          <li key={i} className={`as-change-${c.asked}`}><span className="as-change-tag">{ASKED_LABEL[c.asked] || c.asked}</span> {c.text}</li>
        ))}</ul>
      )}
      {ledger.duplicates.length > 0 && (
        <ul>{ledger.duplicates.map((d, i) => (
          <li key={i} className="as-change-unrequested"><Tx k={"<0>duplicate</0> <1/> on <2/>: <3/> overlapping shapes"} c={[<span className="as-change-tag" />, d.label, d.sheet, d.shapes]} /></li>
        ))}</ul>
      )}
      {ledger.requested.length > 0 && (
        <ul>{ledger.requested.map((r, i) => (
          <li key={i} className={`as-req-${r.status}`}><span className="as-change-tag">{STATUS_LABEL[r.status] || r.status}</span> {r.text}{r.reason ? ` — ${r.reason}` : ""}</li>
        ))}</ul>
      )}
    </details>
  );
}

function offersByScale(offers) {
  const groups = new Map();
  for (const o of offers || []) groups.set(o.label, [...(groups.get(o.label) || []), o]);
  return [...groups.values()];
}

const REPORT_REASONS = ["Wrong symbol or item", "Wrong scale or quantity", "Missed an area", "Wrong source sheet", "Didn't do what I asked"];

// A question the Assistant refused for want of a card. Once a card is on file the refusal is history: it says so, and the last
// one offers to ask again, instead of still asking for a card (launch review 2026-12-02).
function CardRefusal({ isLast, busy, onRetry }) {
  const billing = useBilling();
  if (billing?.card_on_file !== true) return <AddCardCard kind="assistant" compact refresh />;
  return (
    <div className="as-error as-error-resolved" role="status">
      <span className="as-error-ico">{Ico.check(16)}</span>
      <div>
        <strong>{tx("Card added")}</strong>
        <p>{tx("This question was asked before the card was on file, so it was not answered. Nothing was charged.")}</p>
        {isLast && onRetry && <div className="as-error-actions">
          <button type="button" className="as-btn" onClick={onRetry} disabled={busy}>{Ico.retry(13)}{" "}{tx("Ask again")}</button></div>}
      </div>
    </div>
  );
}

function Turn({ turn, details, isLast, busy, jobs, onRetry, onChip, onOpenCanvas, onOpenProject, onDownload, onSettings, canSettings, projectId, conversationId, onOpenCitation, who = "", sheetRefs = null }) {
  const nav = useNavigate();
  const [copied, setCopied] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const [answeredQ, setAnsweredQ] = useState([]);
  const [reporting, setReporting] = useState(false);
  const [reported, setReported] = useState(false);
  const store = browserStore();
  const steps = turn.steps || [];
  const toolSteps = steps.filter((s) => s.tool);
  const running = turn.status === "running";
  // Outside details the trace is one line while the turn runs (what it is doing now) and folded away once the answer is
  // in, behind "N steps"; details shows every call
  const [changesOnly, setChangesOnly] = useState(false);
  const changeSteps = steps.filter((s) => s.writes);
  const rows = details ? steps : groupSteps(changesOnly ? changeSteps : steps);
  const collapsed = !details && !showAll;
  const visible = collapsed ? [] : rows;
  const links = turnLinks(turn);
  const takeoff = links.find((l) => l.kind === "takeoff_result") || null;
  // rooms a takeoff could not add belong on that takeoff's suggestion card, not in a separate card (ReviewCards.jsx)
  const canvasSheets = new Set(links.filter((l) => l.kind === "canvas").map((l) => l.sheet_id || ""));
  const onCard = (q) => q.id.startsWith("withheld:") && canvasSheets.has(q.id.split(":").slice(2).join(":"));
  const isAnswered = (q) => answeredQ.includes(q.id) || !!answeredChoice(store, who, turn.id, q.id);
  const markAnswered = (q, label) => { rememberAnswer(store, who, turn.id, q.id, label); setAnsweredQ((a) => [...a, q.id]); };
  // A choice acts in the app when it can (show the rooms, skip them); only one the assistant must carry out is sent,
  // and the person's bubble shows the choice they clicked, never the prepared wording (audit #22, #59)
  const choose = (q, choice, reply) => {
    const c = choice || { label: reply, reply };
    if (c.action === "show_rooms") {
      const spots = q.spots || [];
      const focus = evidenceWalk(spots.map((s) => ({ title: s.label || tx("Room not added"), citations: [{ sheet_id: s.sheet_id, bbox_norm: s.bbox_norm, text: s.label }] })));
      if (focus && requestOpenEvidence(projectId, focus)) { markAnswered(q, c.label); return; }
      if (focus) { markAnswered(q, c.label); nav(`/projects/${encodeURIComponent(projectId)}/canvas?focus=${encodeFocus(focus)}`); return; }
      const sheet = q.sheet_id || q.id.split(":").slice(2).join(":");
      if (sheet) { markAnswered(q, c.label); onOpenCanvas(sheet); toast.info(tx("These rooms have no outline to point at. They are listed under “Why, room by room”.")); return; }
    }
    if (c.action === "skip") {
      markAnswered(q, c.label);
      toast.info(tx("Left out: {{v1}} room{{v2}}. {{v3}} in the takeoff; draw {{v4}} on the canvas any time.", { v1: q.detail.length || 1, v2: (q.detail.length || 1) === 1 ? "" : "s", v3: (q.detail.length || 1) === 1 ? tx("It isn't") : tx("They aren't"), v4: (q.detail.length || 1) === 1 ? "it" : "them" }));
      return;
    }
    markAnswered(q, c.label);
    onChip({ text: c.reply, label: c.label });
  };
  // an older turn's question still answers: its in-app choices act now, and a request waits its turn (Assistant queues it)
  const answerProps = (q) => ({ q, busy: false, onChip: (reply, choice) => choose(q, choice, reply), answered: isAnswered(q),
                                onAnswered: () => {} });
  const answer = turn.reply || turn.draft;
  const kaSignedIn = usePaidFeatures().signed_in;
  const err0 = turn.error ? errorView(turn.error) : null;
  // no Kentucky AI models because nobody is signed in: the one signed-out sentence, with the sign-in as its action
  const err = err0 && err0.addModels && !kaSignedIn ? { ...err0, title: tx("Sign in to Kentucky AI"), body: SIGNED_OUT_AI } : err0;
  // 2026-10-18 (owner: "all these sources are confusing"): no Sources list under the answer. Citation data still
  // reaches Markdown, whose inline markers are plain underlined words that act only on a click.
  const citations = turnCitations(turn);
  // One spot per cited row; the canvas bar's arrows step through every row this answer cites.
  const asRow = c => {
    const boxes = citations.filter(other => sameCitationRow(other, c)).map(cell => cell.bbox_norm);
    return { ...c, ref: `Row ${c.row_key}`, bbox_norm: [Math.min(...boxes.map(b => b[0])), Math.min(...boxes.map(b => b[1])), Math.max(...boxes.map(b => b[2])), Math.max(...boxes.map(b => b[3]))] };
  };
  const citedRows = () => citations.filter((cell, k) => citations.findIndex(other => sameCitationRow(other, cell)) === k).map(asRow);
  const openRow = c => {
    const rows = citedRows();
    onOpenCitation?.(asRow(c), rows, rows.findIndex(row => sameCitationRow(row, c)));
  };
  // Hover/focus on a citation previews the cited region (crop + box + version) without leaving the answer.
  const peeker = usePeek();
  const onPeek = useMemo(() => ({
    show: (el, c, now) => peeker.show(el, { cite: c }, now), hide: peeker.hide,
  }), [peeker.show, peeker.hide]);
  const peekRows = peeker.peek ? citedRows() : [];
  const lastSheet = [...links].reverse().find((l) => l.sheet_id)?.sheet_id || takeoff?.sheets?.[0]?.sheet_id || "";
  // Several approval cards in one answer (a price per finish, a quantity per line): one click approves and saves them
  // all, each still checked by the server against its own preview; one that is no longer pending is left as it is.
  const approvalLinks = links.filter((l) => l.kind === "approval");
  const [approvingAll, setApprovingAll] = useState(false);
  // Once every card of this answer is decided, the rest of the person's request carries on by itself (live 2026-11-06:
  // "Approve it and I'll carry on with the rest", then nothing carried on after the approval, three times). The server's
  // turn ledger lists what the cards left (changes.after_approval); the continuation turn is told exactly that.
  const carried = useRef(false);
  const carryOn = async () => {
    if (carried.current || !(turn.ledger?.afterApproval?.length > 0)) return;
    const records = await Promise.all(approvalLinks.map((l) => assistantApi.approval(l.project_id, l.approval_id).catch(() => null)));
    const go = carryOnTarget(records);
    if (!go || carried.current) return;
    carried.current = true;
    onChip({ text: tx("Continue the approved request."), label: tx("Carry on with the rest"), approvalId: go });
  };
  const approveAll = async () => {
    setApprovingAll(true);
    let saved = 0;
    const failed = [];
    for (const l of approvalLinks) {
      try {
        const r = await approveAndApply(l);
        if (r?.state === "committed") saved++;
      } catch (e) { if (!/already been decided|expired/i.test(e.message || "")) failed.push(e.message); }
    }
    setApprovingAll(false);
    window.dispatchEvent(new CustomEvent(APPROVALS_CHANGED));
    carryOn();
    if (failed.length) toast.info(tx("Saved {{saved}}. {{length}} could not be approved: {{v1}}", { saved, length: failed.length, v1: failed[0] }));
    else toast.success(tx("Approved and saved {{saved}} change{{v1}}.", { saved, v1: saved === 1 ? "" : "s" }));
  };
  // "Keep the TL3 shape" / "Keep these 22 suggestions": the person's click IS the Keep, so it runs on the open canvas
  // (the same Keep, undo included) instead of asking the model, which cannot keep for them. true when handled.
  const keepChip = (text) => {
    if (!projectId || !keepChipTarget(text, [])) return false;
    const items = requestProposals(projectId, "list", {});
    if (!items) {
      // No canvas open: the same Keep runs on the server, on whatever sheet the suggestions are (live 2026-11-06, run D:
      // "keep the A610 faces" stayed pencil because that sheet was not open). A keep chip never goes to the model.
      keepOnServer(text);
      return true;
    }
    runKeep(text, items);
    return true;
  };
  const keepOnServer = async (text) => {
    try {
      const doc = await api.getAnnotations(projectId);
      const target = keepChipTarget(text, proposalItems(doc?.shapes, doc?.conditions, { labelOf: docSheetLabel(doc) }));
      if (!target?.ids.length) { toast.info(target?.tag ? tx("Nothing suggested on {{tag}} is left to keep.", { tag: target.tag }) : tx("Nothing is left to keep.")); return; }
      const r = await assistantApi.shapeReview(projectId, { op: "keep", shape_ids: target.ids, reason: text });
      const detail = { projectId };
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail }));
      window.dispatchEvent(new CustomEvent("otp:estimate-changed", { detail }));
      toast.success(tx("Kept {{changed}}{{v1}}.{{v2}}{{v3}}", { changed: r.changed, v1: target.tag ? ` on ${target.tag}` : "", v2: target.flaggedLeft ? " " + tx("{{flaggedLeft}} flagged stay for a look.", { flaggedLeft: target.flaggedLeft }) : "", v3: r.note ? ` ${r.note}` : "" }),
        { key: "keep", action: { label: tx("Undo"), onClick: () => assistantApi.undoShapeReview(projectId, r.undo_id)
          .then(() => { window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail })); toast.info(tx("Undone: back to suggestions.")); })
          .catch((e) => toast.warn(e.message)) } });
    } catch (e) { toast.warn(tx("Could not keep them: {{message}}", { message: e.message })); }
  };
  const runKeep = (text, items) => {
    const target = keepChipTarget(text, items);
    if (!target.ids.length) { toast.info(target.tag ? tx("Nothing suggested on {{tag}} is left to keep.", { tag: target.tag }) : tx("Nothing is left to keep.")); return true; }
    const r = requestProposals(projectId, "accept", { ids: target.ids });
    if (!r || r.refused) { toast.info(r?.refused || tx("Open the canvas to keep these suggestions.")); return true; }
    toast.success(tx("Kept {{done}}{{v1}}.{{v2}} Undo is on the canvas.", { done: r.done, v1: target.tag ? ` on ${target.tag}` : "", v2: target.flaggedLeft ? " " + tx("{{flaggedLeft}} flagged stay for a look.", { flaggedLeft: target.flaggedLeft }) : "" }));
  };

  const copy = async () => {
    try { await navigator.clipboard.writeText(turn.reply || ""); setCopied(true); setTimeout(() => setCopied(false), 1400); }
    catch { toast.warn(tx("Couldn't copy: the browser blocked the clipboard.")); }
  };
  const report = async (why) => {
    try {
      await api.sendFeedback({ kind: "bug", page: "assistant", project_id: projectId || "",
        message: tx("Assistant answer marked wrong: {{why}}. Turn {{v1}}. Asked: \"{{slice}}\"", { why, v1: turn.id || "?", slice: String(turn.ask || "").slice(0, 300) }) });
      setReported(true); setReporting(false);
      toast.success(tx("Thanks — sent to the team."));
    } catch (e) {
      toast.error(tx("Couldn't send that: {{plainError}}", { plainError: plainError(e, tx("the server didn't answer")) }), { action: { label: tx("Retry"), onClick: () => report(why) } });
    }
  };

  return (
    <div className="as-turn" data-turn-id={turn.id || undefined}>
      {(turn.ask || turn.images?.length > 0) && (
        <div className="as-ask">
          <h3 className="ot-sr">{tx("You said")}</h3>
          {turn.images?.length > 0 && (
            <div className="as-ask-imgs">
              {turn.images.map((im, i) => im.thumb
                ? <img key={i} src={im.thumb} alt={im.name || tx("attached image")} title={im.name} />
                : <span key={i} className="as-chip-doc">{(im.name || "file").slice(0, 14)}</span>)}
            </div>
          )}
          {turn.ask && <div className="as-ask-text">{turn.label || turn.ask}</div>}
        </div>
      )}

      <div className="as-reply">
        <h3 className="ot-sr">{tx("Assistant")}</h3>
        {running && !details && !showAll && <WorkCard turn={turn} ask={turn.label || turn.ask} />}
        {(steps.length > 0 || (running && turn.thinking)) && (
          <div className="as-trace">
            {collapsed && !running && toolSteps.length > 0 && (
              <button type="button" className="as-trace-more as-trace-summary" onClick={() => setShowAll(true)} title={workSummary(workCard(turn)) || tx("Show every step")}>
                <Tx k={"Worked through <0/> step"} c={[toolSteps.length]} />{toolSteps.length === 1 ? "" : "s"} <span aria-hidden="true">›</span>
              </button>
            )}
            {running && collapsed && toolSteps.length > 0 && (
              <button type="button" className="as-trace-more" onClick={() => setShowAll(true)}>{tx("show every step")}</button>
            )}
            {showAll && !details && (
              <span className="as-trace-tools">
                <button type="button" className="as-trace-more" onClick={() => setShowAll(false)}>{tx("hide steps")}</button>
                {changeSteps.length > 0 && !running && <button type="button" className="as-trace-more" aria-pressed={changesOnly}
                  onClick={() => setChangesOnly((v) => !v)}>{changesOnly ? tx("every step") : tx("what changed ({{length}})", { length: changeSteps.length })}</button>}
              </span>
            )}
            {visible.map((s, j) => s.group ? <GroupLine key={j} g={s} details={details} /> : <StepLine key={j} s={s} details={details} />)}
            {running && (showAll || details) && turn.thinking && !turn.draft && (
              <div className="as-step as-step-run"><span className="as-step-mark"><ScanStar size={12} working /></span><span className="as-step-text">{turn.reconnecting ? tx("Reconnecting…") : tx("Thinking…")}</span></div>
            )}
          </div>
        )}

        {/* an AI takeoff's result is its card; the prose the model would recite is behind "Show the written summary" */}
        {answer && (!takeoff || running) && <Markdown text={answer} streaming={running} citations={citations} onOpenCitation={openRow} onPeek={onPeek}
          sheetRefs={sheetRefs} onOpenSheet={onOpenCanvas} />}
        {answer && takeoff && !running && <WrittenSummary text={answer} citations={citations} openRow={openRow} onPeek={onPeek} sheetRefs={sheetRefs} onOpenCanvas={onOpenCanvas} />}
        {peeker.peek && <SourcePeek projectId={peeker.peek.cite.project_id || projectId} citations={peekRows} anchor={peeker.peek.anchor}
          start={Math.max(0, peekRows.findIndex(row => sameCitationRow(row, peeker.peek.cite)))} onClose={peeker.close}
          onOpen={(c, list, at) => { peeker.close(); onOpenCitation?.(c, list, at); }} />}
        {!running && !turn.error && turn.status !== "stopped" && (turn.specificationEvidence || turn.confirmedSpecInstructionId) &&
          <SpecInstructionCard projectId={projectId} conversationId={conversationId} turn={turn} busy={busy} onContinue={onChip} />}
        {routeNote(turn.route, details) && (
          <div className={`as-route${turn.route?.escalated_from ? " is-escalated" : ""}`} data-testid="route-note">
            {routeNote(turn.route, details)}
          </div>
        )}
        {details && turn.id && <RunEvidence turnId={turn.id} />}
        {turn.status === "stopped" && <div className="as-note">{tx("Stopped.")}{" "}{toolSteps.some((s) => s.state === "ok") ? tx("Anything already suggested stays on the canvas for review.") : ""}</div>}

        {approvalLinks.length > 1 && !running && (
          <div className="as-error-actions" role="group" aria-label={tx("Approve these changes together")}>
            <button type="button" className="as-btn" disabled={busy || approvingAll} onClick={approveAll}>
              {approvingAll ? tx("Approving…") : tx("Approve all {{length}}", { length: approvalLinks.length })}</button>
          </div>
        )}
        {links.length > 0 && (
          <div className="as-links">
            {links.map((l, i) => l.kind === "workflow_review" ? (
              <Link key={i} className="as-link-card" to={`/settings?workflow=${encodeURIComponent(l.workflow_id)}&revision=${encodeURIComponent(l.workflow_revision)}&project=${encodeURIComponent(l.project_id)}#account`}>
                <span><strong>{tx("Review saved workflow")}</strong><small>{tx("Choose conditions and check specifications. No changes yet.")}</small></span>
              </Link>
            ) : l.kind === "takeoff_result" ? (
              <RunResultCard key={`tr:${i}`} card={l} projectId={l.project_id || projectId} who={who}
                runId={`${turn.id}:${i}`} />
            ) : l.kind === "open_suite" ? (
              <OpenSuiteCard key={`os:${i}`} link={l} projectId={projectId} runId={`${turn.id}:${i}`} />
            ) : l.kind === "estimate_proposals" ? (
              <EstimateChangesCard key={`ep:${l.project_id}`} projectId={l.project_id || projectId} proposalIds={l.proposal_ids} />
            ) : l.kind === "approval" ? (
              <ApprovalCard key={l.approval_id} link={l} onContinue={onChip} onSettled={carryOn} busy={busy} />
            ) : l.kind === "inbox_action" ? (
              <Link key={`ia:${l.message_id}`} className="as-link-card" to={`/inbox?m=${encodeURIComponent(l.message_id)}`}>
                <span><strong>{l.title || tx("Review in the Inbox")}</strong><small>{tx("Open the message to confirm. Nothing has run yet.")}</small></span>
              </Link>
            ) : l.kind === "quantity_check" ? (
              <QuantityArtifact key={l.artifact_id} link={l} />
            ) : l.kind === "library_import" ? (
              <LibraryImportCard key={l.preview_id} link={l} />
            ) : l.kind === "library_assemblies" ? (
              <LibraryAssembliesCard key={`${l.intake_id}:${l.drafts.map((d) => d.index).join(",")}`} link={l} />
            ) : l.kind === "floor_job" ? (
              <FloorJobCard key={l.job_id} link={l} onOpenCanvas={onOpenCanvas} />
            ) : l.kind === "parse" ? (
              <ParseCard key={i} link={l} job={jobs?.[l.project_id]} onOpenProject={onOpenProject} />
            ) : l.kind === "project" ? (
              <button key={i} type="button" className="as-link-card" onClick={() => onOpenProject(l.project_id)}>
                <span className="as-link-ico">{Ico.canvas(16)}</span>
                <span><strong>{l.name || tx("Project")}</strong><small>{tx("Open the project")}</small></span>
              </button>
            ) : l.kind === "source" ? (
              <button key={i} type="button" className="as-link-card" onClick={() => onOpenCanvas(l.sheet_id)}>
                <span className="as-link-ico">{Ico.canvas(16)}</span>
                <span><strong>{tx("Source drawing")}</strong><small>{tx("Open the sheet for review")}</small></span>
              </button>
            ) : l.kind === "canvas" ? (
              <ChangeSetCard key={`cs:${l.sheet_id || i}`} link={l} projectId={projectId} busy={busy} onOpenCanvas={onOpenCanvas}
                skipped={(turn.questions || []).filter(onCard).filter((q) => q.id.split(":").slice(2).join(":") === (l.sheet_id || "")).map(answerProps)[0]} />
            ) : l.kind === "download" ? (
              <button key={i} type="button" className="as-link-card" onClick={() => onDownload(l)}>
                <span className="as-link-ico">{Ico.download(16)}</span>
                <span><strong>{l.filename}</strong><small>{tx("Download")}</small></span>
              </button>
            ) : null)}
          </div>
        )}

        {!running && (turn.questions || []).filter((q) => !onCard(q)).map((q) => (
          <QuestionCard key={q.id} {...answerProps(q)} />
        ))}

        {err && turn.error.code === "card_required" && <CardRefusal isLast={isLast} busy={busy} onRetry={onRetry} />}
        {err && turn.error.code !== "card_required" && (
          <div className={`as-error as-error-${turn.error.code}`} role="alert">
            <span className="as-error-ico">{turn.error.code === "offline" ? Ico.offline(16) : turn.error.code === "key_rejected" ? Ico.key(16) : Ico.warn(16)}</span>
            <div>
              <strong>{err.title}</strong>
              <p>{err.body}</p>
              {details && err.detail && <p className="as-muted">{err.detail}</p>}
              <div className="as-error-actions">
                {err.addModels && <AddFeatureAction feature="hosted_models" className="as-btn" />}
                {err.settings && <button type="button" className="as-btn" onClick={onSettings}>{tx("Open Settings → Account & AI")}</button>}
                {err.retry && isLast && <button type="button" className="as-btn as-btn-quiet" onClick={onRetry} disabled={busy}>{Ico.retry(13)}{" "}{tx("Retry")}</button>}
                {err.review && projectId && <button type="button" className="as-btn as-btn-quiet" onClick={() => onOpenCanvas(lastSheet)}>{tx("See what was saved")}</button>}
              </div>
            </div>
          </div>
        )}

        {!running && turn.ledger && <ChangeList ledger={turn.ledger} />}

        {isLast && !running && turn.scaleOffers?.length > 0 && !takeoff?.scale_offers?.length && (
          <div className="as-scale-offers" role="group" aria-label={tx("Set the sheet's scale")}>
            {offersByScale(turn.scaleOffers).map((group) => (
              <ScaleOffer key={group[0].label} offers={group} projectId={projectId} onOpenCanvas={onOpenCanvas} takeoff={takeoff} />
            ))}
          </div>
        )}

        {isLast && !running && !busy && turn.suggestions?.length > 0 && !(turn.questions || []).some((q) => !isAnswered(q)) && (
          <div className="as-chips-next" role="group" aria-label={tx("Suggested next steps")}>
            {turn.suggestions.slice(0, 3).map((c) => {
              // "Show the sheet" opens it rather than asking the chat to (live 2026-10-19: it sent a chat message)
              const sheet = OPEN_SHEET_CHIP.test(c) && (turn.scaleOffers?.[0]?.sheet_id || links.find((l) => l.sheet_id)?.sheet_id);
              const scales = sheet ? [] : scaleChipOffers(c, turn.scaleOffers);
              const click = async () => {
                if (sheet) return onOpenCanvas(sheet);
                if (scales.length && projectId) {
                  // the chip answers the scale button: set the scale it names, then say so in the chat
                  try {
                    for (const o of scales) await api.confirmScale(projectId, o.sheet_id, o.label);
                    window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
                    toast.success(tx("Scale set on {{map2}} ({{label}}).", { map2: scales.map((o) => o.sheet).join(", "), label: scales[0].label }));
                  } catch (e) {
                    toast.error(tx("Couldn't set the scale: {{plainError}}", { plainError: plainError(e) }));
                  }
                }
                return keepChip(c) || onChip(c);
              };
              return <button key={c} type="button" className="as-next" onClick={click}>{c}</button>;
            })}
          </div>
        )}

        {!running && turn.reply && (
          <div className="as-turn-actions">
            <button type="button" className="as-mini as-mini-icon" onClick={copy} title={copied ? tx("Copied") : tx("Copy the answer")} aria-label={copied ? tx("Copied") : tx("Copy")}>{copied ? Ico.check(14) : Ico.copy(14)}</button>
            {isLast && <button type="button" className="as-mini as-mini-icon" onClick={onRetry} disabled={busy} title={tx("Ask again")} aria-label={tx("Retry")}>{Ico.retry(14)}</button>}
            <button type="button" className="as-mini as-mini-icon" aria-expanded={reporting} onClick={() => setReporting((v) => !v)} disabled={reported}
              title={reported ? tx("Thanks — sent to the team") : tx("Not right? Tell the team what was wrong")} aria-label={reported ? tx("Thanks — sent") : tx("Not right?")}>
              {reported ? Ico.check(14) : <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" aria-hidden="true"><path d="M5 9.5V3.5M5 9.5H3a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1h2m0 6 2.6 4.1a1.2 1.2 0 0 0 2.2-.8L9.4 9.5h3.2a1.4 1.4 0 0 0 1.4-1.7l-.9-3.6A1.4 1.4 0 0 0 11.7 3H5" /></svg>}</button>
          </div>
        )}
        {reporting && !reported && (
          <div className="as-report" role="group" aria-label={tx("What was wrong")}>
            {REPORT_REASONS.map((why) => <button key={why} type="button" className="as-next" onClick={() => report(why)}>{why}</button>)}
          </div>
        )}
      </div>
    </div>
  );
}

// The answer's prose when the turn already shows a takeoff's result card: folded, so the card is what one reads.
function WrittenSummary({ text, citations, openRow, onPeek, sheetRefs, onOpenCanvas }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="as-written">
      <button type="button" className="as-link-btn" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? tx("Hide the written summary") : tx("Show the written summary")}</button>
      {open && <Markdown text={text} citations={citations} onOpenCitation={openRow} onPeek={onPeek} sheetRefs={sheetRefs} onOpenSheet={onOpenCanvas} />}
    </div>
  );
}

export default memo(Turn);
