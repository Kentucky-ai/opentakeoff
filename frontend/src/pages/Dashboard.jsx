// Projects — the home page: every job the company has, as a file — active, sent or decided, and archived — with its
// files, how far its work has come and when it was last worked on. Search it, sort by the most recent, open it, archive
// it. The bid pipeline (due dates, stages, values, results, the win rate and the bid-date calendar) is the Bids page's
// job and is not repeated here (fix round H1, 2026-10-31: the two pages read as near-duplicates). A title block (last
// worked on, jobs, files), saved views, search, sort and the archived toggle; the view, search, sort and archived
// toggle live in the URL, so Back from a project and a reload land on the same list. A brand
// new workspace gets one next action on the drafting grid: drop a plan set (New project opens with the files attached,
// lib/pendingFiles.js). Plan files dropped anywhere on the page do the same.
import ListMore, { useListLimit } from "../components/ListMore.jsx";
import ImportProjectsDialog from "../components/ImportProjectsDialog.jsx";   // OpenTakeoff .otkx / .otk / .takeoff.json / .otprofile / folder
import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { confirmDialog } from "../lib/dialogs.js";
import { checkProjectName, keepEditingWords } from "../lib/projectNameDupes.js";
import { useAuth } from "../auth.jsx";
import { Icon } from "../brand/icons.jsx";
import InlineName from "../components/InlineName.jsx";
import { stashPlanFiles } from "../lib/pendingFiles.js";
import { useAccount } from "../lib/account.js";
import { sidebarPerson } from "../lib/sidebarIdentity.js";
import { useCompanyName } from "../lib/companyName.js";
import { greetingName } from "../lib/greetingName.js";
import { SAMPLE_PROJECT_ID, tourHidden } from "../lib/tourPref.js";
import { projectPath } from "../lib/projectNav.js";
import { archiveError, projectMatches, projectsPageMode } from "../lib/projectsPage.js";
import { isSample, stageStrip, stageWord, tradeNames } from "../lib/projectNext.js";
import { plural } from "../lib/vocabulary.js";
import { clearToast, toast } from "../lib/toast.js";
import { dropNotice, sortProjectsDrop } from "../lib/projectsDrop.js";
import { sendToPriceDrop } from "../lib/priceDropOffer.js";
import PriceDropHost from "../components/PriceDropDialog.jsx";
import SameSetOffer from "../components/SameSetOffer.jsx";
import { findSameSet } from "../lib/sameSet.js";
import { ListFill, PageFrame, SetEmpty, SheetThumb, StageStrip, Stamp } from "../components/set/index.js";
import { EmptyState, ErrorState, LoadingTable, ViewTabs, loadingCells } from "../components/set-states/index.jsx";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const DONE = ["exported", "submitted", "won", "lost"];

function relTime(iso) {
  if (!iso) return "—";
  const t = new Date(iso).getTime();
  if (isNaN(t)) return String(iso).slice(0, 10);
  const s = (Date.now() - t) / 1000;
  if (s < 60) return tx("just now");
  if (s < 3600) return tx("{{n}}m ago", { n: Math.floor(s / 60) });
  if (s < 86400) return tx("{{n}}h ago", { n: Math.floor(s / 3600) });
  if (s < 86400 * 7) return tx("{{n}}d ago", { n: Math.floor(s / 86400) });
  return new Date(t).toLocaleDateString(appLocale(), { month: "short", day: "numeric" });
}

// A file list sorts by when a job was worked on, started or named; by due date and by value is the Bids pipeline's.
const SORTS = {
  updated: [tx("Recently updated"), (a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || ""))],
  created: [tx("Newest first"), (a, b) => String(b.created_at || "").localeCompare(String(a.created_at || ""))],
  name: [tx("Name A–Z"), (a, b) => String(a.name || "").localeCompare(String(b.name || ""), undefined, { sensitivity: "base" })],
};

// A ⋯ overflow for the title block's rarer actions (one level, keyboard and outside-click closable).
function MoreMenu({ items }) {
  const [open, setOpen] = useState(false);
  const btn = useRef(null);
  const [pos, setPos] = useState(null);
  useEffect(() => {
    if (!open) return undefined;
    const r = btn.current?.getBoundingClientRect();
    if (r) setPos({ top: r.bottom + 6, right: Math.max(8, window.innerWidth - r.right) });
    const close = (e) => { if (e.type === "keydown" ? e.key === "Escape" : !e.target.closest?.(".pf-more-menu, .pf-more")) { setOpen(false); if (e.type === "keydown") btn.current?.focus(); } };
    document.addEventListener("mousedown", close); document.addEventListener("keydown", close);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", close); };
  }, [open]);
  return (
    <>
      <button ref={btn} type="button" className="ot-btn pf-more" aria-haspopup="menu" aria-expanded={open} aria-label={tx("More actions")} title={tx("More actions")} onClick={() => setOpen((v) => !v)}>
        <Icon name="more" size={16} />
      </button>
      {open && pos && createPortal(
        <div className="ot-menu pf-more-menu" role="menu" style={{ position: "fixed", top: pos.top, right: pos.right }}>
          {items.map((it) => (
            <button key={it.label} type="button" role="menuitem" className="ot-menu-item" title={it.title} {...(it.attr || {})}
              ref={(el) => { if (el && it === items[0]) el.focus(); }} onClick={() => { setOpen(false); it.onClick(); }}>
              <Icon name={it.icon} size={16} />{it.label}{it.hint && <span className="ot-menu-hint">{it.hint}</span>}
            </button>
          ))}
        </div>, document.body)}
    </>
  );
}

// Saved views: which files to show. Each is a filter, never a folder; archived jobs are the toggle at the end.
const VIEWS = [
  { id: "all", label: tx("All"), test: () => true },
  { id: "active", label: tx("Active"), test: (p) => !DONE.includes(p.status) },
  { id: "closed", label: tx("Sent or decided"), test: (p) => DONE.includes(p.status) },
];
// Old saved-view links open where that question is answered now: due dates, pricing, sent bids and results are the
// Bids pipeline's (?view=due, price, sent, won); in review is a bid still in progress.
const MOVED_VIEWS = { due: "/bids", price: "/bids?stage=working", sent: "/bids?stage=submitted", won: "/bids?stage=won", review: "/bids?stage=working" };

// A project's files in words: "1 plan set · 65 sheets", "3 files", "No files yet". Single-sheet PDFs are the sheets of
// one set uploaded sheet by sheet (e2e round 4: the sample read "2 plan sets · 2 sheets"): "1 plan set · 2 sheets".
function filesOf(p) {
  const files = p.source_files || [];
  if (!files.length) return { text: tx("No files yet"), muted: true };
  const plans = files.filter((f) => f.kind === "plan" || f.document_role === "drawing");
  const sheets = plans.reduce((n, f) => n + (Number(f.pages) || Number(f.sorted?.pages) || 0), 0);
  const other = files.length - plans.length;
  const sets = plans.length > 1 && plans.every((f) => (Number(f.pages) || Number(f.sorted?.pages) || 0) === 1) ? 1 : plans.length;
  const first = plans.length ? `${plural(sets, "plan set")}${sheets ? ` · ${plural(sheets, "sheet")}` : ""}` : plural(files.length, "file");
  return { text: first, note: plans.length && other ? tx("and {{plural}}", { plural: plural(other, "other file") }) : "" };
}

// First run: the empty-state pattern at page size — a plan drawing, a title and ONE action, "New project +" (founder
// 2026-11-25: nothing else on this screen), the same form
// the sidebar opens (name, GC, location, bid due, trades, the plans and the spec book). Plan files chosen here or dropped
// on the grid do not make a project by themselves (founder test 2026-11-25: the job had no name, GC or spec book and the
// Plan Indexer flow never showed): they open that form with the files already in its Plans box. A project without plans
// is the same form with its boxes left empty.
function FirstProject({ onFiles, first, onImport }) {
  const inputRef = useRef(null);
  const [over, setOver] = useState(false);
  return (
    <SetEmpty size="page" drawing="plan" sheet={tx("A-000 · First project")} data-over={over ? "" : undefined} data-first-project=""
      title={first ? tx("{{first}}, start your first project", { first }) : tx("Start your first project")}
      action={<Link to="/projects/start" className="ot-btn ot-btn-primary" data-tour="new-project">{tx("New project")}<Icon name="plus" size={16} /></Link>}
      onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); e.stopPropagation(); setOver(false); onFiles(e.dataTransfer.files); }}>
      <input ref={inputRef} type="file" accept="application/pdf,application/zip,.zip,.pdf,.dxf,.png,.jpg,.jpeg,.otk" multiple hidden onChange={(e) => { onFiles(e.target.files ? [...e.target.files] : []); e.target.value = ""; }} />
    </SetEmpty>
  );
}

export default function Dashboard() {
  const nav = useNavigate();
  const { user } = useAuth();
  const account = useAccount();
  const companyName = useCompanyName();
  const [params, setParams] = useSearchParams();
  const [projects, setProjects] = useState(null);
  const [err, setErr] = useState("");
  const [attempt, setAttempt] = useState(0);
  const archived = params.get("archived") === "1";
  const q = params.get("q") || "";
  const viewId = VIEWS.some((v) => v.id === params.get("view")) ? params.get("view") : "all";
  const sort = SORTS[params.get("sort")] ? params.get("sort") : (() => { try { const s = localStorage.getItem("ot.projects.sort"); return SORTS[s] ? s : "updated"; } catch { return "updated"; } })();
  const [pageDrag, setPageDrag] = useState(false);
  const dragDepth = useRef(0);
  const otkRef = useRef(null);
  const tableRef = useRef(null);
  const [importing, setImporting] = useState(false);
  const [importFiles, setImportFiles] = useState(null);   // a job archive dropped on the page, handed to the import dialog

  useEffect(() => {
    const v = params.get("view");
    if (MOVED_VIEWS[v]) nav(MOVED_VIEWS[v], { replace: true });
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  // URL state: replace (not push) so typing in search doesn't stack history; Back leaves the page in one step.
  const setParam = (k, v, dflt) => setParams((p) => { const n = new URLSearchParams(p); if (v === dflt || v === "" || v == null) n.delete(k); else n.set(k, v); return n; }, { replace: true });
  useEffect(() => { try { localStorage.setItem("ot.projects.sort", sort); } catch { /* private mode */ } }, [sort]);

  useEffect(() => {
    let timer, live = true;
    setProjects((p) => (p && archived === p.__archived ? p : null));
    const load = () => api.listProjects(archived).then((ps) => {
      if (!live) return;
      // Settings → My account can hide the tour's sample project from the list
      const list = tourHidden() ? ps.filter((p) => p.id !== SAMPLE_PROJECT_ID) : ps;
      list.__archived = archived;
      setProjects(list); setErr("");
      if (!archived && ps.some((p) => p.status === "generating")) timer = setTimeout(load, 5000);
    }).catch((e) => { if (live) { setErr(e.message); setProjects((p) => p || []); } });
    load();
    return () => { live = false; clearTimeout(timer); };
  }, [archived, attempt]);

  // Projects whose saved file is damaged and cannot be restored: shown as rows that say so, never hidden
  const [broken, setBroken] = useState([]);
  useEffect(() => {
    let live = true;
    api.unreadableProjects().then((r) => { if (live && Array.isArray(r)) setBroken(r); }).catch(() => {});
    return () => { live = false; };
  }, [attempt]);
  const all = useMemo(() => projects || [], [projects]);
  // with no active job, whether archived ones exist: then this is the Projects page with its Archived toggle, not the
  // first run (lib/projectsPage.js)
  const [hasArchived, setHasArchived] = useState(null);
  const noActive = !!projects && !archived && !projects.some((p) => !isSample(p));
  useEffect(() => {
    if (!noActive) return undefined;
    let live = true;
    api.listProjects(true).then((ps) => { if (live) setHasArchived(Array.isArray(ps) && ps.length > 0); }).catch(() => { if (live) setHasArchived(false); });
    return () => { live = false; };
  }, [noActive, attempt]);
  // the tab counts leave the fictional sample out, like the title block's figures (it is still listed, last, labelled)
  const views = useMemo(() => VIEWS.map((v) => ({ ...v, count: projects ? all.filter((p) => !isSample(p) && v.test(p)).length : null })), [all, projects]);
  const shown = useMemo(() => {
    const Q = q.trim().toLowerCase();
    const view = VIEWS.find((v) => v.id === viewId) || VIEWS[0];
    return all
      .filter(view.test)
      .filter((p) => projectMatches(p, Q))
      .sort(SORTS[sort]?.[1] || SORTS.updated[1])
      .sort((a, b) => isSample(a) - isSample(b));   // the fictional sample last (a stable sort keeps the rest in order)
  }, [all, q, viewId, sort]);

  // bounded (owner: pages must not grow without end): the first 20 rows, "Show more" opens the rest
  const [limit, setLimit] = useListLimit(20, `${viewId}|${q}|${sort}|${archived}`);
  // the figures count the company's own jobs: the fictional sample is listed (last, labelled) but never counted
  const real = all.filter((p) => !isSample(p));
  const open = real.filter((p) => !DONE.includes(p.status));
  // The very first time a person reaches Projects with no job of their own, they land on a blank canvas to drop plans
  // on (owner, 2026-12-09: "opening the app on sign in to the new project canvas where you just drag and drop your
  // plans"). Once on this computer: coming back to an empty list after that shows the page as it is.
  const firstLanding = projects && !err && !archived && !q && real.length === 0 && !params.get("view") && hasArchived === false;
  useEffect(() => {
    if (!firstLanding) return;
    try { if (localStorage.getItem("ot.firstCanvas")) return; localStorage.setItem("ot.firstCanvas", "1"); } catch { return; }   // no storage: never redirect
    nav("/projects/start", { replace: true });
  }, [firstLanding]);   // eslint-disable-line react-hooks/exhaustive-deps
  // One teal primary on this page (owner art direction): New project, in the title block. A row opens its job; the
  // bid's next action (price, send, record the result) is the Bids pipeline's.

  // Archive / restore straight from the list, with Undo: the project leaves the current view at once.
  // Its toast belongs to this list: leaving the page takes it away (retest G13: "X restored" followed you into another
  // project, its Undo still live there).
  const archiveToasts = useRef(new Set());
  useEffect(() => () => { for (const k of archiveToasts.current) clearToast(k); }, []);
  async function toggleArchive(e, p) {
    e.preventDefault(); e.stopPropagation();
    const to = !archived;
    const key = `archive-${p.id}`;
    archiveToasts.current.add(key);
    try {
      await api.archiveProject(p.id, to);
      if (to) setHasArchived(true);
      setProjects((ps) => Object.assign((ps || []).filter((x) => x.id !== p.id), { __archived: archived }));
      toast.info(to ? tx("{{name}} archived.", { name: p.name }) : tx("{{name}} restored to active.", { name: p.name }), { key, action: { label: tx("Undo"), onClick: async () => {
        try { await api.archiveProject(p.id, !to); setAttempt((n) => n + 1); } catch (e2) { toast.error(archiveError(e2, p), { key }); }
      } } });
    } catch (e2) {
      // deleted elsewhere (another tab, another person): it leaves the list, said in words, never a raw "project not found"
      if (e2?.status === 404) setProjects((ps) => Object.assign((ps || []).filter((x) => x.id !== p.id), { __archived: archived }));
      toast.error(archiveError(e2, p), { key });
    }
  }

  async function startWith(files) {
    // a project archive goes through the guided import (shown first; estimate, approvals, RFIs and revisions come with it)
    const list = [...(files || [])];
    const otk = list.find((f) => /\.otk$/i.test(f.name));
    if (otk) { setImportFiles([otk]); setImporting(true); return; }
    if (!list.length) return;
    // every file is sorted first (retest G2): price lists go to the Library's price drop, the rest that is not plans (a
    // .txt, a fake zip) is named, never dropped without a word, and a drop with no plans opens no new project
    const sorted = await sortProjectsDrop(list);
    const notice = dropNotice(sorted);
    if (sorted.prices.length) sendToPriceDrop(sorted.prices);
    if (!sorted.plans.length) {
      if (notice) toast(notice, { tone: sorted.others.length || sorted.badZips.length ? "warn" : "info", key: "drop", ms: 12000 });
      return;
    }
    if (notice) toast(notice, { tone: "info", key: "drop", ms: 12000 });
    // the same plan set dropped again (retest G3): offered the project that has it, or a copy
    const same = await findSameSet(sorted.plans, all).catch(() => null);
    if (same) { setSameSet({ project: same, plans: sorted.plans }); return; }
    stashPlanFiles(sorted.plans);
    nav("/projects/new");
  }
  const [sameSet, setSameSet] = useState(null);
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  const pageDnD = {
    onDragEnter: (e) => { if (!hasFiles(e)) return; dragDepth.current++; setPageDrag(true); },
    onDragLeave: () => { dragDepth.current = Math.max(0, dragDepth.current - 1); if (!dragDepth.current) setPageDrag(false); },
    onDragOver: (e) => { if (hasFiles(e)) e.preventDefault(); },
    onDrop: (e) => { if (!hasFiles(e)) return; e.preventDefault(); dragDepth.current = 0; setPageDrag(false); startWith([...e.dataTransfer.files]); },
  };

  // J/K or ↑/↓ move between rows (focus stays on each row's project link); Enter opens it.
  function onTableKey(e) {
    const keys = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 };
    if (!(e.key in keys)) return;
    const links = [...(tableRef.current?.querySelectorAll("a.pf-row-link") || [])];
    const i = links.indexOf(document.activeElement);
    if (i < 0) return;
    e.preventDefault();
    links[Math.max(0, Math.min(links.length - 1, i + keys[e.key]))]?.focus();
  }

  const first = greetingName(sidebarPerson(user, account).name);   // signed in to Kentucky AI: the account's name, as the sidebar shows
  const mode = projectsPageMode({ loaded: projects !== null, archivedView: archived, count: all.length, broken: broken.length, err, hasArchived });
  const brandNew = mode === "first";
  const loading = mode === "loading";
  // One summary (owner legibility rules): the saved views carry the counts; the title block carries what they don't.
  // Projects is every job — active, sent, won, archived — with its files and its activity; the bid pipeline (what is
  // due, sent and decided, the pipeline value and the win rate) is the Bids page's job, so it is not repeated here.
  const lastWorked = [...real].sort(SORTS.updated[1])[0] || null;
  const done = real.length - open.length;
  const fileCount = open.reduce((n, p) => n + (p.source_files || []).length, 0);
  const sheetCount = open.reduce((n, p) => n + (p.source_files || []).reduce((m, f) => m + (Number(f.pages) || 0), 0), 0);
  const cells = loading ? loadingCells(["Last worked on", "Jobs", "Files"]) : archived ? [
    { label: tx("Archived"), value: plural(all.length, "project"), lead: true, note: tx("restore any one from its row") },
  ] : [
    lastWorked
      ? { label: tx("Last worked on"), value: lastWorked.name, lead: true, note: tx("updated {{relTime}} · {{stageWord}}", { relTime: relTime(lastWorked.updated_at), stageWord: stageWord(lastWorked) }),
        href: projectPath(lastWorked.id), title: tx("Open this project where you left it") }
      : { label: tx("Last worked on"), value: tx("Nothing yet"), lead: true, tone: "muted" },
    { label: tx("Jobs"), value: `${plural(open.length, "active job")}`, note: done ? tx("{{done}} sent or decided", { done }) : tx("none sent yet") },
    { label: tx("Files"), value: fileCount ? plural(fileCount, "file") : tx("No files yet"), tone: fileCount ? undefined : "muted", note: sheetCount ? tx("{{plural}} in active jobs", { plural: plural(sheetCount, "sheet") }) : tx("in active jobs") },
  ];
  const actions = brandNew ? null : (<>
    <Link className="ot-btn ot-btn-primary" to="/projects/start" data-tour="new-project"><Icon name="plus" size={16} />{tx("New project")}</Link>
    <MoreMenu items={[{ label: tx("Import projects"), hint: tx(".otkx · .otk · folder"), icon: "upload", attr: { "data-open-import": "" },
      title: tx("OpenTakeoff work — a browser backup, project archive, takeoff export, company profile or Drive project folder — shown before anything is written"),
      onClick: () => { setImportFiles(null); setImporting(true); } },
      { label: tx("Import a job file"), hint: ".otk", icon: "upload", attr: { "data-open-archive": "" },
      title: tx("A job archive (.otk): shown first, then its plans, takeoff, estimate and project details become a new project here"), onClick: () => otkRef.current?.click() }]} />
  </>);

  return (
    <PageFrame className="pf" mainLabel={tx("Projects")} titleBlock={{ cells, actions, label: tx("Projects summary") }} {...pageDnD} style={{ position: "relative" }}>
      {pageDrag && !brandNew && (
        <div className="pf-drop-veil" aria-hidden="true">
          <div className="set-empty-in"><h2 className="set-empty-title">{tx("Drop to start a new project")}</h2><p className="set-empty-body">{tx("PDF plan sets or a planset .zip — or a job archive (.otk)")}</p></div>
        </div>
      )}
      <input ref={otkRef} type="file" accept=".otk" hidden onChange={(e) => { const f = e.target.files; startWith(f ? [...f] : []); e.target.value = ""; }} />

      {/* a price list dropped here goes to the Library's price drop (no project is made for it) */}
      <PriceDropHost projectId="" />
      {sameSet && <SameSetOffer project={sameSet.project} onClose={() => setSameSet(null)} onOpen={() => nav(projectPath(sameSet.project.id))}
        onCopy={() => { stashPlanFiles(sameSet.plans); setSameSet(null); nav("/projects/new"); }} />}
      {importing && <ImportProjectsDialog files={importFiles} onClose={() => { setImporting(false); setImportFiles(null); }} onImported={() => setAttempt((n) => n + 1)} />}
      {brandNew ? <FirstProject onFiles={startWith} first={first} onImport={() => setImporting(true)} /> : (
        <div className="pf-body" data-fill="">
          {/* No "Finish setting up" list here (owner, 2026-12-09): the Projects page is the projects. Company setup stays
              one click away in the sidebar (Finish setup) and in Settings. */}
          <div className="pf-bar pf-toolbar" data-tour="projects">
            <ViewTabs label={tx("Saved views")} views={views} value={viewId} onChange={(v) => setParam("view", v, "all")} />
            <span className="pf-spacer" />
            <label className="pf-search pf-search-sm">
              <Icon name="search" size={15} />
              <input className="ot-input" type="search" placeholder={tx("Search projects, GCs…")} aria-label={tx("Search projects")} value={q} onChange={(e) => setParam("q", e.target.value, "")} />
            </label>
            <select className="ot-input pf-select" aria-label={tx("Sort projects")} value={sort} onChange={(e) => setParam("sort", e.target.value, null)}>
              {Object.entries(SORTS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
            </select>
            <button type="button" className="ps-views ps-view pf-archived-toggle" aria-pressed={archived} onClick={() => setParam("archived", archived ? null : "1")}
              title={archived ? tx("Showing archived projects — show active") : tx("Show archived projects")}><Icon name="archive" size={16} />{archived ? tx("Archived") : <span className="set-sr">{tx("Archived")}</span>}</button>
          </div>

          {!archived && broken.length > 0 && (
            <ul className="pf-broken" role="alert" style={{ listStyle: "none", margin: "0 0 12px", padding: 0 }}>
              {broken.map((b) => (
                <li key={b.id} style={{ border: "1px solid var(--set-needs)", borderRadius: 8, padding: "10px 12px", marginBottom: 8 }}>
                  <b>{b.name}{" "}{tx("— can't be opened: project file damaged")}</b>
                  <div>
                    {tx("This project's saved file is damaged and there is no earlier save to restore. Nothing was changed or deleted; your plans are still in its folder. Put back a copy of project.json from a backup or export, or import the plans again as a new project.")}{" "}
                    <button type="button" className="btn" onClick={() => api.showProjectFile(b.id).then((r) => toast.info(r.folder)).catch((e) => toast.error(e.message))}>{tx("Show the file")}</button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {loading ? <LoadingTable rows={6} cols={[40, 16, 16, 14, 14]} label={tx("Loading projects")} />
            : err && !all.length ? <ErrorState title={tx("Your projects didn't load")} error={err} onRetry={() => setAttempt((n) => n + 1)} />
            : all.length === 0 && !archived ? <EmptyState icon="archive" title={tx("No active projects")} body={tx("Every project is archived. Start a new one, or restore one from the archived list.")} action={{ label: tx("Show archived projects"), onClick: () => setParam("archived", "1") }} />
            : all.length === 0 ? <EmptyState icon="archive" title={tx("No archived projects")} body={tx("Projects you archive from the list land here, and can be restored any time.")} action={{ label: tx("Show active projects"), onClick: () => setParam("archived", null) }} />
            : shown.length === 0 ? <EmptyState icon="search" title={tx("No projects match")} body={<>{tx("Nothing matches")}{" "}{q ? <>“{q}”</> : tx("this view")}.</>}
              action={{ label: tx("Clear filters"), onClick: () => setParams({}, { replace: true }) }} />
            : (
              // Projects' own columns (Bids has the due dates, values, the pipeline stage and the next bid action): the
              // job, how far its work has come, its files, when it was last worked on, and open / archive
              <div className="set-table-wrap pf-sheet pf-list pf-projects" style={{ "--set-table-min": "820px" }}>
                <table className="set-table" data-fixed="" ref={tableRef} onKeyDown={onTableKey} aria-label={archived ? tx("Archived projects") : tx("Projects")}>
                  <colgroup><col /><col data-hide-sm="" style={{ width: 168 }} /><col data-hide-sm="" style={{ width: 190 }} /><col style={{ width: 252 }} /></colgroup>
                  <thead><tr>
                    <th aria-sort={sort === "name" ? "ascending" : undefined}>{tx("Project")}</th>
                    <th data-hide-sm="">{tx("Progress")}</th>
                    <th data-hide-sm="">{tx("Files")}</th>
                    <th><span className="set-sr">{tx("Open or archive")}</span></th>
                  </tr></thead>
                  <tbody className="set-enter">
                    {shown.slice(0, limit).map((p) => {
                      const files = filesOf(p);
                      const strip = stageStrip(p);
                      const estimator = p.owner || (p.bid && p.bid.claimed_by);
                      const to = projectPath(p.id);   // a project opens on its canvas, as it was left
                      const sub = [p.gc || tx("No GC yet"), estimator && (/^visitor-/.test(estimator) ? tx("demo visitor {{id}}", { id: estimator.slice(8, 12) }) : estimator),
                        tradeNames(p).map((t) => tx(t)).join(", ")].filter(Boolean).join(" · ");
                      const plan = (p.source_files || []).find((f) => f.kind === "plan" && /\.pdf$/i.test(f.name)) || (p.source_files || []).find((f) => /\.pdf$/i.test(f.name));
                      const stamp = ["submitted", "won", "lost"].includes(p.status) ? <Stamp kind={p.status === "submitted" ? "sent" : p.status} size="sm">{p.status === "submitted" ? tx("Sent") : p.status === "won" ? tx("Won") : tx("Lost")}</Stamp> : null;
                      return (
                        <tr key={p.id} data-row="" onClick={(e) => { if (!e.target.closest("a,button")) nav(to); }}>
                          <td><span className="pf-bid">
                            <SheetThumb projectId={p.id} file={plan?.name} sha={plan?.sha256} title={plan?.name} />
                            <span className="pf-cell-main">
                              <b><InlineName value={p.name} label={tx("Rename project")} onSave={async (name) => { if (!(await checkProjectName(name, p.id, { list: api.listProjects, confirm: confirmDialog }))) throw new Error(keepEditingWords()); const r = await api.renameProject(p.id, name); setProjects((ps) => Object.assign((ps || []).map((x) => (x.id === p.id ? { ...x, name: r.name } : x)), { __archived: archived })); }}><Link className="pf-row-link pf-ellipsis" to={to} title={tx("{{name}} · updated {{relTime}}", { name: p.name, relTime: relTime(p.updated_at) })}>{p.name}</Link></InlineName>{isSample(p) && <span className="pf-sample">{tx("Sample")}</span>}</b>
                              <span title={sub}>
                                {sub}
                                {p.extraction_degraded?.length ? <span title={p.extraction_degraded.join("; ")} style={{ color: "var(--set-needs)" }}>{" "}{tx("· plan reading ran short")}</span> : null}
                              </span>
                            </span>
                          </span></td>
                          <td data-hide-sm=""><StageStrip marks={strip.marks} current={strip.current} end={stamp} /></td>
                          <td data-hide-sm=""><span className="pf-cell-main"><b className={files.muted ? "pf-muted" : undefined} style={{ fontWeight: 500 }}>{files.text}</b>{files.note && <span>{files.note}</span>}</span></td>
                          <td className="pf-next-cell">
                            <span className="pf-next-group">
                              <Link className="ot-btn ot-btn-sm pf-next" to={to} title={tx("Open the canvas")}><span className="pf-next-label">{tx("Canvas")}</span></Link>
                              <Link className="ot-btn ot-btn-sm ot-btn-primary pf-next" to={projectPath(p.id, "estimate")} title={tx("Open the estimate")}><span className="pf-next-label">{tx("Estimate")}</span></Link>
                              <button type="button" className="ot-icon-btn pf-row-act" onClick={(e) => toggleArchive(e, p)}
                                title={archived ? tx("Restore to active") : tx("Archive project")} aria-label={archived ? tx("Restore {{name}}", { name: p.name }) : tx("Archive {{name}}", { name: p.name })}>
                                <Icon name={archived ? "undo" : "archive"} size={16} />
                              </button>
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                <ListMore shown={Math.min(limit, shown.length)} total={shown.length} page={20} onLimit={setLimit} noun="projects" className="pf-listmore" />
                <div className="pf-table-foot">
                  <span>{SORTS[sort]?.[0] || tx("Recently updated")}</span>
                  <span className="pf-kbd-hint"><Tx k={"<0>J</0><1>K</1> move · <2/> open"} c={[<kbd />, <kbd />, <kbd>↵</kbd>]} /></span>
                </div>
              </div>
            )}
          {!loading && shown.length > 0 && shown.length < 10 && (
            <ListFill data-guide-room="">{archived ? tx("{{plural}} · restore any one from its row", { plural: plural(all.length, "archived project") }) : tx("{{plural}} · drop a plan set anywhere here to start another", { plural: plural(open.length, "open project") })}</ListFill>
          )}
        </div>
      )}
    </PageFrame>
  );
}
