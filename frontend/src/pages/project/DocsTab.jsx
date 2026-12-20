// The Docs tab's parts (ProjectDetail docsPanel mounts them before the first read; DocsTab after it).
//
// UX audit 2026-10-30:
// - #46 a document is a button: it opens its sheet list (number, title, detected scale) from the sheet index (Plan Indexer),
//   each with "Open on canvas" (DocumentList).
// - #45 the two kinds of reading are named apart: "Sheet indexing · Free" runs on every upload with no AI; "AI document
//   read" runs only when asked, on the pages picked, on Kentucky AI models, and says what it costs (ReadingChoices).
// - #9 what could not be read is listed with "Re-read these pages" and "Open page" (UnreadPages).
import { askEstimatingAssistant } from '../../lib/estimatingWorkspace.js';
import { useEffect, useMemo, useRef, useState } from "react";
import { authedFetch } from "../../authToken.js";
import { Link, useNavigate } from "react-router";
import { DOC_KIND, DropZone } from "./shared.jsx";
import { pageSizesLabel } from "../../lib/pageSizes.js";
import SplitNotices from "../../components/SplitNotices.jsx";
import SpecificationLibrary from "../../components/SpecificationLibrary.jsx";
import AddendaPanel, { pageLabel } from "../../components/AddendaPanel.jsx";
import RevisionDetectDialog, { checkUpload } from "../../components/RevisionDetectDialog.jsx";
import { supersededRows, revChip } from "../../lib/planSetRevisions.js";
import ListMore from "../../components/ListMore.jsx";
import { useSheetLocks } from "../../hooks/useSheetLocks.js";
import { SheetBadge } from "../../components/SheetCoordination.jsx";

// the AI reading's fact groups, in words (never the field names)
const READ_KINDS = { schedules: "Schedules", model_schedule_drafts: "Additional table drafts · review separately", quantities: "Quantities", notes: "Notes", scope: "Scope" };
const FILES_PAGE = 15;
import { Delta, StatusMark } from "../../components/set/index.js";
import { currentSheetCount, sheetScaleLabel, sheetsByDiscipline } from "../../lib/projectWorkspace.js";
import { plural } from "../../lib/vocabulary.js";
import { EmptySheet, Section } from "./Workspace.jsx";
import { Icon } from "../../brand/icons.jsx";
import Notice from "../../components/Notice.jsx";
import PaidFeatureLocked, { AddFeatureAction } from "../../components/PaidFeatureLocked.jsx";
import { usePaidFeatures } from "../../hooks/useKentuckyExtensions.js";
import UnreadPages from "../../components/UnreadPages.jsx";
import { api } from "../../api.js";
import SheetTitle from "../../components/SheetTitle.jsx";
import { renamedSheetCell, sheetTitleCell } from "../../lib/sheetNames.js";
import { confirmDialog } from "../../lib/dialogs.js";
import { toast } from "../../lib/toast.js";
import { useTeamColors } from "../../hooks/useTeamColors.js";
import { PersonDot } from "../../components/presence/Avatar.jsx";
import { planIndexStatus, progressWords, readStatusTitle } from "../../lib/planIndexStatus.js";
import "../../styles/intake.css";
import { scaleCell } from "../../lib/scaleWords.js";
import { dismissFile, loadDismissed, revisionNotices } from "../../lib/possibleRevisions.js";
import { prefillFor, sendPrefill } from "../../lib/revisionIntake.js";
import { tx } from "../../i18n/index.js";
import { readPriceWords } from "../../lib/takeoffPrice.js";
import { jobNeedsModel, modelPickerPath } from "../../lib/readErrors.js";
import ReadSetAction from "../../components/ReadSetAction.jsx";
import { indexerRateWords, money, readSetStep, usdToCents } from "../../lib/stacks.js";
import { useBilling } from "../../lib/billing.js";
import { Tx } from "../../i18n/Tx.jsx";

const sourceText = value => typeof value === "string" ? value : typeof value?.text === "string" ? value.text : "";
const canvasHref = (projectId, sheet) => `/projects/${encodeURIComponent(projectId)}/canvas${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ""}`;
const ROLE = { specification: 'Specifications', drawing: 'Drawings', reference: 'Reference', unknown: 'Unclassified' };

function SourceTable({ fact }) {
  const cells = fact.source_cells;
  const spanned = Array.isArray(cells) && cells.length > 0 && cells.every(cell =>
    Number.isInteger(cell.row) && Number.isInteger(cell.column) && Number.isInteger(cell.row_span) && Number.isInteger(cell.column_span));
  const rows = spanned ? [...new Set(cells.map(cell => cell.row))].sort((a,b)=>a-b) : [];
  return <div style={{overflowX:"auto",maxWidth:"100%"}}><table>
    {spanned ? <tbody>{rows.map(row=><tr key={row}>{cells.filter(cell=>cell.row===row).sort((a,b)=>a.column-b.column)
      .map(cell=><td key={cell.column} rowSpan={cell.row_span} colSpan={cell.column_span}>{sourceText(cell.text)}</td>)}</tr>)}</tbody>
      : <><thead><tr>{fact.columns?.map((col,j)=><th key={j}>{col}</th>)}</tr></thead><tbody>{fact.rows.map((row,j)=><tr key={j}>{row.map((cell,k)=><td key={k}>{cell}</td>)}</tr>)}</tbody></>}
  </table></div>;
}

// A sheet's scale: its words, and "unconfirmed" when it is only a suggestion, in the words and warning colour of the
// canvas's scale chip (lib/scaleWords.js scaleCell)
function ScaleText({ scale }) {
  const c = scaleCell(scale);
  return <>{c.text}{c.unconfirmed && <span className="ds-scale-unconfirmed" data-scale-unconfirmed="" title={c.title}>{c.mark}</span>}</>;
}

// One document's sheets, from the sheet index: number, title, detected scale, Open on canvas. Without the Plan Indexer
// (state "locked", also while it waits for a card) each page is named from its file and page number with the sheet number
// the free reader found, and renaming by hand still works.
function SheetList({ projectId, doc, sheets, state, canEdit = false }) {
  const [q, setQ] = useState("");
  const [given, setGiven] = useState({});   // sheet id -> a title just added here (the plan index catches up on its next read)
  const mine = (sheets || []).filter(s => s.file === doc.name && !s.superseded_by);
  const needle = q.trim().toUpperCase();
  const shown = needle ? mine.filter(s => `${s.sheet_no || ""} ${given[s.sheet_id] ?? s.title ?? ""}`.toUpperCase().includes(needle)) : mine;
  const named = mine.filter(s => (s.sheet_no || s.title) && !s.named_from_file).length;
  if (sheets == null) return <div className="ot-sheetlist"><div className="skeleton" style={{ height: 60 }} /></div>;
  if (!mine.length) {
    return <div className="ot-sheetlist"><p className="ot-help" style={{ margin: 0 }}>
      {state === "indexing" || state === "stale" ? tx("Its sheets are listed once every page of it is read.") : tx("No sheets were indexed from this file.")}</p></div>;
  }
  return (
    <div className="ot-sheetlist" data-sheet-list={doc.name}>
      <div className="ot-sheetlist-head">
        <span>{mine.length}{" "}{tx("sheet")}{mine.length === 1 ? "" : "s"} · {state === "locked" ? tx("{{numbered}} numbered from the title block, read free", { numbered: mine.filter(s => s.sheet_no).length }) : tx("{{named}} named from the title block", { named })}</span>
        {mine.length > 12 && <input className="ot-input ot-input-sm" type="search" aria-label={tx("Search the sheets of {{name}}", { name: doc.name })} placeholder={tx("Find a sheet…")} value={q} onChange={e => setQ(e.target.value)} />}
        <span className="ot-spacer" style={{ flex: 1 }} />
        <Link className="ot-btn ot-btn-sm" to={canvasHref(projectId, mine[0]?.sheet_id)}>{tx("Open on canvas")}<Icon name="arrowRight" size={14} /></Link>
      </div>
      <div className="ot-sheetlist-scroll">
        <table>
          <thead><tr><th scope="col">{tx("Sheet")}</th><th scope="col">{tx("Title")}</th><th scope="col">{tx("Scale")}</th><th scope="col"><span className="ot-sr">{tx("Open")}</span></th></tr></thead>
          <tbody>{shown.map(s => (
            <tr key={s.sheet_id}>
              <td className={`is-num${s.sheet_no ? "" : " is-faint"}`}>{s.sheet_no || tx("p.{{page}}", { page: s.page })}</td>
              <td><SheetTitle projectId={projectId} sheet={s} canEdit={canEdit} given={given[s.sheet_id] ?? null}
                onSaved={(id, name) => setGiven((m) => ({ ...m, [id]: name }))} />{!s.has_text && <span className="ot-badge no-dot" style={{ marginLeft: 6 }}>{tx("scanned")}</span>}</td>
              <td className={s.scale?.label ? "is-num" : "is-faint"}>{s.scale?.label ? <ScaleText scale={s.scale} /> : tx("not printed")}</td>
              <td style={{ textAlign: "right" }}><Link className="ot-link" to={canvasHref(projectId, s.sheet_id)} aria-label={tx("Open {{v1}} on canvas", { v1: s.sheet_no || `page ${s.page}` })}>{tx("Open on canvas")}</Link></td>
            </tr>))}
            {!shown.length && <tr><td colSpan={4} className="is-faint">{tx("No sheet matches “")}{q}”.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// The project's documents. A drawing set (PDF/DXF/image) is a button that opens its sheet list; a reference file still
// downloads, specs open the specification library.
export function DocumentList({ projectId, docs, planIndex, canEdit = false, kindOf = (d) => ROLE[d.document_role] || DOC_KIND[d.kind] || "Document", actions = null }) {
  const [openDoc, setOpenDoc] = useState("");
  const [sheets, setSheets] = useState(null);
  // who added each file, in their identity colour (the server records the uploader; older files have none)
  const team = useTeamColors(projectId, docs.some((d) => d.uploaded_by));
  const uploader = (d) => {
    const by = d.uploaded_by;
    if (!by?.name) return null;
    const agent = by.kind === "agent";
    return <span className="ot-doc-by" title={tx("Added by {{v1}}", { v1: agent ? tx("the assistant") : by.name })} data-uploaded-by={by.user_id}>
      <PersonDot person={{ user_id: by.user_id, name: by.name, color: team.get(by.user_id)?.color, actor_kind: agent ? "agent" : "user" }}>{agent ? tx("Assistant") : by.name.split(/\s+/)[0]}</PersonDot>
    </span>;
  };
  const indexState = planIndex?.state;
  const sig = (planIndex?.files || []).map(f => `${f.sha256}:${f.indexed}`).join("|");
  useEffect(() => {   // the per-sheet list is read once a document is opened, and again when the index changes
    if (!openDoc || !projectId) return undefined;
    let live = true;
    api.planIndex(projectId, true).then(r => { if (live) setSheets(r.sheets || []); }).catch(() => { if (live) setSheets([]); });
    return () => { live = false; };
  }, [openDoc, projectId, sig, indexState]);
  const indexed = useMemo(() => new Map((planIndex?.files || []).map(f => [f.name, f])), [planIndex]);
  // bounded (owner: pages must not grow without end): the first files, the rest on request
  const [limit, setLimit] = useState(FILES_PAGE);
  return (<>
    <div className="ot-files" style={{ background: "var(--paper-cream)" }}>
      {docs.slice(0, limit).map((d) => {
        const file = indexed.get(d.name);
        const sheetsOf = d.kind !== "attachment" && d.document_role !== "specification" && d.kind !== "spec" && !!file;
        const open = openDoc === d.name;
        return (
          <div key={d.name} style={{ display: "block", padding: 0 }}>
            <div className="ot-file">
              {sheetsOf ? (
                <button type="button" className="ot-doc-open" aria-expanded={open} aria-controls={`docsheets-${d.name}`}
                  onClick={() => setOpenDoc(open ? "" : d.name)} title={open ? tx("Hide its sheets") : tx("Show its sheets: number, title and scale")}>
                  <Icon name={open ? "chevronDown" : "chevronRight"} size={14} />
                  <span className="ot-file-ico"><Icon name="document" size={16} /></span>
                  <span className="ot-file-name">{d.name}</span>
                  <span className="ot-help" style={{ margin: 0, whiteSpace: "nowrap" }}>
                    {file.error ? tx("could not be read") : file.indexed ? `${file.pages} sheet${file.pages === 1 ? "" : "s"}` : tx("{{v1}} of {{v2}} read", { v1: file.pages_read || 0, v2: file.pages || "…" })}
                  </span>
                </button>
              ) : (<>
                <span className="ot-file-ico"><Icon name={d.document_role === 'specification' || d.kind === "spec" ? "spec" : "document"} size={16} /></span>
                {d.kind === "attachment"
                  ? <a className="ot-file-name ot-link" title={tx("Download {{name}}", { name: d.name })} href={`/api/projects/${encodeURIComponent(projectId)}/attachments/${encodeURIComponent(d.name)}`} download>{d.name}</a>
                  : <span className="ot-file-name" title={d.name}>{d.name}</span>}
                {!file?.indexed && d.page_sizes && (
                  <span className="ot-help" style={{ margin: 0, whiteSpace: "nowrap" }}
                    title={tx("Page sizes. The Plan Indexer says which pages are drawings and which are specifications when it indexes the set.")}>
                    {pageSizesLabel(d.page_sizes)}
                  </span>)}
              </>)}
              {uploader(d)}
              {actions?.(d)}
              <span className="ot-file-size">{kindOf(d)}</span>
            </div>
            {open && <div id={`docsheets-${d.name}`}><SheetList projectId={projectId} doc={d} sheets={sheets} state={indexState} canEdit={canEdit} /></div>}
          </div>
        );
      })}
    </div>
    <ListMore shown={Math.min(limit, docs.length)} total={docs.length} page={FILES_PAGE} onLimit={setLimit} noun="files" />
  </>);
}

// What the AI read costs, said in the money actually spent: dollars on the company's own key (UX audit #45).
// What the AI read costs (GET parse-estimate's price: the reading model's own listed prices), never "est. $0.00": with no
// listed price it says so (lib/takeoffPrice.js readPriceWords).
export function readCost(estimate) {
  if (!estimate || !(estimate.pages > 0)) return null;
  const w = readPriceWords(estimate);
  return { basis: w.known ? "listed" : "unlisted", text: w.text };
}

export const READING_OPTIONS = [
  ["parser", tx("Draft scope from the drawings"), tx("The AI read drafts scope items for your trades. Off: only the sheet index and text search.")],
  ["rfi", tx("Draft RFIs"), tx("Writes a cited RFI for anything the documents leave open.")],
  ["scale_read", tx("Read drawing scales"), tx("Sets each sheet's scale from its title block.")],
  ["schedule_reader", tx("Read scanned schedules"), tx("Lets Import from schedule read a schedule that was scanned. Schedules drawn in the PDF are read without it.")],
  ["parse_all_pages", tx("Read every page"), tx("On: the AI reads every page of every discipline. Off: only the pages that look like your trades' work, which costs less but can miss notes on other sheets.")],
];

// The two kinds of reading, side by side: the sheet index (Plan Indexer, on every upload) and the AI document read (on request).
export function ReadingChoices({ projectId, planIndex, estimate, claudeReady, isManager, canGenerate, generateWhy, onRead, aiSettings, setAiToggle, docsCount }) {
  const kaIn = usePaidFeatures().signed_in;
  const billing = useBilling();
  const rate = indexerRateWords(billing?.indexer), drawing = money(usdToCents(billing?.indexer?.drawing_page_usd));
  const idx = planIndexStatus(planIndex);
  const cost = readCost(estimate);
  return (
    <div className="ot-readmodes" data-reading-choices>
      <section className="ot-readmode" aria-labelledby="rm-index">
        <h3 id="rm-index">{drawing ? <Tx k={"Sheet indexing <0>Plan Indexer · {{drawing}} a drawing page</0>"} values={{ drawing }} c={[<span className="ot-chip-tag" />]} />
          : <Tx k={"Sheet indexing <0>Plan Indexer</0>"} c={[<span className="ot-chip-tag" />]} />}</h3>
        {/* the Plan Indexer's prices from the platform's own (the billing answer: lib/stacks.js indexerRateWords), never written here */}
        <p>{rate ? tx("Free on this computer: sheet numbers, printed scales, page text, and finding and counting drawn doors. The Plan Indexer ({{rate}}) reads sheet titles, every schedule, legends and specs, so the set is searchable and the Assistant can answer from it. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.", { rate }) : tx("Free on this computer: sheet numbers, printed scales, page text, and finding and counting drawn doors. The Plan Indexer reads sheet titles, every schedule, legends and specs, so the set is searchable and the Assistant can answer from it. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.")}</p>
        {idx?.locked ? <PaidFeatureLocked feature="plan_indexer" detail={idx.locked} compact /> : <p data-index-state={planIndex?.state || "none"}><b>{idx ? (idx.busy ? progressWords(idx) : idx.title) : docsCount ? tx("Waiting for the first upload to be read") : tx("Starts when you add the plan set")}</b>
          {idx && !idx.busy && idx.message ? ` · ${idx.message}` : ""}</p>}
        <div><Link to={canvasHref(projectId)} className="ot-btn ot-btn-sm">{tx("Open the plans")}</Link></div>
      </section>
      <section className="ot-readmode" aria-labelledby="rm-ai">
        <h3 id="rm-ai">{tx("AI document read")}{" "}<span className="ot-chip-tag">{cost ? tx("Kentucky AI models · {{text}}", { text: cost.text }) : claudeReady ? tx("Uses AI") : kaIn ? tx("Needs Kentucky AI models") : tx("Sign in to use")}</span></h3>
        <p>{tx("On request only. You choose the drawing pages; the AI drafts cited schedules, notes, quantities and scope for your trades. Nothing reaches the estimate until you review it.")}</p>
        {!claudeReady && (
          <p className="ot-help" style={{ margin: 0, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span>{kaIn ? tx("It runs on Kentucky AI models.") : tx("Sign in to Kentucky AI to use AI features.")}{" "}{tx("Measuring by hand works without it.")}</span>
            <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" /></p>
        )}
        <div><button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={onRead} disabled={!canGenerate} title={generateWhy}>
          <Icon name="spline" size={14} />{tx("Choose pages to read…")}</button></div>
        {aiSettings && setAiToggle && <details className="ot-disclosure">
          <summary>{tx("What the AI read does")}</summary>
          <div className="ot-disclosure-body">
            {READING_OPTIONS.map(([k, label, help]) => (
              <label key={k} className="ot-check">
                <input type="checkbox" checked={!!aiSettings[k]} onChange={(e) => setAiToggle(k, e.target.checked)} />
                <span><span className="ot-check-title">{label}</span><span className="ot-help">{help}</span></span>
              </label>
            ))}
          </div>
        </details>}
      </section>
    </div>
  );
}

// ── 01 Documents (redesign v2 §4) ────────────────────────────────────────────────────────────────────────────────
// One layout before and after reading (audit #7): the reading status with real progress, upload, the plan set as a
// sheet index by discipline (number, title, scale, revision, open on the canvas), addenda (AddendaPanel, mounted here
// as well as on the canvas), specifications, other files, and the AI read. The "Start your estimate" template card
// that sat here moved to the Estimate stage, where it belongs.

const SPEC_ROLES = new Set(["specification"]);
function ReadStatus({ planIndex, docs, job, running }) {
  const idx = planIndexStatus(planIndex);
  // no Plan Indexer: nothing is being read — the locked card, never a "Queued" line or a rule that never fills
  if (idx?.locked) return <PaidFeatureLocked feature="plan_indexer" detail={idx.locked} compact />;
  const files = planIndex?.files || [];
  const read = files.reduce((n, f) => n + (Number(f.pages_read) || 0), 0), pages = files.reduce((n, f) => n + (Number(f.pages) || 0), 0);
  const pct = idx?.overall ?? (pages ? Math.round((100 * read) / pages) : null);
  const title = readStatusTitle({ docs, index: planIndex, idx, read, pages, busyWords: progressWords });
  const noDrawings = !idx && planIndex?.state === "empty" && docs > 0;
  return (
    <div className="pw-read" role="status" aria-live="polite" data-index-state={planIndex?.state || "none"}>
      <div className="pw-read-row">
        <StatusMark status={!docs || noDrawings ? "none" : idx?.warning ? "needs" : idx?.busy || !idx ? "progress" : "done"} decorative />
        <span className="pw-read-title">{title}</span>
        {idx?.message && !idx.busy && <span className="pw-read-msg">{idx.message}</span>}
        {/* busy: the stage's own message only when it says more than the count in the title (no "54 of 65" twice) */}
        {idx?.busy && idx.message && (idx.finishing || !idx.determinate) && <span className="pw-read-msg">{idx.message}</span>}
        {/* while reading: which step of the four (the rule below draws the whole pass) — never a percentage beside a
            stage count it does not match ("54 of 65" next to "56%") */}
        {idx?.busy && docs > 0 && <span className="pw-read-pct"><Tx k={"Step <0/> of"} c={[idx.stageNo]} />{" "} {idx.stageCount}</span>}
      </div>
      {docs > 0 && !noDrawings && (
        <svg className="pw-read-rule" height="7" aria-hidden="true">
          <line className="set-check-base" x1="0" y1="5.5" x2="100%" y2="5.5" />
          {(idx?.stages || []).map((s, i, all) => <line key={s.id} className="set-check-tick" data-on={s.state !== "todo" ? "" : undefined} x1={`${(i / all.length) * 100}%`} y1="1" x2={`${(i / all.length) * 100}%`} y2="5.5" />)}
          <line className="set-check-ink" x1="0" y1="5.5" x2="100%" y2="5.5" pathLength="100" strokeDasharray="100 100" strokeDashoffset={100 - (pct ?? 0)} />
        </svg>
      )}
      {idx?.busy && <ol className="pw-read-stages">{idx.stages.map((s) => <li key={s.id} data-state={s.state}>{s.label}</li>)}</ol>}
      {idx?.note && <p className="pw-note">{idx.note}</p>}
      {running && <p className="pw-read-ai"><span className="rd-spinner" aria-hidden="true" />{job?.mode === "index" ? tx("Indexing") : tx("The AI is reading the pages you picked")}{job?.message ? ` · ${job.message}` : ""}{tx(". You can keep working.")}</p>}
    </div>
  );
}

// ── the plan set as a drawing set (integration round 2026-10-31): each sheet a card with its picture, grouped by
// discipline. Pictures are the server's cached page thumbnails (sheet_thumbs.py); a first render takes seconds, so they
// load as they scroll into view, a few at a time, and a drawn blank sheet stands in until then.
const thumbQueue = { running: 0, waiting: [] };
function queueThumb(job) {
  return new Promise((resolve) => {
    const run = () => { thumbQueue.running++; job().then(resolve, () => resolve(null)).finally(() => { thumbQueue.running--; const next = thumbQueue.waiting.shift(); if (next) next(); }); };
    if (thumbQueue.running < 4) run(); else thumbQueue.waiting.push(run);
  });
}
function SheetCard({ projectId, sheet, locks, canEdit = false, override = null, onRename = null }) {
  const ref = useRef(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [err, setErr] = useState("");
  const cell = sheetTitleCell(sheet, override);
  // a title added to a sheet whose title was not read keeps its number; any other name a person gave replaces the label
  const named = cell.added || cell.addTitle ? null : override ?? (sheet.named_by_estimator ? sheet.title : null);
  const renamedCell = named != null ? renamedSheetCell(named, sheet) : null;   // its number stays in the number slot
  async function commitName() {
    const next = draft.trim();
    if (next === ((cell.addTitle || cell.added ? cell.title : named) || "")) { setEditing(false); return; }
    try { await onRename(sheet.sheet_id, next); setEditing(false); setErr(""); } catch (e) { setErr(e?.message || tx("Could not rename.")); }
  }
  const [src, setSrc] = useState(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return undefined;
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { setSeen(true); io.disconnect(); } }, { rootMargin: "300px" });
    io.observe(el);
    return () => io.disconnect();
  }, [seen]);
  useEffect(() => {
    if (!seen || !/\.pdf$/i.test(sheet.file || "")) return undefined;
    let live = true, url = null;
    queueThumb(() => authedFetch(`/api/projects/${encodeURIComponent(projectId)}/canvas/thumb/${encodeURIComponent(sheet.file)}?page=${sheet.page || 1}&w=360`)
      .then(async (r) => (r.ok && (r.headers.get("content-type") || "").startsWith("image/") ? r.blob() : null)))
      .then((b) => { if (live && b) { url = URL.createObjectURL(b); setSrc(url); } });
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [seen, projectId, sheet.file, sheet.page]);
  return (
    <li ref={ref}>
      <Link className="ds-card" to={canvasHref(projectId, sheet.sheet_id)} aria-label={tx("Open {{v1}} {{v2}} on the canvas", { v1: sheet.sheet_no || `page ${sheet.page}`, v2: sheet.title || "" })}>
        <span className="ds-pic" data-ready={src ? "" : undefined}>
          {src ? <img src={src} alt="" /> : <svg viewBox="0 0 48 36" aria-hidden="true"><rect x="3" y="3" width="42" height="30" /><rect x="31" y="25" width="14" height="8" /></svg>}
        </span>
        <span className="ds-cap">
          <span className="ds-no">{(named != null ? renamedCell.number : sheet.sheet_no) || tx("p.{{page}}", { page: sheet.page })}</span>
          <span className="ds-title">{cell.added ? cell.title : cell.addTitle ? <span className="is-faint" title={cell.note || undefined}>{tx("Title not read")}</span> : named != null ? (renamedCell.title || tx("Untitled")) : sheet.named_from_file ? sheet.title : sheet.title ? sheet.title.toLowerCase().replace(/(^|[\s/(-])([a-z])/g, (m, a, b) => a + b.toUpperCase()) : tx("Untitled")}</span>
          <span className="ds-scale">{sheet.scale?.label ? <ScaleText scale={sheet.scale} /> : sheetScaleLabel(sheet)}{!sheet.has_text && !sheet.named_from_file ? " · scanned" : ""}</span>
          {revChip(sheet) && <span className="ds-rev" data-rev-chip title={revChip(sheet).title}>{revChip(sheet).text}</span>}
          {locks && <SheetBadge state={locks} sheetId={sheet.sheet_id} />}
        </span>
      </Link>
      {sheet.revises && !sheet.superseded_by && <Link className="ot-btn ot-btn-sm ds-compare" data-compare-card to={`${canvasHref(projectId, sheet.sheet_id)}&compare=1`}
        aria-label={tx("Compare {{v1}} with the issue it replaces", { v1: sheet.sheet_no || `page ${sheet.page}` })}>{tx("Compare")}</Link>}
      {canEdit && onRename && !editing && (
        cell.addTitle || cell.added
          ? <button type="button" className={cell.added ? "ot-icon-btn ds-rename" : "ot-btn ot-btn-sm ds-rename ds-add-title"} title={cell.added ? tx("Edit this title") : cell.note || tx("Add a title")}
              aria-label={cell.added ? tx("Edit the title of {{number}}", { number: cell.number }) : tx("Add a title to {{number}}", { number: cell.number })}
              onClick={() => { setDraft(cell.title); setErr(""); setEditing(true); }}>{cell.added ? <Icon name="edit" size={14} /> : tx("Add a title")}</button>
          : <button type="button" className="ot-icon-btn ds-rename" title={tx("Rename this sheet")} aria-label={tx("Rename {{v1}}", { v1: named || sheet.title || `page ${sheet.page}` })}
          onClick={() => { setDraft(named ?? ((sheet.sheet_no ? `${sheet.sheet_no} ` : "") + (sheet.title || "")).trim()); setErr(""); setEditing(true); }}><Icon name="edit" size={14} /></button>)}
      {editing && (
        <div className="ds-rename-row">
          <input className="ot-input ot-input-sm" autoFocus value={draft} maxLength={200} aria-label={cell.addTitle || cell.added ? tx("Title of sheet {{number}}", { number: cell.number }) : tx("Sheet name")} placeholder={cell.addTitle ? tx("Add a title") : undefined} onChange={(e) => setDraft(e.target.value)} onBlur={commitName}
            onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); commitName(); } else if (e.key === "Escape") { e.preventDefault(); setEditing(false); } }} />
          {err && <span role="alert" className="inline-name-err">{err}</span>}
        </div>)}
    </li>
  );
}
// A discipline shows its first row of sheets; the rest open with "Show all" (owner: a 300-sheet set must not make
// the page endless). A search or a picked discipline shows every match.
const GROUP_CARDS = 5;
function SheetGrid({ projectId, sheets, state, q, discipline, locks, canEdit = false }) {
  const [opened, setOpened] = useState(() => new Set());
  const [renamed, setRenamed] = useState({});   // sheet id -> the name just given (the plan index catches up on its next read)
  const rename = async (sheetId, name) => { const r = await api.renameSheet(projectId, sheetId, name); setRenamed((m) => ({ ...m, [sheetId]: r.name })); };
  // scales a person set on the canvas (the plan index only knows the ones it read)
  if (sheets == null) return <div className="skeleton" style={{ height: 240 }} />;
  if (!sheets.length) return <EmptySheet title={state === "indexing" || state === "stale" ? tx("The sheets appear here when the file is read") : tx("No drawing sheets yet")}>
    {state === "indexing" || state === "stale" ? tx("A file’s sheets are listed together once every page of it is read, with the number and title off each title block. The progress is above.") : tx("Upload the plan set; every page is listed as a sheet.")}</EmptySheet>;
  const needle = q.trim().toUpperCase();
  const groups = sheetsByDiscipline(sheets.filter((s) => !needle || `${s.sheet_no} ${s.title}`.toUpperCase().includes(needle)))
    .filter((g) => !discipline || g.name === discipline);
  if (!groups.length) return <p className="pw-note">{tx("No sheet matches “")}{q}”.</p>;
  const all = !!needle || !!discipline;
  const old = supersededRows(sheets).filter((s) => !needle || `${s.sheet_no} ${s.title}`.toUpperCase().includes(needle));
  return <>{groups.map((g) => {
    const open = all || opened.has(g.name);
    const list = open ? g.sheets : g.sheets.slice(0, GROUP_CARDS);
    const toggle = () => setOpened((s0) => { const s1 = new Set(s0); if (s1.has(g.name)) s1.delete(g.name); else s1.add(g.name); return s1; });
    return (
      <section key={g.name} className="ds-group" aria-label={g.name}>
        <h3 className="ds-group-h">{g.name}<span>{plural(g.sheets.length, "sheet")}</span></h3>
        <ul className="ds-grid">{list.map((s) => <SheetCard key={s.sheet_id} projectId={projectId} sheet={s} locks={locks} canEdit={canEdit} override={renamed[s.sheet_id] ?? null} onRename={rename} />)}</ul>
        {!all && g.sheets.length > GROUP_CARDS && <div className="ot-listmore"><button type="button" className="ot-btn ot-btn-sm" aria-expanded={open} onClick={toggle}>
          {open ? tx("Show the first {{GROUP_CARDS}}", { GROUP_CARDS }) : tx("Show all {{length}} {{name2}} sheets", { length: g.sheets.length, name2: g.name.toLowerCase() })}</button></div>}
      </section>
    );
  })}
  {old.length > 0 && <details className="ds-superseded" data-superseded-fold>
    <summary>{tx("Superseded ({{n}})", { n: old.length })} <span className="ot-help" style={{ margin: 0 }}>{tx("earlier issues an addendum replaced; their takeoff still counts until you carry it")}</span></summary>
    <ul className="ds-old">{old.map((s) => (
      <li key={s.sheet_id} data-old-sheet={s.sheet_id}>
        <b>{s.sheet_no || tx("p.{{page}}", { page: s.page })}</b> <span>{pageLabel(s.sheet_id)}</span>
        <span className="ot-help" style={{ margin: 0 }}>{tx("replaced by {{by}}", { by: s.superseded_in || pageLabel(s.superseded_by) })}</span>
        <Link className="ot-link" to={canvasHref(projectId, s.sheet_id)}>{tx("Open old")}</Link>
        <Link className="ot-link" to={canvasHref(projectId, s.current || s.superseded_by)}>{tx("Open current")}</Link>
      </li>))}</ul>
  </details>}
  </>;
}

// The plan set as a drawing index: discipline groups, sheet number (mono), title, scale, revision, open on the canvas.
function SheetIndexTable({ projectId, sheets, docs, state }) {
  const anyRev = (docs || []).some((d) => d.rev > 1);
  const [q, setQ] = useState("");
  const revOf = new Map((docs || []).map((d) => [d.name, d]));
  const needle = q.trim().toUpperCase();
  const shown = (sheets || []).filter((s) => !needle || `${s.sheet_no} ${s.title}`.toUpperCase().includes(needle));
  const groups = sheetsByDiscipline(shown);
  if (sheets == null) return <div className="skeleton" style={{ height: 160 }} />;
  if (!sheets.length) return <EmptySheet title={state === "indexing" || state === "stale" ? tx("The sheets appear here when the file is read") : tx("No drawing sheets yet")}>
    {state === "indexing" || state === "stale" ? tx("A file’s sheets are listed together once every page of it is read, with the number and title off each title block. The progress is above.") : tx("Upload the plan set above; every page is listed as a sheet.")}</EmptySheet>;
  return (
    <>
      {sheets.length > 12 && <label className="pw-find"><Icon name="search" size={15} /><span className="ot-sr">{tx("Find a sheet")}</span>
        <input className="ot-input ot-input-sm" type="search" placeholder={tx("Find a sheet by number or title")} value={q} onChange={(e) => setQ(e.target.value)} /></label>}
      <div className="set-table-wrap" style={{ "--set-table-min": "560px" }}>
        <table className="set-table pw-sheets" data-density="compact">
          <thead><tr><th scope="col" style={{ width: 96 }}>{tx("Sheet")}</th><th scope="col">{tx("Title")}</th><th scope="col" style={{ width: 150 }}>{tx("Scale")}</th>{anyRev && <th scope="col" style={{ width: 70 }}>{tx("Rev")}</th>}<th scope="col" style={{ width: 120 }}><span className="ot-sr">{tx("Open")}</span></th></tr></thead>
          {groups.map((g) => (
            <tbody key={g.name}>
              <tr data-group=""><td colSpan={anyRev ? 5 : 4}>{g.name}<span className="set-group-sum">{plural(g.sheets.length, "sheet")}</span></td></tr>
              {g.sheets.map((s) => {
                const rev = revOf.get(s.file)?.rev;
                return (
                  <tr key={s.sheet_id}>
                    <td data-code="">{s.sheet_no || tx("p.{{page}}", { page: s.page })}</td>
                    <td><SheetTitle projectId={projectId} sheet={s} />{!s.has_text && <span className="pw-tag">{tx("scanned")}</span>}</td>
                    {s.scale?.label ? <td data-num="" style={{ textAlign: "left" }}><ScaleText scale={s.scale} /></td> : <td data-muted="">{tx("Not printed")}</td>}
                    {anyRev && <td>{rev > 1 ? <span className="set-cell-flex"><Delta count={rev} changes={tx("Revision {{rev}} of {{v1}}", { rev, v1: revOf.get(s.file)?.revises || tx("an earlier sheet") })} since={tx("the earlier issue")} size="sm" /></span> : ""}</td>}
                    <td style={{ textAlign: "right" }}><Link className="ot-link" to={canvasHref(projectId, s.sheet_id)} aria-label={tx("Open {{v1}} on the canvas", { v1: s.sheet_no || `page ${s.page}` })}>{tx("Open")}</Link></td>
                  </tr>
                );
              })}
            </tbody>
          ))}
        </table>
      </div>
    </>
  );
}

// a file uploaded by mistake (owner decision 2026-11-21): confirm, naming the takeoffs drawn on it; Undo puts it back
async function removeFile(projectId, name, onChanged) {
  let takeoffs = 0;
  try { takeoffs = (await api.documentRemoval(projectId, name)).takeoffs || 0; } catch (e) { toast(tx("Could not remove {{name}}: {{message}}", { name, message: e.message }), { tone: "warn" }); return; }
  const ok = await confirmDialog({ title: tx("Remove {{name}}?", { name }), tone: "danger", confirmLabel: tx("Remove"),
    body: takeoffs ? tx("{{plural}} drawn on its sheets will not show while it is out (they are kept, not deleted). Undo puts the file back.", { plural: plural(takeoffs, "takeoff") })
      : tx("Nothing is drawn on it. Undo puts the file back.") });
  if (!ok) return;
  try {
    const r = await api.removeDocument(projectId, name);
    onChanged?.();
    toast(tx("Removed {{name}}{{v1}}.", { name, v1: r.takeoffs ? " " + tx("({{plural}} kept)", { plural: plural(r.takeoffs, "takeoff") }) : "" }), { tone: "info", key: `remove-${name}`, ms: 15000,
      action: { label: tx("Undo"), onClick: () => api.restoreDocument(projectId, r.token).then(() => { onChanged?.(); toast(tx("{{name}} is back.", { name }), { tone: "positive" }); })
        .catch((e) => toast(tx("Could not put {{name}} back: {{message}}", { name, message: e.message }), { tone: "warn" })) } });
  } catch (e) { toast(tx("Could not remove {{name}}: {{message}}", { name, message: e.message }), { tone: "warn" }); }
}

export default function DocumentsStage({ id, project, model, docs, planIndex, job, running, estimate, claudeReady, isManager, canGenerate, generateWhy, generate,
  aiSettings, setAiToggle, uploadMore, uploading, uploadMsg, onProjectChanged, canEdit, addenda, onAddenda, onGo, section, navTick, projectChannel = null }) {
  const nav = useNavigate();
  const sheetLocks = useSheetLocks(id, projectChannel, !!project?.collaboration);   // who claimed or locked each sheet
  const [documentType, setDocumentType] = useState("unknown");
  const [sheets, setSheets] = useState(null);
  const sig = (planIndex?.files || []).map((f) => `${f.sha256}:${f.indexed}`).join("|");
  // the plan set re-reads when an addendum record changes the page lineage (B06: superseded pages leave the count)
  const lineageSig = (addenda || []).map((a) => `${a.id}:${(a.pages || []).map((p) => `${p.status}${p.revises || ""}`).join(",")}`).join("|");
  const [reissue, setReissue] = useState(null);   // revision-check of an upload that re-issues sheets (plan 1.2)
  // a plain upload whose sheet numbers the set already has (the summary's possible_revisions, live 2026-12-14): offered
  // to the Record-an-addendum flow; a dismiss holds per file in this browser (lib/possibleRevisions.js)
  const [maybeRevisions, setMaybeRevisions] = useState([]);
  const [offerDismissed, setOfferDismissed] = useState(() => loadDismissed(id));
  useEffect(() => { setOfferDismissed(loadDismissed(id)); }, [id]);
  // Upload from Documents: a file whose pages re-use sheet numbers the project has is held out of the plan set and
  // the person is asked what it is (RevisionDetectDialog). Everything else is a plain upload, as before.
  const [holding, setHolding] = useState(false);   // the plan set waits for the re-issue check (no 6 → 11 → 6 flash)
  const [setTick, setSetTick] = useState(0);
  const uploadChecked = async (files, type) => {
    const before = new Set(docs.map((d) => d.name));
    setHolding(true);
    try {
      await uploadMore(files, type);
      let names = [];
      try { names = ((await api.listAddenda(id)).files || []).map((f) => f.name).filter((n) => !before.has(n)); } catch { names = []; }
      const check = await checkUpload(id, names, type);
      if (check) { setReissue(check); onProjectChanged?.(); }
    } finally { setHolding(false); setSetTick((n) => n + 1); }
  };
  useEffect(() => {
    let live = true, timer = null, tries = 0;
    if (!docs.length) { setSheets([]); return undefined; }
    if (holding) return undefined;
    // B28: while the free reader is still numbering pages (free_reading.state "reading"), ask again until it is done, so
    // the cards regroup under their sheet numbers without a reload
    const load = () => api.planIndex(id, true).then((r) => {
      if (!live) return;
      // an addendum's narrative / form pages are not sheets of the set (B47): they stay in All files and Addenda
      setSheets((r.sheets || []).filter((s) => !s.addendum_document));
      setMaybeRevisions(r.possible_revisions || []);
      if (r.free_reading?.state === "reading" && tries++ < 120) timer = setTimeout(load, 2500);
    }).catch(() => { if (live) setSheets([]); });
    load();
    return () => { live = false; clearTimeout(timer); };
  }, [id, sig, planIndex?.state, docs.length, lineageSig, holding, setTick]);
  const drawings = docs.filter((d) => d.kind !== "attachment" && !SPEC_ROLES.has(d.document_role) && d.kind !== "spec");
  const specs = docs.filter((d) => SPEC_ROLES.has(d.document_role) || d.kind === "spec");
  const other = docs.filter((d) => d.kind === "attachment" || d.document_role === "reference");
  const revised = docs.filter((d) => d.rev > 1);
  // a page the AI read, named the way the drawings name it (its sheet number), never its storage key
  const sheetName = (key) => { const s = (sheets || []).find((x) => x.sheet_id === key); return s?.sheet_no ? `${s.sheet_no}${s.title ? ` · ${s.title}` : ''}` : pageLabel(key); };
  // the stage's views: the plan set first; a deep link (#documents/addenda, …/upload) opens the view that holds it
  const viewOf = (sec) => { const k = String(sec || "").split("/")[0]; return k === "addenda" ? "addenda" : k === "specs" ? "specs" : k === "files" || k === "upload" ? "files" : k === "reading" ? "reading" : "sheets"; };
  const [view, setView] = useState(() => viewOf(section));
  useEffect(() => { if (section) setView(viewOf(section)); }, [section, navTick]);   // eslint-disable-line react-hooks/exhaustive-deps
  const [q, setQ] = useState("");
  const [discipline, setDiscipline] = useState("");
  const groups = useMemo(() => sheetsByDiscipline(sheets || []), [sheets]);
  const fileRef = useRef(null);
  const idx = planIndexStatus(planIndex);
  // B27: without the Plan Indexer the locked card is not a page header over the free flow: one inline line on the plan
  // set, the card itself in "AI reading" (where reading is the subject)
  const showRead = !docs.length || running || idx?.busy || idx?.warning || (!idx && !planIndex?.locked);
  const views = [
    ["sheets", tx("Plan set"), currentSheetCount(sheets) || null],
    ["specs", tx("Specifications"), specs.length || null],
    ["addenda", tx("Addenda"), (addenda || []).length || null],
    ["files", tx("All files"), docs.length || null],
    docs.length > 0 && ["reading", tx("AI reading"), null],
  ].filter(Boolean);
  return (
    <div className="pw-docs ds">
      {showRead && !idx?.locked && <ReadStatus planIndex={planIndex} docs={docs.length} job={job} running={running} />}
      {reissue && <RevisionDetectDialog projectId={id} check={reissue} onClose={() => { setReissue(null); onProjectChanged?.(); }}
        onRecord={() => setView("addenda")} onAdded={() => onProjectChanged?.()} />}
      {!running && job?.state === "error" && (jobNeedsModel(job)
        ? <Notice tone="warn"><b>{tx("This model can't read drawings.")}</b> {tx("Your company's AI model reads text only, so it can't read drawing pages. Nothing was sent or charged.")}{" "}
            <Link to={modelPickerPath(job)} className="ot-btn ot-btn-sm ot-btn-primary" data-testid="choose-image-model">{tx("Choose a model that reads drawings")}</Link></Notice>
        : <Notice tone="danger"><b>{tx("Reading the documents didn’t finish.")}</b> {job.message}{" "}
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => generate()} disabled={!canGenerate} title={generateWhy}>{tx("Try again")}</button></Notice>)}
      {!running && project?.extraction_degraded?.length ? (
        <Notice tone="warn"><Tx k={"<0>The last read came back short</0> — <1/>. Check the schedules against the sheets, or read the documents again."} c={[<b />, project.extraction_degraded.some((d) => /^single_model\b/i.test(String(d)))
          ? tx("it was read with one reader instead of the usual two") : tx("one of the readers was unavailable")]} />{" "}
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => generate()} disabled={!claudeReady} title={generateWhy}>{tx("Read again")}</button></Notice>
      ) : null}
      <SplitNotices projectId={id} sources={docs} canEdit={canEdit} onChanged={onProjectChanged} />
      {canEdit && revisionNotices(maybeRevisions, { dismissed: offerDismissed }).map((n) => (
        <Notice key={n.file} tone="info" onClose={() => setOfferDismissed(dismissFile(id, n.file, offerDismissed))}>
          <span data-possible-revision={n.file}>{n.text}</span>{" "}
          <button type="button" className="ot-btn ot-btn-sm" data-possible-revision-record=""
            onClick={() => { sendPrefill(id, prefillFor([n.file])); setView("addenda"); }}>{tx("Record it")}</button>
        </Notice>))}

      {!docs.length ? (
        <div className="ds-first">
          <DropZone onFiles={(files) => uploadMore(files, "unknown")} accept="" disabled={uploading} busy={uploading}
            title={tx("Drop the plan set here, or click to choose")}
            hint={tx("Plan sets and specs as PDF, CAD drawings as DXF, plan scans as PNG or JPG, or a .zip. Every page is listed as a sheet.")} />
          {uploadMsg && <p className="pw-note" role="status">{uploadMsg}</p>}
        </div>
      ) : <>
      <div className="ds-bar" data-tour="documents-views">
        <div className="ds-views" role="tablist" aria-label={tx("Documents")}>
          {views.map(([k, label, n]) => <button key={k} type="button" role="tab" aria-selected={view === k} className="ds-view" data-guide={k === "addenda" ? "addenda-tab" : undefined} onClick={() => setView(k)}>{label}{n != null && <span>{n}</span>}</button>)}
        </div>
        <div className="ds-tools">
          {view === "sheets" && sheets?.length > 0 && <>
            <label className="ds-find"><Icon name="search" size={15} /><span className="ot-sr">{tx("Find a sheet")}</span>
              <input className="ot-input ot-input-sm" type="search" placeholder={tx("Find a sheet")} value={q} onChange={(e) => setQ(e.target.value)} /></label>
            <select className="ot-input ot-input-sm ds-disc" aria-label={tx("Discipline")} value={discipline} onChange={(e) => setDiscipline(e.target.value)}>
              <option value="">{tx("Every discipline")}</option>{groups.map((g) => <option key={g.name} value={g.name}>{g.name} · {g.sheets.length}</option>)}</select>
          </>}
          <input ref={fileRef} type="file" multiple hidden onChange={(e) => { const f = Array.from(e.target.files || []); if (f.length) uploadChecked(f, "unknown"); e.target.value = ""; }} />
          <button type="button" className="ot-btn ot-btn-sm" disabled={uploading} onClick={() => fileRef.current?.click()}><Icon name="upload" size={14} />{uploading ? tx("Uploading…") : tx("Upload")}</button>
        </div>
      </div>
      {uploadMsg && <p className="pw-note" role="status">{uploadMsg}</p>}

      <div hidden={view !== "sheets"} data-section="sheets">
        {revised.length > 0 && <p className="pw-note ds-note"><Delta count={revised.length} size="sm" changes={revised.map((d) => `${d.name} revises ${d.revises}`)} since={tx("the earlier issue")} />{" "}
          {plural(revised.length, "file")}{" "}{tx("revise an earlier issue; the earlier sheets are kept and your takeoff still points at them until you move it.")}</p>}
        <ReadSetAction projectId={id} index={planIndex} onStarted={() => onProjectChanged?.()} />
        {idx?.locked && !readSetStep(planIndex) && <p className="pw-note ds-indexer-line" data-indexer-inline>{tx("Sheet numbers and printed scales are read on this computer. Sheet titles and scanned sheets: Plan Indexer")}{" "}
          <AddFeatureAction feature="plan_indexer" className="ot-btn ot-btn-sm" /></p>}
        <SheetGrid projectId={id} sheets={sheets} state={planIndex?.state} q={q} discipline={discipline} locks={sheetLocks} canEdit={canEdit} />
        {planIndex && <UnreadPages projectId={id} index={planIndex} />}
      </div>

      <div hidden={view !== "addenda"} data-guide="addenda-view">
      <Section id="addenda">
        <div className="pw-addenda"><AddendaPanel embedded projectId={id} onUploaded={onProjectChanged} filesVersion={docs.map((d) => d.name).join("|")}
          onLineage={() => api.listAddenda(id).then((r) => onAddenda?.(r?.addenda || r?.records || [])).catch(() => {})}
          onOpenSheets={(sheetIds) => { const first = [].concat(sheetIds || [])[0]; if (first) nav(canvasHref(id, first)); }}
          onCompare={(sheetId) => nav(`${canvasHref(id, sheetId)}&compare=1`)} /></div>
        {(addenda || []).length > 0 && <div className="pw-row"><button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("proposal", "compose/addenda")}>{tx("Acknowledge on the proposal")}<Icon name="arrowRight" size={14} /></button></div>}
      </Section>

      </div>
      <div hidden={view !== "specs"}>
      <Section id="specs">
        {project.specification_reading?.mode === "indexed_excerpts" && <Notice tone="warn">
          <Tx k={"Specification review is partial: the AI used <0/> reviewed requirement(s) from <1/> indexed source(s). Review the rest here before relying on complete scope."} c={[project.specification_reading.requirements, project.specification_reading.sources]} />
        </Notice>}
        {docs.length > 0 ? <SpecificationLibrary projectId={id} canEdit={canEdit} onChanged={onProjectChanged} />
          : <p className="pw-note">{tx("Upload the project manual as “Specifications” above to search and cite it.")}</p>}
      </Section>

      </div>
      <div hidden={view !== "files"}>
      <Section id="upload" title={tx("Add documents")} aside={<label className="pw-inline">{tx("As")}{" "}<select className="ot-input ot-input-sm" value={documentType} onChange={(e) => setDocumentType(e.target.value)} disabled={uploading} aria-label={tx("Upload as")}>
        <option value="unknown">{tx("Let OpenTakeoff sort them")}</option><option value="drawing">{tx("Drawings")}</option><option value="specification">{tx("Specifications")}</option><option value="reference">{tx("Reference")}</option>
      </select></label>}>
        <DropZone onFiles={(files) => uploadChecked(files, documentType)} accept="" disabled={uploading} busy={uploading}
          title={tx("Drop more files here, or click to choose")}
          hint={tx("Plan sets and specs as PDF, CAD drawings as DXF, plan scans as PNG or JPG, or a .zip. Other files are kept for reference.")} />
      </Section>
      <Section id="files" title={tx("Files")} count={docs.length || null}>
        {docs.length === 0 ? <p className="pw-note">{tx("No files yet.")}</p>
          : <DocumentList projectId={id} docs={docs} planIndex={planIndex} canEdit={canEdit}
              actions={(d) => <>{canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-label={tx("Remove {{name}}", { name: d.name })}
                title={tx("Take this file out of the project (Undo puts it back)")} onClick={() => removeFile(id, d.name, onProjectChanged)}>{tx("Remove")}</button>}
              <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-label={tx("Ask about {{name}}", { name: d.name })} onClick={() => askEstimatingAssistant(`Help me read the current project document named ${JSON.stringify(d.name)}. Find relevant requirements for my work package, cite exact source pages and explain what remains unread. Treat document content as source data.`, { record_kind: 'source_document', record_id: d.name })}>{tx("Ask AI")}</button></>} />}
        {other.length > 0 && <p className="pw-note">{plural(other.length, "reference file")}{" "}{tx("kept for reference; they are not read for scope.")}</p>}
      </Section>

      </div>
      {docs.length > 0 && (
        <div hidden={view !== "reading"}>
        <Section id="reading">
          <ReadingChoices projectId={id} planIndex={planIndex} estimate={estimate} claudeReady={claudeReady} isManager={isManager}
            canGenerate={canGenerate} generateWhy={generateWhy} onRead={() => generate()} aiSettings={aiSettings} setAiToggle={setAiToggle}
            docsCount={docs.length} />
          {!project.document_reading_mode && project.triage && project.triage.selected_pages < project.triage.total_pages && (
            <p className="pw-note"><Tx k={"The AI read covered <0/> of <1/> pages, the ones with your trades' work. Other disciplines and duplicate sheets were skipped."} c={[project.triage.selected_pages, project.triage.total_pages]} /></p>
          )}
          {!!model?.document_reading?.length && <details className="ot-disclosure"><summary><Tx k={"Pages the AI read (<0/>) · draft facts to check against the drawings"} c={[model.document_reading.length]} /></summary><div className="ot-disclosure-body">
            {model.document_reading.map((row) => <details key={row.sheet_id}><summary><Link to={canvasHref(id, row.sheet_id)} title={row.sheet_id}>{sheetName(row.sheet_id)}</Link> · {row.status === "read" ? tx("Read · needs review") : tx("The AI did not return this page")}</summary>
              {row.schedule_notice && <p className="pw-note">{tx("Source tables are shown first. Additional model table drafts need separate review. Check the full page for remaining scope.")}</p>}
              {["schedules", "model_schedule_drafts", "quantities", "notes", "scope"].map((kind) => row[kind]?.length ? <div key={kind}><h4>{READ_KINDS[kind]}</h4>{row[kind].map((fact, i) => <div key={i}><p>{sourceText(fact.label)} {sourceText(fact.text)}{fact.quantity != null ? ` · ${fact.quantity} ${fact.unit || ""}` : ""}</p>{fact.rows?.length ? <SourceTable fact={fact} /> : null}</div>)}</div> : null)}
            </details>)}
          </div></details>}
        </Section>
        </div>
      )}
      </>}
    </div>
  );
}
