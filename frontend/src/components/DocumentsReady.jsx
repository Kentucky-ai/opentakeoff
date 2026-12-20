// Where a project's documents stand, drawings and spec books together (backend inbox_actions.readiness): the Inbox card
// of a bid invite that became a project, and the project's Home while the readers work. Polls until both are done, then
// says it is ready for takeoff. Nobody has to wait on this page: the team is alerted when the reading finishes.
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import UnreadPages from "./UnreadPages.jsx";
import { PlanIndexerNote } from "./PaidFeatureLocked.jsx";
import { tx, appLocale } from "../i18n/index.js";

const pct = (a, b) => (b > 0 ? Math.max(4, Math.min(100, Math.round((a / b) * 100))) : 0);
const plural = (n, word) => `${n.toLocaleString(appLocale())} ${tx(n === 1 ? word : `${word}s`)}`;

// Without the Plan Indexer nothing reads the drawings or the spec books ("locked"): said once, never a bar that waits.
const LOCKED = "locked";
const SPEC_SETTLED = ["ready", "partial", "error", LOCKED];
/** Nothing more will happen on its own: everything is read, or what is left needs the Plan Indexer. */
export function documentsSettled(state) {
  if (!state) return false;
  if (state.ready) return true;
  const specs = state.specifications || [];
  const anyLocked = state.plans?.state === LOCKED || specs.some((s) => s.state === LOCKED);
  return anyLocked && [LOCKED, "ready", "empty", "error", "unavailable"].includes(state.plans?.state || "empty")
    && specs.every((s) => SPEC_SETTLED.includes(s.state));
}

function plansLine(p) {
  if (!p || p.state === "empty") return { text: tx("No drawings came with it"), tone: "muted" };
  if (p.state === LOCKED) return { text: tx("{{v1}} by file and page. Measuring by hand works.", { v1: p.pages_total ? tx("{{plural}}, named", { plural: plural(p.pages_total, "page") }) : tx("Named") }), tone: "muted", locked: true };
  if (p.state === "ready") {
    const extra = [p.rooms > 0 && plural(p.rooms, "room"), p.schedules > 0 && plural(p.schedules, "schedule")].filter(Boolean);
    const read = tx("{{pages}} read", { pages: plural(p.pages_total || p.pages_read, "page") }) + (extra.length ? " · " + tx("{{what}} found", { what: extra.join(" · ") }) : "");
    const missing = [p.failed_files > 0 && tx("{{files}} could not be opened", { files: plural(p.failed_files, "file") }),
      p.scanned_pages > 0 && tx("{{pages}} without searchable text", { pages: plural(p.scanned_pages, "scanned page") })].filter(Boolean);
    return missing.length ? { text: `${read}. ${missing.join("; ")}.`, tone: "warn", unread: true } : { text: read, tone: "done" };
  }
  if (p.state === "error") return { text: tx("Some pages could not be read. Re-read them, or open them and measure by hand."), tone: "warn", unread: true };
  if (p.state === "unavailable") return { text: tx("Plan reading is unavailable here. You can still open and measure the sheets."), tone: "warn" };
  return { text: p.pages_total ? tx("Reading… {{pages_read2}} of {{plural}}", { pages_read2: p.pages_read.toLocaleString(appLocale()), plural: plural(p.pages_total, "page") }) : tx("Starting to read…"), tone: "busy",
           bar: p.pages_total ? pct(p.pages_read, p.pages_total) : null };
}

function specLine(s) {
  if (s.state === LOCKED) return { text: tx("Not indexed: needs the Plan Indexer"), tone: "muted", locked: true };
  if (s.state === "ready") return { text: tx("{{v1}}. Every section can be looked up", { v1: s.pages_read ? `${plural(s.pages_read, "page")} indexed` : "Indexed" }), tone: "done" };
  if (s.state === "partial" && !s.pages_read) return { text: tx("No pages could be read. Retry, or check the file opens"), tone: "warn", retry: true };
  if (s.state === "partial") return { text: tx("{{v1}}; some pages could not be read", { v1: s.pages_read ? `${plural(s.pages_read, "page")} indexed` : "Indexed" }), tone: "warn" };
  if (s.state === "error") return { text: tx("Could not be indexed"), tone: "warn", retry: true };
  if (s.state === "not_started") return { text: tx("Not indexed yet"), tone: "muted", retry: true };
  return { text: s.state === "running" ? tx("Indexing sections…") : tx("Queued to index…"), tone: "busy", bar: null };
}

function Row({ icon, title, line, onRetry, children = null }) {
  return (
    <li className={`ot-docready-row is-${line.tone}`}>
      <span className="ot-docready-icon" aria-hidden="true">
        {line.tone === "done" ? <Icon name="check" size={14} /> : line.tone === "warn" ? <Icon name="warning" size={14} /> : <Icon name={icon} size={14} />}
      </span>
      <div className="ot-docready-body">
        <div className="ot-docready-title">{title}</div>
        <div className="ot-docready-text">{line.text}</div>
        {line.tone === "busy" && (
          <div className={`ot-progress${line.bar == null ? " is-indeterminate" : ""}`} role="progressbar"
            aria-label={`${title}: ${line.text}`} {...(line.bar != null ? { "aria-valuenow": line.bar, "aria-valuemin": 0, "aria-valuemax": 100 } : {})}>
            <span style={line.bar != null ? { width: `${line.bar}%` } : undefined} />
          </div>
        )}
        {children}
      </div>
      {line.retry && onRetry && <button type="button" className="ot-btn ot-btn-sm" onClick={onRetry}>{line.tone === "muted" ? tx("Index now") : tx("Retry")}</button>}
    </li>
  );
}

export function useDocumentsReady(projectId, initial = null) {
  const [state, setState] = useState(initial);
  const load = useCallback(async () => {
    if (!projectId) return;
    try { setState(await api.documentsReady(projectId)); } catch { /* the last answer stays on screen */ }
  }, [projectId]);
  useEffect(() => { if (!initial) load(); }, [load, initial]);
  const ready = documentsSettled(state);
  useEffect(() => (ready ? undefined : pollWhileVisible(load, 5000)), [load, ready]);
  return [state, load];
}

// `state` may be passed in (the Inbox message already carries it); the card keeps it fresh either way.
export default function DocumentsReady({ projectId, initial = null, heading, onOpenTab, showOpen = true }) {
  const [state, reload] = useDocumentsReady(projectId, initial);
  const [err, setErr] = useState("");
  // the pages that could not be read, with Re-read / Open page (UX audit #9): read from the plan index only when needed
  const [index, setIndex] = useState(null);
  const plansFailed = state?.plans?.state === "error" || state?.plans?.failed_files > 0 || state?.plans?.scanned_pages > 0;
  useEffect(() => {
    if (!plansFailed || !projectId) { setIndex(null); return undefined; }
    let live = true;
    api.planIndex(projectId, false).then((i) => { if (live) setIndex(i); }).catch(() => {});
    return () => { live = false; };
  }, [plansFailed, projectId]);
  if (!state) return <div className="ot-docready ot-card" aria-busy="true"><div className="skeleton" style={{ height: 64, borderRadius: 8 }} /></div>;
  const specs = state.specifications || [];
  const ready = state.ready;
  const settledLocked = !ready && documentsSettled(state);
  const unindexed = specs.filter((s) => s.state === "not_started" || s.state === "error" || (s.state === "partial" && !s.pages_read)).length;
  const readySub = unindexed
    ? tx("The drawings are searchable from the takeoff and the assistant. {{v1}} not indexed yet.", { v1: unindexed === 1 ? tx("One spec book is") : tx("{{unindexed}} spec books are", { unindexed }) })
    : specs.length
      ? tx("Every sheet and spec section is searchable from the takeoff and the assistant.")
      : tx("Every sheet is searchable from the takeoff and the assistant.");
  async function retry(sha) {
    setErr("");
    try { await api.specIndex(projectId, sha); reload(); } catch (e) { setErr(e.message); }
  }
  return (
    <section className={`ot-docready ot-card${ready ? " is-ready" : ""}`} aria-live="polite" aria-label={tx("Documents")}>
      <header className="ot-docready-head">
        <span className="ot-docready-badge" aria-hidden="true">{ready ? <Icon name="check" size={16} /> : <Icon name="sparkle" size={16} />}</span>
        <div>
          <strong>{heading || (ready ? tx("Ready for takeoff") : settledLocked ? tx("Ready to measure by hand") : tx("Reading the plans and specs"))}</strong>
          <div className="ot-docready-sub">
            {ready ? readySub : settledLocked ? tx("Nothing on the drawings is read without the Plan Indexer.") : tx("This runs on its own. You'll get an alert when it's done; no need to wait here.")}
          </div>
        </div>
      </header>
      <ul className="ot-docready-list">
        <Row icon="sheets" title={state.plans?.files ? tx("Drawings · {{plural}}", { plural: plural(state.plans.files, "file") }) : tx("Drawings")} line={plansLine(state.plans)}>
          {plansFailed && index && <div style={{ marginTop: "var(--sp-2)" }}><UnreadPages projectId={projectId} index={index} compact minor={false} onRereading={reload} /></div>}
          {state.plans?.state === LOCKED && <PlanIndexerNote text={tx("Sheet numbers, titles, scales, search and schedules need the Plan Indexer.")} />}
        </Row>
        {specs.map((s) => <Row key={s.sha256 || s.name} icon="spec" title={s.name} line={specLine(s)} onRetry={s.state === LOCKED ? undefined : () => retry(s.sha256)} />)}
      </ul>
      {err && <div role="alert" className="ot-docready-err">{err}</div>}
      {(ready || settledLocked) && (
        <div className="ot-docready-actions">
          {state.plans?.files > 0 && (
            <Link className="ot-btn ot-btn-primary" to={`/projects/${encodeURIComponent(projectId)}/canvas`}>
              {tx("Start the takeoff")}<Icon name="arrowRight" size={15} />
            </Link>
          )}
          {onOpenTab
            ? specs.length > 0 && <button type="button" className="ot-btn" onClick={() => onOpenTab("docs")}>{tx("Browse the specs")}</button>
            : showOpen && <Link className="ot-btn" to={`/projects/${encodeURIComponent(projectId)}`}>{tx("Open the project")}</Link>}
        </div>
      )}
    </section>
  );
}
