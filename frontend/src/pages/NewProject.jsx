import { fileSizeLabel } from "../lib/displayFormat.js";
// New project: name the job, check its trades, drop the plan set (redesign v2: a setup sheet in the set's language —
// ruled, numbered sections on the left, "what happens next" on the right, the drop zone on the drafting grid). Files
// dropped on the projects page arrive here already attached (lib/pendingFiles.js). Opened from company setup's last
// sheet (?from=setup) or as a re-bid of a past job (?mode=rebid), it says so and keeps the same form.
import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router";
import { projectPath } from "../lib/projectNav.js";
import { nameFromFile } from "../lib/projectName.js";
import { api } from "../api.js";
import { confirmDialog } from "../lib/dialogs.js";
import { checkProjectName, keepEditingWords } from "../lib/projectNameDupes.js";
import { Icon } from "../brand/icons.jsx";
import { createProjectUpload, isCancelled, refusedWords, uploadLabel, uploadOutcome } from "../lib/projectUpload.mjs";
import Notice from "../components/Notice.jsx";
import { takePlanFiles, takeSpecFiles, takeProjectName, takeProjectSource, heldFiles, PLAN_FILE } from "../lib/pendingFiles.js";
import { newProjectRedirect } from "../lib/projectStart.js";
import { track, trackOnce } from "../lib/track.js";
import { batchProps } from "../lib/uploadEvents.js";
// a spec book (project manual) is a PDF, or a .zip of them; the server's spec reader takes nothing else
const SPEC_FILE = /\.(pdf|zip)$/i;
import { defaultActivePackageId } from '../lib/projectPackages.js';
import TradeChips from '../components/TradeChips.jsx';
import "./Setup/setup.css";
import { tx, isEnglish } from "../i18n/index.js";
import { useBilling } from "../lib/billing.js";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { freePagesWords, indexerRateWords } from "../lib/stacks.js";
import { Tx } from "../i18n/Tx.jsx";

const fmtSize = fileSizeLabel;   // an empty file says "0 KB", not "1 KB"
const fmtMB = (b) => (b / 1024 / 1024).toFixed(b < 10 * 1024 * 1024 ? 1 : 0);
// "Flooring", "Flooring and Paint": the suggested trades by the label the trade chips show
const tradeWords = (trades, choices) => {
  const names = trades.map((t) => (choices || []).find((c) => c.trade === t)?.label || t.charAt(0).toUpperCase() + t.slice(1));
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0] || "";
};

// A plain New project is the blank canvas (lib/projectStart.js newProjectRedirect); the form opens only for handed-over
// plans, a re-bid or the canvas's "Use the full form instead".
export default function NewProject() {
  const loc = useLocation();
  const to = newProjectRedirect(loc.search, heldFiles());
  if (to) return <Navigate to={to} replace />;
  return <NewProjectForm />;
}

function NewProjectForm() {
  const nav = useNavigate();
  // the Plan Indexer's prices from the platform's own (the billing answer: lib/stacks.js indexerRateWords), never written here
  const indexerRate = indexerRateWords(useBilling()?.indexer);
  // whether the company has the Plan Indexer, and the free pages the platform says are left (tester W20: the lead said
  // "Add the Plan Indexer" with it on, and nothing about the free pages)
  const billing = useBilling();
  const paid = usePaidFeatures();
  const indexerOn = !!(paid.loaded && paid.plan_indexer);
  const freePages = freePagesWords(billing);
  const [params] = useSearchParams();
  const rebid = params.get("mode") === "rebid";
  const fromSetup = params.get("from") === "setup";
  const fileRef = useRef(null), specRef = useRef(null);
  const nameRef = useRef(null);
  const uploadSession = useRef(null);
  if (!uploadSession.current) uploadSession.current = createProjectUpload(api);
  const [created, setCreated] = useState(null);
  const submitting = useRef(false);
  const sourceRef = useRef("");   // analytics: "practice_set" when the setup guide handed over its practice set
  const lastPct = useRef(null);   // how far the plans got when an upload stopped
  const [name, setName] = useState("");
  const [gc, setGc] = useState("");
  const [market, setMarket] = useState("");
  const [bidDate, setBidDate] = useState("");
  // Trades in this bid start from the company's "Trades you bid" (one Scope, 2026-10-21); the Scope tab edits them later.
  const [packages, setPackages] = useState([{ id: 'general', label: tx("General"), trade: 'general', suite_id: null }]);
  const [tradeChoices, setTradeChoices] = useState([]);
  const [tradeCatalog, setTradeCatalog] = useState([]);
  const [tradesLoaded, setTradesLoaded] = useState(false);
  const [companyTradesSet, setCompanyTradesSet] = useState(true);   // false: the company has not picked its trades yet
  const [suggested, setSuggested] = useState(null);   // {trades, projects}: what its recent jobs bid, offered checked
  // Late company defaults must not change the trades once the person has added or removed one (TradeChips onAdd /
  // onRemove). Typing the project name is not that: a form-wide onInputCapture once counted it, so a name typed before
  // the company's trades arrived left the new project with General only (integration journey 2026-11-20).
  const packageEdited = useRef(false);
  const [companyActiveId, setCompanyActiveId] = useState("");   // the company's primary trade's package
  useEffect(() => {
    api.tradePackages().then(r => {
      setTradeChoices(r.choices || []);
      setTradeCatalog(r.catalog || []);
      setCompanyTradesSet(r.company_trades_set !== false);
      if (r.suggested_trades?.length) setSuggested({ trades: r.suggested_trades, projects: r.suggested_from_projects || 0 });
      if (r.company_active_package_id) setCompanyActiveId(r.company_active_package_id);
      if (!packageEdited.current && r.company_packages?.length) setPackages(r.company_packages);
    }).catch(() => {}).finally(() => setTradesLoaded(true));
  }, []);
  const [plans, setPlans] = useState([]);   // the plan box → the plan indexer
  const [specs, setSpecs] = useState([]);   // the spec box → the spec indexer
  const files = [...plans, ...specs];       // one upload run, in that order
  const roleOf = (f) => (specs.includes(f) ? "specification" : "drawing");
  const [busy, setBusy] = useState(false);
  const [prog, setProg] = useState(null); // {pct,file,fileIndex,fileCount,...}
  const [err, setErr] = useState("");
  const [outcome, setOutcome] = useState(null);   // {kind: "cancelled"|"failed", error} once a run ended without opening the project
  const [skipped, setSkipped] = useState([]);
  const [nameErr, setNameErr] = useState("");   // the inline error under Project name (UX audit #78)

  // a dropped file goes to the box it was dropped on; a file already in either box is not added twice
  function addTo(kind, list) {
    if (busy) return;
    const all = Array.from(list || []);
    const test = kind === "spec" ? SPEC_FILE : PLAN_FILE;
    const ok = all.filter((f) => test.test(f.name));
    setSkipped(all.filter((f) => !test.test(f.name)).map((f) => ({ name: f.name, kind })));
    if (!ok.length) return;
    const seen = new Set(files.map((f) => `${f.name}:${f.size}`));
    const fresh = ok.filter((f) => !seen.has(`${f.name}:${f.size}`));
    (kind === "spec" ? setSpecs : setPlans)((cur) => [...cur, ...fresh]);
    if (kind === "plan") setName((n) => n || (ok.length === 1 ? nameFromFile(ok[0]) : ""));
  }
  const addFiles = (list) => addTo("plan", list);
  useEffect(() => { const pending = takePlanFiles(), specBook = takeSpecFiles(), named = takeProjectName(); sourceRef.current = takeProjectSource() || sourceRef.current; if (pending.length) addFiles(pending); if (named) setName(named); if (specBook.length) addTo("spec", specBook); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  async function submit(e) {
    e.preventDefault();
    if (submitting.current) return;
    if (outcome?.kind === "refused" && created) { nav(projectPath(created.id)); return; }   // they have read what was left out
    if (!name.trim()) { setNameErr(tx("Give the project a name.")); nameRef.current?.focus(); return; }
    submitting.current = true;
    // a name another project has is asked about before the project is made, never refused (P3)
    if (!created && !(await checkProjectName(name, null, { list: api.listProjects, confirm: confirmDialog, create: true }))) {
      submitting.current = false; setNameErr(keepEditingWords()); nameRef.current?.focus(); return;
    }
    setBusy(true); setErr(""); setOutcome(null); setProg(null);
    try {
      const work_packages = packages.map(({ id, label, trade, suite_id }) => ({ id, label, trade, suite_id: suite_id || null }));
      if (!work_packages.length) throw new Error(tx("Add at least one trade."));
      const proj = await uploadSession.current.run({ name, gc, market, bid_due_date: bidDate,
        work_packages, active_work_package_id: defaultActivePackageId(work_packages, companyActiveId) }, files, (p) => { lastPct.current = p?.pct ?? lastPct.current; setProg(p); },
        (p) => { setCreated(p); trackOnce(`np:${p?.id}`, "project_source_chosen", { source: sourceRef.current === "practice_set" ? "practice_set" : "blank", has_files: files.length > 0 }); },
        { roleOf, onBatch: (sums) => { if (sums.added) track("plans_uploaded", batchProps({ files: sums.added, pages: sums.pages_added })); } });
      const refused = uploadSession.current.refusedFiles();
      if (refused.length) { setBusy(false); setProg(null); setOutcome({ kind: "refused", words: refusedWords(refused) }); }   // read it before the project opens
      else nav(projectPath(proj.id));
    } catch (e2) {
      setBusy(false); setProg(null);
      // Before the project exists the error is about the form; after, it is about the upload of a project that is safe.
      if (!uploadSession.current.project) setErr(e2.message);
      else setOutcome(isCancelled(e2) ? { kind: "cancelled", pct: lastPct.current } : { kind: "failed", error: e2.message, pct: lastPct.current });
    } finally { submitting.current = false; }
  }
  const cancelUpload = () => uploadSession.current.cancel();

  const totalBytes = files.reduce((s, f) => s + f.size, 0);
  const locked = busy || !!created;
  const primary = busy ? (prog ? tx("Uploading {{pct}}%", { pct: prog.pct }) : tx("Creating…"))
    : created ? (outcome?.kind === "refused" ? tx("Open the project") : outcome?.kind === "failed" ? tx("Retry upload") : tx("Continue upload"))
    : files.length ? tx("Create project and upload") : tx("Create project");

  return (
    // A file dropped anywhere on the page (not only on a box) is a plan file: the drafting grid around the form is not a dead
    // area that drops (or, in a webview, opens) the file elsewhere. A drop on the spec box stays a spec book (it stops here).
    <div className="np-page set-grid"
      onDragOver={(e) => { if (!locked && Array.from(e.dataTransfer?.types || []).includes("Files")) e.preventDefault(); }}
      onDrop={(e) => { if (!e.dataTransfer?.files?.length) return; e.preventDefault(); if (!locked) addTo("plan", e.dataTransfer.files); }}>
      <header className="np-head">
        <p className="np-crumb"><Link to={fromSetup ? "/setup/first_bid" : "/"} className="ot-link">{fromSetup ? tx("Company setup") : tx("Projects")}</Link><span aria-hidden="true">/</span>{rebid ? tx("Re-bid") : tx("New")}</p>
        <h1 className="set-sheet-title">{rebid ? tx("Re-bid a past job") : tx("New project")}</h1>
        <p className="set-sheet-lead">{rebid
          ? tx("Upload the plans of a job you already bid. When it is priced, compare our total with the number you sent: the quickest way to trust your setup.")
          : tx("Name the job, check its trades, drop the plans and the spec book. Either can follow any time, addenda too.")}</p>
      </header>

      <form className="np-grid" onSubmit={submit} noValidate>
        <div className="np-main">
          <section aria-labelledby="np-details" className="np-section">
            <h2 className="set-h" id="np-details"><span className="set-h-n">01</span>{tx("Project")}</h2>
            <div className="setup-field">
              <label className="setup-label" htmlFor="np-name">{tx("Project name")}</label>
              <input id="np-name" ref={nameRef} className="ot-input setup-input-lg" disabled={locked} value={name} onChange={(e) => { setName(e.target.value); setNameErr(""); }}
                placeholder={rebid ? tx("The job's name, as you bid it") : tx("e.g. Harbor Clinic, level 2")} autoFocus aria-invalid={!!nameErr} aria-required="true"
                aria-describedby={nameErr ? "np-name-err" : undefined} />
              {nameErr && <p className="setup-error" id="np-name-err" role="alert">{nameErr}</p>}
            </div>
            <div className="np-row-3">
              <div className="setup-field">
                <label className="setup-label" htmlFor="np-gc"><Tx k={"General contractor<0>optional</0>"} c={[<span className="setup-opt" />]} /></label>
                <input id="np-gc" className="ot-input" disabled={locked} value={gc} onChange={(e) => setGc(e.target.value)} />
              </div>
              <div className="setup-field">
                <label className="setup-label" htmlFor="np-market"><Tx k={"Location<0>optional</0>"} c={[<span className="setup-opt" />]} /></label>
                <input id="np-market" className="ot-input" disabled={locked} value={market} onChange={(e) => setMarket(e.target.value)} />
              </div>
              <div className="setup-field" data-tour="np-bid-date">
                <label className="setup-label" htmlFor="np-date"><Tx k={"Bid due<0>optional</0>"} c={[<span className="setup-opt" />]} /></label>
                <input id="np-date" className="ot-input" type="date" disabled={locked} value={bidDate} onChange={(e) => setBidDate(e.target.value)} aria-describedby="np-date-help" />
                <p className="setup-help" id="np-date-help">{tx("Drives the due-soon flags and the calendar.")}</p>
              </div>
            </div>
          </section>

          <section aria-labelledby="np-trades" className="np-section">
            <h2 className="set-h" id="np-trades"><span className="set-h-n">02</span>{tx("Trades in this bid")}</h2>
            <p className="setup-help np-section-lead">{companyTradesSet ? tx("Your company's trades, plus General for anything else. Add or remove any for this job; the project's Scope changes them later.")
              : suggested ? <>{tradeWords(suggested.trades, tradeChoices)} {isEnglish() ? (suggested.trades.length === 1 ? "is" : "are") : ""} {" "}<Tx k={"checked because your recent jobs bid <0/>. Add or remove any for this job, or <1>pick your company's trades</1> to make this the default."} c={[suggested.trades.length === 1 ? "it" : "them", <Link to="/setup/trades" className="ot-link" />]} /></>
              : <><Tx k={"Your company has not picked its trades, so this job starts with General only. Add its trades here, or <0>pick your company's trades</0>"} c={[<Link to="/setup/trades" className="ot-link" />]} />.</>}
              {" "}{tx("Tile, carpet, resilient (LVT, VCT) and base are all under Flooring.")}</p>
            {!tradesLoaded ? <div className="np-chips-skeleton" aria-hidden="true">{[96, 120, 84].map((w) => <span key={w} className="skeleton" style={{ width: w }} />)}</div>
              : <TradeChips packages={packages} choices={tradeChoices} catalog={tradeCatalog} canEdit={!locked}
                onAdd={(p) => { packageEdited.current = true; setPackages(list => list.some(x => x.id === p.id || x.trade === p.trade) ? list : [...list, p]); }}
                onRemove={(pid) => { packageEdited.current = true; setPackages(list => list.filter(x => x.id !== pid)); }}
                removeNote={tx("It won't be part of this bid.")} />}
          </section>

          <section aria-labelledby="np-docs" className="np-section">
            <h2 className="set-h" id="np-docs"><span className="set-h-n">03</span>{tx("Plans and specifications")}</h2>
            <p className="setup-help np-section-lead">{tx("Uploading, opening and measuring on plans is free.")}{" "}{indexerOn ? (indexerRate ? tx("The Plan Indexer is on ({{rate}}): it reads every sheet, scanned ones too: sheet titles, every schedule, legends and the spec book, so the set is searchable and the Assistant can answer from it. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.", { rate: indexerRate })
              : tx("The Plan Indexer is on: it reads every sheet, scanned ones too: sheet titles, every schedule, legends and the spec book, so the set is searchable and the Assistant can answer from it. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature."))
              : indexerRate ? tx("Add the Plan Indexer ({{rate}}) and it reads every sheet, scanned ones too: sheet titles, every schedule, legends and the spec book, so the set is searchable and the Assistant can answer from it. Without it the app has only the text printed into each PDF, which is often missing or scrambled. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.", { rate: indexerRate }) : tx("Add the Plan Indexer and it reads every sheet, scanned ones too: sheet titles, every schedule, legends and the spec book, so the set is searchable and the Assistant can answer from it. Without it the app has only the text printed into each PDF, which is often missing or scrambled. The door suite (a box on each door, the review list and the door schedule match) is a paid Kentucky AI feature.")}{freePages ? ` ${freePages}` : ""}</p>
            <div className="np-drops">
              <DropBox kind="plan" title={tx("Plans")} empty={tx("Drop the plan set here")} sub={tx("PDF, DXF, PNG, JPG or a .zip")} accept="application/pdf,application/zip,image/png,image/jpeg,.zip,.pdf,.dxf,.png,.jpg,.jpeg"
                list={plans} busy={busy} inputRef={fileRef} onAdd={(l) => addTo("plan", l)} />
              <DropBox kind="spec" title={tx("Specifications")} empty={tx("Drop the spec book here")} sub={tx("the project manual · PDF or a .zip")} accept="application/pdf,application/zip,.zip,.pdf"
                list={specs} busy={busy} inputRef={specRef} onAdd={(l) => addTo("spec", l)} />
            </div>
            {skipped.length > 0 && (
              <Notice tone="warn" onClose={() => setSkipped([])}>
                {tx("Skipped")}{" "}{skipped.length === 1 ? <b>{skipped[0].name}</b> : tx("{{n}} files", { n: skipped.length })}: {skipped[0].kind === "spec"
                  ? tx("a spec book needs to be a PDF, or a .zip of PDFs.")
                  : tx("plans need to be PDF, DXF, PNG, JPG or a planset .zip (a DWG: export it as DXF or PDF first).")}
              </Notice>
            )}
            {files.length > 0 && (
              <table className="set-table np-files" aria-label={tx("Files to upload")} data-density="compact">
                <tbody>
                  {files.map((f) => (
                    <tr key={`${f.name}:${f.size}`}>
                      <td data-code="">{f.name.split(".").pop().toUpperCase()}</td>
                      <td data-wrap="" title={f.name}>{f.name}</td>
                      <td className="np-file-role">{specs.includes(f) ? tx("Spec book") : tx("Plans")}</td>
                      <td data-num="">{fmtSize(f.size)}</td>
                      <td className="np-file-x"><button type="button" className="ot-icon-btn" disabled={busy} onClick={() => { setPlans((fs) => fs.filter((x) => x !== f)); setSpecs((fs) => fs.filter((x) => x !== f)); }} aria-label={tx("Remove {{name}}", { name: f.name })}><Icon name="close" size={14} /></button></td>
                    </tr>
                  ))}
                  <tr className="np-files-total"><td /><td>{files.length}{" "}{tx("file")}{files.length === 1 ? "" : "s"}</td><td /><td data-num="">{fmtSize(totalBytes)}</td><td /></tr>
                </tbody>
              </table>
            )}

            {busy && files.length > 0 && (
              <div data-upload-progress className="np-progress">
                <div className="np-progress-row">
                  <span aria-live="polite">{uploadLabel(prog, files.length)}</span>
                  <span className="np-progress-pct">{prog ? `${prog.pct}%` : ""}
                    {created && <button type="button" className="ot-btn ot-btn-sm" onClick={cancelUpload}>{tx("Cancel upload")}</button>}</span>
                </div>
                <div className="ot-progress" role="progressbar" aria-label={tx("Upload progress")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={prog?.pct ?? 0}><span style={{ width: `${prog?.pct ?? 0}%` }} /></div>
                <p className="setup-help">
                  {prog ? tx("{{mB}} of {{mB2}} MB", { mB: fmtMB(prog.loaded), mB2: fmtMB(prog.total) }) : `${fmtMB(totalBytes)} MB`}
                  {created ? " " + tx("· “{{v1}}” is created; the files finish uploading here", { v1: created.name || name }) : ""}
                  {prog?.pct === 100 ? " " + tx("· finishing…") : ""}
                </p>
              </div>
            )}
          </section>

          {/* Only after the run ended without opening the project: Cancel ("stopped") or a real failure ("failed").
              While the upload runs, the progress row above says what is happening — never "Retry". */}
          {created && outcome?.kind === "refused" && !busy && (
            <Notice tone="warn"><b>“{created.name || name}{tx("” was created; some files were left out.")}</b> {outcome.words} <Link to={projectPath(created.id)}>{tx("Open the project")}</Link></Notice>
          )}
          {created && outcome && outcome.kind !== "refused" && !busy && (() => {
            const o = uploadOutcome({ kind: outcome.kind, name: created.name || name, error: outcome.error, pct: outcome.pct,
              done: uploadSession.current.completedCount(files), total: files.length });
            return <Notice tone={o.tone}><b>{o.title}.</b> {o.text} <Link to={projectPath(created.id)}>{tx("Open the project")}</Link></Notice>;
          })()}
          <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>

          {/* the one next step stays in view while the form scrolls (people hunted for it below a long form) */}
          <footer className="set-sheet-foot np-foot" data-sticky="">
            {!busy && !created && <span className="np-foot-hint" aria-live="polite">{!name.trim() ? tx("Name the project to create it. Plans can follow any time.")
              : files.length ? tx("{{n}} file{{v1}} ready to upload.", { n: files.length, v1: files.length === 1 ? "" : "s" }) : tx("No plans yet: you can add them on the project.")}</span>}
            <button type="button" className="ot-btn ot-btn-ghost" onClick={() => nav(fromSetup ? "/setup/first_bid" : "/")} disabled={busy}>{tx("Cancel")}</button>
            <button type="submit" className="ot-btn ot-btn-primary setup-next" data-guide="np-create" disabled={busy}>{primary}{!busy && <Icon name="arrowRight" size={15} />}</button>
          </footer>
        </div>

        {/* read-only notes: never looks like a stepper to click (dead clicks 2026-12) */}
        <aside className="set-sheet-preview np-aside" aria-label={tx("What happens next")} data-static="">
          <div className="set-sheet-preview-cap">{tx("What happens next")}</div>
          <div className="set-sheet-preview-body"><ol className="setup-steps-mini">
            <li data-on={!files.length ? "" : undefined}><Tx k={"<0>Upload.</0> The plans and specs land on the project; you can leave this page once it is created."} c={[<b />]} /></li>
            <li><Tx k={"<0>Sheets and specs are indexed.</0> With the Plan Indexer added, sheet numbers, titles and schedules, and the spec book's sections and requirements, are read for you. Without it, upload, measuring and estimating work the same by hand."} c={[<b />]} /></li>
            <li><Tx k={"<0>You choose when AI reads.</0> AI takeoffs arrive as suggestions you keep or dismiss."} c={[<b />]} /></li>
            <li><Tx k={"<0>Take off on the canvas.</0> Pick a condition from your library and measure; the estimate prices it."} c={[<b />]} /></li>
          </ol></div>
        </aside>
      </form>
    </div>
  );
}

// One drop box: its own files, its own picker. `kind` names the reader the files go to (plan → sheet index, spec → spec index).
function DropBox({ kind, title, empty, sub, accept, list, busy, inputRef, onAdd }) {
  const [over, setOver] = useState(false);
  return (
    <div className={`np-drop ${over ? "is-over" : ""}`} data-kind={kind} data-guide={`np-${kind}s`} data-has-files={list.length ? "" : undefined} role="button" tabIndex={0}
      aria-label={`${kind === "spec" ? tx("Add the spec book") : tx("Add plan files")}${list.length ? tx(", {{length}} added", { length: list.length }) : ""}`} aria-disabled={busy || undefined}
      onClick={() => !busy && inputRef.current?.click()}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); inputRef.current?.click(); } }}
      onDragOver={(e) => { e.preventDefault(); e.stopPropagation(); if (!busy) setOver(true); }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); e.stopPropagation(); setOver(false); if (!busy) onAdd(e.dataTransfer.files); }}>
      <span className="np-drop-kind">{title}</span>
      <Icon name={kind === "spec" ? "spec" : "upload"} size={list.length ? 18 : 24} />
      <span className="np-drop-title">{list.length ? tx("{{length}} file{{v1}} · add more", { length: list.length, v1: list.length === 1 ? "" : "s" }) : empty}</span>
      {/* the whole box is the button; this is its visible face (a span: no button inside a button) */}
      <span className="ot-btn ot-btn-sm np-drop-pick" aria-hidden="true">{list.length ? tx("Add files") : tx("Choose files")}</span>
      <span className="np-drop-sub">{sub}</span>
      <input ref={inputRef} type="file" accept={accept} multiple hidden disabled={busy} onChange={(e) => { onAdd(e.target.files); e.target.value = ""; }} />
    </div>
  );
}
