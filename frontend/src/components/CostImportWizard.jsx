// The price-list import wizard (docs/ui-rewrite/redesign-v2.md §3.3; audit S1 "the importer fails on ordinary vendor
// headers and then accepts suspect rows"). Five steps, nothing saved until Commit:
//   01 Source   the file; worksheet and header row detected (a title or notes above the headers is fine)
//   02 Columns  every column pre-mapped (ordinary vendor headers, or the supplier's saved mapping) beside sample values
//   03 Check    grouped issues fixed in place — duplicate codes, rows with no code / unit, a waste of 0.1, prices that
//               look like totals, $0 / $1 / TBD placeholders, labor priced per GAL, blank prices. Each group needs a
//               choice; none commits silently (the server refuses too)
//   04 Dry run  New / Update / Unchanged / Conflict and every change, then Commit as a named batch
//   05 Done     roll back in one click; "Make conditions from these items"; the items that still need a price
//
// Reusable: the Library opens it as a dialog; onboarding (R1, the cover sheet's G-004 Import) embeds it inline.
//
//   <CostImportWizard
//     kind="items"                 costbook kind (items, labor_classes, crews, productivity, equipment, cost_codes, taxes)
//     book={book}                  the loaded costbook (optional — fetched when absent)
//     embedded                     render inline (inside a setup sheet) instead of as a dialog
//     currency="USD"               money format for the dry run
//     onCommitted={(result) => …}  after a commit: { preview_id, batch_name, added, changed, revision, book }
//     onBookChange={(book) => …}   the costbook after the commit or a roll-back (the Library's shared copy)
//     onConditionsMade={(r) => …}  after "Make conditions from these items" saved them (MakeConditionsDialog result)
//     onShowNeedsPrice={() => …}   "Review N items that need a price" (the Library opens its Needs price view)
//     onClose={() => …}            Cancel / Done / ×   (dialog mode; embedded hosts may omit it)
//     onFooter={(foot) => …}       embedded hosts that own the page's ONE footer (the setup Import sheet, e2e P1-2): the
//                                  wizard renders no footer of its own and reports { step, back, note, primary } instead,
//                                  so the page shows one Back and one teal primary that changes with the step. Its step
//                                  tabs drop their numbers (the page's sheet index is the one numbered list) and Done
//                                  leaves "Make conditions" to the host.
//     file={File}                  start from a file already chosen (drag-and-drop onto the host)
//     projectId="…"                the project the Library was opened from: after making conditions, "Add them on
//                                  <project>" opens its takeoff; otherwise the recent open projects are offered
//   />
import { lazy, Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { safeWebHref } from "../lib/safeHref.js";
import { formatMoney } from "../lib/displayFormat.js";
import { dryRunPrice, itemCounts, itemsAndPrices, importKindFor } from "../lib/importCounts.js";
import { confirmDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import StatusMark from "./set/StatusMark.jsx";
import MakeConditionsDialog, { madeMessage } from "./MakeConditionsDialog.jsx";
import LibraryAssistant from "./LibraryAssistant.jsx";
import "./CostImportWizard.css";
import { batchNameText } from "../lib/storedWords.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
const CostbookGrid = lazy(() => import("./CostbookGrid.jsx"));

export const STEPS = [["source", "Source"], ["columns", "Columns"], ["check", "Check"], ["dryrun", "Dry run"], ["done", "Done"]];
const ORDER = STEPS.map(([id]) => id);

// What each library field is called here (never the engine's field names).
export const FIELD_LABELS = {
  id: tx("Library ID (a re-import)"), name: tx("Name / description"), code: tx("Code / SKU"), unit: tx("Unit"), unit_cost: tx("Unit price (one price)"),
  material_cost: tx("Material price"), labor_cost: tx("Labor price"), hours_per_unit: tx("Labor hours per unit"), suggested_waste: tx("Waste %"),
  vendor: tx("Supplier"), cost_code: tx("Cost code"), category: tx("Cost type"), coverage: tx("Coverage per purchase unit"), taxable: tx("Taxable"),
  aliases: tx("Also known as"), base_wage: tx("Base wage / hour"), burden_pct: tx("Burden %"), fringe: tx("Fringe / hour"),
  overtime_multiplier: tx("Overtime multiplier"), rate: tx("Rate"), period: tx("Rate period"), hours_per_period: tx("Hours per period"),
  labor_label: tx("Labor line"), crew_id: tx("Crew"), units_per_hour: tx("Units per crew-hour"), parent_id: tx("Parent code"), trade: tx("Trade"),
  rate_pct: tx("Tax rate %"), categories: tx("Taxed cost types"), basis: tx("Taxed on"), members: tx("Crew members"), equipment: tx("Crew equipment"),
  labor_class_id: tx("Labor class"), count: tx("Count"), equipment_id: tx("Equipment"), equipment_count: tx("Equipment count"),
};
const KIND_WORDS = { items: "price list", labor_classes: "labor rates", crews: "crews", productivity: "productivity rates", equipment: "equipment rates", cost_codes: "cost codes", taxes: "tax rates" };
const UNITS = ["sf", "lf", "ea", "sy", "sq", "cy", "gal", "box", "roll", "bag", "sheet", "hr", "ls"];
const label = (f) => FIELD_LABELS[f] || f.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
const today = () => new Date().toLocaleDateString(appLocale(), { month: "short", day: "numeric", year: "numeric" });

/** The most common supplier value in the file (to name a saved mapping). */
function supplierGuess(preview, mapping) {
  const column = mapping?.vendor;
  const values = column ? preview?.samples?.[column] || [] : [];
  return values[0] || "";
}

export default function CostImportWizard({ kind: askedKind = "items", book: bookProp, embedded = false, currency = "USD", file: initialFile,
  onCommitted, onBookChange, onConditionsMade, onShowNeedsPrice, onClose, onFooter, projectId = "" }) {
  const uid = useId();
  // a labor unit-price sheet opened in the Labor import is read as the price list reads it (importKindFor)
  const [kind, setKind] = useState(askedKind);
  const readAsUnits = kind !== askedKind;
  const [book, setBook] = useState(bookProp || null);
  useEffect(() => { if (bookProp) setBook(bookProp); else api.costbook().then(setBook).catch(() => {}); }, [bookProp]);
  const [step, setStep] = useState("source");
  const [file, setFile] = useState(null);
  const [source, setSource] = useState({ sheets: [], sheet: "", header_row: 1, detected: null });
  const [first, setFirst] = useState(null);          // the unmapped read: headers, samples, suggested mapping
  const [mapping, setMapping] = useState({});
  const [resolutions, setResolutions] = useState(kind === "items" ? { blank_price: { action: "keep" } } : {});
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(""), [error, setError] = useState("");
  const [batchName, setBatchName] = useState(""), [remember, setRemember] = useState(false), [supplier, setSupplier] = useState("");
  const [result, setResult] = useState(null), [rolledBack, setRolledBack] = useState(false);
  const [making, setMaking] = useState(false), [made, setMade] = useState(null);
  const [assist, setAssist] = useState(false), [grid, setGrid] = useState(false);
  const [diffFilter, setDiffFilter] = useState("all");
  // "Look up manufacturer coverage" on a container row with none (Check step): the backend's search over
  // manufacturer sites (backend/coverage_lookup.py); a picked candidate corrects the staged row with its coverage and
  // source, and is re-applied whenever the rows are staged again. Nothing reaches the library until Commit.
  const [lookups, setLookups] = useState({});
  const [coverageFills, setCoverageFills] = useState({});
  const ticket = useRef(0);
  const bodyRef = useRef(null), dialogRef = useRef(null), fileRef = useRef(null);
  const at = ORDER.indexOf(step);
  const money = (v) => formatMoney(v, currency);
  const importFields = useMemo(() => (book?.import_fields?.[kind] || book?.fields?.[kind] || []), [book, kind]);

  useEffect(() => {
    bodyRef.current?.scrollTo?.({ top: 0 });
    // embedded in a page with a sticky bar (setup): a step that starts above the fold brings the wizard's top into view,
    // so the text above it no longer peeks out from under the bar (e2e4 #09); scroll-margin-top keeps the bar clear
    const sec = embedded ? bodyRef.current?.closest(".ciw") : null;
    if (sec && sec.getBoundingClientRect().top < 80) sec.scrollIntoView({ block: "start" });
  }, [step]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!embedded) dialogRef.current?.focus(); }, [embedded]);

  const run = useCallback(async (label, fn) => {
    const mine = ++ticket.current;
    setBusy(label); setError("");
    try { const value = await fn(); return mine === ticket.current ? value : undefined; }
    catch (e) { if (mine === ticket.current) setError(e.message); return undefined; }
    finally { if (mine === ticket.current) setBusy(""); }
  }, []);

  async function choose(next) {
    if (!next) return;
    setFile(next); setFirst(null); setPreview(null); setResult(null);
    const options = await run(tx("Reading the file…"), async () => {
      if (/\.json$/i.test(next.name)) return { sheets: [], sheet: "", header_row: 1 };
      return api.costbookImportOptions(next, undefined, kind);
    });
    if (!options) return;
    const src = { sheets: options.sheets || [], sheet: options.sheet || "", header_row: options.header_row || 1, detected: options.header_row || 1 };
    setSource(src);
    await readHeaders(next, src);
  }
  useEffect(() => { if (initialFile) choose(initialFile); }, [initialFile]);   // eslint-disable-line react-hooks/exhaustive-deps
  // another worksheet has its own title rows: detect ITS header row (the previous sheet's row read the wrong line)
  async function pickSheet(sheet) {
    setSource((s) => ({ ...s, sheet }));
    const options = await run(tx("Reading the worksheet…"), () => api.costbookImportOptions(file, sheet));
    if (!options) return;
    setSource((s) => ({ ...s, sheet, header_row: options.header_row || 1, detected: options.header_row || 1 }));
  }

  async function readHeaders(f = file, src = source) {
    let p = await run(tx("Reading the columns…"), () => api.costbookPreview(askedKind, f, undefined, src));
    if (!p) return;
    const as = importKindFor(askedKind, p.headers);
    setKind(as);
    if (as !== askedKind) {
      setResolutions((r) => ({ blank_price: { action: "keep" }, ...r }));
      p = await run(tx("Reading the labor unit prices…"), () => api.costbookPreview(as, f, undefined, src));
      if (!p) return;
    }
    setFirst(p);
    setMapping(p.suggested_mapping || p.mapping || {});
    setStep("columns");
    if (p.vendor) setSupplier(p.vendor);
    setBatchName(`${p.filename.replace(/\.[^.]+$/, "")} · ${today()}`);
  }

  async function stage(nextMapping = mapping, nextResolutions = resolutions, goTo) {
    const p = await run(goTo ? tx("Checking every row…") : tx("Updating…"), async () => {
      let staged = await api.costbookPreview(kind, file, nextMapping, { ...source, resolutions: nextResolutions });
      for (const [id, fields] of Object.entries(coverageFills)) {
        if (!(staged.diff || []).some((c) => c.after?.id === id)) continue;
        staged = await api.costbookCorrectPreview(staged.preview_id, id, fields).catch(() => staged);
      }
      return staged;
    });
    if (!p) return;
    setPreview(p);
    if (goTo === "auto") setStep(p.issues?.length || p.row_errors?.length ? "check" : "dryrun");
    if (!supplier) setSupplier(supplierGuess(first, nextMapping));
  }

  const setChoice = (key, action, value) => {
    const next = { ...resolutions, [key]: value ? { action, value } : { action } };
    setResolutions(next);
    stage(mapping, next);
  };
  const clearRowChoice = (key) => {
    const next = { ...resolutions }; delete next[key];
    setResolutions(next); stage(mapping, next);
  };

  async function lookupCoverage(r) {
    setLookups((l) => ({ ...l, [r.id]: { busy: true } }));
    try {
      const result = await api.coverageLookup({ manufacturer: r.note || "", product: r.name, sales_unit: String(r.value || "") });
      setLookups((l) => ({ ...l, [r.id]: { result } }));
    } catch (e) { setLookups((l) => ({ ...l, [r.id]: { error: e.message } })); }
  }
  async function applyCoverage(r, c, result) {
    const fields = { coverage: c.coverage, coverage_source: { coverage: c.coverage, measure: c.coverage_unit, source_url: c.url,
      quote: c.quote, retrieved_at: c.retrieved_at, manufacturer: result.manufacturer, product: result.product, per_unit: c.per_unit,
      per: c.per, title: c.title, conditions: c.assumes, ...(c.range ? { range: c.range } : {}) } };
    const p = await run(tx("Using the manufacturer's coverage…"), () => api.costbookCorrectPreview(preview.preview_id, r.id, fields));
    if (!p) return;
    setPreview(p);
    setCoverageFills((f) => ({ ...f, [r.id]: fields }));
    toast.success(tx("{{name}}: {{coverage}} {{coverage_unit}} per {{per_unit}}, cited", { name: r.name, coverage: c.coverage, coverage_unit: c.coverage_unit, per_unit: c.per_unit }));
  }

  async function commit() {
    const r = await run(tx("Committing…"), () => api.costbookCommit(preview.preview_id, { name: batchName, ...(remember && supplier.trim() ? { remember_mapping: supplier.trim() } : {}) }));
    if (!r) return;
    const next = await api.costbook().catch(() => null);
    if (next) { setBook(next); onBookChange?.(next); }
    setResult({ ...r, book: next });
    setStep("done");
    onCommitted?.({ ...r, preview_id: preview.preview_id, book: next });
  }
  async function rollback() {
    if (!(await confirmDialog({ title: tx("Roll back “{{batch_name}}”?", { batch_name: batchNameText(result.batch_name) }), confirmLabel: tx("Roll back"), tone: "danger",
      body: tx("The {{plural}} it added are removed and the {{plural2}} it changed get their earlier values back. Anything edited since is left alone (the roll back is refused).", { plural: plural(result.added, "entry", "entries"), plural2: plural(result.changed, "entry", "entries") }) }))) return;
    const r = await run(tx("Rolling back…"), () => api.costbookRollback(result.preview_id));
    if (!r) return;
    setRolledBack(true);
    const next = await api.costbook().catch(() => null);
    if (next) { setBook(next); onBookChange?.(next); }
    toast.success(tx("Rolled back: {{removed}} removed, {{restored}} restored", { removed: r.removed, restored: r.restored }));
  }
  async function close() {
    if (step !== "source" && step !== "done" && !result && !(await confirmDialog({ title: tx("Leave this import?"), body: tx("Nothing was saved to your library."), confirmLabel: tx("Leave"), cancelLabel: tx("Keep importing") }))) return;
    onClose?.();
  }

  // what may come next
  const nameMapped = !!mapping.name;
  const splitAndSingle = (mapping.material_cost || mapping.labor_cost) && mapping.unit_cost;
  const openIssues = (preview?.issues || []).filter((g) => !g.resolved);
  const rowErrors = preview?.row_errors || [];
  const canCheckNext = preview && !openIssues.length && !rowErrors.length && !busy;
  const statusOf = (id) => {
    const i = ORDER.indexOf(id);
    if (id === "check" && preview && (openIssues.length || rowErrors.length)) return i <= at ? "needs" : "needs";
    return i < at || (id === "done" && result) ? "done" : i === at ? "progress" : "none";
  };
  const reachable = (id) => {
    if (result) return id === "done";
    if (id === "source") return true;
    if (id === "columns") return !!first;
    if (id === "check") return !!preview;
    if (id === "dryrun") return !!preview && !openIssues.length && !rowErrors.length;
    return false;
  };

  const batch = useMemo(() => (preview?.diff ? itemCounts(preview.diff) : null), [preview]);
  // the footer as data: the dialog renders it, an embedded host (onFooter) renders it as the page's one footer
  const foot = (() => {
    if (step === "source") return { note: onFooter ? "" : tx("Nothing is saved until you commit."),
      primary: file ? { label: busy || tx("Read the columns"), disabled: !!busy, onClick: () => readHeaders() }
        : { label: busy || tx("Choose a file"), disabled: !!busy, onClick: () => fileRef.current?.click() } };
    if (step === "columns") return { back: () => setStep("source"),
      note: !nameMapped ? tx("Choose the column that names each item.") : splitAndSingle ? tx("Map material and labor prices, or one unit price — not both.") : tx("{{length}} columns mapped", { length: Object.keys(mapping).length }),
      primary: { label: busy || tx("Check the rows"), disabled: !nameMapped || splitAndSingle || !!busy, onClick: () => stage(mapping, resolutions, "auto") } };
    if (step === "check") return { back: () => setStep("columns"),
      note: rowErrors.length ? tx("{{plural}} must be fixed in the file", { plural: plural(rowErrors.length, "row") }) : openIssues.length ? tx("{{plural}} still need{{v1}} a choice", { plural: plural(openIssues.length, "group"), v1: openIssues.length === 1 ? "s" : "" }) : busy || tx("Every flagged row has a choice"),
      primary: { label: tx("See the dry run"), disabled: !canCheckNext, onClick: () => setStep("dryrun") } };
    if (step === "dryrun") return { back: () => setStep(preview?.issues?.length ? "check" : "columns"),
      note: busy || (!((preview?.added || 0) + (preview?.changed || 0)) ? tx("Nothing to commit: every row already matches your library") : kind === "items" && batch
        ? tx("Commits {{itemsAndPrices}} as one batch you can roll back", { itemsAndPrices: itemsAndPrices(batch.added + batch.changed, (preview?.added || 0) + (preview?.changed || 0)) })
        : tx("Commits {{plural}} as one batch you can roll back", { plural: plural((preview?.added || 0) + (preview?.changed || 0), "change") })),
      primary: { label: tx("Commit import"), disabled: !canCheckNext || !((preview?.added || 0) + (preview?.changed || 0)), onClick: commit } };
    return { note: rolledBack ? tx("Rolled back.") : tx("Saved to your library."),
      primary: onClose ? { label: tx("Done"), quiet: kind === "items" && !rolledBack, onClick: onClose } : null };
  })();
  const footNow = useRef(foot);
  footNow.current = foot;
  const footKey = JSON.stringify([step, !!foot.back, foot.note, foot.primary?.label, !!foot.primary?.disabled, !!busy, !!result, rolledBack]);
  useEffect(() => {
    if (!onFooter) return;
    onFooter({ step, busy: !!busy, note: foot.note, back: foot.back ? () => footNow.current.back?.() : null,
      primary: foot.primary ? { label: foot.primary.label, disabled: !!foot.primary.disabled, onClick: () => footNow.current.primary?.onClick() } : null });
  }, [footKey]);   // eslint-disable-line react-hooks/exhaustive-deps
  const footer = <>
    {foot.back && <button type="button" className="ot-btn" onClick={foot.back} disabled={!!busy}>{tx("Back")}</button>}
    <span className="ciw-foot-note">{foot.note}</span>
    {foot.primary && <button type="button" className={`ot-btn ${foot.primary.quiet ? "" : "ot-btn-primary"}`} disabled={foot.primary.disabled} onClick={foot.primary.onClick}>{foot.primary.label}</button>}
  </>;

  const body = (
    <>
      <ol className="ciw-steps" aria-label={tx("Import steps")}>
        {STEPS.map(([id, name], i) => (
          <li key={id}>
            <button type="button" className="ciw-step" aria-current={step === id ? "step" : undefined} disabled={!reachable(id) || !!busy}
              onClick={() => setStep(id)}>
              {!onFooter && <span className="ciw-step-n" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>}
              <span>{name}</span>
              <StatusMark status={statusOf(id)} size="sm" decorative />
            </button>
          </li>
        ))}
      </ol>
      <div className="ciw-body" ref={bodyRef} aria-busy={!!busy}>
        {error && <p className="ciw-error" role="alert">{error}</p>}
        {step === "source" && <SourceStep kind={kind} file={file} source={source} setSource={setSource} busy={busy}
          fileRef={fileRef} onFile={choose} onSheet={pickSheet} formats={book?.import_formats} />}
        {step === "columns" && first && <ColumnsStep first={first} mapping={mapping} setMapping={setMapping} fields={importFields}
          kind={kind} readAsUnits={readAsUnits} assist={assist} setAssist={setAssist} busy={busy} />}
        {step === "check" && preview && <CheckStep preview={preview} resolutions={resolutions} setChoice={setChoice} clearRowChoice={clearRowChoice}
          lookups={lookups} onLookup={lookupCoverage} onUseCoverage={applyCoverage} filled={coverageFills}
          busy={busy} money={money} onSource={() => setStep("source")} />}
        {step === "dryrun" && preview && <DryRun preview={preview} batch={batch} kind={kind} money={money} filter={diffFilter} setFilter={setDiffFilter}
          batchName={batchName} setBatchName={setBatchName} remember={remember} setRemember={setRemember} supplier={supplier}
          setSupplier={setSupplier} canGrid={!!book?.grid_enabled} onGrid={() => setGrid(true)} uid={uid} />}
        {step === "done" && result && <DoneStep kind={kind} result={result} batch={batch} rolledBack={rolledBack} made={made} book={result.book || book}
          onRollback={rollback} onMake={onFooter ? null : () => setMaking(true)} onShowNeedsPrice={onShowNeedsPrice} busy={busy} projectId={projectId} />}
      </div>
      {!onFooter && <footer className="ciw-foot">{footer}</footer>}
      {making && <MakeConditionsDialog previewId={preview?.preview_id} onClose={() => setMaking(false)}
        onDone={(r) => { setMaking(false); setMade(r); onConditionsMade?.(r); }} />}
      {grid && book && <Suspense fallback={null}><CostbookGrid book={book} kind={kind} label={label} sourcePreview={preview}
        onReload={(next) => { setBook(next); onBookChange?.(next); }} onClose={() => setGrid(false)}
        onSaved={(next) => { setGrid(false); setBook(next); onBookChange?.(next); setResult({ preview_id: preview.preview_id, batch_name: "Reviewed table edits", added: preview.added, changed: preview.changed, book: next }); setStep("done"); onCommitted?.({ preview_id: preview.preview_id, book: next }); }} /></Suspense>}
    </>
  );

  if (embedded) return <section className="ciw ciw-embedded" aria-label={tx("Import {{v1}}", { v1: KIND_WORDS[kind] || kind })}>{body}</section>;
  return (
    <div className="ciw-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) close(); }}>
      <div ref={dialogRef} className="ciw ciw-dialog" role="dialog" aria-modal="true" aria-labelledby={`${uid}-title`} tabIndex={-1}
        onKeyDown={(e) => { if (e.key === "Escape" && !busy && !making && !grid) { e.stopPropagation(); close(); } }}>
        <header className="ciw-head">
          <div>
            <div className="set-label">{tx("Library · import")}</div>
            <h2 id={`${uid}-title`}>{tx("Import your")}{" "}{KIND_WORDS[kind] || kind}</h2>
          </div>
          {file && <span className="ciw-file" title={file.name}>{file.name}{source.sheet ? ` · ${source.sheet}` : ""}</span>}
          <button type="button" className="set-insp-close" aria-label={tx("Close import")} onClick={close} disabled={!!busy}>×</button>
        </header>
        {body}
      </div>
    </div>
  );
}

const plural = (n, one, many = `${one}s`) => `${Number(n || 0).toLocaleString(appLocale())} ${tx(Number(n) === 1 ? one : many)}`;

// ── 01 source ────────────────────────────────────────────────────────────────────────────────────────────────────────
function SourceStep({ kind, file, source, setSource, busy, fileRef, onFile, onSheet, formats }) {
  const [over, setOver] = useState(false);
  const [pasting, setPasting] = useState(false), [pasted, setPasted] = useState("");
  const accept = (formats || [".csv", ".tsv", ".txt", ".json", ".xlsx"]).join(",");
  const documents = (formats || []).includes(".pdf");
  // a quote pasted from an email or a web page: read line by line on the server like any other file
  const usePasted = () => { onFile(new File([pasted], "Pasted price list.txt", { type: "text/plain" })); setPasting(false); };
  return (
    <div className="ciw-source">
      <div className={`ciw-drop set-grid ${over ? "is-over" : ""}`} data-framed=""
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); onFile(e.dataTransfer.files?.[0]); }}
        onClick={(e) => { if (!file && !busy && e.target === e.currentTarget || (!file && !busy && e.target.tagName === "P")) fileRef.current?.click(); }} data-pick={file ? undefined : ""}>
        <p className="ciw-drop-title">{file ? file.name : tx("Drop your {{v1}} here", { v1: KIND_WORDS[kind] || "file" })}</p>
        <p className="ciw-drop-sub">{file ? "" : tx("Or click here to choose one.") + " "}{documents
          ? tx("Excel (.xlsx, .xls), CSV, a PDF price list, or a photo or scan of a quote, up to 10 MB and 20,000 rows.")
          : tx("Excel (.xlsx), CSV, TSV or JSON, up to 10 MB and 20,000 rows.")}{" "}{tx("Your supplier's own export is fine — a title or notes above the column names is detected.")}</p>
        {/* the ONE "Choose a file" is the footer's primary (e2e: "Browse files" here duplicated it); a chosen file
            can be swapped from here */}
        {file && <button type="button" className="ot-btn" disabled={!!busy} onClick={() => fileRef.current?.click()}>{tx("Choose another file")}</button>}
        <input ref={fileRef} type="file" hidden accept={accept} aria-label={tx("Price list file")} onChange={(e) => { onFile(e.target.files?.[0]); e.target.value = ""; }} />
      </div>
      {!file && !pasting && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost ciw-paste-open" disabled={!!busy} onClick={() => setPasting(true)}>{tx("Paste a price list instead")}</button>}
      {pasting && <div className="ciw-paste">
        <label className="ciw-field"><span>{tx("Pasted price list")}</span>
          <textarea className="ot-input" rows={8} value={pasted} aria-label={tx("Pasted price list")} disabled={!!busy}
            placeholder={tx("One item per line with its price, as the quote or email has it, e.g.\nRT-P-1224  Porcelain tile 12x24  4.85 per sf")}
            onChange={(e) => setPasted(e.target.value)} /></label>
        <div className="ciw-paste-actions">
          <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!pasted.trim() || !!busy} onClick={usePasted}>{tx("Read the pasted text")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setPasting(false)}>{tx("Cancel")}</button>
        </div>
      </div>}
      {file && !/\.json$/i.test(file.name) && (
        <div className="ciw-source-opts">
          {source.sheets.length > 1 && <label className="ciw-field"><span>{tx("Worksheet")}</span>
            <select className="ot-input" value={source.sheet} disabled={!!busy} onChange={(e) => (onSheet ? onSheet(e.target.value) : setSource((s) => ({ ...s, sheet: e.target.value })))}>
              {source.sheets.map((s) => <option key={s} value={s}>{s}</option>)}</select></label>}
          <label className="ciw-field"><span>{tx("Header row")}</span>
            <input className="ot-input ciw-num" type="number" min="1" max="1000" value={source.header_row} disabled={!!busy}
              onChange={(e) => setSource((s) => ({ ...s, header_row: Math.max(1, Number(e.target.value) || 1) }))} />
            <small>{source.detected ? (Number(source.header_row) === source.detected ? tx("Row {{detected}} names the columns (detected)", { detected: source.detected }) : tx("Detected row {{detected}}", { detected: source.detected })) : ""}</small>
          </label>
        </div>
      )}
    </div>
  );
}

// ── 02 columns ───────────────────────────────────────────────────────────────────────────────────────────────────────
function ColumnsStep({ first, mapping, setMapping, fields, kind, readAsUnits = false, assist, setAssist, busy }) {
  const used = new Set(Object.values(mapping));
  const unmapped = first.headers.filter((h) => !used.has(h));
  const order = ["name", "code", "unit", "material_cost", "labor_cost", "unit_cost", "hours_per_unit", "labor_class_id", "crew_id", "suggested_waste", "vendor", "cost_code", "category", "coverage", "aliases", "taxable", "id"];
  const list = [...order.filter((f) => f === "id" || fields.includes(f)), ...fields.filter((f) => !order.includes(f))];
  const set = (field, header) => setMapping((m) => { const n = { ...m }; for (const [k, v] of Object.entries(n)) if (v === header && k !== field) delete n[k]; if (header) n[field] = header; else delete n[field]; return n; });
  const auto = new Set(Object.keys(first.suggested_mapping || {}));
  return (
    <div className="ciw-columns">
      <p className="ciw-lead">{first.mapping_profile ? <><Tx k={"Using your saved mapping for <0/>. Check it against the samples."} c={[<b>{first.mapping_profile}</b>]} /></>
        : <><Tx k={"Each library field is matched to a column of <0/>. Check the samples; change any that are wrong."} c={[<b>{first.filename}</b>]} /></>}</p>
      <div className="set-table-wrap">
        <table className="set-table ciw-map" data-fixed="">
          <colgroup><col style={{ width: "28%" }} /><col style={{ width: "30%" }} /><col /></colgroup>
          <thead><tr><th>{tx("Library field")}</th><th>{tx("From column")}</th><th>{tx("Sample values")}</th></tr></thead>
          <tbody>{list.map((field) => {
            const header = mapping[field] || "";
            return (
              <tr key={field} data-mapped={header ? "" : undefined}>
                <td>{label(field)}{field === "name" && <span className="ciw-req" aria-label={tx("required")}> *</span>}</td>
                <td><div className="ciw-map-cell"><select className="ot-input ciw-select" aria-label={tx("Column for {{label}}", { label: label(field) })} value={header} disabled={!!busy} onChange={(e) => set(field, e.target.value)}>
                  <option value="">{field === "name" ? tx("Choose a column…") : tx("Not imported")}</option>
                  {first.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                </select>{header && auto.has(field) && first.suggested_mapping?.[field] === header && <span className="ciw-auto">{tx("matched")}</span>}</div></td>
                <td data-wrap=""><div className="ciw-samples">{header ? (first.samples?.[header] || []).map((v, i) => <span key={i} title={String(v)}>{v}</span>) : <span className="ciw-muted">{tx("Not imported")}</span>}</div></td>
              </tr>
            );
          })}</tbody>
        </table>
      </div>
      {readAsUnits && <p className="ciw-group-why" role="note"><Tx k={"These columns read like labor <0>unit prices</0> (a price per SF, EA or LF), not worker rates, so they are read as a price list: each task becomes a labor item at its price, and a material item with the same code or name carries it as its labor. They land in <1>Library › Items</1>"} c={[<b />, <Link to="/library?tab=cost_items" />]} />.</p>}
      {unmapped.length > 0 && <p className="ciw-muted"><Tx k={"Not imported: <0/>. Notes columns are still read for the checks (a note like “per SF labor” is compared with the unit)."} c={[unmapped.join(", ")]} /></p>}
      {kind === "items" && <p className="ciw-muted">{tx("One row with a material and a labor price becomes a material item and its labor item, shown as one row in Items.")}</p>}
      <div className="ciw-assist">
        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-expanded={assist} onClick={() => setAssist(!assist)} disabled={!!busy}>{tx("Ask the assistant to map the columns")}</button>
        {assist && <LibraryAssistant purpose="import_mapping" previewId={first.preview_id} disabled={!!busy}
          onUse={(s) => { setMapping(s.mapping || {}); setAssist(false); toast.info(tx("Assistant mapping filled in. Check it against the samples.")); }} />}
      </div>
    </div>
  );
}

// ── 03 check ─────────────────────────────────────────────────────────────────────────────────────────────────────────
function CheckStep({ preview, resolutions, setChoice, clearRowChoice, busy, money, onSource, lookups = {}, onLookup, onUseCoverage, filled = {} }) {
  const groups = preview.issues || [];
  // "Set the hours per day" opens the hours field first: the hours are the person's, never a default
  const [hoursFor, setHoursFor] = useState("");
  const setHours = (type) => setHoursFor(type);
  const resolutionsShown = hoursFor ? { ...resolutions, [hoursFor]: resolutions[hoursFor] || { action: "set" } } : resolutions;
  const errors = preview.row_errors || [];
  const fmt = (v) => (typeof v === "number" ? (v >= 1 || v === 0 ? money(v) : String(v)) : v ?? "blank");
  return (
    <div className="ciw-check">
      <p className="ciw-lead">{groups.length || errors.length
        ? tx("These rows look wrong. Choose what to do with each group — nothing here commits until every group has a choice.")
        : tx("Nothing looks wrong in this file.")}</p>
      {errors.length > 0 && <section className="ciw-group" data-tone="error" aria-label={tx("Rows to fix in the file")}>
        <header className="ciw-group-head"><StatusMark status="needs" decorative /><h3>{tx("Rows the import cannot read")}</h3><span className="ciw-count">{errors.length}</span></header>
        <p className="ciw-group-why">{tx("Fix these in the file and choose it again, or pick another header row.")}</p>
        <ul className="ciw-errors">{errors.slice(0, 50).map((e, i) => <li key={i}><b>{e.row ? tx("Row {{row}}", { row: e.row }) : tx("File")}</b> {e.message}</li>)}</ul>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onSource}>{tx("Back to the source")}</button>
      </section>}
      {groups.map((g) => {
        const chosen = (resolutionsShown[g.type] || {}).action || (g.resolution && (g.type === "blank_price" || g.type === "left_out") ? g.resolution : "");
        const value = (resolutions[g.type] || {}).value || "";
        return (
          <section key={g.type} className="ciw-group" data-resolved={g.resolved ? "" : undefined} aria-label={g.title}>
            <header className="ciw-group-head">
              <StatusMark status={g.resolved ? "done" : "needs"} label={g.resolved ? tx("Has a choice") : tx("Needs a choice")} />
              <h3>{g.title}</h3><span className="ciw-count">{plural(g.count, "row")}</span>
            </header>
            <p className="ciw-group-why">{g.detail}</p>
            <div className="ciw-choices" role="group" aria-label={tx("What to do: {{title}}", { title: g.title })}>
              {g.actions.filter((a) => !(g.type === "item_match" && a.id === "use")).map((a) => (
                <button key={a.id} type="button" className="ciw-choice" aria-pressed={chosen === a.id} disabled={!!busy}
                  onClick={() => (g.type === "day_rate" && a.id === "set" && !value ? setHours(g.type)
                    : setChoice(g.type, a.id, a.id === "set" ? value || g.rows[0]?.suggestion || "sf" : undefined))}>{a.label}</button>
              ))}
              {g.type === "day_rate" && chosen === "set" && <label className="ciw-inline"><span>{tx("Hours per day")}</span>
                <input className="ot-input ciw-num" type="number" min="1" max="24" step="0.5" defaultValue={value} disabled={!!busy} aria-label={tx("Hours per day")}
                  onBlur={(e) => { const h = Number(e.target.value); if (h > 0 && String(h) !== value) setChoice(g.type, "set", String(h)); }} /></label>}
              {g.type !== "day_rate" && chosen === "set" && <label className="ciw-inline"><span className="set-sr">{tx("Unit")}</span>
                <select className="ot-input ciw-select" value={value} disabled={!!busy} onChange={(e) => setChoice(g.type, "set", e.target.value)}>
                  {UNITS.map((u) => <option key={u} value={u}>{u.toUpperCase()}</option>)}</select></label>}
            </div>
            <div className="set-table-wrap">
              <table className="set-table" data-density="compact">
                <thead><tr><th data-num="">{tx("Row")}</th><th>{tx("Code")}</th><th>{g.type === "left_out" ? tx("Row text") : tx("Name")}</th><th>{g.type === "unit_mismatch" || g.type === "missing_unit" || g.type === "unit_conflict" ? tx("Unit") : g.type === "day_rate" ? tx("Day rate") : g.type === "left_out" ? "" : tx("Value")}</th><th>{g.type === "waste_fraction" ? tx("Did you mean") : g.type === "left_out" ? tx("Why") : tx("Note")}</th><th>{tx("Choice")}</th></tr></thead>
                <tbody>{g.rows.slice(0, 40).map((r) => {
                  const key = `${g.type}:${r.row}:${r.category || ""}`;
                  const own = resolutions[key] || resolutions[`${g.type}:${r.row}`];
                  return (
                    <tr key={key}>
                      <td data-num="">{r.row}</td>
                      <td data-code="">{r.code || <span className="ciw-muted">{tx("No code")}</span>}</td>
                      <td>{r.name}{r.category ? <span className="ciw-muted"> · {r.category}</span> : ""}</td>
                      <td data-num="">{g.type === "unit_mismatch" || g.type === "unit_conflict" || g.type === "item_match" ? String(r.value || "").toUpperCase() : g.type === "left_out" ? "" : fmt(r.value)}</td>
                      <td data-muted="">{g.type === "item_match" ? (r.candidates || []).map((c) => `${c.code ? `${c.code} ` : ""}${c.name} (${String(c.unit || "").toUpperCase()}, ${c.unit_cost == null ? tx("needs price") : money(c.unit_cost)})`).join(" · ")
                        : g.type === "waste_fraction" ? `${r.suggestion} %` : g.type === "container_coverage"
                        ? <CoverageCell row={r} state={lookups[r.id]} filled={filled[r.id]} busy={busy} onLookup={onLookup} onUse={onUseCoverage} />
                        : r.note || (r.suggestion ? `→ ${String(r.suggestion).toUpperCase()}` : "")}</td>
                      <td>
                        <select className="ot-input ciw-select ciw-row-choice" aria-label={tx("Choice for row {{row}}", { row: r.row })} value={own?.action === "use" ? `use:${own.value}` : own?.action || ""} disabled={!!busy}
                          onChange={(e) => (e.target.value.startsWith("use:") ? setChoice(key, "use", e.target.value.slice(4))
                            : e.target.value ? (g.type === "day_rate" && e.target.value === "set" ? setHours(g.type)
                            : setChoice(key, e.target.value, e.target.value === "set" ? (r.suggestion || "sf") : undefined)) : clearRowChoice(key))}>
                          <option value="">{chosen ? tx("As the group ({{label2}})", { label2: g.actions.find((a) => a.id === chosen)?.label.toLowerCase() }) : tx("Choose…")}</option>
                          {/* item_match: each candidate is its own choice ("this row is that library item") */}
                          {(r.candidates || []).map((c) => <option key={c.id} value={`use:${c.id}`}>{tx("Use")}{" "}{c.name}{c.code ? ` (${c.code})` : ""}</option>)}
                          {g.actions.filter((a) => a.id !== "use" || !r.candidates).map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
                        </select>
                      </td>
                    </tr>
                  );
                })}</tbody>
              </table>
              {g.rows.length > 40 && <p className="ciw-muted"><Tx k={"…and <0/> more rows take the group's choice."} c={[g.rows.length - 40]} /></p>}
            </div>
          </section>
        );
      })}
      {(preview.units_normalized || []).length > 0 && <section className="ciw-group" data-resolved="" aria-label={tx("Units normalized")}>
        <header className="ciw-group-head"><StatusMark status="done" decorative /><h3>{tx("Units spelled the library's way")}</h3></header>
        <p className="ciw-group-why">{preview.units_normalized.map((u) => `${u.from} → ${u.to.toUpperCase()} (${plural(u.count, "row")})`).join(" · ")}</p>
      </section>}
    </div>
  );
}

// A container row's coverage: look it up on the manufacturer's site, then use one cited figure.
function CoverageCell({ row, state, filled, busy, onLookup, onUse }) {
  if (filled) return <span>{filled.coverage} {filled.coverage_source?.measure || "SF"} {" "}<Tx k={"per <0/> · cited"} c={[String(row.value || "").toUpperCase()]} /></span>;
  if (!state) return <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || !onLookup} onClick={() => onLookup(row)}>{tx("Look up manufacturer coverage")}</button>;
  if (state.busy) return <span className="ciw-muted">{tx("Searching manufacturer sites…")}</span>;
  if (state.error) return <span role="alert">{state.error}</span>;
  const result = state.result || {};
  if (result.status === "unavailable") return <span className="ciw-muted">{result.message}</span>;
  const usable = (result.candidates || []).filter((c) => c.applies);
  if (!usable.length) return <span className="ciw-muted"><Tx k={"None found on the manufacturer's pages<0/>. Enter it from the data sheet."} c={[(result.candidates || []).length ? " " + tx("per this unit") : ""]} /></span>;
  return <ul className="ciw-coverage">{usable.slice(0, 3).map((c) => <li key={c.id}>
    <q>{c.quote}</q> {safeWebHref(c.url) ? <a href={safeWebHref(c.url)} target="_blank" rel="noopener noreferrer">{tx("source")}</a> : null}
    {c.range_note ? <small> {c.range_note}</small> : null}
    {(c.differs || []).filter((d) => d.published).map((d, i) => <small key={i} role="note"> {d.note}</small>)}
    {" "}<button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={() => onUse(row, c, result)}><Tx k={"Use <0/> <1/> per"} c={[c.coverage, c.coverage_unit]} />{" "} {c.per_unit}</button>
  </li>)}</ul>;
}

// ── 04 dry run ───────────────────────────────────────────────────────────────────────────────────────────────────────
const STATE = { added: "New", changed: "Update", unchanged: "Unchanged" };
function DryRun({ preview, batch, kind, money, filter, setFilter, batchName, setBatchName, remember, setRemember, supplier, setSupplier, canGrid, onGrid, uid }) {
  // items, not library entries: a row with a material and a labor price is one item (e2e: "20 new" for 10 items)
  const byItem = kind === "items" && batch;
  const counts = [["added", "New", byItem ? batch.added : preview.added], ["changed", "Update", byItem ? batch.changed : preview.changed],
    ["unchanged", "Unchanged", byItem ? batch.unchanged : preview.unchanged], ["conflict", "Conflict", preview.conflict || 0]];
  const rows = preview.diff.filter((c) => filter === "all" || c.state === filter);
  // a labor class / crew shows its loaded rate (the price it bids at), named as such; anything else its own price
  const rateLabel = preview.diff.map((c) => dryRunPrice(c).label).find(Boolean) || null;
  // "Now" only says something when a row is already in the library (e2e: a column of "New" beside Change "New")
  const hasBefore = preview.diff.some((c) => c.before);
  return (
    <div className="ciw-dry">
      <dl className="ciw-stats">
        {counts.map(([id, name, n]) => (
          <div key={id} className="ciw-stat" data-tone={id === "conflict" && n ? "needs" : undefined}>
            <dt className="set-label">{name}</dt><dd>{Number(n || 0).toLocaleString(appLocale())}</dd>
          </div>
        ))}
      </dl>
      <div className="ciw-filter" role="group" aria-label={tx("Show")}>
        {[["all", "All"], ["added", "New"], ["changed", "Update"], ["unchanged", "Unchanged"]].map(([id, name]) =>
          <button key={id} type="button" className="ciw-choice" aria-pressed={filter === id} onClick={() => setFilter(id)}>{name}</button>)}
        {canGrid && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost ciw-grid-btn" onClick={onGrid}>{tx("Edit these rows in a table")}</button>}
      </div>
      <div className="set-table-wrap ciw-diff-wrap" data-scroll="">
        <table className="set-table" data-density="compact">
          <thead><tr><th data-num="">{tx("Row")}</th><th>{tx("Change")}</th><th>{tx("Code")}</th><th>{tx("Name")}</th>{kind === "items" && <th>{tx("Type")}</th>}<th>{tx("Unit")}</th>{hasBefore && <th data-num="">{tx("Now")}</th>}<th data-num="">{hasBefore ? tx("After") : rateLabel || tx("Price")}</th></tr></thead>
          <tbody>{rows.slice(0, 300).map((c) => {
            const before = c.before ? dryRunPrice(c, "before").value : null, after = dryRunPrice(c, "after").value;
            return (
              <tr key={c.after.id}>
                <td data-num="">{c.row}</td>
                <td><span className="ciw-state" data-state={c.state}>{STATE[c.state]}</span></td>
                <td data-code="">{c.after.code || <span className="ciw-muted">{tx("No code")}</span>}</td>
                <td>{c.after.name}</td>
                {kind === "items" && <td data-muted="">{c.after.category}</td>}
                <td data-code="">{String(c.after.unit || c.after.period || "").toUpperCase()}</td>
                {hasBefore && <td data-num="" data-muted="">{c.before ? (before == null ? tx("Needs price") : money(before)) : tx("Not in library")}</td>}
                <td data-num="" data-changed={c.state !== "unchanged" ? "" : undefined}>{after == null ? <span className="lib-needs">{tx("Needs price")}</span> : money(after)}</td>
              </tr>
            );
          })}</tbody>
        </table>
        {rows.length > 300 && <p className="ciw-muted">{tx("Showing 300 of")}{" "}{rows.length.toLocaleString(appLocale())}.</p>}
      </div>
      {(preview.warnings || []).map((w, i) => <p key={i} className="ciw-muted">{w}</p>)}
      <div className="ciw-commit">
        <label className="ciw-field"><span>{tx("Name this batch")}</span>
          <input className="ot-input" id={`${uid}-batch`} value={batchName} maxLength={120} onChange={(e) => setBatchName(e.target.value)} />
          <small>{tx("Listed in Price lists & imports, where it can be rolled back.")}</small></label>
        <div className="ciw-field">
          <label className="ciw-check-line"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />{" "}{tx("Remember this mapping for the supplier")}</label>
          <input className="ot-input" aria-label={tx("Supplier name")} value={supplier} disabled={!remember} placeholder={tx("Supplier name")} maxLength={80} onChange={(e) => setSupplier(e.target.value)} />
          <small>{tx("Next time a file with the same columns opens already mapped.")}</small>
        </div>
      </div>
    </div>
  );
}

// ── 05 done ──────────────────────────────────────────────────────────────────────────────────────────────────────────
function DoneStep({ kind, result, batch, rolledBack, made, book, onRollback, onMake, onShowNeedsPrice, busy, projectId }) {
  const needs = (book?.items || []).filter((r) => r.unit_cost == null).length;
  const batchNeeds = (!rolledBack && batch?.needs) || [];
  const [projects, setProjects] = useState(null);
  useEffect(() => {
    if (!made) return;
    // open projects, newest first, one per name (demo copies share a name)
    api.listProjects().then((rows) => {
      const seen = new Set();
      setProjects((Array.isArray(rows) ? rows : rows?.projects || []).filter((p) => !p.archived
        && !seen.has(p.name) && seen.add(p.name)).slice(0, 3));
    }).catch(() => setProjects([]));
  }, [made]);
  const here = projectId && (projects || []).find((p) => p.id === projectId);
  return (
    <div className="ciw-done">
      <div className="ciw-done-head set-grid">
        <span className="set-stamp" data-tone={rolledBack ? "muted" : "accent"}><span className="set-stamp-word">{rolledBack ? tx("Rolled back") : tx("Imported")}</span></span>
        <h3>{batchNameText(result.batch_name)}</h3>
        <p>{rolledBack ? tx("The library is back as it was before this batch.") : tx("{{v1}} — now in your library.", { v1: (kind === "items" && batch
          ? [batch.added && plural(batch.added, "new item"), batch.changed && plural(batch.changed, "updated item")]
          : [result.added && plural(result.added, "new entry", "new entries"), result.changed && plural(result.changed, "updated entry", "updated entries")]
        ).filter(Boolean).join(" and ") || tx("Nothing changed") })}</p>
      </div>
      {!rolledBack && <ol className="ciw-next">
        {kind === "items" && onMake && <li data-done={made ? "" : undefined}>
          <div><b>{tx("Make conditions from these items")}</b><span>{tx("One takeoff condition per item, measured by its unit and priced from it and its labor. Every project's Add condition offers them under their trade.")}</span></div>
          {made ? <span className="ciw-made">{madeMessage(made)}</span>
            : <button type="button" className="ot-btn ot-btn-primary" onClick={onMake} disabled={!!busy}>{tx("Make conditions")}</button>}
        </li>}
        {kind === "items" && made && <li>
          <div><b>{tx("Add them on a project")}</b><span>{tx("Open a project's takeoff and press Add condition: your new conditions are listed under their trade.")}</span></div>
          <span className="ciw-projects">
            {projectId ? <Link className="ot-btn ot-btn-primary" to={`/projects/${encodeURIComponent(projectId)}/canvas`}>{tx("Open")}{" "}{here?.name || tx("the project")}</Link>
              : projects === null ? <span className="ciw-muted">{tx("Finding your projects…")}</span>
              : projects.length ? projects.map((p, i) => <Link key={p.id} className={`ot-btn ${i ? "ot-btn-ghost" : "ot-btn-primary"}`} to={`/projects/${encodeURIComponent(p.id)}/canvas`}>{p.name || p.id}</Link>)
              : <Link className="ot-btn ot-btn-primary" to="/projects/start">{tx("Start a project")}</Link>}
          </span>
        </li>}
        {kind === "items" && (batchNeeds.length > 0 || (needs > 0 && onShowNeedsPrice)) && <li data-needs="">
          <div><b>{batchNeeds.length ? tx("{{plural}} from this list {{v1}} a price", { plural: plural(batchNeeds.length, "item"), v1: batchNeeds.length === 1 ? "needs" : "need" })
            : tx("{{plural}} still need{{v1}} a price", { plural: plural(needs, "item"), v1: needs === 1 ? "s" : "" })}</b>
            <span>{batchNeeds.length ? `${batchNeeds.slice(0, 3).map((x) => [x.code, x.name].filter(Boolean).join(" ")).join(", ")}${batchNeeds.length > 3 ? " " + tx("and {{v1}} more", { v1: batchNeeds.length - 3 }) : ""}. ` : ""}
              {(batchNeeds.length || needs) === 1 ? tx("It prices nothing until you enter one; a bid shows it as needs price and cannot go out with it.") : tx("They price nothing until you enter prices; a bid shows them as needs price and cannot go out with them.")}</span></div>
          {onShowNeedsPrice ? <button type="button" className="ot-btn" onClick={onShowNeedsPrice}>{(batchNeeds.length || needs) === 1 ? tx("Review it") : tx("Review them")}</button>
            : <Link className="ot-btn" to={`/library?tab=cost_items&view=needs&f=${encodeURIComponent("status:needs")}`}>{(batchNeeds.length || needs) === 1 ? tx("Price it in Library") : tx("Price them in Library")}</Link>}
        </li>}
        <li>
          <div><b>{tx("Something wrong?")}</b><span>{tx("Roll the whole batch back while nothing has changed it since.")}</span></div>
          <button type="button" className="ot-btn ot-btn-ghost" onClick={onRollback} disabled={!!busy}>{tx("Roll back this import")}</button>
        </li>
      </ol>}
    </div>
  );
}
