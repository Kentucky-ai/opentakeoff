// Company Library — "the spec book" (docs/ui-rewrite/redesign-v2.md §3). One page in the set's language: a title block
// (what the library holds, what needs you, the one next action), a numbered left index (01 Items … 09 Templates, with
// counts and △ marks), and the section on the right; each section owns its inspector. Anyone signed in can look; only a
// company admin can change it. Built-in documents always exist, are read-only and are what exports use until the
// company adds its own.
//
// The Library is also the one home for what the company and the person set up: the Settings page moved in. Its
// sections (the company's sheets, Contacts, Account & AI, My account, AI & data) are groups in the same index, drawn by
// pages/Settings.jsx SettingsPanel, and keep Settings' addresses (#company?section=…, #account, ?focus=…).
//
// The page loads the library, the costbook, the setup steps, the item usage and the import batches once and hands them
// down, so switching sections never refetches what is on screen. Every older ?tab= key still opens its section;
// switching sections pushes history (Back steps back through them), filters and the open item replace it.
import DecimalInput from "../components/DecimalInput.jsx";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import Notice from "../components/Notice.jsx";
import TemplateTransfer from "../components/TemplateTransfer.jsx";
import CostbookPanel from "../components/CostbookPanel.jsx";
import AssemblyLibraryPanel from "../components/AssemblyLibraryPanel.jsx";
import ConditionLibraryPanel from "../components/ConditionLibraryPanel.jsx";
import CostImportWizard from "../components/CostImportWizard.jsx";
import LibraryNav, { LibraryGroups } from "../components/LibraryNav.jsx";
import ItemsSection from "../components/library/ItemsSection.jsx";
import ImportsSection from "../components/library/ImportsSection.jsx";
import LibraryBuild from "../components/library/LibraryBuild.jsx";
import AssemblySetup from "../components/library/AssemblySetup.jsx";
import LibraryDrop, { dropCells, useDropFlow } from "../components/library/LibraryDrop.jsx";
import LibrarySetup, { HandCard, HAND_STEPS } from "../components/library/LibrarySetup.jsx";
import PricingRules from "../components/library/PricingRules.jsx";
import { SectionHead } from "../components/library/parts.jsx";
import TitleBlock from "../components/set/TitleBlock.jsx";
import SetupChecklist from "../components/set/SetupChecklist.jsx";
import StatusMark from "../components/set/StatusMark.jsx";
import { publishAssistantContext } from "../lib/assistantContext.js";
import { askEstimatingAssistant } from "../lib/estimatingWorkspace.js";
import { productRows } from "../lib/libraryItems.js";
import { ACCOUNT_ENTRIES, SECTION_LABELS, TEMPLATE_TABS, entryLocation, letterheadNeed, libraryRoute, sectionStatus, stepSection, templateTab } from "../lib/libraryNav.js";
import { SettingsPanel } from "./Settings.jsx";
import CompanyArea, { COMPANY_SECTIONS } from "./Setup/CompanyArea.jsx";
import { useSetup } from "./Setup/setupStore.js";
import { sheetIndexItems } from "../lib/setupModel.js";
import { useAuth } from "../auth.jsx";
import { useHostedWorkspace } from "../lib/hostedWorkspace.js";
import { useTradeCatalog } from "../lib/tradeCatalog.js";
import { formatDay, fileSizeLabel } from "../lib/displayFormat.js";
import { Icon } from "../brand/icons.jsx";
import { confirmDialog, promptDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import { useSuite } from "../lib/suites.js";
import { DETAIL_LEVELS, PROPOSAL_SECTIONS, asAdvanced, layoutOf, withDetail, withSection } from "../lib/proposalBuilder.js";
import "./Library.css";
import { tx, appLocale, formatCurrency } from "../i18n/index.js";
import { batchNameText } from "../lib/storedWords.js";
import { templateName } from "../lib/builtinNames.js";
import { Tx } from "../i18n/Tx.jsx";

const HEADER_LABELS = {
  company_name: tx("Company name"), company_address: tx("Company address"), company_phone: tx("Company phone"),
  company_email: tx("Company email"), project_name: tx("Project name"), project_address: tx("Project address"),
  client_name: tx("Client / GC"), client_contact: tx("Client contact"), architect: tx("Architect"),
  bid_date: tx("Bid date"), bid_due_date: tx("Bid due date"), estimator: tx("Estimator"), plan_date: tx("Plan date"),
};
const COLUMN_LABELS = {
  description: tx("Description"), tag: tx("Tag / code"), section: tx("Section"), kind: tx("Labor / Material"),
  qty: tx("Quantity"), unit: tx("Unit"), material: tx("Material $ / unit"), labor: tx("Labor $ / unit"),
  unit_price: tx("Unit price"), total: tx("Line total"), note: tx("Notes"),
};
const TOTAL_LABELS = {
  labor_cost: tx("Labor cost"), material_cost: tx("Material cost"), direct_cost: tx("Direct cost"),
  labor_bid: tx("Labor bid"), material_bid: tx("Material bid"), travel: tx("Travel"), tax: tx("Sales tax"),
  overhead: tx("Overhead"), contingency: tx("Contingency"), bond: tx("Bond"), bid_total: tx("Bid total"),
};
const MARKUP_LABELS = [
  ["labor_margin_pct", tx("Labor margin %")], ["material_margin_pct", tx("Material margin %")],
  ["overhead_pct", tx("Overhead %")], ["contingency_pct", tx("Contingency %")], ["bond_pct", tx("Bond %")],
  ["profit_pct", tx("Profit %")], ["tax_rate_pct", tx("Sales tax %")], ["freight_rate_pct", tx("Materials handling %")],
];
const TEMPLATE_HINTS = {
  bidsheets: tx("The spreadsheet every bid export fills. The built-in sheet works until you upload your own."),
  estimate: tx("Sections, markups and default lines a project starts from. Duplicate the standard to make your own."),
  proposal: tx("The proposal your customer reads. Duplicate the standard to change wording, terms or layout."),
  rfi: tx("How RFIs are numbered, worded and addressed. Duplicate the standard to make your own."),
  letterhead: tx("The logo and company details printed on proposals and RFIs."),
};

const fmtSize = fileSizeLabel;
const fmtDate = (s) => formatDay(s);   // the one date format ("Nov 14, 2026")

// The Library's sources, each loaded once. A reload keeps the previous value on screen until the new one arrives.
function useLibraryData() {
  const [lib, setLib] = useState(null), [book, setBook] = useState(null), [setup, setSetup] = useState(null);
  const [settings, setSettings] = useState(null), [usage, setUsage] = useState(null), [batches, setBatches] = useState(null), [conditions, setConditions] = useState(null);
  const [libError, setLibError] = useState(""), [bookError, setBookError] = useState(""), [batchError, setBatchError] = useState("");
  const reloadSetup = useCallback(() => api.estimatingSetup().then(setSetup).catch(() => {}), []);
  const reload = useCallback(() => api.library().then((v) => { setLib(v); setLibError(""); }).then(reloadSetup).catch((e) => toast.error(e.message)), [reloadSetup]);
  const reloadBook = useCallback(async () => { const next = await api.costbook(); setBook(next); setBookError(""); reloadSetup(); return next; }, [reloadSetup]);
  const retryBook = useCallback(() => { setBookError(""); reloadBook().catch((e) => setBookError(e.message)); }, [reloadBook]);
  const reloadUsage = useCallback(() => api.costbookUsage().then((u) => setUsage(u.items)).catch(() => setUsage({})), []);
  const reloadBatches = useCallback(() => api.costbookBatches().then((b) => { setBatches(b); setBatchError(""); }).catch((e) => setBatchError(e.message)), []);
  useEffect(() => {
    api.library().then(setLib).catch((e) => setLibError(e.message));
    api.costbook().then(setBook).catch((e) => setBookError(e.message));
    api.getSettings().then(setSettings).catch(() => setSettings({}));
    api.libraryConditions().then(setConditions).catch(() => {});
    reloadSetup(); reloadUsage(); reloadBatches();
  }, [reloadSetup, reloadUsage, reloadBatches]);
  useEffect(() => {   // an estimate review elsewhere can complete a setup step
    window.addEventListener("otp:estimate-reviewed", reloadSetup);
    return () => window.removeEventListener("otp:estimate-reviewed", reloadSetup);
  }, [reloadSetup]);
  const updateBook = useCallback((next) => { setBook(next); reloadSetup(); reloadUsage(); reloadBatches(); }, [reloadSetup, reloadUsage, reloadBatches]);
  return { lib, book, setup, settings, usage, batches, conditions, setConditions, libError, bookError, batchError,
    reload, reloadBook, retryBook, reloadSetup, reloadUsage, reloadBatches, updateBook, setSettings };
}

const plural = (n, word) => `${n.toLocaleString(appLocale())} ${tx(n === 1 ? word : `${word}s`)}`;

export default function Library() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { isManager: isAdmin } = useAuth();
  const hosted = useHostedWorkspace();
  // what the address shows: a price section (?tab=) or a settings section (#company, #account, …)
  const route = useMemo(() => libraryRoute(location, { isAdmin, hosted }), [location.search, location.hash, isAdmin, hosted]);   // eslint-disable-line react-hooks/exhaustive-deps
  const inSettings = route.kind === "settings";
  const tab = inSettings ? "" : route.tab;
  const section = inSettings ? "" : route.entry;
  // the company's sheets in the index, each with its ○ ◐ ● △ mark (admin seats only)
  const companySetup = useSetup(isAdmin);
  const companyItems = useMemo(() => (isAdmin ? [
    ...sheetIndexItems(companySetup.view).filter((x) => COMPANY_SECTIONS.includes(x.id)).map((x) => (x.id === "labor" ? { ...x, label: tx("Labor rates") } : x)),
    { id: "more", label: tx("More settings") },
  ] : []), [isAdmin, companySetup.view]);
  const data = useLibraryData();
  const { lib, book, setup, settings } = data;
  const currency = settings?.currency || "USD";
  const { trades: catalog } = useTradeCatalog(api.trades) || {};
  const companyTrades = useMemo(() => {
    const picked = (settings?.trades_in_scope || []).map((t) => String(t).toLowerCase());
    const labels = (catalog || []).filter((t) => picked.includes(String(t.id).toLowerCase())).map((t) => t.label);
    return labels.length ? labels : picked;
  }, [settings, catalog]);
  // a section switch pushes history; ?project and other params are kept (lib/libraryNav sectionSearch)
  const setTab = useCallback((k) => navigate(entryLocation(location.search, k)), [navigate, location.search]);
  const [importing, setImporting] = useState(null);
  const [building, setBuilding] = useState(null);   // { dropId } while the "Build from your prices" builder is open
  // ?import=items opens the import wizard (Settings › Company › Cost data links here: imports are library work)
  useEffect(() => {
    const kind = params.get("import");
    if (!kind) return;
    setImporting(kind);
    setParams((p) => { const n = new URLSearchParams(p); n.delete("import"); return n; }, { replace: true });
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  // A section opens at its top: the scroll container is the shell's .ot-content (or the frame's main).
  const pageRef = useRef(null), shown = useRef(null);
  const mapping = params.get("map");
  useLayoutEffect(() => {
    const view = `${route.entry}|${tab}|${mapping || ""}`;
    if (shown.current === view) return;
    const first = shown.current === null;
    shown.current = view;
    if (!first) pageRef.current?.querySelector(".lib-main")?.scrollTo?.({ top: 0 });
  }, [route.entry, tab, mapping]);
  useEffect(() => {
    publishAssistantContext({ page: "company library", librarySection: tab || route.entry });
    return () => publishAssistantContext(null);
  }, [tab, route.entry]);
  const canEdit = !!lib?.can_edit;
  const shared = { lib, canEdit, reload: data.reload };
  const onStep = useCallback((step, event) => {
    const target = stepSection(step.href);
    if (!target || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    setTab(target);
  }, [setTab]);
  const project = params.get("project");
  const rateWords = (n) => (n === 1 ? tx("1 needs a labor rate") : tx("{{n}} need a labor rate", { n: n.toLocaleString(appLocale()) }));
  const products = useMemo(() => (book ? productRows(book.items, { tags: book.item_tags || {}, codes: book.cost_codes }) : null), [book]);
  const needs = products ? products.filter((r) => r.statuses.includes("needs") || r.statuses.includes("sample")).length : null;
  // priced items whose labor waits for a rate: said as such, never counted "to price" (lib/libraryItems.js rowStatuses)
  const rates = products ? products.filter((r) => r.statuses.includes("labor_rate") && !r.statuses.includes("sample")).length : null;
  const lastBatch = (data.batches?.batches || []).find((b) => !b.rolled_back_at);
  const items = products ? products.length : null;
  const nav = useMemo(() => ({ ...data, products: items, productNeeds: needs }), [data, items, needs]);
  const openImport = (kind = "items") => setImporting(kind);
  const onBuild = canEdit ? (dropId = "") => setBuilding({ dropId }) : null;
  useEffect(() => { setBuilding(null); }, [section]);
  // one drop for the whole page: it keeps its place while the page goes full width for the sorting and the review
  const drop = useDropFlow({ canEdit, reloadBook: data.reloadBook, reloadBatches: data.reloadBatches });
  const dropSection = section === "cost_items" || section === "imports";
  const handStep = params.get("setup") === "hand" ? (params.get("step") || "trades") : "";
  const setHand = (step) => setParams((p) => { const n = new URLSearchParams(p); if (step) { n.set("setup", "hand"); n.set("step", step); } else { n.delete("setup"); n.delete("step"); } return n; });
  // the first visit to an empty Library: drop everything in, or set it up by hand
  const choice = canEdit && items === 0 && section === "cost_items" && drop.phase === "idle" && !handStep && !building;
  const full = !inSettings && ((drop.active && (dropSection || handStep)) || choice || (!!handStep && canEdit && !building));
  const dropNow = dropCells(drop);
  const counts = {
    items: items ?? undefined,
    labor: book ? (book.labor_classes || []).length : undefined,
    assemblies: sectionStatus("assembly", nav)?.count ?? undefined,
    conditions: data.conditions ? (data.conditions.conditions || []).length : undefined,
  };
  const handDone = { trades: (settings?.trades_in_scope || []).length > 0, cost_items: !!items, labor_crews: !!counts.labor, assembly: !!counts.assemblies, conditions: !!counts.conditions };

  // the one next action, by what the library still lacks
  const nextAction = !canEdit ? null
    : items === 0 ? <button type="button" className="ot-btn ot-btn-primary" onClick={() => openImport()}>{tx("Import your price list")}</button>
    : needs ? <button type="button" className="ot-btn ot-btn-primary" onClick={() => navigate({ search: `?tab=cost_items&view=needs&f=${encodeURIComponent("status:needs,sample")}${project ? `&project=${encodeURIComponent(project)}` : ""}` })}>{needs === 1 ? tx("Price 1 item") : tx("Price {{n}} items", { n: needs.toLocaleString(appLocale()) })}</button>
    : (data.conditions?.conditions || []).length === 0 && items ? <button type="button" className="ot-btn ot-btn-primary" onClick={() => setTab("conditions")}>{tx("Make conditions")}</button>
    : null;
  // the title block's next action steps aside on the section whose own empty state already offers it
  const nextTarget = items === 0 ? "cost_items" : needs ? "cost_items" : "conditions";
  const showNext = nextAction && !(section === nextTarget && (items === 0 || nextTarget === "conditions")) && !(section === "imports" && items === 0);
  // a settings section's title block says where it is (its group, its name); the price book's cells belong to the prices
  const settingsEntry = inSettings ? [...companyItems.map((x) => ({ ...x, id: `company:${x.id}` })), ...ACCOUNT_ENTRIES, { id: "contacts", label: tx("Contacts") }].find((x) => x.id === route.entry) : null;
  const cells = inSettings ? [
    { label: tx("Library"), value: route.tab === "company" || route.tab === "contacts" ? tx("Company") : tx("Account"), lead: true, note: settingsEntry?.label || "" },
  ] : [
    { label: tx("Library"), value: tx("Cost library"), lead: true, note: lib && !canEdit ? tx("View only") : tx("Prices, labor and build-ups") },
    dropNow ? { label: tx("Price book"), value: dropNow.reading ? tx("Reading…") : tx("{{n}} found", { n: dropNow.items.toLocaleString(appLocale()) }), note: dropNow.reading ? plural(dropNow.files, "file") : `${plural(dropNow.trades, "trade")} · ${plural(dropNow.files, "file")}` }
    : { label: tx("Price book"), value: items == null ? tx("Loading") : items ? (items === 1 ? tx("1 item") : tx("{{n}} items", { n: items.toLocaleString(appLocale()) })) : tx("Empty"), note: data.conditions ? plural((data.conditions.conditions || []).length, "condition") : "" },
    dropNow && !dropNow.reading ? { label: tx("Needs you"), value: dropNow.held ? tx("{{n}} to check", { n: dropNow.held.toLocaleString(appLocale()) }) : tx("Nothing to check"), note: dropNow.held ? tx("before they go in") : tx("ready to add"), tone: dropNow.held ? "needs" : "default" }
    : { label: tx("Needs you"), value: needs == null ? tx("Loading") : needs ? tx("{{n}} to price", { n: needs }) : rates ? rateWords(rates) : items ? tx("All priced") : tx("Nothing yet"),
      note: needs && rates ? rateWords(rates) : needs || rates || items ? "" : tx("Import prices first"), tone: needs || rates ? "needs" : "default",
      onClick: needs ? () => navigate({ search: `?tab=cost_items&view=needs&f=${encodeURIComponent("status:needs,sample")}` }) : rates ? () => navigate({ search: `?tab=cost_items&view=labor_rate&f=${encodeURIComponent("status:labor_rate")}` }) : undefined,
      title: needs ? tx("No price yet, or a sample price") : rates ? tx("Priced, with install hours waiting for a labor rate") : undefined },
    { label: tx("Last import"), value: lastBatch ? fmtDate(lastBatch.committed_at) : tx("Never"), note: lastBatch ? batchNameText(lastBatch.name) : "" },
  ];
  const actions = <>
    {project && <Link className="ot-btn" to={`/projects/${encodeURIComponent(project)}#estimate`}><Icon name="chevronLeft" size={14} />{tx("Back to the estimate")}</Link>}
    <button type="button" className="ot-btn ot-btn-ghost lib-ask" aria-label={tx("Ask the assistant")} title={tx("Ask the assistant")} onClick={() => askEstimatingAssistant("Help me set up my estimating library. Read my company library and explain the next useful step. Do not invent prices or change company data.", { library_section: tab || route.entry })}><Icon name="assistant" size={16} /><span className="lib-ask-label">{tx("Ask the assistant")}</span></button>
    {showNext && !inSettings && nextAction}
  </>;

  // one section's own screen (the index opens it; a setup step shows the same one)
  const sectionBody = (key) => <>
    {key === "cost_items" && <ItemsSection book={book} setBook={data.updateBook} reloadBook={data.reloadBook} canEdit={canEdit} currency={currency}
      usage={data.usage} reloadUsage={data.reloadUsage} reloadBatches={data.reloadBatches} onBuild={onBuild} params={params} setParams={setParams} onImport={() => openImport("items")}
      loadError={data.bookError} onRetry={data.retryBook} drop={drop} />}
    {key === "labor_crews" && <CostbookPanel kinds={["labor_classes", "crews", "productivity"]} number="02" title={tx("Labor")}
      lead={tx("Wages become loaded rates, rates become crews, and crews install at a productivity — read both ways, so 40 SF an hour is never mistaken for 40 hours a foot.")}
      canEdit={canEdit} book={book} setBook={data.updateBook} reload={data.reloadBook} loadError={data.bookError} onRetry={data.retryBook} currency={currency} />}
    {key === "equipment" && <CostbookPanel kinds={["equipment"]} number="03" title={tx("Equipment")} lead={tx("Rentals and owned machines, priced by the hour, day, week or month.")}
      canEdit={canEdit} book={book} setBook={data.updateBook} reload={data.reloadBook} loadError={data.bookError} onRetry={data.retryBook} currency={currency} />}
    {key === "assembly" && <AssemblyLibraryPanel onBuild={onBuild} canEdit={canEdit} book={book} currency={currency} params={params} setParams={setParams} trades={companyTrades} tradeIds={settings?.trades_in_scope || []}
      onChanged={data.reload} onConditionsMade={() => api.libraryConditions().then(data.setConditions).catch(() => {})} />}
    {key === "conditions" && <ConditionLibraryPanel onBuild={onBuild} reloadBook={data.reloadBook} units={data.settings?.units_system === "metric" ? "metric" : "imperial"} book={book} params={params} setParams={setParams} onChanged={data.setConditions} onImport={canEdit ? () => openImport("items") : null} />}
    {key === "cost_codes" && <CostbookPanel kinds={["cost_codes"]} number="06" title={tx("Cost codes")} lead={tx("Your cost-code tree. An item's trade is the trade of its cost code, so trades filter the price book.")}
      canEdit={canEdit} book={book} setBook={data.updateBook} reload={data.reloadBook} loadError={data.bookError} onRetry={data.retryBook} currency={currency} />}
    {key === "imports" && <ImportsSection canEdit={canEdit} batches={data.batches} reloadBatches={data.reloadBatches} onImport={openImport} reloadBook={data.reloadBook} error={data.batchError} currency={currency} onBuild={onBuild} onShowItems={() => setTab("cost_items")} drop={drop} />}
    {key === "pricing" && <PricingRules canEdit={canEdit} book={book} setBook={data.updateBook} reloadBook={data.reloadBook} bookError={data.bookError} onRetryBook={data.retryBook} currency={currency} />}
    {key === "templates" && <Templates tab={templateTab(tab)} setTab={setTab} shared={shared} libError={data.libError}
      need={letterheadNeed({ lib, setup })} />}
    {key === "setup" && <SetupSection setup={setup} onStep={onStep} />}
  </>;
  const afterBuild = () => Promise.all([api.libraryConditions().then(data.setConditions).catch(() => {}), data.reloadBook(), data.reload()]);
  // "Build your assemblies": tick what the company prices, Kentucky AI builds each from its items; the rule builder
  // (items whose names match a recipe) is one click away, and is what opens when asked for by name
  const builder = !building || !canEdit ? null
    : building.mode === "rules" ? <LibraryBuild dropId={building.dropId} currency={currency} onClose={() => setBuilding(null)}
      onSaved={afterBuild} onGo={(to) => { setBuilding(null); setTab(to); }} />
    : <AssemblySetup book={book} currency={currency} onClose={() => setBuilding(null)} onSaved={afterBuild}
      onGo={(to) => { setBuilding(null); setTab(to); }} />;
  // the drop's done banner sits above the section it was dropped on (and above a setup step)
  const doneBanner = drop.phase === "done" && (dropSection || handStep) ? <LibraryDrop flow={drop} layout="flow" currency={currency}
    onBuild={onBuild} onShowItems={() => { drop.reset(); setTab("cost_items"); }} /> : null;

  return (
    <div className={inSettings ? "lib-frame" : "lib-frame lib2"} ref={pageRef} data-full={full ? "" : undefined}>
      <TitleBlock cells={cells} actions={actions} label={tx("Library summary")} className="lib-tb" />
      <LibraryGroups current={route.entry} companyItems={companyItems} onSelect={setTab} />
      {full ? (
        /* full width: the first visit's two ways in, the drop's sorting and review, or the by-hand steps */
        <div className="lib-body lm-full">
          {(drop.active || choice) ? <div className="lib-main lm-pane" role="region" aria-label={tx("Set up your Library")}>
            <LibraryDrop flow={drop} layout="flow" currency={currency} onWizard={openImport} onBuild={onBuild}
              aside={choice ? <HandCard onStart={() => setHand("trades")} /> : null} /></div>
          : <div className="lib-main lib-main-flush lm-hand-main" role="region" aria-label={tx("Set up your Library")}>
            {doneBanner && <div className="lm-hand-banner">{doneBanner}</div>}
            <LibrarySetup step={handStep} done={handDone} onStep={setHand} onClose={() => setHand("")} flow={drop} counts={counts}
              settings={settings} onSettings={data.setSettings} render={(id) => sectionBody(id)} /></div>}
        </div>
      ) : (
      <div className="lib-body">
        <div className="lib-side"><LibraryNav current={route.entry} data={nav} companyItems={companyItems} onSelect={setTab} onOpen={navigate} /></div>
        {inSettings ? <div className="lib-main lib-main-flush"><SettingsPanel route={route} /></div>
        /* one Setup checklist: an admin seat gets the company's (it was Settings › Company › Setup checklist: the same
           steps, with Hide from the dashboard and Walk through setup), in the settings look it was drawn in */
        : section === "setup" && isAdmin ? <div className="lib-main lib-main-flush"><div className="pf pf-settings st"><div className="pf-body"><div className="pf-company"><CompanyArea only="checklist" /></div></div></div></div>
        : <div className="lib-main" role="region" aria-label={SECTION_LABELS[tab]}>
          {builder || <>{doneBanner}{sectionBody(section)}</>}
        </div>}
      </div>)}
      {importing && <CostImportWizard kind={importing} book={book} currency={currency} projectId={project || ""}
        onBookChange={data.updateBook} onClose={() => setImporting(null)}
        onConditionsMade={() => api.libraryConditions().then(data.setConditions).catch(() => {})}
        onShowNeedsPrice={() => { setImporting(null); navigate({ search: `?tab=cost_items&view=needs&f=${encodeURIComponent("status:needs")}` }); }} />}
    </div>
  );
}

// ── setup checklist (the library's steps, from api.estimatingSetup) ──────────────────────────────────────────────────
function SetupSection({ setup, onStep }) {
  if (!setup?.steps) return <><SectionHead title={tx("Setup checklist")} lead={tx("Loading…")} /><div className="skeleton" style={{ height: 240 }} /></>;
  const items = setup.steps.map((s) => ({ id: s.id, label: s.label, detail: s.detail, done: s.done, href: s.href, onClick: (e) => onStep(s, e) }));
  return (
    <div className="lib-setup">
      <SectionHead title={tx("Setup checklist")} lead={tx("What every project prices from. An item ticks off only when the work is really done; each one opens where it is done.")} />
      <SetupChecklist items={items} title={tx("Your estimating library")} linkAs={LinkTo} />
      <p className="ciw-muted lib-setup-fresh"><Tx k={"Starting fresh? <0>Start a project</0> — you can price with unit rates first and add crews and assemblies later."} c={[<Link className="lib-link" to="/projects/start" />]} /></p>
    </div>
  );
}
function LinkTo({ to, href, ...rest }) { return <Link to={to || href} {...rest} />; }

// ── 09 Templates: proposal, estimate, RFI, bid sheets, letterhead ────────────────────────────────────────────────────
function Templates({ tab, setTab, shared, libError, need }) {
  const { lib } = shared;
  return (
    <div className="lib-templates">
      <SectionHead number="09" title={tx("Templates")} lead={TEMPLATE_HINTS[tab]} />
      <div className="lib-views" role="tablist" aria-label={tx("Templates")}>
        {TEMPLATE_TABS.map(([k, name]) => <button key={k} type="button" role="tab" className="lib-view" aria-selected={tab === k} onClick={() => setTab(k)}>
          {name}{k === "letterhead" && need && <StatusMark status="needs" size="sm" label={tx("Letterhead needs you")} />}</button>)}
      </div>
      {/* the index's △ said in words, with the way to fix it */}
      {need && tab !== "letterhead" && <p className="lib-tpl-need" role="status"><StatusMark status="needs" size="sm" decorative />
        <span className="lib-tpl-need-text"><b>{need.label}.</b> {need.detail ? need.detail.replace(/([^.])$/, "$1.") : tx("Printed on every proposal and RFI.")}</span>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => setTab("letterhead")}>{tx("Open Letterhead")}</button></p>}
      {!lib ? (libError ? <p className="ciw-error">{libError} <button type="button" className="ot-btn ot-btn-sm" onClick={shared.reload}>{tx("Try again")}</button></p> : <PaneSkeleton kind={tab} />) : <>
        {tab === "bidsheets" && <BidSheets {...shared} />}
        {tab === "estimate" && <EstimateTemplates {...shared} />}
        {(tab === "proposal" || tab === "rfi") && <DocTemplates key={tab} kind={tab} {...shared} />}
        {tab === "letterhead" && <Letterhead canEdit={shared.canEdit} />}
      </>}
    </div>
  );
}

// a message from a library action: one toast, replaced by the next
const setMsg = (m) => { if (!m?.text) return; (m.tone === "danger" ? toast.error : m.tone === "positive" ? toast.success : toast.info)(m.text, { key: "library" }); };

// Loading placeholders shaped like the section they stand in for.
function PaneSkeleton({ kind }) {
  if (kind === "estimate" || kind === "proposal" || kind === "rfi") return <div className="tpl-wrap" role="status" aria-label={tx("Loading templates")}>
    <div className="tpl-list">{[0, 1, 2].map((i) => <div key={i} className="skeleton" style={{ height: 52, margin: 8 }} />)}</div>
    <div className="tpl-editor"><div className="skeleton" style={{ height: 32 }} /><div className="skeleton" style={{ height: 44 }} /><div className="skeleton" style={{ height: 420 }} /></div>
  </div>;
  return <div className="lib-card" role="status" aria-label={tx("Loading")}>{[0, 1, 2].map((i) => <div key={i} className="lib-row"><div className="skeleton" style={{ width: 36, height: 36 }} /><div className="skeleton" style={{ flex: 1, height: 36 }} /></div>)}</div>;
}

// ── bid sheets ───────────────────────────────────────────────────────────────

function BidSheets({ lib, canEdit, reload }) {
  const [params, setParams] = useSearchParams();
  const mapping = params.get("map");
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const fileRef = useRef(null);
  const openMap = (sid) => setParams((p) => { const n = new URLSearchParams(p); if (sid) n.set("map", sid); else n.delete("map"); return n; });
  const uploads = lib.bidsheets.filter((b) => !b.builtin);

  async function upload(file) {
    if (!file) return;
    setBusy(true); setMsg({});
    try {
      const meta = await api.libraryUploadBidsheet(file);
      await reload();
      setMsg({ tone: "positive", text: tx("“{{name}}” uploaded. Now point at the cells your sheet uses — the export fills exactly those.", { name: meta.name }) });
      openMap(meta.id);
    } catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setBusy(false);
    if (fileRef.current) fileRef.current.value = "";
  }
  const act = (fn, ok) => async () => {
    try { await fn(); await reload(); if (ok) setMsg({ tone: "positive", text: ok }); } catch (e) { setMsg({ tone: "danger", text: e.message }); }
  };

  if (mapping) {
    return <MappingEditor sid={mapping} lib={lib} canEdit={canEdit}
      onClose={() => openMap(null)} onSaved={async () => { await reload(); }} />;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <input ref={fileRef} type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden
        onChange={(e) => upload(e.target.files?.[0])} />
      {uploads.length === 0 && (
        <div className={`ot-card ot-empty ot-drop lib-empty ${over ? "is-over" : ""}`}
          onDragOver={(e) => { if (canEdit) { e.preventDefault(); setOver(true); } }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); if (canEdit) upload(e.dataTransfer.files?.[0]); }}>
          <h2>{tx("No bid sheet yet — using the OpenTakeoff default")}</h2>
          <div className="small">{tx("Upload the .xlsx your company already bids with. You'll point at where the project name, client and line items go once, and every export fills a copy of it — your formatting and formulas intact.")}</div>
          {canEdit && <button className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={() => fileRef.current?.click()}>{busy ? tx("Uploading…") : tx("Upload a bid sheet")}</button>}
          <div className="small">{tx("Plain .xlsx only (no macros), up to 10 MB.")}</div>
        </div>
      )}
      <div className="ot-card lib-card">
        {lib.bidsheets.map((b) => (
          <div key={b.id} className="lib-row">
            <div className="ico" aria-hidden>{tx("XLS")}</div>
            <div className="main">
              <div className="title">
                {b.name}
                {b.default && <span className="ot-badge is-info">{tx("Default")}</span>}
                {b.builtin && <span className="ot-badge no-dot">{tx("Built-in")}</span>}
                {!b.builtin && (b.mapped ? <span className="ot-badge is-positive">{tx("Mapped")}</span> : <span className="ot-badge is-warning">{tx("Needs mapping")}</span>)}
              </div>
              <div className="sub">
                {b.builtin ? tx("Neutral layout with live formulas: lines by section, margins, tax, overhead, bond, rounding.")
                  : [b.original_filename, fmtSize(b.size), b.sheet && `sheet “${b.sheet}”`, b.uploaded_by && `by ${b.uploaded_by}`, fmtDate(b.uploaded_at)].filter(Boolean).join(" · ")}
              </div>
            </div>
            <div className="acts">
              <button className="ot-btn ot-btn-sm" onClick={() => openMap(b.id)}>{b.builtin || !canEdit ? tx("View layout") : b.mapped ? tx("Edit mapping") : tx("Map it")}</button>
              {canEdit && !b.default && (b.builtin || b.mapped) && <button className="ot-btn ot-btn-sm" onClick={act(() => api.librarySetDefault("bidsheet", b.id), tx("{{name}} is now the default bid sheet.", { name: b.name }))}>{tx("Make default")}</button>}
              <button className="ot-btn ot-btn-sm" onClick={() => api.libraryDownloadBidsheet(b.id, b.original_filename || `${b.name}.xlsx`).catch((e) => setMsg({ tone: "danger", text: e.message }))}>{tx("Download")}</button>
              {canEdit && !b.builtin && <button className="ot-btn ot-btn-sm" onClick={act(async () => { const n = await promptDialog({ title: tx("Rename bid sheet"), label: tx("Name"), defaultValue: b.name, confirmLabel: tx("Rename") }); if (n && n.trim()) await api.libraryRenameBidsheet(b.id, n.trim()); })}>{tx("Rename")}</button>}
              {canEdit && !b.builtin && <button className="ot-btn ot-btn-sm ot-btn-danger" onClick={act(async () => { if (await confirmDialog({ title: tx("Delete “{{name}}”?", { name: b.name }), body: tx("Projects that picked it go back to the default bid sheet."), confirmLabel: tx("Delete"), tone: "danger" })) await api.libraryDeleteBidsheet(b.id); })}>{tx("Delete")}</button>}
            </div>
          </div>
        ))}
      </div>
      {canEdit && uploads.length > 0 && (
        <div><button className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={() => fileRef.current?.click()}>{busy ? tx("Uploading…") : tx("Upload another bid sheet")}</button></div>
      )}
    </div>
  );
}

const EMPTY_MAPPING = { sheet: "", header: {}, lines: { start_row: null, end_row: null, columns: {}, section_rows: true, prices: "cost" }, totals: { mode: "formulas", cells: {} } };

function MappingEditor({ sid, lib, canEdit, onClose, onSaved }) {
  const [meta, setMeta] = useState(null);
  const [pv, setPv] = useState(null);
  const [m, setM] = useState(EMPTY_MAPPING);
  const [active, setActive] = useState({ group: "col", key: "description" });
  const [saving, setSaving] = useState(false);
  const [loadingSheet, setLoadingSheet] = useState("");
  const sheetRequest = useRef(0);
  const readOnly = !canEdit || sid === "builtin";
  const fields = lib.mapping_fields;

  useEffect(() => {
    const request = ++sheetRequest.current;
    api.libraryBidsheet(sid).then((got) => {
      if (request !== sheetRequest.current) return null;
      setMeta(got);
      const mp = got.mapping || {};
      setM({ ...EMPTY_MAPPING, ...mp, header: { ...(mp.header || {}) },
        lines: { ...EMPTY_MAPPING.lines, ...(mp.lines || {}), columns: { ...(mp.lines?.columns || {}) } },
        totals: { mode: mp.totals?.mode || "formulas", cells: { ...(mp.totals?.cells || {}) } } });
      return api.libraryPreviewBidsheet(sid, mp.sheet);
    }).then((p) => { if (p && request === sheetRequest.current) { setPv(p); setM((cur) => ({ ...cur, sheet: cur.sheet || p.sheet })); } })
      .catch((e) => { if (request === sheetRequest.current) setMsg({ tone: "danger", text: e.message }); });
    return () => { sheetRequest.current++; };
  }, [sid, setMsg]);

  async function loadSheet(name) {
    const request = ++sheetRequest.current;
    setLoadingSheet(name);
    try {
      const preview = await api.libraryPreviewBidsheet(sid, name);
      if (request !== sheetRequest.current) return;
      setPv(preview); setM((cur) => ({ ...cur, sheet: name }));
    } catch (e) {
      if (request === sheetRequest.current) setMsg({ tone: "danger", text: e.message });
    } finally {
      if (request === sheetRequest.current) setLoadingSheet("");
    }
  }

  // what every mapped cell is called, for the grid's labels
  const cellTags = useMemo(() => {
    const t = {};
    for (const [k, ref] of Object.entries(m.header || {})) if (ref) t[ref] = HEADER_LABELS[k] || k;
    if (m.totals?.mode === "cells") for (const [k, ref] of Object.entries(m.totals.cells || {})) if (ref) t[ref] = TOTAL_LABELS[k] || k;
    return t;
  }, [m]);
  const colTags = useMemo(() => {
    const t = {};
    for (const [k, col] of Object.entries(m.lines?.columns || {})) if (col) t[col] = COLUMN_LABELS[k] || k;
    return t;
  }, [m]);

  const order = useMemo(() => [
    ...fields.columns.map((k) => ({ group: "col", key: k })),
    ...fields.header.map((k) => ({ group: "header", key: k })),
  ], [fields]);
  const advance = (cur) => {
    const i = order.findIndex((o) => o.group === cur.group && o.key === cur.key);
    if (i >= 0 && i < order.length - 1) setActive(order[i + 1]);
  };

  function pick(r, col) {
    if (readOnly || loadingSheet || !active) return;
    const ref = `${col}${r}`;
    setM((cur) => {
      const n = structuredClone(cur);
      if (active.group === "header") n.header[active.key] = ref;
      else if (active.group === "total") n.totals.cells[active.key] = ref;
      else if (active.group === "start") n.lines.start_row = r;
      else if (active.group === "end") n.lines.end_row = r;
      else if (active.group === "col") {
        n.lines.columns[active.key] = col;
        if (!n.lines.start_row) n.lines.start_row = r;
      }
      return n;
    });
    if (active.group === "col" || active.group === "header") advance(active);
  }
  const clear = (group, key) => setM((cur) => {
    const n = structuredClone(cur);
    if (group === "header") delete n.header[key];
    else if (group === "total") delete n.totals.cells[key];
    else if (group === "col") delete n.lines.columns[key];
    return n;
  });

  async function save() {
    setSaving(true);
    try {
      await api.librarySaveMapping(sid, m);
      await onSaved();
      setMsg({ tone: "positive", text: tx("Mapping saved. Projects can pick this bid sheet now — or make it the company default.") });
      onClose();
    } catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setSaving(false);
  }

  const start = Number(m.lines?.start_row) || 0;
  const end = Number(m.lines?.end_row) || 0;
  const inTable = (r) => start && r >= start && (!end || r <= end);
  const Field = ({ group, k, label, value }) => {
    const on = active?.group === group && active?.key === k;
    return (
      <div className={`map-field ${on ? "active" : ""}`} onClick={() => !readOnly && setActive({ group, key: k })} role="button" tabIndex={0}
        onKeyDown={(e) => { if (e.key === "Enter" && !readOnly) setActive({ group, key: k }); }}>
        <span>{label}{group === "col" && k === "description" ? " *" : ""}</span>
        <span className={`v ${value ? "" : "none"}`}>{value || "—"}</span>
        {value && !readOnly && <button className="x" title={tx("Clear")} aria-label={tx("Clear {{k}} mapping", { k })} onClick={(e) => { e.stopPropagation(); clear(group, k); }}>×</button>}
      </div>
    );
  };
  const activeLabel = active && ({ header: HEADER_LABELS, col: COLUMN_LABELS, total: TOTAL_LABELS }[active.group]?.[active.key]
    || (active.group === "start" ? tx("first line-item row") : active.group === "end" ? tx("last line-item row") : ""));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {/* the mapping replaces the list in this pane, so say where you are and how to get back */}
      <nav className="lib-crumbs" aria-label={tx("Breadcrumb")}>
        <button type="button" className="lib-crumb" onClick={onClose}><Icon name="chevronLeft" size={14} />{tx("Bid sheets")}</button>
        <span aria-hidden="true">/</span>
        <span className="lib-crumb-here" aria-current="page">{meta?.name || "…"}</span>
        {readOnly && <span className="ot-badge no-dot">{sid === "builtin" ? tx("Built-in · read-only") : tx("View only")}</span>}
      </nav>
      <div className="map-wrap">
        <div className="map-grid-card">
          <div className="map-grid-bar">
            {pv && pv.sheets.length > 1 && (
              <label className="lib-pick">{tx("Worksheet")}
                <select value={loadingSheet || m.sheet || pv.sheet} onChange={(e) => loadSheet(e.target.value)} disabled={readOnly}>
                  {pv.sheets.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            )}
            <span className="map-hint">{readOnly ? tx("This is how the sheet is laid out. Formulas show as ƒ.") : <>{tx("Click a cell to set")}{" "}<b>{activeLabel || "a field"}</b>{active?.group === "col" ? " " + tx("— any cell in that column") : ""}.</>}</span>
          </div>
          <div className="map-scroll">
            {!pv || loadingSheet ? <div className="skeleton" aria-label={tx("Loading worksheet")} style={{ height: 300, margin: 12 }} /> : (
              <table className="map-grid">
                <thead>
                  <tr><th className="rn" />{pv.columns.map((c) => <th key={c} className={colTags[c] ? "col-mapped" : ""} title={colTags[c] || ""}>{c}{colTags[c] ? ` · ${colTags[c]}` : ""}</th>)}</tr>
                </thead>
                <tbody>
                  {pv.rows.map((row, i) => {
                    const r = i + 1;
                    return (
                      <tr key={r}>
                        <td className="rn">{r}</td>
                        {row.map((v, j) => {
                          const col = pv.columns[j];
                          const ref = `${col}${r}`;
                          const cls = [inTable(r) ? "in-table" : "", inTable(r) && colTags[col] ? "col-mapped" : "",
                            cellTags[ref] ? "mapped" : "", pv.formulas.includes(ref) ? "formula" : ""].join(" ");
                          return (
                            <td key={col} className={cls}>
                              <span className="c" onClick={() => pick(r, col)} title={`${ref}${v ? ` · ${v}` : ""}`}>
                                {pv.formulas.includes(ref) ? `ƒ ${v}` : v}
                                {cellTags[ref] && <span className="map-tag">{cellTags[ref]}</span>}
                              </span>
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
          {pv?.truncated && <div className="map-hint" style={{ padding: "6px 12px" }}><Tx k={"Showing the first <0/> rows × <1/> columns of"} c={[pv.rows.length, pv.columns.length]} />{" "} {pv.max_row} × {pv.max_column}.</div>}
        </div>
        <div className="map-side">
          <div className="scroll">
            <div>
              <div className="lib-section-title">{tx("Line items")}</div>
              <div className="map-rows" style={{ marginBottom: 8 }}>
                <label className="lib-label">{tx("First row")}
                  <input className="ot-input lib-input num" type="number" min="1" value={m.lines.start_row || ""} disabled={readOnly}
                    onFocus={() => setActive({ group: "start", key: "start" })}
                    onChange={(e) => setM({ ...m, lines: { ...m.lines, start_row: e.target.value ? Number(e.target.value) : null } })} />
                </label>
                <label className="lib-label" title={tx("Blank = down to the row before your totals")}>{tx("Last row")}
                  <input className="ot-input lib-input num" type="number" min="1" placeholder={tx("auto")} value={m.lines.end_row || ""} disabled={readOnly}
                    onFocus={() => setActive({ group: "end", key: "end" })}
                    onChange={(e) => setM({ ...m, lines: { ...m.lines, end_row: e.target.value ? Number(e.target.value) : null } })} />
                </label>
              </div>
              {fields.columns.map((k) => <Field key={k} group="col" k={k} label={COLUMN_LABELS[k] || k} value={m.lines.columns[k]} />)}
              <label style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 8, fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)" }}>
                <input type="checkbox" checked={!!m.lines.section_rows} disabled={readOnly} onChange={(e) => setM({ ...m, lines: { ...m.lines, section_rows: e.target.checked } })} />
                {tx("Insert section header rows (from the estimate template)")}
              </label>
              <label className="lib-label" style={{ marginTop: 8 }}>{tx("Unit prices")}
                <select className="ot-input lib-select" value={m.lines.prices || "cost"} disabled={readOnly} onChange={(e) => setM({ ...m, lines: { ...m.lines, prices: e.target.value } })}>
                  <option value="cost">{tx("Cost — markups applied in the totals")}</option>
                  <option value="sell">{tx("Sell — marked up, like the proposal")}</option>
                </select>
              </label>
            </div>
            <div>
              <div className="lib-section-title">{tx("Header cells")}</div>
              {fields.header.map((k) => <Field key={k} group="header" k={k} label={HEADER_LABELS[k] || k} value={m.header[k]} />)}
            </div>
            <div>
              <div className="lib-section-title">{tx("Totals")}</div>
              <label style={{ display: "flex", gap: 8, alignItems: "center", fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)", marginBottom: 4 }}>
                <input type="radio" name="tmode" checked={m.totals.mode !== "cells"} disabled={readOnly} onChange={() => setM({ ...m, totals: { ...m.totals, mode: "formulas" } })} />
                {tx("Let my sheet's formulas compute them")}
              </label>
              <label style={{ display: "flex", gap: 8, alignItems: "center", fontFamily: "var(--f-body)", fontSize: 13, color: "var(--ink-soft)" }}>
                <input type="radio" name="tmode" checked={m.totals.mode === "cells"} disabled={readOnly} onChange={() => setM({ ...m, totals: { ...m.totals, mode: "cells" } })} />
                {tx("Write the totals into cells")}
              </label>
              {m.totals.mode === "cells" && <div style={{ marginTop: 6 }}>{fields.totals.map((k) => <Field key={k} group="total" k={k} label={TOTAL_LABELS[k] || k} value={m.totals.cells[k]} />)}</div>}
            </div>
            <div className="map-hint" style={{ lineHeight: 1.5 }}>
              {tx("A cell that already holds a formula is never overwritten. Values left in the line table from an old job are cleared on export. Lines that don't fit go to an “Overflow lines” tab — rows are never inserted.")}
            </div>
          </div>
          <div className="foot">
            <button className="ot-btn ot-btn-sm" onClick={onClose}>{readOnly ? tx("Close") : tx("Cancel")}</button>
            {!readOnly && <button className="ot-btn ot-btn-sm ot-btn-primary" disabled={saving || !!loadingSheet || !m.lines.start_row || !m.lines.columns.description} onClick={save}>{saving ? tx("Saving…") : tx("Save mapping")}</button>}
          </div>
        </div>
      </div>
    </div>
  );
}

// ── shared template list ─────────────────────────────────────────────────────

function TemplateList({ rows, sel, setSel, canEdit, onNew }) {
  return (
    <div className="tpl-list">
      {rows.map((t) => (
        <button key={t.id} className="tpl-item" aria-current={sel === t.id} onClick={() => setSel(t.id)}>
          <span className="t">{templateName(t)}{t.default && <span className="ot-badge is-info">{tx("Default")}</span>}</span>
          <span className="d">{t.builtin ? tx("Built-in") : tx("Edited {{date}}{{v1}}", { date: fmtDate(t.updated_at), v1: t.updated_by ? ` · ${t.updated_by}` : "" })}</span>
        </button>
      ))}
      {canEdit && <div className="tpl-new"><button className="ot-btn ot-btn-sm" style={{ width: "100%" }} onClick={onNew}>{tx("+ New from the standard")}</button></div>}
    </div>
  );
}

function useTemplateRows(lib, kind) {
  const rows = lib.templates[kind];
  const [sel, setSel] = useState(() => (rows.find((t) => t.default) || rows[0]).id);
  const current = rows.find((t) => t.id === sel) || rows[0];
  return { rows, sel: current.id, setSel, current };
}

function EditorBar({ t, kind, canEdit, dirty, saving, onSave, reload, setSel }) {
  const dup = async () => {
    try {
      const n = await api.libraryCreateTemplate(kind, { from: t.id });
      await reload(); setSel(n.id);
      setMsg({ tone: "positive", text: tx("Copied to “{{name}}” — edit away.", { name: n.name }) });
    } catch (e) { setMsg({ tone: "danger", text: e.message }); }
  };
  const del = async () => {
    if (!await confirmDialog({ title: tx("Delete “{{name}}”?", { name: t.name }), body: tx("Projects that picked it go back to the company default."), confirmLabel: tx("Delete"), tone: "danger" })) return;
    try { await api.libraryDeleteTemplate(kind, t.id); await reload(); setSel("builtin"); } catch (e) { setMsg({ tone: "danger", text: e.message }); }
  };
  const makeDefault = async () => {
    try { await api.librarySetDefault(kind, t.id); await reload(); setMsg({ tone: "positive", text: tx("“{{name}}” is now the default for new exports.", { name: t.name }) }); } catch (e) { setMsg({ tone: "danger", text: e.message }); }
  };
  return (
    <div className="bar">
      {t.builtin && <span className="ot-badge no-dot">{tx("Built-in · read-only")}</span>}
      {t.default && <span className="ot-badge is-info">{tx("Company default")}</span>}
      <span style={{ marginLeft: "auto" }} />
      <TemplateTransfer kind={kind} template={t} canEdit={canEdit} disabled={saving || dirty}
        onImported={async (row) => { await reload(); setSel(row.id); }} />
      {canEdit && !t.default && <button className="ot-btn ot-btn-sm" onClick={makeDefault}>{tx("Make default")}</button>}
      {canEdit && <button className="ot-btn ot-btn-sm" onClick={dup}>{tx("Duplicate")}</button>}
      {canEdit && !t.builtin && <button className="ot-btn ot-btn-sm ot-btn-danger" onClick={del}>{tx("Delete")}</button>}
      {canEdit && !t.builtin && <button className="ot-btn ot-btn-sm ot-btn-primary" disabled={!dirty || saving} onClick={onSave}>{saving ? tx("Saving…") : dirty ? tx("Save") : tx("Saved")}</button>}
    </div>
  );
}

// ── estimate templates ───────────────────────────────────────────────────────

// what each estimate line kind is called; the floor-covering kinds show only when the company bids flooring (or a
// section already uses one)
const ROLE_WORDS = { finish: "primary material", base: "base", trim: "trim", transition: "transitions", adhesive: "adhesive", primer: "primer",
  prep: "prep", sundry: "supporting materials", weld_rod: "weld rod", labor: "labor", addon: "add-ons", equipment: "equipment", subcontract: "subcontract", other: "other" };
const FLOORING_ROLES = new Set(["base", "trim", "transition", "adhesive", "primer", "prep", "weld_rod"]);

function EstimateTemplates({ lib, canEdit, reload }) {
  const flooring = useSuite("flooring");
  const { rows, sel, setSel, current } = useTemplateRows(lib, "estimate");
  const [draft, setDraft] = useState(current);
  const [saving, setSaving] = useState(false);
  useEffect(() => { setDraft(structuredClone(current)); }, [current]);
  const ro = !canEdit || current.builtin;
  const dirty = JSON.stringify(draft) !== JSON.stringify(current);
  const meta = lib.estimate;
  const set = (patch) => setDraft((d) => ({ ...d, ...patch }));
  const setSection = (i, patch) => set({ sections: draft.sections.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const setItem = (i, patch) => set({ items: draft.items.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const num = (v) => (v === "" || v == null ? null : Number(v));

  async function save() {
    setSaving(true);
    try { await api.librarySaveTemplate("estimate", draft.id, draft); await reload(); setMsg({ tone: "positive", text: tx("Estimate template saved.") }); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setSaving(false);
  }
  const onNew = async () => {
    try { const n = await api.libraryCreateTemplate("estimate", { from: "builtin", name: "New estimate template" }); await reload(); setSel(n.id); } catch (e) { setMsg({ tone: "danger", text: e.message }); }
  };
  if (!draft) return null;
  return (
    <div className="tpl-wrap">
      <TemplateList rows={rows} sel={sel} setSel={setSel} canEdit={canEdit} onNew={onNew} />
      <div className="tpl-editor">
        <EditorBar t={current} kind="estimate" canEdit={canEdit} dirty={dirty} saving={saving} onSave={save} reload={reload} setSel={setSel} />
        <div style={{ display: "grid", gridTemplateColumns: "1fr 2fr", gap: 12 }}>
          <label className="lib-label">{tx("Name")}<input className="ot-input lib-input" value={draft.name} disabled={ro} onChange={(e) => set({ name: e.target.value })} /></label>
          <label className="lib-label">{tx("Description")}<input className="ot-input lib-input" value={draft.description || ""} disabled={ro} onChange={(e) => set({ description: e.target.value })} /></label>
        </div>
        <div>
          <div className="lib-section-title">{tx("Markups & rounding")}</div>
          <div className="tpl-markups">
            {MARKUP_LABELS.map(([k, label]) => (
              <label key={k} className="lib-label">{label}
                <DecimalInput className="ot-input lib-input num" percent max={k.includes("margin") ? 95 : 100} disabled={ro}
                  value={draft.markups?.[k] ?? ""} placeholder={tx("Project's")} onChange={(v) => {
                    if (v !== "" && !Number.isFinite(Number(v))) return;   // not one number: the box says so, nothing is kept
                    const markups = { ...draft.markups };
                    if (v === "") delete markups[k];
                    else markups[k] = num(v);
                    set({ markups });
                  }} />
              </label>
            ))}
            <label className="lib-label">{tx("Round bid up to")}
              <select className="ot-input lib-select" disabled={ro} value={draft.rounding?.round_to ?? ""} onChange={(e) => set({ rounding: e.target.value === "" ? {} : { round_to: Number(e.target.value) } })}>
                <option value="">{tx("The project's setting")}</option>
                {meta.round_to.map((v) => <option key={v} value={v}>{v ? formatCurrency(v, "USD", { minimumFractionDigits: 0, maximumFractionDigits: 2 }) : tx("No rounding")}</option>)}
              </select>
            </label>
          </div>
          <div className="map-hint" style={{ marginTop: 6 }}>{tx("A blank rate keeps the project's own (company defaults: 08 Pricing rules); enter 0 to explicitly turn off a rate. Margins are gross margin per section (bid = cost ÷ (1 − m)). Overhead and contingency are on direct cost; bond is on the bid before it. Tax applies to the material bid.")}</div>
        </div>
        <div>
          <div className="lib-section-title">{tx("Sections · which estimate lines each one groups")}</div>
          <table className="tpl-table">
            <thead><tr><th style={{ width: "32%" }}>{tx("Section")}</th><th>{tx("Lines it takes")}</th><th style={{ width: 30 }} /></tr></thead>
            <tbody>
              {draft.sections.map((s, i) => (
                <tr key={i}>
                  <td><input className="ot-input lib-input" value={s.name} disabled={ro} onChange={(e) => setSection(i, { name: e.target.value })} /></td>
                  <td><div className="tpl-roles">{meta.roles.filter((r) => flooring || !FLOORING_ROLES.has(r) || s.roles.includes(r)).map((r) => (
                    <button key={r} className="tpl-role" aria-pressed={s.roles.includes(r)} disabled={ro}
                      onClick={() => setSection(i, { roles: s.roles.includes(r) ? s.roles.filter((x) => x !== r) : [...s.roles, r] })}>{ROLE_WORDS[r] || r.replace("_", " ")}</button>
                  ))}</div></td>
                  <td>{!ro && <button className="ot-btn ot-btn-sm ot-btn-ghost" title={tx("Remove section")} aria-label={tx("Remove section {{v1}}", { v1: s.name || i + 1 })} onClick={() => set({ sections: draft.sections.filter((_, j) => j !== i) })}>×</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!ro && <button className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => set({ sections: [...draft.sections, { name: "New section", roles: [] }] })}>{tx("+ section")}</button>}
        </div>
        <div>
          <div className="lib-section-title">{tx("Default lines · added as add-ons when the template is applied")}</div>
          {draft.items.length === 0 && <div className="map-hint" style={{ marginBottom: 6 }}><Tx k={"None yet. Add the costs every job carries — supervision, protection, mobilization. A quantity can be a formula over the takeoff, e.g. <0>ceil(area_sf / 2500)</0>"} c={[<code />]} />.</div>}
          {draft.items.length > 0 && (
            <table className="tpl-table">
              <thead><tr><th>{tx("Line")}</th><th>{tx("Section")}</th><th>{tx("Unit")}</th><th>{tx("Qty")}</th><th>{tx("or formula")}</th><th>{tx("Unit cost")}</th><th>{tx("Cost category")}</th><th /></tr></thead>
              <tbody>
                {draft.items.map((it, i) => (
                  <tr key={i}>
                    <td><input className="ot-input lib-input" value={it.name} disabled={ro} onChange={(e) => setItem(i, { name: e.target.value })} /></td>
                    <td><select className="ot-input lib-select" value={it.section || ""} disabled={ro} onChange={(e) => setItem(i, { section: e.target.value })}>
                      <option value="">—</option>{draft.sections.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}</select></td>
                    <td><select className="ot-input lib-select" value={it.unit} disabled={ro} onChange={(e) => setItem(i, { unit: e.target.value })}>{meta.units.map((u) => <option key={u}>{u}</option>)}</select></td>
                    <td style={{ width: 72 }}><input className="ot-input lib-input num" type="number" min="0" value={it.qty ?? ""} disabled={ro || !!it.qty_formula} onChange={(e) => setItem(i, { qty: num(e.target.value) })} /></td>
                    <td><input className="ot-input lib-input num" placeholder={meta.formula_names[0]} value={it.qty_formula || ""} disabled={ro} title={tx("Names: {{formula_names2}} · ceil floor round min max", { formula_names2: meta.formula_names.join(", ") })} onChange={(e) => setItem(i, { qty_formula: e.target.value })} /></td>
                    <td style={{ width: 90 }}><DecimalInput className="ot-input lib-input num" aria-label={tx("Unit cost for {{v1}}", { v1: it.name || i + 1 })} value={it.unit_cost ?? ""} disabled={ro} onChange={(v) => { if (v === "" || Number.isFinite(Number(v))) setItem(i, { unit_cost: num(v) }); }} /></td>
                    <td><select className="ot-input lib-select" value={it.cost_section} disabled={ro} onChange={(e) => setItem(i, { cost_section: e.target.value })}><option value="labor">{tx("Labor")}</option><option value="material">{tx("Material")}</option><option value="equipment">{tx("Equipment")}</option><option value="subcontract">{tx("Subcontract")}</option><option value="other">{tx("Other")}</option></select></td>
                    <td>{!ro && <button className="ot-btn ot-btn-sm ot-btn-ghost" aria-label={tx("Remove default line {{v1}}", { v1: it.name || i + 1 })} onClick={() => set({ items: draft.items.filter((_, j) => j !== i) })}>×</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {!ro && <button className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => set({ items: [...draft.items, { name: "", section: draft.sections.at(-1)?.name || "", unit: "ls", qty: 1, qty_formula: "", unit_cost: null, cost_section: "labor", note: "" }] })}>{tx("+ default line")}</button>}
        </div>
      </div>
    </div>
  );
}

// ── proposal + RFI templates ─────────────────────────────────────────────────

function DocTemplates({ kind, lib, canEdit, reload }) {
  const { rows, sel, setSel, current } = useTemplateRows(lib, kind);
  const [draft, setDraft] = useState(current);
  const [saving, setSaving] = useState(false);
  const [preview, setPreview] = useState(null);
  const ta = useRef(null);
  useEffect(() => { setDraft(structuredClone(current)); }, [current]);
  const ro = !canEdit || current.builtin;
  const dirty = JSON.stringify(draft) !== JSON.stringify(current);
  const fields = lib.fields[kind];

  // live preview — debounced so typing stays smooth; the server renders with sample data
  useEffect(() => {
    if (!draft) return undefined;
    const h = setTimeout(() => {
      api.libraryPreviewTemplate(kind, draft).then(setPreview).catch((e) => setPreview({ html: "", error: e.message }));
    }, 350);
    return () => clearTimeout(h);
  }, [kind, draft]);

  function insert(name) {
    if (ro) return;
    const el = ta.current;
    const token = `{{${name}}}`;
    const body = draft.body || "";
    const a = el ? el.selectionStart : body.length, b = el ? el.selectionEnd : body.length;
    const blockish = fields[name]?.startsWith("BLOCK");
    const ins = blockish && a > 0 && body[a - 1] !== "\n" ? `\n${token}\n` : token;
    setDraft({ ...draft, body: body.slice(0, a) + ins + body.slice(b) });
    requestAnimationFrame(() => { if (el) { el.focus(); el.selectionStart = el.selectionEnd = a + ins.length; } });
  }
  async function save() {
    setSaving(true);
    try { await api.librarySaveTemplate(kind, draft.id, draft); await reload(); setMsg({ tone: "positive", text: tx("{{v1}} template saved.", { v1: kind === "rfi" ? tx("RFI") : tx("Proposal") }) }); }
    catch (e) { setMsg({ tone: "danger", text: e.message }); }
    setSaving(false);
  }
  const onNew = async () => {
    try { const n = await api.libraryCreateTemplate(kind, { from: "builtin", name: `New ${kind === "rfi" ? "RFI" : "proposal"} template` }); await reload(); setSel(n.id); } catch (e) { setMsg({ tone: "danger", text: e.message }); }
  };
  if (!draft) return null;
  const scalar = Object.entries(fields).filter(([, d]) => !d.startsWith("BLOCK"));
  const blocks = Object.entries(fields).filter(([, d]) => d.startsWith("BLOCK"));
  // A proposal template is built from sections with toggles and a detail level (audit #74); the raw template code is
  // the Advanced option. Templates saved before the builder (body, no layout) open in Advanced, unchanged.
  const layout = kind === "proposal" ? layoutOf(draft) : null;
  async function editAsCode() {
    if (!await confirmDialog({ title: tx("Edit this template as code?"), confirmLabel: tx("Edit as code"),
      body: tx("Its sections become template code you edit directly, for full control of the wording and order. The section toggles stop applying to this template; duplicate the standard proposal to get them back.") })) return;
    setDraft(asAdvanced(draft, preview?.body));
  }
  return (
    <div className="tpl-wrap">
      <TemplateList rows={rows} sel={sel} setSel={setSel} canEdit={canEdit} onNew={onNew} />
      <div className="tpl-editor">
        <EditorBar t={current} kind={kind} canEdit={canEdit} dirty={dirty} saving={saving} onSave={save} reload={reload} setSel={setSel} />
        <div style={{ display: "grid", gridTemplateColumns: kind === "rfi" ? "1.2fr 1fr 1.4fr" : "1.4fr 1fr", gap: 12 }}>
          <label className="lib-label">{tx("Name")}<input className="ot-input lib-input" value={draft.name} disabled={ro} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
          {kind === "proposal" && <label className="lib-label">{tx("Document title")}<input className="ot-input lib-input" value={draft.doc_title || ""} disabled={ro} onChange={(e) => setDraft({ ...draft, doc_title: e.target.value })} /></label>}
          {kind === "rfi" && <label className="lib-label" title={tx("{{n}} is the sequence; {{n:03}} pads it to 001")}>{tx("Number format")}<input className="ot-input lib-input num" value={draft.numbering || ""} disabled={ro} onChange={(e) => setDraft({ ...draft, numbering: e.target.value })} /></label>}
          {kind === "rfi" && <label className="lib-label">{tx("Email subject")}<input className="ot-input lib-input num" value={draft.subject || ""} disabled={ro} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} /></label>}
        </div>
        {kind === "rfi" && (
          <label className="lib-label">{tx("Distribution list · one per line")}
            <textarea className="ot-input lib-textarea" rows={2} disabled={ro} value={(draft.distribution || []).join("\n")}
              onChange={(e) => setDraft({ ...draft, distribution: e.target.value.split("\n") })} placeholder={tx("Architect of record\nOwner's representative")} />
          </label>
        )}
        <div className="tpl-split">
          {layout ? (
          <div style={{ display: "flex", flexDirection: "column", gap: "var(--sp-3)", minWidth: 0 }}>
            <fieldset disabled={ro} style={{ border: 0, padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: "var(--sp-2)" }}>
              <legend className="lib-section-title">{tx("Sections the proposal prints")}</legend>
              {PROPOSAL_SECTIONS.map((sec) => (
                <label key={sec.key} style={{ display: "flex", alignItems: "center", gap: "var(--sp-2)", minHeight: 28, color: sec.fixed ? "var(--ink-muted)" : "var(--ink)" }}>
                  <input type="checkbox" checked={!!layout.sections[sec.key]} disabled={ro || sec.fixed} onChange={(e) => setDraft(withSection(draft, sec.key, e.target.checked))} />
                  {sec.label}{sec.fixed && <span className="map-hint">{" "}{tx("· always printed")}</span>}
                </label>
              ))}
            </fieldset>
            <label className="lib-label">{tx("Price detail")}
              <select className="ot-input lib-input" value={layout.detail} disabled={ro} onChange={(e) => setDraft(withDetail(draft, e.target.value))}>
                {Object.entries(DETAIL_LEVELS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            </label>
            <div className="map-hint" style={{ lineHeight: 1.55 }}>
              <Tx k={"Projects can switch sections on and off for one bid (Bid & proposal › Build). Logo, company details and terms come from the one company profile in <0>Settings › Company</0>"} c={[<Link className="ot-link" to="/library#company" />]} />.
            </div>
            <div className="map-hint">{tx("They print in the order listed. To reorder them or change the wording, edit the template as code.")}</div>
            {!ro && <div><button type="button" className="ot-btn ot-btn-sm" onClick={editAsCode} title={tx("Write the template's wording, order and merge fields yourself")}>{tx("Advanced: edit as code")}</button></div>}
            {ro && <div className="map-hint">{tx("Built-in templates are read-only: Duplicate it to change the sections.")}</div>}
          </div>
          ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10, minWidth: 0 }}>
            {kind === "proposal" && <div className="map-hint"><Tx k={"<0>Advanced</0> This template is written as code. To use the section builder, duplicate the standard proposal."} c={[<span className="ot-badge no-dot" />]} /></div>}
            <div>
              <div className="lib-section-title">{tx("Merge fields · click to insert")}</div>
              <div className="tpl-fields">{scalar.map(([k, d]) => <button key={k} className="tpl-chip" title={d} disabled={ro} onClick={() => insert(k)}>{k}</button>)}</div>
              <div className="tpl-fields" style={{ marginTop: 6 }}>{blocks.map(([k, d]) => <button key={k} className="tpl-chip block" title={d.replace("BLOCK · ", "")} disabled={ro} onClick={() => insert(k)}>{k}</button>)}</div>
            </div>
            <textarea ref={ta} id="lib-tpl-body" className="ot-input lib-textarea code" spellCheck={false} readOnly={ro} value={draft.body || ""} aria-label={tx("Template body")}
              onChange={(e) => setDraft({ ...draft, body: e.target.value })} />
            <div className="map-hint" style={{ lineHeight: 1.55 }}>
              <Tx k={"<0># Heading</0>, <1>- bullet</1>, <2>**bold**</2>, <3/> rule. Green fields are blocks — put them on their own line. Wrap text in <4/> to print it only when the field has a value."} c={[<code />, <code />, <code />, <code>---</code>, <code>{"{{#field}} … {{/field}}"}</code>]} />
            </div>
          </div>
          )}
          <div style={{ minWidth: 0 }}>
            <div className="tpl-preview-head"><span>{tx("Sample preview · your company and trades")}</span>{preview?.unknown?.length > 0 && <span style={{ color: "var(--c-warning)", textTransform: "none", letterSpacing: 0 }}>{tx("Unknown:")}{" "}{preview.unknown.map((u) => `{{${u}}}`).join(", ")}</span>}</div>
            {preview?.error ? <Notice tone="warn">{preview.error}</Notice>
              : <iframe className="tpl-preview" title={tx("Template preview")} sandbox="" srcDoc={preview?.html || ""} />}
            {kind === "rfi" && preview?.text && (
              <>
                <div className="tpl-preview-head" style={{ marginTop: 10 }}><span>{tx("Email draft ·")}{" "}{preview.subject}</span></div>
                <pre className="tpl-mail">{preview.text}</pre>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ── letterhead ───────────────────────────────────────────────────────────────

function Letterhead({ canEdit }) {
  // The ONE company profile (audit #74): logo, company details, terms and warranty are all set in Settings → Company;
  // proposals and RFIs print them. This card shows what prints and links there — nothing here is a second copy.
  const [s, setS] = useState(null);
  useEffect(() => { api.getSettings().then(setS).catch(() => setS({})); }, []);
  const logo = s?.company_logo || "";
  return (
    <div className="ot-card lib-card">
      <div className="lh-box">
        <div className="lh-frame">
          {s == null ? <div className="skeleton" style={{ width: 160, height: 60 }} />
            : logo ? <img src={logo} alt={tx("Company logo")} />
            : <span className="lib-muted-13">{tx("No logo yet")}</span>}
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8, flex: 1, minWidth: 240 }}>
          <div style={{ fontFamily: "var(--f-body)", fontSize: 15.5, fontWeight: 600, color: "var(--ink)" }}><Tx k={"Company profile <0>Company-wide</0>"} c={[<span className="ot-badge no-dot" />]} /></div>
          <div className="map-hint" style={{ lineHeight: 1.55 }}>
            <Tx k={"Every proposal and RFI prints your logo beside the company name, address and phone, and the proposal ends with your terms and warranty. They are kept in one place, <0>Settings → Company</0>, the same logo the workspace shows."} c={[<b />]} />
            {s && !logo && " " + tx("Until there is one, the letterhead is the company name alone.")}
          </div>
          {s && (
            <div className="map-hint" style={{ fontSize: 13 }}>
              {[s.company_name, s.company_contact, s.company_address, [s.company_phone, s.company_email].filter(Boolean).join(" · ")].filter(Boolean).join(" — ") || tx("No company details yet.")}
              <br /><Tx k={"Terms: <0/> · warranty: <1/> · license:"} c={[s.terms_text ? "set" : "none", s.warranty_text ? "set" : "none"]} />{" "} {s.company_license || "none"}
            </div>
          )}
          {canEdit && <div><Link className="ot-btn ot-btn-sm" to="/library#company">{logo ? tx("Edit the company profile") : tx("Add a logo and company details")}</Link></div>}
        </div>
      </div>
    </div>
  );
}
