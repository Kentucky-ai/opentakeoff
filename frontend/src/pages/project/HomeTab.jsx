// 00 Overview (redesign v2 §4) — the project's front sheet: where the bid stands (readiness, stepped, each check from
// the project's own data), what changed since it was last looked at (△ deltas: canvas changes not in the estimate,
// suggestions waiting, lines changed since review, answered questions, addenda, a plans/project address conflict),
// the job's facts from its email, and the team's activity. ONE tracker (fix round F1, 2026-10-31): the readiness
// checklist — the same list as the title block and the drawer. The separate "Steps" list (8 steps against 10 checks,
// "NEXT: Take off quantities" after everything was measured) is folded in: until the estimate has lines, the one step
// that comes first (upload, read, measure) leads the checklist; after that the checks are the tracker.
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { Icon } from "../../brand/icons.jsx";
import { homeChecklist } from "../../lib/projectNav.js";
import { takeoffStep, reviewLink } from "../../lib/estimateReviewQueue.js";
import { formatDay, formatMoney } from "../../lib/displayFormat.js";
import { plural } from "../../lib/vocabulary.js";
import { checksDoneText } from "../../lib/projectWorkspace.js";
import { documentsFigure, planIndexStatus } from "../../lib/planIndexStatus.js";
import DocumentsReady from "../../components/DocumentsReady.jsx";
import ProjectComments from "../../components/ProjectComments.jsx";
import { QualityReview } from "../../components/QualityQueue.jsx";
import { Delta, Stamp, StatusMark } from "../../components/set/index.js";
import ActivityFeed from "./ActivityFeed.jsx";
import CatchUpPanel from "../../components/CatchUpPanel.jsx";
import EstimateChangesCard from "../../components/EstimateChangesCard.jsx";
import { Section } from "./Workspace.jsx";
import { tx } from "../../i18n/index.js";
import { AddendaDashboardRows } from "../../components/AddendumMoney.jsx";
import { notInBidWords } from "../../lib/estimateGrid.js";

// A project that came in by email: where its plans and specs reading stands, until the person puts the card away.
function FromEmail({ id, project, onTab }) {
  const src = project.from_inbox;
  const key = `otp-docready-hidden:${id}`;
  const [hidden, setHidden] = useState(() => { try { return localStorage.getItem(key) === "1"; } catch { return false; } });
  if (!src || hidden) return null;
  const sender = String(src.from || "").replace(/\s*<[^>]*>/, "").trim();
  return (
    <div className="pw-email">
      <div className="pw-email-head">
        <Icon name="inbox" size={15} />
        <span>{src.auto ? tx("Set up from an email") : tx("Started from an email")}{sender ? <>{" "}{tx("from")}{" "}<strong>{sender}</strong></> : null}
          {src.subject ? <> · <Link to={`/inbox?m=${encodeURIComponent(src.message_id)}`}>{src.subject}</Link></> : null}</span>
        <button type="button" className="ot-icon-btn" aria-label={tx("Hide this card")}
          onClick={() => { setHidden(true); try { localStorage.setItem(key, "1"); } catch { /* shown again next visit */ } }}>
          <Icon name="close" size={14} />
        </button>
      </div>
      <DocumentsReady projectId={id} onOpenTab={onTab} />
    </div>
  );
}

// What the job's mail recorded (backend/inbox_actions.py): the invite's bid time, packages and meetings, the award and
// the PO or subcontract, the bid result, and the dates on the timeline. Shown only when there is something to show.
function JobFacts({ project, onGo }) {
  const money = (v) => (v === null || v === undefined ? "" : formatMoney(v, "USD"));
  const po = project.customer_po, award = project.award, result = project.bid_result, timeline = project.timeline || [];
  const rows = [
    project.bid_due_time && ["Bids due", `${project.bid_due_date || ""} ${project.bid_due_time}`.trim()],
    (project.bid_packages || []).length > 0 && ["Packages", project.bid_packages.join(", ")],
    project.prebid_meeting && ["Pre-bid", project.prebid_meeting],
    project.site_walk && ["Site walk", project.site_walk],
    project.project_number && ["Project no.", project.project_number],
    award && ["Awarded", [award.date, award.total != null && money(award.total), award.po_number && `PO ${award.po_number}`].filter(Boolean).join(" · ")],
    po && ["PO / subcontract", [po.number || "no number", po.amount != null && money(po.amount), po.date, po.retainage_pct != null && `${po.retainage_pct}% retainage`, po.scope_note].filter(Boolean).join(" · ")],
    result && ["Bid result", [result.result, result.note].filter(Boolean).join(" · ")],
  ].filter(Boolean);
  if (!rows.length && !timeline.length) return null;
  return (
    <Section id="job" title={tx("The job")}>
      <dl className="set-fields pw-facts">
        {rows.map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{k}</dt><dd>{v}</dd></div>)}
        {(po?.documents || []).length > 0 && <><dt>{tx("PO documents")}</dt><dd><button type="button" className="ot-link" onClick={() => onGo("documents")}>{po.documents.join(", ")}</button></dd></>}
      </dl>
      {timeline.length > 0 && <ol className="pw-timeline">{timeline.map((e, i) => <li key={i}><span className="pw-mono">{e.date}{e.time ? ` ${e.time}` : ""}</span>{e.what}</li>)}</ol>}
    </Section>
  );
}

/** One "what changed" row: a delta, what it is, and the one place to look at it. */
function Change({ n, changes, text, detail, action }) {
  return (
    <li className="pw-change">
      <Delta count={n} changes={changes} size="sm" />
      <div className="pw-change-text"><span>{text}</span>{detail && <small>{detail}</small>}</div>
      {action}
    </li>
  );
}

export default function OverviewStage({ id, project, model, priced, docs, indexReady, onGo, checks, rsum, onOpenReadiness, onCheck,
  canvasState, questions, flags, addenda, conflict, total, projectChannel, actionBusy, user, onSendUnsent, sending, currency, planIndex, loading = false }) {
  const [workflow, setWorkflow] = useState([]);
  const [orders, setOrders] = useState([]);
  const [takeoff, setTakeoff] = useState(null);
  const won = project.status === "won";
  const revision = `${model?.rev}|${docs}|${project.status}`;
  useEffect(() => {
    let live = true;
    api.estimatingWorkflow(id).then((w) => { if (live) setWorkflow(w?.steps || []); }).catch(() => { if (live) setWorkflow([]); });
    if (won) api.purchaseOrders(id).then((r) => { if (live) setOrders(r?.orders || []); }).catch(() => { if (live) setOrders([]); });
    // What the canvas holds: suggestions still waiting, and conditions with nothing kept (audit #29). Unreadable
    // annotations leave the step as the model says, never ticked on a guess.
    Promise.all([api.getAnnotations(id), api.planIndex(id, true).catch(() => null)])
      .then(([ann, index]) => { if (live) setTakeoff(takeoffStep(ann, index?.sheets || [], id)); })
      .catch(() => { if (live) setTakeoff(null); });
    return () => { live = false; };
  }, [id, won, revision]);
  const { next } = homeChecklist({ project, model, docs, indexReady, workflow, orders, takeoff });
  const sent = ["submitted", "won", "lost"].includes(project.status);
  const lines = priced?.lines || [];
  const changedLines = lines.filter((l) => l.line_key && l.review && !l.review.current);
  const answered = (questions || []).filter((q) => q.status === "decided");
  const unacked = checks.find((c) => c.id === "addenda" && !c.done);
  const unsent = canvasState?.unsent || [];
  const money = (v) => formatMoney(v, currency);
  // a not-yet-applicable check (it passes with nothing to judge until the estimate has lines) is neither open nor done
  const openChecks = checks.filter((c) => !c.done && !c.na);
  const notYet = checks.filter((c) => c.na);
  const first = !sent && !lines.length && next && ["docs", "read", "scope", "takeoff"].includes(next.id) ? next : null;

  // ── at a glance: one tile per stage, each a figure and a line, each opening its stage ─────────────────────────
  const idx = planIndexStatus(planIndex);
  // the uploaded set's size, with how much is read while reading ("56 pages · 44 read"); the file count until it is known
  const docsFigure = documentsFigure(planIndex, docs);
  const scope = (model?.scope_items || []).filter((si) => !si.excluded);
  const measured = scope.filter((si) => ["area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy"].some((k) => Number(si.measure?.[k]) > 0)).length;
  const unreviewed = lines.filter((l) => l.line_key && !(l.review && l.review.current)).length;
  const openQs = (questions || []).filter((q) => q.status !== "decided" && q.status !== "closed").length;
  const tiles = [
    { id: "documents", label: tx("Documents"), value: !docs ? "No plans yet" : docsFigure || plural(docs, "file"),
      note: !docs ? tx("Upload the plan set") : idx?.locked ? (idx.locked.code === "card_required" ? tx("Sheet numbers read free · the Plan Indexer starts once a card is on file") : tx("Sheet numbers read free · the Plan Indexer adds titles and schedules")) : idx?.busy ? idx.title : (String(idx?.message || "").replace(/^\d+ pages? read\s*·\s*/i, "").replace(/\.$/, "") || idx?.title || ""), tone: !docs ? "muted" : idx?.warning ? "needs" : undefined },
    { id: "takeoff", label: tx("Takeoff"), value: scope.length ? `${measured} of ${scope.length} measured` : "Nothing measured",
      note: canvasState?.pending ? tx("{{plural}} waiting on the canvas", { plural: plural(canvasState.pending, "suggestion") }) : unsent.length ? tx("{{plural}} not in the estimate", { plural: plural(unsent.length, "change") }) : scope.length ? tx("Every condition is in the estimate") : tx("Measure on the canvas"),
      tone: canvasState?.pending ? "needs" : !scope.length ? "muted" : undefined },
    { id: "estimate", label: tx("Estimate"), value: total?.state === "priced" ? money(total.total) : lines.length ? "Not priced" : "No lines yet",
      note: lines.length ? [plural(lines.length, "line"), unreviewed && `${unreviewed} to review`, (total?.placeholders || 0) + (total?.noPrice ?? total?.unpriced ?? 0) > 0 && `${(total.placeholders || 0) + (total.noPrice ?? total.unpriced ?? 0)} without a price`, total?.noQty > 0 && (total.noQty === 1 ? tx("1 line has no quantity") : tx("{{n}} lines have no quantity", { n: total.noQty })), total?.noOwner > 0 && notInBidWords(total.noOwner)].filter(Boolean).join(" · ") : tx("Lines arrive as you measure"),
      tone: total?.state === "draft" ? "needs" : !lines.length ? "muted" : undefined },
    { id: "questions", label: tx("Questions"), value: openQs ? `${openQs} open` : "None open",
      note: openQs ? tx("The estimate carries a default for each") : tx("Nothing waiting on an answer"), tone: openQs ? "needs" : "muted" },
  ];
  // still loading (lib/projectWorkspace.js figuresPending): the tiles that read the takeoff, the estimate and the questions show
  // no figure at all rather than a wrong one ("No lines yet" while 30 lines existed)
  if (loading) for (const t of tiles) if (t.id === "takeoff" || t.id === "estimate" || t.id === "questions") Object.assign(t, { value: null, note: tx("Loading…"), tone: "muted" });
  if (sent && !loading) {
    // a sent bid's estimate is locked: it has nothing "to review" — it says it went out
    const est = tiles.find((t) => t.id === "estimate");
    est.note = [plural(lines.length, "line"), project.status === "won" ? "frozen as awarded" : "locked as sent"].join(" · ");
    est.tone = undefined;
  }
  const done = checks.filter((c) => c.done);
  const [showDone, setShowDone] = useState(false);
  // "What changed" shows only when a row will (e2e4: an empty heading while the plans were still reading)
  const hasChanges = !!(unsent.length || canvasState?.pending > 0 || changedLines.length || flags.size || conflict || (addenda || []).length);
  // a sent bid: its status, the client's answer and what follows — never the pre-send checklist (e2e4 P1-3)
  const sentOn = formatDay(project.submitted_at || "") || formatDay((project.proposal_sent || []).slice(-1)[0]?.at || "");
  const lastSend = (project.proposal_sent || []).slice(-1)[0];
  const sentTo = lastSend?.to ? [].concat(lastSend.to).join(", ") : project.gc || "";
  const accepted = project.acceptance?.accepted;
  const sentRows = sent ? [
    { id: "sent", done: true, label: tx("Sent{{v1}}{{v2}}", { v1: sentOn ? ` ${sentOn}` : "", v2: sentTo ? ` to ${sentTo}` : "" }),
      detail: tx("{{v1}} · the estimate is locked as sent", { v1: (project.proposal_sent || []).length ? plural(project.proposal_sent.length, "send") : tx("Recorded as sent") }),
      action: "Track", go: () => onGo("proposal", "track") },
    { id: "answer", done: !!accepted || project.status === "won" || project.status === "lost",
      label: accepted ? tx("Accepted online by {{name}}", { name: accepted.name }) : project.status === "won" ? tx("The client said yes") : project.status === "lost" ? tx("The client went another way") : tx("Waiting for the client's answer"),
      detail: accepted ? formatDay(accepted.date) || accepted.date : project.status === "submitted" ? tx("Follow up if nothing comes back by the bid date") : "",
      action: project.status === "submitted" ? "Track" : null, go: () => onGo("proposal", "track") },
    project.status === "won"
      ? { id: "result", done: true, label: tx("Won{{v1}}", { v1: project.award?.total != null ? ` · ${money(project.award.total)}` : "" }), detail: tx("Purchasing and change orders follow from the bid as awarded"),
          action: "Open purchasing", go: () => onGo("purchasing") }
      : project.status === "lost"
        ? { id: "result", done: true, label: tx("Lost"), detail: project.bid_result?.note || tx("Kept with the project for the bid board"), action: null }
        : { id: "result", done: false, label: tx("Record the result"), detail: tx("Won freezes the bid as awarded; lost keeps the reason for the bid board"),
            action: "Record result", go: () => onGo("proposal", "track") },
  ] : [];

  return (
    <div className="pw-overview ov">
      <FromEmail id={id} project={project} onTab={(t) => onGo(t)} />
      <CatchUpPanel projectId={id} enabled={!!project.collaboration} currency={currency} />
      {/* the assistant's pending estimate changes, kept or dismissed here (renders nothing when none wait) */}
      <EstimateChangesCard projectId={id} anchor="estimate-changes" />

      <ul className="ov-tiles" aria-label={tx("The project at a glance")} data-tour="overview-tiles">
        {tiles.map((t) => (
          <li key={t.id}>
            <button type="button" className="ov-tile" onClick={() => onGo(t.id)}>
              <span className="ov-tile-label">{t.label}<Icon name="chevronRight" size={14} /></span>
              <span className="ov-tile-value" data-tone={t.tone || undefined}>{t.value == null ? <span className="skeleton ov-skel" aria-hidden="true" />
                : <>{t.tone === "needs" && <StatusMark status="needs" decorative size="sm" />}{t.value}</>}</span>
              <span className="ov-tile-note">{t.note}</span>
            </button>
          </li>
        ))}
      </ul>

      <div className="ov-cols">
        <section className="ov-main" aria-labelledby="ov-open-h">
          <div className="ov-h-row">
            <h2 className="ov-h" id="ov-open-h">{sent ? tx("The bid") : loading || openChecks.length ? tx("Before the bid goes out") : tx("Ready to send")}</h2>
            {!sent && !loading && <span className="ov-h-n">{checksDoneText(rsum)}</span>}
            {!sent && !loading && <button type="button" className="ot-btn ot-btn-sm ov-h-act" onClick={onOpenReadiness}>{tx("Step through them")}</button>}
          </div>
          {/* loading: the checklist in its final shape, no counts and no verdicts until every source is in */}
          {!sent && loading && <div className="ov-loading" role="status" aria-live="polite" data-overview-loading="">
            <p className="ov-loading-text">{tx("Checking the estimate, questions and quantity checks…")}</p>
            <ol className="ov-list" aria-hidden="true">{[0, 1, 2, 3].map((i) => <li key={i}><div className="ov-item" data-static="">
              <span className="skeleton ov-skel-mark" /><span className="ov-item-text"><span className="skeleton ov-skel-line" style={{ width: `${62 - i * 9}%` }} />
              <span className="skeleton ov-skel-line ov-skel-detail" style={{ width: `${44 - i * 5}%` }} /></span></div></li>)}</ol>
          </div>}
          {sent && <div className="pw-sent"><Stamp kind={project.status === "won" ? "won" : project.status === "lost" ? "lost" : "sent"}
            date={formatDay(project.status === "won" ? project.award?.date || project.updated_at : project.submitted_at || project.updated_at)} />
            <p>{project.status === "won" ? tx("Won. The bid is frozen as awarded.")
              : project.status === "lost" ? tx("Lost{{v1}}", { v1: project.bid_result?.note ? `: ${project.bid_result.note}` : "." })
              : tx("Sent. The estimate is locked as the numbers that went out.")}</p></div>}
          {sent && <ol className="ov-list" aria-label={tx("Where the bid stands")}>
            {sentRows.map((r) => {
              const body = <>
                <StatusMark status={r.done ? "done" : "none"} decorative />
                <span className="ov-item-text"><span className="ov-item-label">{r.label}</span>{r.detail && <span className="ov-item-detail">{r.detail}</span>}</span>
                {r.action && <span className="ov-item-go">{r.action}<Icon name="chevronRight" size={14} /></span>}
              </>;
              return <li key={r.id}>{r.action
                ? <button type="button" className="ov-item" onClick={r.go}>{body}</button>
                : <div className="ov-item" data-static="">{body}</div>}</li>;
            })}
          </ol>}
          {/* the first thing to do on a fresh project is the list's first row, in the same shape as the rest (e2e3 #28:
              it floated in a box with its mark far left and its words centred) */}
          {!sent && !loading && (first || openChecks.length > 0) && <ol className="ov-list">
            {first && <li key="first">
              {(() => {
                const body = <>
                  <StatusMark status="progress" decorative />
                  <span className="ov-item-text"><span className="ov-item-label">{tx("First:")}{" "}{first.label.charAt(0).toLowerCase() + first.label.slice(1)}</span>
                    {first.detail && <span className="ov-item-detail">{first.detail}</span>}</span>
                  <span className="ov-item-go">{first.action || tx("Go")}<Icon name="chevronRight" size={14} /></span>
                </>;
                return first.href ? <Link className="ov-item" data-first="" to={first.href} title={first.detail || undefined}>{body}</Link>
                  : <button type="button" className="ov-item" data-first="" onClick={() => onGo(first.tab, first.section || "")} title={first.detail || undefined}>{body}</button>;
              })()}
            </li>}
            {openChecks.map((c) => (
              <li key={c.id}>
                <button type="button" className="ov-item" onClick={() => onCheck(c)} title={c.detail || undefined}>
                  <StatusMark status={c.blocking ? "needs" : "none"} decorative />
                  <span className="ov-item-text"><span className="ov-item-label">{c.label}</span>
                    {c.detail && <span className="ov-item-detail">{c.blocking && <b>{tx("Blocks the bid ·")}{" "}</b>}{c.detail}</span>}</span>
                  <span className="ov-item-go">{c.action}<Icon name="chevronRight" size={14} /></span>
                </button>
              </li>
            ))}
          </ol>}
          {!openChecks.length && !sent && !loading && <p className="pw-note">{tx("Every check passes.")}{" "}<button type="button" className="ot-link" onClick={() => onGo("proposal", "send")}>{tx("Send the proposal")}</button></p>}
          {!sent && !loading && (done.length > 0 || notYet.length > 0) && <div className="ov-done">
            <button type="button" className="ov-done-btn" aria-expanded={showDone} onClick={() => setShowDone((v) => !v)}>
              <StatusMark status={done.length ? "done" : "none"} decorative size="sm" />
              {[done.length && `${plural(done.length, "check")} done`, notYet.length && `${plural(notYet.length, "check")} once the estimate has lines`].filter(Boolean).join(" · ")}
              <Icon name="chevronDown" size={14} /></button>
            {showDone && <ul className="ov-done-list">{done.map((c) => <li key={c.id}>{c.label}</li>)}
              {notYet.map((c) => <li key={c.id} data-na="" title={c.detail || undefined}>{c.label}{" "}{tx("· not yet applicable")}</li>)}</ul>}
          </div>}
        </section>

        <aside className="ov-side" aria-label={tx("Changes, the job and the team")}>
          {hasChanges && <section aria-labelledby="ov-ch-h">
            <div className="ov-h-row"><h2 className="ov-h" id="ov-ch-h">{tx("What changed")}</h2></div>
            <ul className="pw-changes">
              {unsent.length > 0 && <Change n={unsent.length} changes={unsent.map((c) => c.tag)} text={tx("{{plural}} changed on the canvas", { plural: plural(unsent.length, "condition") })}
                detail={unsent.slice(0, 6).map((c) => c.tag).join(", ") + (unsent.length > 6 ? "…" : "")}
                action={sent ? null : <button type="button" className="ot-btn ot-btn-sm" disabled={sending} onClick={onSendUnsent}>{tx("Bring in")}</button>} />}
              {canvasState?.pending > 0 && <Change n={canvasState.pending} text={tx("{{plural}} waiting on the canvas", { plural: plural(canvasState.pending, "suggestion") })}
                action={<Link className="ot-btn ot-btn-sm" to={reviewLink(id, "all", canvasState.sheets[0] || "")}>{tx("Review")}</Link>} />}
              {changedLines.length > 0 && <Change n={changedLines.length} changes={changedLines.slice(0, 5).map((l) => l.item)} text={tx("{{plural}} changed since reviewed", { plural: plural(changedLines.length, "line") })}
                action={<button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("estimate", "unreviewed")}>{tx("Review")}</button>} />}
              {flags.size > 0 && <Change n={flags.size} text={tx("{{plural}} touched by an answered question", { plural: plural(flags.size, "line") })}
                detail={answered.slice(0, 2).map((q) => q.title).join(" · ")}
                action={<button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("estimate", "answered")}>{tx("Check")}</button>} />}
              {/* each latest addendum: arrived, sheets, pairing, its price impact and whether it is acknowledged (plan 3.3) */}
              <AddendaDashboardRows projectId={id} records={addenda || []} version={unacked ? unacked.detail : ""} onOpen={() => onGo("documents", "addenda")} />
              {conflict && <Change n={1} text={tx("The plans and the project disagree on the address")} detail={conflict.message}
                action={<button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("proposal", "compose/project")}>{tx("Check")}</button>} />}
            </ul>
          </section>}
          {!sent && <Section id="qa" title={tx("Quantity checks")}>
            <QualityReview projectId={id} collaboration={!!project.collaboration} lines={lines} currency={currency} sync={projectChannel} />
          </Section>}
          <JobFacts project={project} onGo={onGo} />
          {project.collaboration
            ? <>
                <Section id="activity" title={tx("Activity")}><ActivityFeed key={id} projectId={id} sync={projectChannel} canEdit={project.collaboration.can_edit} actionBusy={actionBusy} /></Section>
                <Section id="comments" title={tx("Comments")}><ProjectComments key={`c-${id}`} projectId={id} sync={projectChannel} userId={user?.user_id} /></Section>
              </>
            : <section aria-labelledby="ov-rec-h">
                <div className="ov-h-row"><h2 className="ov-h" id="ov-rec-h">{tx("Recently")}</h2></div>
                <ul className="ov-recent">
                  {(project.proposal_sent || []).slice(-3).reverse().map((s, i) => <li key={`s${i}`}><span>{tx("Proposal sent")}{s.to ? ` to ${[].concat(s.to).join(", ")}` : ""}</span><time>{formatDay(s.at)}</time></li>)}
                  {(project.rfq_sent || []).slice(-2).reverse().map((s, i) => <li key={`r${i}`}><span>{tx("Vendor request sent")}{s.vendor ? ` to ${s.vendor}` : ""}</span><time>{formatDay(s.at)}</time></li>)}
                  <li><span>{tx("Last change")}</span><time>{formatDay(project.updated_at)}</time></li>
                  <li><span>{project.owner ? tx("Created by {{owner}}", { owner: project.owner }) : tx("Created")}</span><time>{formatDay(project.created_at)}</time></li>
                </ul>
              </section>}
        </aside>
      </div>
    </div>
  );
}
