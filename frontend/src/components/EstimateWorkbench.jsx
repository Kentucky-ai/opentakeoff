// The estimate grid (redesign v2 §4, 03 Estimate). Rebuilt on the set's `.set-table`: one dense, scannable sheet of
// lines grouped by trade (or cost code, area, sheet, condition), material / labor / other side by side with labor hours,
// quantity and unit cost typed in place (no pop-ups), overrides marked ◆ with the takeoff value beside them, and each
// line's state — Draft · Needs review △ · Reviewed (stamp). A review queue moves with J / K (Enter opens the line, R
// marks it reviewed), selected lines get a glass bulk bar, and one Inspector shows a line's details, its source (to the
// canvas and back), its history and the price item it uses. It replaced (audit 3.2): ~4 rows under three sticky bands,
// a provenance paragraph and nine controls on every row, the "Choose labor item" popover over the sidebar with a
// non-link "Open the cost library", "Edit quantities & build-ups" leaving for the canvas without a word, and columns
// the assistant clipped. A $1 placeholder never reads as a price: its cells say "placeholder" and the total says
// "Not priced".
//
// Every dollar comes from the priced estimate (backend pricing.price_model); nothing is re-priced in the browser.
// Writes go through the same /edit targets as before (line_override, line_review, labor_binding, cost_code_override,
// labor_override / finish_price / installed_price).
import { SetupLaborRateButton, WorkerLaborRateChoice } from "./ReadinessPanel.jsx";
import LaborRateOffer from "./LaborRateOffer.jsx";
import { SETUP_LABOR_HREF, lineSetupOffer, lineTwinOffer, offerWords } from "../lib/laborOffer.js";
import { rankForLine } from "../lib/libraryCodePrice.js";
import { Fragment, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import CostCodeSelect from "./CostCodeSelect.jsx";   // the company's trades first (e2e P1-11)
import { Link, useLocation } from "react-router";
import { projectPath } from "../lib/projectNav.js";
import { estimateView, lineTagLabel } from "../lib/estimateView.js";
import { metricLine, metricMeasured, storedLine, toShownRate, toStoredQty, toStoredRate } from "../lib/units.js";
import { ADD_LINE_KEYS, isAddLineKey } from "../lib/addLineShortcut.js";
import { formatDay, formatMoney, formatUnitMoney } from "../lib/displayFormat.js";
import { askEstimatingAssistant, coverageLookupPrompt } from "../lib/estimatingWorkspace.js";
import { measuredAreaWalk } from "../lib/schedulePlan.js";
import { requestOpenEvidence } from "../lib/assistantContext.js";
import { encodeFocus } from "../lib/decisionFocus.js";
import { hasUnassignedWork, cellCommits, addonFigureOk, tabRows, linesSubtotal, lineUnit, perUnitText, addLineTrade, bidTotalShows, bookItemFor, groupReviewWord, lineStateWord, measuredOnText, measuredWords, qtyFromWord, showFirstPricing, costColumn, costTiles, filterLines, isFurnishedByOthers, lineNeedsPrice, lineNeedsQty, lineStatus, nextCell, outlierLines, parsePastedPrices, placeholderSummary, priceSanity, priceSourceWords, pricedShare, rateCellText, rateKind, ratePlaces, reconcileEstimate, rememberBody, shownQty, typedQtyText, bidCardSteps, conditionCountOf, amountGaps, needWords, conditionMeasured, typedQtyRefusal, qtyRefusalText, quantityQuestion, rateSanity, addLineTradeOptions, pricedShareWords, laborShare, rememberSkip } from "../lib/estimateGrid.js";
import { priceAge } from "../lib/priceAge.js";
import { pendingForTag, reviewLink, waitingText, waitingWithoutLines } from "../lib/estimateReviewQueue.js";
import { estimateNeeds, groupRows, hasEstimateRows, lineState } from "../lib/projectWorkspace.js";
import { scopeCiteHref } from "../lib/docSources.js";
import { sheetLabelForKey, sourceFileLine, sourceSheetLabel } from "../lib/projectNav.js";
import usePlanSheets from "../hooks/usePlanSheets.js";
import SourceSheetThumb from "./SourceSheetThumb.jsx";
import { confirmDialog } from "../lib/dialogs.js";
import { keepAllTarget } from "../lib/proposalReview.js";
import { keepSuggestions } from "./assistant/keepSuggestions.js";
import { toast } from "../lib/toast.js";
import { plural } from "../lib/vocabulary.js";
import { Icon } from "../brand/icons.jsx";
import { Delta, GlassBar, GlassButton, GlassRule, Inspector, Stamp, StatusMark } from "./set/index.js";
import LineProvenance from "./LineProvenance.jsx";
import EstimateTabsRow from "./EstimateTabsRow.jsx";
import { AddLineEditor } from "./EstimateAddLine.jsx";
import { ProjectMenu } from "../pages/project/Workspace.jsx";
import { useLayoutEffect } from "react";
import { fitColumns, markScrollEdges } from "../lib/fitColumns.js";
import { parseAmountText } from "../lib/numericInput.js";
import { scrollBehavior } from "../lib/motion.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { tradeLabelText } from "../lib/tradeWords.js";

export { rateKind };

/** Within a group, an item's labor follows its material as a sub-line (one item, its two cost halves), never a second
 *  row that repeats the name. A labor row is paired with the first material row of the same condition and name. */
export function pairRows(rows) {
  const keyOf = (r) => `${r.finish_tag || ""}|${r.description || r.item}`;
  const labor = new Map();
  for (const r of rows) if (costColumn(r) === "labor") { const k = keyOf(r); if (!labor.has(k)) labor.set(k, r); }
  const out = [], used = new Set();
  for (const r of rows) {
    if (used.has(r.id)) continue;
    if (costColumn(r) === "labor" && rows.some((m) => costColumn(m) !== "labor" && keyOf(m) === keyOf(r) && !used.has(m.id))) continue;  // placed under its material
    out.push(r); used.add(r.id);
    const twin = costColumn(r) !== "labor" ? labor.get(keyOf(r)) : null;
    if (twin && !used.has(twin.id)) { out.push({ ...twin, _sub: true }); used.add(twin.id); out[out.length - 2] = { ...r, _twin: true }; }
  }
  return out;
}

const norm = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");   // pricing._norm
const num = parseAmountText;   // a decimal comma is refused, never read as thousands (lib/numericInput.js)
// a quantity prints with thousands separators and at most two decimals, exactly the figure its amount is computed from
// (lib/estimateGrid.js reconcileEstimate); a unit cost with the decimals it has (2 to 4)
const fmtQty = (v) => (v == null ? "—" : shownQty(v).toLocaleString(appLocale(), { maximumFractionDigits: 2 }));
// labor hours: always two decimals, grouped (e2e4: "2.7", "6", "95.2" side by side)
const HRS = { minimumFractionDigits: 2, maximumFractionDigits: 2 };
const fmtHrs = (v) => (v == null ? "—" : Number(v).toLocaleString(appLocale(), HRS));
const qtyText = (v) => (v == null ? "" : fmtQty(v));
// a quantity the estimator typed keeps every decimal typed in its cell (lib/estimateGrid.js typedQtyText); a measured
// one prints as the grid prints it
const typedQty = (v) => typedQtyText(v);
// a converted (metric) row's quantity is a conversion, not what was typed: it prints as every converted quantity does.
// A typed quantity (pricing qty_typed: the line's own, or the material's a labor line typed on it carries) prints as it
// is priced, to its typed decimals (owner E2)
const typedShown = (row) => ((row.qty_override || row.qty_typed) && !row.stored ? typedQty : qtyText);
const lineQtyText = (row) => (row.qty == null ? "—" : typedShown(row)(row.qty));
// a library add-on's typed net, before the waste it is bought with (pricing base_qty_typed)
const baseQtyText = (row) => (row.base_qty_typed && !row.stored ? typedQty(row.base_qty) : fmtQty(row.base_qty));
const COLS = { qty: 0, rate: 1, labor: 2 };   // labor: the labor typed on a takeoff material line
// the Show lines menu's words, said in the app's language when it opens (es / de: "Por trade", "Von trade", "Needs review △")
const GROUPS = [["trade", () => tx("By trade")], ["code", () => tx("By cost code")], ["area", () => tx("By area")], ["sheet", () => tx("By sheet")], ["condition", () => tx("By condition")]];
const SHOWS = [["", () => tx("Every line")], ["review", () => tx("Needs review △")], ["unreviewed", () => tx("Not reviewed")], ["placeholder", () => tx("At the $1 placeholder")],
  ["attention", () => tx("Needs a price or quantity")], ["answered", () => tx("Touched by an answer")], ["sample", () => tx("Sample prices")]];
const isPlaceholder = (r) => r.matched_by === "stub";

// One typed cell (quantity or unit cost), styled as the cell itself until focused. It stays mounted through a re-price
// and takes the saved value only while nobody is typing in it. Commits on blur or Enter; Esc puts the value back.
// Only what the person typed is committed: a cell they merely passed through (Enter or an arrow moved focus into it)
// takes the saved value on blur, even when another edit changed it meanwhile — a library item's material and labor
// rows share one quantity, and the labor cell used to write its stale figure back.
// A refused figure (a negative, letters, "1e9") says why under the cell, not only with a red outline (live test 81).
function Cell({ value, onCommit, label, error, grid, placeholder, title, format = qtyText, ...props }) {
  const ref = useRef(null), typed = useRef(false);
  const errId = useId();
  useEffect(() => { const el = ref.current; if (el && (document.activeElement !== el || !typed.current)) el.value = format(value); }, [value]); // eslint-disable-line react-hooks/exhaustive-deps
  return <><input ref={ref} type="text" inputMode="decimal" className={`eg-cell-input ot-grid-cell${error ? " is-error" : ""}`} defaultValue={format(value)} aria-label={label}
    aria-invalid={!!error} aria-describedby={error ? errId : undefined} title={error || title || undefined} placeholder={placeholder} data-grid-row={grid?.[0]} data-grid-col={grid?.[1]} {...props}
    // the first click into a cell selects its figure, so typing replaces it (e2e3 #56: "1.85" + typed "129510" read
    // $129,510.85); a click in a cell already being edited places the caret as usual
    onMouseDown={(e) => { const el = e.currentTarget; if (e.button === 0 && document.activeElement !== el) { e.preventDefault(); el.focus(); el.select(); } }}
    onFocus={() => { typed.current = false; }} onInput={() => { typed.current = true; }}
    onKeyDown={(e) => { if (e.key === "Escape") { e.currentTarget.value = format(value); typed.current = false; e.currentTarget.blur(); e.stopPropagation(); } }}
    onBlur={(e) => {
      if (!typed.current) { e.target.value = format(value); return; }
      typed.current = false;
      if (e.target.value.trim() === format(value)) return;
      const v = num(e.target.value);
      if (cellCommits(v, value)) onCommit(v, e.target);
      else e.target.value = format(value);   // "1.5" for 1.50: the same figure, printed the grid's way
    }} />{error && <span className="eg-cell-error" id={errId} role="alert">{error}</span>}</>;
}

// What a line is called: the estimator's own words, else its item — except a line that is only its tag ("E1", a condition
// taken in from a schedule with nothing priced on it yet) reads as the schedule row says it ("2x2 LED flat panel")
const normWords = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");
const lineName = (row) => row.description || (row.schedule_text && row.item === row.finish_tag ? row.schedule_text : row.item);

// Close Library items for a line that still needs a price (up to three, unit converted by the server): one click uses it.
// The row sits under the line while its price cell is being edited; its buttons keep the cell's focus on press.
function SimilarPrices({ row, kind, cols, money, onUse, onLeave }) {
  const [items, setItems] = useState(null);
  const category = kind === "labor" ? "labor" : "material";
  useEffect(() => {
    let live = true;
    api.similarItems({ name: lineName(row), unit: row.unit, category, limit: 3 }).then((r) => { if (live) setItems(r.items || []); }).catch(() => { if (live) setItems([]); });
    return () => { live = false; };
  }, [row.item, row.description, row.schedule_text, row.unit, category]);
  const shown = (items || []).filter((i) => (i.converted_cost ?? i.unit_cost) != null);
  if (!shown.length) return null;
  return (
    <tr className="eg-add-row" data-eg-similar={row.id}>
      <td colSpan={cols} data-wrap="">
        <div className="eg-similar" role="group" aria-label={tx("Close items in your Library")}
          onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget) && !e.relatedTarget?.closest?.(`[data-eg-rate="${row.id}"]`)) onLeave(); }}>
          <span className="set-label">{tx("Close in your Library")}</span>
          {shown.map((i) => {
            const price = i.converted_cost ?? i.unit_cost, unit = i.converted_unit || i.unit || row.unit;
            const age = priceAge(i);
            return (
              <button key={i.id} type="button" className="ot-btn ot-btn-sm" title={i.why || undefined} onMouseDown={(e) => e.preventDefault()} onClick={() => onUse(price, i)}>
                <b>{i.name}</b>{" "}{money(price)}/{unit}{i.why ? <span className="eg-similar-why">{i.why}</span> : null}{(i.old ?? age.old) && <span className="ot-badge is-warning no-dot">{tx("Old price")}</span>}
              </button>);
          })}
        </div>
      </td>
    </tr>
  );
}

// "Work out labor": one sentence about the crew gives the labor price per unit, with the math shown; one button uses it.
function LaborSentence({ row, onUse, unitMoney }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  async function work() {
    if (!text.trim()) return;
    setBusy(true); setRes(null);
    try { setRes(await api.laborSentence(text.trim())); } catch (e) { toast.error(e.message); }
    setBusy(false);
  }
  const ready = res?.ok && Number.isFinite(Number(res.per_unit)) && !(res.missing || []).length;
  const unit = String(res?.unit || row.unit || "").toUpperCase();
  const sameUnit = !res?.unit || norm(res.unit) === norm(row.unit);
  return (
    <div className="eg-insp-block">
      <p className="set-label">{tx("Work out labor")}</p>
      <label className="eg-insp-field"><span className="ot-sr">{tx("Describe your crew in one sentence")}</span>
        <input className="ot-input ot-input-sm" value={text} placeholder={tx("My crew hangs 1,200 SF of board a day, 3 guys, $85 an hour loaded")} maxLength={400}
          onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); work(); } }} /></label>
      <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !text.trim()} onClick={work}>{busy ? tx("Working it out…") : tx("Work it out")}</button>
      {res && (ready ? <>
        <ul className="eg-hist">{(res.math || []).map((m, i) => <li key={i}><span>{m}</span></li>)}</ul>
        {!sameUnit && <p className="pw-note">{tx("This line is priced per {{unit}}, so this rate does not fit it.", { unit: row.unit })}</p>}
        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!sameUnit} onClick={() => onUse(Number(res.per_unit), text.trim())}>{tx("Use {{price}}/{{unit}}", { price: unitMoney(Number(res.per_unit)), unit })}</button>
      </> : <p className="pw-note" role="status">{(res.missing || []).length ? tx("Still needed: {{what}}", { what: res.missing.join(", ") }) : tx("That did not work out to a price. Say how much the crew does in a day and what they cost.")}</p>)}
    </div>
  );
}

// The price item a line uses, chosen in the Inspector (never a popover over the page): a labor line binds to a company
// production rate (hours follow); a material line takes a company cost item's price in its unit.
function PriceItemPicker({ row, book, onPick, projectId }) {
  const [q, setQ] = useState("");
  const labor = row.role === "labor";
  const options = labor
    ? (book?.productivity || []).map((p) => ({ id: p.id, name: p.name, detail: tx("{{labor_label}} · {{units_per_hour}} {{v1}}/crew-hour", { labor_label: p.labor_label, units_per_hour: p.units_per_hour, v1: p.unit || row.unit }) }))
    // best fit for the line first: its kind, size and code, its words and its trade (lib/libraryCodePrice.js rankForLine)
    : rankForLine(row, (book?.items || []).filter((i) => i.category !== "labor" && i.unit_cost != null && norm(i.unit) === norm(row.unit)),
      (i) => (book?.item_trades || {})[i.id] || i.trade || "")
      .map((i) => ({ id: i.id, name: i.name, detail: `${formatMoney(i.unit_cost, "USD")} / ${i.unit}${i.vendor ? ` · ${i.vendor}` : ""}`, price: i.unit_cost }));
  const shown = options.filter((o) => !q || `${o.name} ${o.detail}`.toLowerCase().includes(q.toLowerCase())).slice(0, 30);
  const libraryHref = `/library?tab=${labor ? "labor_crews" : "cost_items"}&project=${encodeURIComponent(projectId)}`;
  return (
    <div className="eg-pick">
      <label className="eg-pick-find"><span className="ot-sr">{labor ? tx("Find a production rate") : tx("Find a cost item in {{unit}}", { unit: row.unit })}</span>
        <input className="ot-input ot-input-sm" placeholder={labor ? tx("Find a production rate") : tx("Find a cost item priced per {{unit}}", { unit: row.unit })} value={q} onChange={(e) => setQ(e.target.value)} /></label>
      {options.length ? (
        <ul className="eg-pick-list">{shown.map((o) => <li key={o.id}><button type="button" onClick={() => onPick(o)}><span>{o.name}</span><small>{o.detail}</small></button></li>)}</ul>
      ) : (
        <p className="pw-note">{labor ? tx("No production rates in the company library yet.") : tx("No company cost item is priced per {{unit}}.", { unit: row.unit })}{" "}
          <Tx k={"<0>Open the cost library</0> to add one, or type a rate in the grid."} c={[<Link className="ot-link" to={libraryHref} />]} /></p>
      )}
    </div>
  );
}

export default function EstimateWorkbench({ exportMenu = null, id, model, project, pricing, current, pricedBusy, priceError, onRefresh, onRate, onEdit, pending, book,
  canEdit = true, highlight, flags = new Map(), questions = [], section = "", navTick = 0, onGo, canvasState, onSendUnsent, sending, locked = false,
  commitAddon, deleteAddon, onOpenMarkups, menu = [], readiness = null, onOpenReadiness, addRequest = null, conditionColors = null, conditionKinds = null, conditionSheets = null, areaDocument = null, onProposal = null, pages = [], openSheet = "", units = "imperial" }) {
  const location = useLocation();
  // the grid's view survives leaving for the canvas and coming back (per project, this browser tab only)
  const storeKey = `otp:estimate-view:${id}`;
  const saved = useMemo(() => { try { return JSON.parse(sessionStorage.getItem(storeKey) || "{}"); } catch { return {}; } }, [storeKey]);
  const [groupBy, setGroupBy] = useState(saved.groupBy || "condition");
  const [filters, setFilters] = useState(saved.filters || {});
  const [selectedId, setSelectedId] = useState(saved.selectedId || null);
  const [inspecting, setInspecting] = useState(!!saved.inspecting);
  const [insTab, setInsTab] = useState("details");
  const [checked, setChecked] = useState(() => new Set());
  const [errors, setErrors] = useState({});
  const [marking, setMarking] = useState({});
  const [keeping, setKeeping] = useState(false);   // Keep all of the canvas's suggestions in flight
  const [keptNow, setKeptNow] = useState(null);     // { n, from: the waiting suggestions it was kept from }
  useEffect(() => { try { sessionStorage.setItem(storeKey, JSON.stringify({ groupBy, filters, selectedId, inspecting })); } catch { /* per-tab only */ } }, [storeKey, groupBy, filters, selectedId, inspecting]);
  useEffect(() => { setMarking({}); }, [pricing]);
  // Alt+N opens Add line from anywhere on the estimate (lib/addLineShortcut.js); openAddRef keeps the latest target
  const openAddRef = useRef(null);
  useEffect(() => {
    const onKey = (e) => { if (isAddLineKey(e) && openAddRef.current) { e.preventDefault(); openAddRef.current(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const isReviewed = (r) => marking[r.line_key] ?? (!!r.review?.current && !flags.has(r.id));
  const tableRef = useRef(null), totalsRef = useRef(null);
  // THE GRID IS THE PAGE: it fills the stage from the toolbar to the totals bar and scrolls inside itself
  const [wrapH, setWrapH] = useState(0);
  useLayoutEffect(() => {
    const fit = () => {
      const el = tableRef.current;
      if (!el || el.closest("[hidden]")) return;
      const scroller = el.closest("[data-project-panel], .ot-content") || document.scrollingElement;
      const top = el.getBoundingClientRect().top + (scroller?.scrollTop || 0) - (scroller?.getBoundingClientRect?.().top || 0);
      const foot = totalsRef.current?.offsetHeight || 60;
      const avail = (scroller?.clientHeight || window.innerHeight) - top - foot - 26;
      setWrapH(window.innerWidth <= 760 ? 0 : Math.max(280, Math.round(avail)));
      // the visible width of the grid: the add-line row and a group's name stay in it while the grid scrolls sideways
      el.style.setProperty("--eg-view", `${el.clientWidth}px`);
      markScrollEdges(el);
      // toasts and the floating "Back to the checklist" bar sit above the totals bar, never over it (workspace.css)
      const tb = totalsRef.current?.getBoundingClientRect();
      if (tb?.height) document.documentElement.style.setProperty("--eg-float-bottom", `${Math.max(0, Math.round(window.innerHeight - tb.top)) + 12}px`);
    };
    fit();
    window.addEventListener("resize", fit);
    const t = setTimeout(fit, 300);
    return () => { window.removeEventListener("resize", fit); clearTimeout(t); };
  });
  // the number columns grow to what this language prints ("Mano de obra / unidad", "Lohnkosten hinzufügen"): lib/fitColumns.js
  useLayoutEffect(() => {
    const table = tableRef.current?.querySelector("table.es2-table");
    fitColumns(table);
    markScrollEdges(tableRef.current);
    let live = true;
    document.fonts?.ready?.then(() => { if (live) { fitColumns(table); markScrollEdges(tableRef.current); } });
    return () => { live = false; };
  });
  useEffect(() => () => document.documentElement.style.removeProperty("--eg-float-bottom"), []);
  // the sticky item column casts an edge shadow only while the numbers have scrolled under it, the sticky Total while
  // more lies to its right (lib/fitColumns.js markScrollEdges)
  const onWrapScroll = (e) => markScrollEdges(e.currentTarget);
  // the add-line row: { group, pkg, takeoff } — at the end of a trade's group, or at the top from the toolbar
  const [adding, setAdding] = useState(null);
  const canAdd = !!commitAddon && canEdit && !locked;
  // the company's trades, offered in Add line's Trade list beside the project's (R9; lib/estimateGrid.js addLineTradeOptions)
  const [companyTrades, setCompanyTrades] = useState([]);
  useEffect(() => { if (!canAdd) return undefined; let live = true; api.tradePackages?.().then((v) => { if (live) setCompanyTrades((v?.company_packages || []).map((p) => p.trade)); }).catch(() => {}); return () => { live = false; }; }, [canAdd]);
  const openAdd = (target) => { setAdding({ ...target, n: Date.now() }); setTimeout(() => {
    const wrap = tableRef.current, form = wrap?.querySelector(".eg-add-form");
    if (!wrap || !form) return;
    const off = form.getBoundingClientRect().top - wrap.getBoundingClientRect().top;
    wrap.scrollTop += off - Math.max(40, wrap.clientHeight * 0.3);
  }, 60); };
  useEffect(() => { if (addRequest) openAdd({ ...addTarget(), takeoff: !!addRequest.takeoff }); }, [addRequest]); // eslint-disable-line react-hooks/exhaustive-deps
  // a metric estimate shows its measured lines in m / m² / m³, priced per that unit, as the proposal prints them (lib/units.js
  // metricLine; tester W6): what is typed is saved in the stored unit (toStoredQty / toStoredRate), every amount is the engine's
  const view = useMemo(() => { const v = estimateView(pricing || { lines: model.estimate_lines || [] }, model, project);
    return units === "metric" ? { ...v, rows: v.rows.map((r) => metricLine(r, units)) } : v; }, [pricing, model, project, units]);
  const scopeById = useMemo(() => new Map((model.scope_items || []).map((s) => [s.id, s])), [model]);
  const codes = book?.cost_codes || [];
  const codeLabel = useCallback((c) => { const hit = codes.find((x) => x.id === c || x.code === c); return hit ? `${hit.code || ""} ${hit.name || ""}`.trim() : c; }, [codes]);
  const pendingFor = (row) => (pending ? pendingForTag(pending, row.finish_tag) : null);
  const stateOf = (row) => lineState({ ...row, review: row.review && { ...row.review, current: isReviewed(row) } },
    { attention: lineStatus(row, { pending: pendingFor(row), current: !!current }).attention, flagged: flags.has(row.id) });

  // the section in the URL is a filter: #estimate/placeholder, #estimate/unreviewed, #estimate/answered …
  useEffect(() => {
    const show = { placeholder: "placeholder", attention: "attention", unreviewed: "unreviewed", review: "review", answered: "answered", sample: "sample" }[section];
    if (show) setFilters((f) => ({ ...f, show }));
    if (section && section.startsWith("line/")) { setSelectedId(section.slice(5)); setInspecting(true); }
  }, [section, navTick]);

  // Lines you add or edit stay in view while a filter is on (owner, 2026-10-31: "as I add stuff to the estimate it just
  // disappears"): a priced line stops matching "Needs a price or quantity", but it must not vanish under your hands.
  // Every row present when the filter was set is judged by the filter; a row added since, or touched since, stays.
  const [kept, setKept] = useState(() => ({ base: null, ids: new Set() }));
  const filterKey = JSON.stringify(filters);
  useEffect(() => { setKept({ base: new Set(view.rows.map((r) => r.id)), ids: new Set() }); }, [filterKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const keep = (rowId) => { if (rowId) setKept((k) => (k.ids.has(rowId) ? k : { base: k.base, ids: new Set([...k.ids, rowId]) })); };
  const rows = useMemo(() => {
    const filtered = filteredRows();
    const filtering = filtered.length !== view.rows.length;
    if (!filtering || !kept.base) return filtered;
    const inView = new Set(filtered.map((r) => r.id));
    const extra = view.rows.filter((r) => !inView.has(r.id) && (kept.ids.has(r.id) || !kept.base.has(r.id)));
    if (!extra.length) return filtered;
    const order = new Map(view.rows.map((r, i) => [r.id, i]));
    return [...filtered, ...extra].sort((a, b) => order.get(a.id) - order.get(b.id));
  }, [view, filters, pending, flags, marking, kept]); // eslint-disable-line react-hooks/exhaustive-deps
  function filteredRows() {
    const base = filterLines(view.rows, { ...filters, show: ["placeholder", "attention", "unreviewed"].includes(filters.show) ? filters.show : "" }, pendingFor);
    if (filters.show === "review") return base.filter((r) => stateOf(r) === "needs");
    if (filters.show === "answered") return base.filter((r) => flags.has(r.id));
    if (filters.show === "sample") return base.filter((r) => /\b(sample|starter)\b/i.test(r.library_source || ""));
    return base;
  }
  // the plan-set index's sheet names: a source reads "A121 · Roof plan" (grouping by sheet, the inspector's Source tab)
  const planSheets = usePlanSheets(id);
  const sheetLabel = useCallback((si) => sourceSheetLabel(si, planSheets), [planSheets]);
  // groups of the visible rows; subtotals always of the WHOLE group (a filter never restates a group's money)
  const groups = useMemo(() => groupRows(rows, groupBy, { scopeById, codeLabel, sheetLabel }).map((g) => ({ ...g, rows: pairRows(g.rows) })), [rows, groupBy, scopeById, codeLabel, sheetLabel]);
  // a trade tab's groups total that trade's lines (tester W8: its Add-ons header totalled every trade's add-ons)
  const tabbed = useMemo(() => tabRows(view.rows, filters.packageId), [view, filters.packageId]);
  const wholeGroups = useMemo(() => new Map(groupRows(tabbed, groupBy, { scopeById, codeLabel, sheetLabel }).map((g) => [g.key, g])), [tabbed, groupBy, scopeById, codeLabel, sheetLabel]);
  const params = new URLSearchParams(location.search);
  const referenced = params.get("activity_kind") === "estimate_line" ? params.get("activity_id") : null;
  useEffect(() => { if (referenced) { setSelectedId(referenced); setFilters({}); } }, [referenced]);
  const priced = current ? pricing : null;
  const currency = pricing?.currency || model.currency || "USD";
  const money = (v) => (v == null ? "—" : formatMoney(v, currency));
  const live = (v) => (priced ? money(v) : "—");
  const recon = useMemo(() => reconcileEstimate(pricing, model), [pricing, model]);
  const tiles = costTiles(pricing, model);
  const unitMoney = (v) => formatUnitMoney(v, currency, ratePlaces(v));
  // an item priced twice (its material and its labor) reads the same name on two rows: those rows say which they are
  const twice = useMemo(() => { const n = new Map(); for (const r of view.rows) { const k = `${r.finish_tag}|${r.description || r.item}`; n.set(k, (n.get(k) || 0) + 1); } return n; }, [view]);
  const placeholders = placeholderSummary(pricing);
  // the Bid total card's steps: sales tax always, overhead, profit and any other step only when it adds money (handling,
  // margins, bond, …), each as the engine figured it; a bid with no markup at all says so once (lib/estimateGrid.js)
  const { steps: sideSteps, noMarkup } = bidCardSteps(pricing?.totals, recon.rows);
  // a line with no amount yet (no quantity, or no price) leaves the bid Not priced, as the project head says; which of
  // the two is said as the pre-flight says it (lib/estimateGrid.js lineAmountGap)
  const gaps = amountGaps(view.rows);
  const needPriceN = placeholders.count + gaps.noPrice + gaps.noQty + gaps.noOwner;
  const unassigned = view.rows.find(row => hasUnassignedWork([row]));
  const heldTag = unassigned?.finish_tag || scopeById.get(unassigned?.scope_item_ref)?.finish_tag;
  const heldFocus = useMemo(() => measuredAreaWalk(areaDocument, heldTag), [areaDocument, heldTag]);
  const totalShows = bidTotalShows({ rows: view.rows.length, needs: needPriceN, current: !!priced, pricedBusy, priceError, hasRows: hasEstimateRows(model) });
  const method = pricing?.pricing_method || model.pricing_method || "separate";
  const waiting = pending ? waitingWithoutLines(pending, view.rows) : [];
  // every suggestion still waiting on the canvas, kept from here by the canvas's own Keep (Keep all, flagged ones left)
  const waitingN = pending ? [...pending.values()].reduce((n, row) => n + (row.count || 0), 0) : 0;
  // flagged ones (a revision carry over changed linework) are never kept from here: Keep all offers the rest, and the
  // flagged ones get a link to the canvas review (verify-b H05, B8: "Keep all · 6 suggestions" that kept nothing)
  const flaggedN = pending ? [...pending.values()].reduce((n, row) => n + (row.flagged || 0), 0) : 0;
  // what a Keep all just kept, off the count at once: the canvas saves and sends it a few seconds later and the waiting
  // count is read again only then (retest 2026-12-16: the chip stayed as it was after the click). Cleared when the
  // waiting suggestions are read again.
  const justKept = keptNow && keptNow.from === pending ? keptNow.n : 0;
  const keepN = Math.max(0, waitingN - flaggedN - justKept);
  const flaggedRow = pending ? [...pending.values()].find((row) => row.flagged) : null;
  const keepAllWaiting = async () => {
    setKeeping(true);
    try {
      const n = await keepSuggestions(id, (list) => keepAllTarget(list), "Keep all (Estimate)");
      if (n > 0) setKeptNow({ n, from: pending });
    } finally { setKeeping(false); }
  };
  const order = groups.flatMap((g) => g.rows);
  const selected = view.rows.find((r) => r.id === selectedId) || null;
  const update = (patch) => setFilters((f) => ({ ...f, ...patch }));
  useEffect(() => {
    if (!highlight?.size) return;
    tableRef.current?.querySelector(".eg-new")?.scrollIntoView({ block: "center", behavior: scrollBehavior() });
  }, [highlight]);
  useEffect(() => {   // keep the selected row in view as the queue moves
    if (!selectedId) return;
    tableRef.current?.querySelector(`tr[data-estimate-line="${CSS.escape(selectedId)}"]`)?.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  const attempt = async (key, fn) => {
    keep(String(key).split(":")[0]);
    setErrors((e) => { const n = { ...e }; delete n[key]; return n; });
    try { await fn(); return true; }
    catch (err) { setErrors((e) => ({ ...e, [key]: { message: err.message || tx("Could not save"), retry: fn } })); toast.error(tx("Not saved: {{v1}}", { v1: err.message || tx("try again") }), { key: `ew-${key}`, action: { label: tx("Retry"), onClick: () => attempt(key, fn) } }); return false; }
  };
  // A price is kept per label across the project, or per finish when it was set for one finish (pricing.scoped_price_key).
  const scoped = (row, kind) => {
    const map = kind === "labor" ? model.labor_rate_overrides : kind === "material" ? model.finish_price_overrides : null;
    return !!(row.finish_tag && map && Object.hasOwn(map, `${norm(row.finish_tag)} :: ${norm(row.item)}`));
  };
  async function commitRate(row, kind, value, input, { saveToLibrary = true } = {}) {
    const own = scoped(row, kind);
    let cleared = false;      // 0 below is the "clear my price" sentinel, not a typed $0.00
    if (value == null) {
      if (row.matched_by !== "override") return;
      const placeholder = /^Placeholder/.test(row.library_source || "");
      const back = row.library_price == null ? "This line will need a price again."
        : placeholder ? "No price source has this item, so it goes back to unpriced (the $1 placeholder) and the bid reads “Not priced” until you type a price."
        : `It returns to ${perUnitText(formatMoney(row.library_price, currency), row.unit)} (${row.library_source || "the price source"}).`;
      const ok = await confirmDialog({ title: row.library_price == null || placeholder ? tx("Clear your price for “{{item}}”?", { item: row.item }) : tx("Revert to the library price {{money}}?", { money: formatMoney(row.library_price, currency) }),
        body: `${back}${own ? "" : " " + tx("Every line labelled “{{item}}” in this project changes with it.", { item: row.item })}`, confirmLabel: row.library_price == null || placeholder ? tx("Clear price") : tx("Revert") });
      if (!ok) { if (input) input.value = rateCellText(row.unit_price); return; }
      value = 0; cleared = true;
    } else if (!Number.isFinite(value) || value < 0) {
      setErrors((e) => ({ ...e, [`${row.id}:rate`]: { message: Number.isNaN(value) ? tx("Type the price with a decimal point (12.50) and commas only for thousands (1,250.50).") : tx("Enter a price of 0 or more."), retry: null } }));
      return;
    } else if (row.matched_by === "override" && row.library_price != null && !/^Placeholder/.test(row.library_source || "")
      && Math.abs(value - row.library_price) < 5e-5) {
      value = 0; cleared = true;   // typing the library's own price back is restoring it: the override (and its ◆ mark) goes
    }
    const zero = value === 0 && !cleared;   // a typed 0 is a real $0.00 (owner-furnished, no charge); blank is "Needs price"
    if (value > 0 && !(await priceLooksRight(row, value))) {
      if (input) input.value = rateCellText(isPlaceholder(row) ? null : row.unit_price);
      // "Keep the old price" is the safe default, but it threw the typed price away silently (demo 2026-11-21): say so,
      // and Undo applies the typed price after all
      toast.info(tx("{{item}}: price not changed", { item: row.item }), { key: `rate-kept-${row.id}`, action: { label: tx("Undo"), onClick: () =>
        attempt(`${row.id}:rate`, () => onRate(kind, row.item, toStoredRate(row, value), own ? row.finish_tag : null, false)) } });
      return;
    }
    const before = row.matched_by === "override" ? row.unit_price : null;
    const needed = lineNeedsPrice(row);   // a typed price on a line that had none is remembered in the Library too
    const ok = await attempt(`${row.id}:rate`, () => onRate(kind, row.item, toStoredRate(row, value), own ? row.finish_tag : null, zero));
    if (ok && needed && saveToLibrary && !zero && !cleared && value > 0) remember(row, kind, value);
    const others = view.rows.filter((o) => o.item === row.item && o.id !== row.id && rateKind(o, method) === kind).length;
    if (ok) toast.info(`${row.item}: ${zero ? tx("{{money}} (no charge)", { money: formatMoney(0, currency) }) : value === 0 && row.library_price != null ? tx("back to the library price {{money}}", { money: formatMoney(row.library_price, currency) }) : formatMoney(value, currency)} / ${lineUnit(row.unit)}${!own && others ? " " + tx("· also on {{plural}} with this name", { plural: plural(others, "other line") }) : ""}`, {
      key: `rate-${row.id}`, action: { label: tx("Undo"), onClick: () => onRate(kind, row.item, toStoredRate(row, before ?? 0), own ? row.finish_tag : null, before === 0).catch((e) => toast.error(e.message)) } });
  }
  // "Use a company price" on a takeoff line: the line is that Library item's line (backend line_override cost_item), priced
  // from it with its labor twin as the line's labor, never a bare price for this bid only (tester 2026-12-15). A price
  // typed for the line before gives way to it.
  async function priceFromCompanyItem(row, item) {
    if (row.matched_by === "override") await onRate("material", row.item, 0, scoped(row, "material") ? row.finish_tag : null, false);
    await onEdit("line_override", { cost_item: item.id }, row.line_key);
  }
  // A typed price that cannot be right asks before it lands: 10× (or a tenth of) the library price or the price the
  // line had, or — on a line with neither — a figure that alone makes the estimate more than 5× bigger.
  async function priceLooksRight(row, value) {
    const per = (v) => `${formatMoney(v, currency)}/${lineUnit(row.unit)}`;
    // past an absolute bound first (live test 81): no line of a bid costs that much per unit, or comes to that much
    const abs = rateSanity({ value, unit: row.unit, qty: row.qty });
    if (abs) return confirmDialog({
      title: tx("Use {{per}}?", { per: per(value) }),
      body: abs.kind === "rate"
        ? tx("That is more than {{limit}} per {{unit}}, more than anything bought by the {{unit}} costs. Check the figure: a slip of the keyboard adds zeros.", { limit: formatMoney(abs.limit, currency), unit: row.unit })
        : tx("On {{qty}} {{unit}} this line alone comes to {{money}}, more than {{limit}}. Check the quantity and the price.", { qty: lineQtyText(row), unit: row.unit, money: formatMoney(abs.amount, currency), limit: formatMoney(abs.limit, currency) }),
      confirmLabel: tx("Use {{per}}", { per: per(value) }), cancelLabel: tx("Keep the old price"),
    });
    const realLibrary = row.library_price != null && !/^Placeholder/.test(row.library_source || "") ? row.library_price : null;
    const total = [...recon.lines.values()].reduce((n, l) => n + (Number(l?.amount) || 0), 0);
    const q = priceSanity({ value, library: realLibrary, previous: isPlaceholder(row) ? null : row.unit_price, qty: row.qty,
      lineAmount: isPlaceholder(row) ? 0 : recon.lines.get(row.id)?.amount || 0, total });
    if (!q) return true;
    const times = (r) => (r >= 1 ? `${Math.round(r).toLocaleString(appLocale())}× ` : `1/${Math.round(1 / r).toLocaleString(appLocale())} of `);
    return confirmDialog({
      title: tx("Use {{per}}?", { per: per(value) }),
      body: q.kind === "ratio"
        ? tx("{{v1}} {{per}} — this is {{times}}that.{{v2}}", { v1: q.refSource === "library" ? tx("Library price") : tx("It was"), per: per(q.ref), times: times(q.ratio), v2: row.qty ? " " + tx("On {{qty}} {{unit}} the line comes to {{money}}.", { qty: lineQtyText(row), unit: row.unit, money: formatMoney(row.qty * value, currency) }) : "" })
        : tx("This line alone takes the estimate from {{money}} to {{money2}} ({{ratio2}}× ).", { money: formatMoney(q.before, currency), money2: formatMoney(q.after, currency), ratio2: Math.round(q.ratio) }),
      confirmLabel: tx("Use {{per}}", { per: per(value) }), cancelLabel: tx("Keep the old price"),
    });
  }
  // A typed quantity that cannot be right asks before it lands (live test 81: 0 SF and 99,999,999,999 SF went in without a
  // word): a 0, more than any one line measures in its unit, or a line amount past the absolute bound (lib/estimateGrid.js).
  async function quantityLooksRight(row, value) {
    const q = quantityQuestion({ value, unit: row.unit, price: isPlaceholder(row) ? null : row.unit_price,
      qty: qtyText, money: (v) => formatMoney(v, currency), perUnit: (p, u) => `${formatMoney(p, currency)}/${lineUnit(u)}` });
    return q ? confirmDialog(q) : true;
  }
  async function commitQty(row, value, input) {
    // the one rule the Add-a-line row follows too (lib/estimateGrid.js typedQtyRefusal): said under the cell, the saved
    // figure put back (tester W4: "-5", "abc" and "1e9" stayed in the cell)
    const refused = typedQtyRefusal(value);
    if (refused) {
      setErrors((e) => ({ ...e, [`${row.id}:qty`]: { message: qtyRefusalText(refused), retry: null } }));
      if (input) input.value = typedShown(row)(row.qty);
      return;
    }
    if (value == null && !row.qty_override) { if (input) input.value = qtyText(row.qty); return; }
    if (!(await quantityLooksRight(row, value))) { if (input) input.value = typedShown(row)(row.qty); return; }
    const ok = await attempt(`${row.id}:qty`, () => onEdit("line_override", { qty: toStoredQty(row, value) }, row.line_key));
    if (ok && value == null) toast.info(tx("{{item}}: back to the takeoff quantity", { item: row.item }), { key: `qty-${row.line_key}` });
    else if (ok) toast.info(tx("{{item}}: your quantity {{qtyText}} {{unit}}{{v1}}", { item: row.item, qtyText: typedQty(value), unit: row.unit, v1: row.takeoff_qty != null ? " " + tx("(takeoff {{qtyText}}); the takeoff is unchanged", { qtyText: qtyText(row.takeoff_qty) }) : "" }), {
      key: `qty-${row.line_key}`, action: { label: tx("Undo"), onClick: () => onEdit("line_override", { qty: row.qty_override ? storedLine(row).qty : null }, row.line_key).catch((err) => toast.error(err.message)) } });
  }
  // Labor per unit typed on a takeoff material line that has no labor line (live test 2026-12-14): a labor rate scoped to
  // the condition and named for the material — the backend prices it as a labor line beside it (pricing.line_labor_rows),
  // which then shows as this line's Labor sub-line and is edited, or cleared, there like any labor rate.
  const canAddLabor = (row) => !!(row.line_key && !row.addon && !row._twin && row.finish_tag && row.scope_item_ref && costColumn(row) === "material"
    && rateKind(row, method) === "material" && !isFurnishedByOthers(row) && canEdit && !locked
    && !view.rows.some((o) => o.scope_item_ref === row.scope_item_ref && costColumn(o) === "labor" && !o.labor_of));   // its condition's own labor line is where its labor is typed
  async function commitLineLabor(row, value) {
    if (value == null) return;   // nothing typed: there is no labor to clear on this line yet
    if (!Number.isFinite(value) || value < 0) {
      setErrors((e) => ({ ...e, [`${row.id}:labor`]: { message: Number.isNaN(value) ? tx("Type the price with a decimal point (12.50) and commas only for thousands (1,250.50).") : tx("Enter a price of 0 or more."), retry: null } }));
      return;
    }
    const ok = await attempt(`${row.id}:labor`, () => onRate("labor", row.item, toStoredRate(row, value), row.finish_tag, value === 0));
    if (ok) toast.info(tx("{{item}}: labor {{money}} / {{unit}}", { item: row.item, money: formatMoney(value, currency), unit: lineUnit(row.unit) }), {
      key: `labor-${row.id}`, action: { label: tx("Undo"), onClick: () => onRate("labor", row.item, 0, row.finish_tag, false).catch((e) => toast.error(e.message)) } });
  }
  // Bulk pricing for onboarding (demo 2026-11-21): select lines, type one unit price, one confirm for the batch. Each line
  // takes it as its own price, exactly as typing it in that line's rate cell would; the toast's Undo puts them back.
  const [bulkPrice, setBulkPrice] = useState("");
  // typed prices also go to the Library (so the next bid finds them): on by default, remembered per person
  const [saveLib, setSaveLib] = useState(() => { try { return globalThis.localStorage?.getItem("ot.estimate.saveToLibrary") !== "0"; } catch { return true; } });
  const toggleSaveLib = (on) => { setSaveLib(on); try { globalThis.localStorage?.setItem("ot.estimate.saveToLibrary", on ? "1" : "0"); } catch { /* storage blocked: the choice lasts this visit */ } };
  const [similarId, setSimilarId] = useState("");   // the line whose price cell is being edited, to offer close Library items
  // "N lines still need a price" lands the cursor in the first one's price: type, Enter moves on (nextCell)
  const focusFirstPrice = () => setTimeout(() => {
    if (!canEdit || locked) return;
    const tr = [...(tableRef.current?.querySelectorAll("tr") || [])].find((t) => t.querySelector('.es2-pill[data-kind="need"]'));
    const el = tr?.querySelector("input[data-eg-rate], [data-eg-rate] input");
    if (el) { el.scrollIntoView({ block: "center" }); el.focus(); el.select?.(); }
  }, 80);
  const [savedIds, setSavedIds] = useState(() => new Set());   // lines whose typed price went to the Library this visit
  // a typed price the Library also holds (same words, unit and price) is not "this bid only": the next bid finds it too
  const inLibrary = (shown) => { const row = storedLine(shown); return savedIds.has(row.id) || (book?.items || []).some((i) => i.category !== "labor"
    && normWords(i.name) === normWords(lineName(row)) && normWords(i.unit) === normWords(row.unit) && Math.abs(Number(i.unit_cost) - Number(row.unit_price)) < 0.005); };
  function remember(shown, kind, typed, label = "") {
    const row = storedLine(shown), value = toStoredRate(shown, typed);   // the Library keeps the unit the line is saved in
    const body = saveLib && canEdit && !locked ? rememberBody(row, kind, value, id, label) : null;
    if (!body) return;
    // a line with no unit prices as a lump sum: the Library's item per SF is not overwritten by it, and that is said
    // plainly, not as an error (retest 14)
    const skip = rememberSkip(row, kind, book);
    if (skip) {
      toast.info(tx("{{item}}: priced on this estimate only. Your Library prices it per {{unit}} and this line has no unit, so the Library keeps its own price. Give the line a unit to save it there.", { item: row.item, unit: skip.unit.toUpperCase() }), { key: `remember-${row.id}` });
      return;
    }
    api.rememberPrice(body).then(() => setSavedIds((was) => new Set(was).add(row.id))).catch((e) => { if (e?.status !== 403) toast.error(tx("Priced on this estimate, but not saved to your Library: {{message}}", { message: e.message }), { key: `remember-${row.id}` }); });   // 403: only a company admin changes the Library
  }
  // a line typed or picked in the estimate prices through its add-on (not a project override); a price typed on one that had
  // none is remembered in the Library too
  const addonKind = (row) => (row.addon_part === "labor" || row.role === "labor" || row.cost_category === "labor" ? "labor" : "material");
  // letters or "1e9" in an add-on's figure: said under the cell, the saved figure kept (never sent as a blank)
  function refuseAddonFigure(row, field, el, shown, v) {
    const price = field === "rate";
    const message = Number.isNaN(v) || !Number.isFinite(v)
      ? (price ? tx("Type the price with a decimal point (12.50) and commas only for thousands (1,250.50).") : tx("Type the quantity with a decimal point (12.5) and commas only for thousands (1,250.5)."))
      : (price ? tx("Enter a price of 0 or more.") : tx("Enter a quantity of 0 or more."));
    setErrors((e) => ({ ...e, [`${row.id}:${field}`]: { message, retry: null } }));
    if (el) el.value = shown;
    return false;
  }
  async function commitAddonRate(row, v, el, { saveToLibrary = true, check = true } = {}) {
    const aid = row.addon_id || String(row.id).replace(/^ADD-/, "");
    if (!addonFigureOk(v) || (v != null && v < 0 && !row.credit)) return refuseAddonFigure(row, "rate", el, rateCellText(row.unit_price), v);
    if (check && v > 0 && !(await priceLooksRight(row, v))) {
      if (el) el.value = rateCellText(row.unit_price);
      toast.info(tx("{{item}}: price not changed", { item: row.item }), { key: `rate-kept-${row.id}` });
      return false;
    }
    const needed = lineNeedsPrice(row);
    const ok = await attempt(`${row.id}:rate`, () => commitAddon(aid, row.addon_part === "labor" ? { labor_unit_cost: toStoredRate(row, v) } : { unit_cost: toStoredRate(row, v) }));
    if (ok && needed && saveToLibrary && v > 0) remember(row, addonKind(row), v);
    return ok;
  }
  const isAddonLine = (r) => !!(r.addon && commitAddon && (r.addon_id || String(r.id).startsWith("ADD-")));
  // a column copied from a spreadsheet, pasted into a price cell: this line and the ones below it, in the grid's order
  async function pasteRates(e, row) {
    const prices = parsePastedPrices(e.clipboardData?.getData("text") || "");
    if (prices.length < 2) return;   // one value pastes as it always did
    e.preventDefault();
    const at = Math.max(0, order.findIndex((r) => r.id === row.id));
    const targets = order.slice(at).filter((r) => canEdit && !locked && !isFurnishedByOthers(r) && (isAddonLine(r) || (!r.addon && rateKind(r, method))));
    const done = [];
    for (let i = 0; i < prices.length && i < targets.length; i++) {
      const t = targets[i], v = prices[i];
      if (v == null) continue;
      if (isAddonLine(t)) {
        if (await commitAddonRate(t, v, null, { check: false })) done.push([t, "addon", false, t.unit_price]);
        continue;
      }
      const kind = rateKind(t, method);
      const own = scoped(t, kind), before = t.matched_by === "override" ? t.unit_price : null, needed = lineNeedsPrice(t);
      if (await attempt(`${t.id}:rate`, () => onRate(kind, t.item, toStoredRate(t, v), own ? t.finish_tag : null, false))) {
        done.push([t, kind, own, before]);
        if (needed) remember(t, kind, v);
      }
    }
    if (!done.length) { toast.info(tx("Nothing to fill: those were not prices."), { key: "paste-prices" }); return; }
    toast.success(tx("Filled {{n}} price{{v1}}", { n: done.length, v1: done.length === 1 ? "" : "s" }), { key: "paste-prices", action: { label: tx("Undo"), onClick: async () => {
      for (const [t, kind, own, was] of done) {
        if (kind === "addon") await commitAddonRate(t, was ?? null, null, { saveToLibrary: false, check: false });
        else await onRate(kind, t.item, toStoredRate(t, was ?? 0), own ? t.finish_tag : null, was === 0).catch((err) => toast.error(err.message));
      }
    } } });
  }
  async function setBulk() {
    const value = parseAmountText(bulkPrice);
    if (!(value > 0) || !checkedRows.length) return;
    const rowsNow = checkedRows.filter((r) => r.line_key || r.item);
    const ok = await confirmDialog({ title: tx("Set {{money}} on {{plural}}?", { money: formatMoney(value, currency), plural: plural(rowsNow.length, "line") }),
      body: tx("Each selected line takes {{money}} per its own unit as your price.", { money: formatMoney(value, currency) }), confirmLabel: tx("Set price") });
    if (!ok) return;
    const before = rowsNow.map((r) => [r, rateKind(r, method), r.matched_by === "override" ? r.unit_price : null]);
    for (const [r, kind] of before) await attempt(`${r.id}:rate`, () => onRate(kind, r.item, toStoredRate(r, value), scoped(r, kind) ? r.finish_tag : null, false));
    setBulkPrice(""); setChecked(new Set());
    toast.success(tx("{{money}} set on {{plural}}.", { money: formatMoney(value, currency), plural: plural(rowsNow.length, "line") }), { key: "bulk-price", action: { label: tx("Undo"), onClick: async () => {
      for (const [r, kind, was] of before) await onRate(kind, r.item, toStoredRate(r, was ?? 0), scoped(r, kind) ? r.finish_tag : null, was === 0).catch((e) => toast.error(e.message));
    } } });
  }
  const review = (rowsToMark, reviewed) => {
    const keys = Object.fromEntries(rowsToMark.filter((r) => r.line_key).map((r) => [r.line_key, r.review_sig || ""]));
    if (!Object.keys(keys).length) return;
    setMarking((m) => ({ ...m, ...Object.fromEntries(Object.keys(keys).map((k) => [k, reviewed])) }));
    onEdit("line_review", { keys, reviewed }).catch((err) => {
      setMarking((m) => { const n = { ...m }; for (const k of Object.keys(keys)) delete n[k]; return n; });
      toast.error(tx("Could not save the reviewed mark: {{message}}", { message: err.message }), { action: { label: tx("Retry"), onClick: () => review(rowsToMark, reviewed) } });
    });
    if (rowsToMark.length > 1) toast.success(tx("{{plural}} marked {{v1}}.", { plural: plural(rowsToMark.length, "line"), v1: reviewed ? "reviewed" : tx("not reviewed") }), { key: "bulk-review", action: { label: tx("Undo"), onClick: () => review(rowsToMark, !reviewed) } });
  };

  // ── the review queue: J / K move through the lines that need a look, Enter opens one, R marks it reviewed ──────
  const queue = order.filter((r) => r.line_key && stateOf(r) !== "reviewed");
  const move = (d) => {
    const list = queue.length ? queue : order;
    if (!list.length) return;
    const at = list.findIndex((r) => r.id === selectedId);
    const next = list[at < 0 ? (d > 0 ? 0 : list.length - 1) : (at + d + list.length) % list.length];
    setSelectedId(next.id);
  };
  function onGridKey(e) {
    const t = e.target;
    if (t.dataset?.gridRow != null && t.tagName === "INPUT") {
      // Tab goes on to the next typed cell of the grid (a material's price → its labor), never to the group header's
      // hidden "Mark all reviewed" between them (live test 2026-12-14)
      if (e.key === "Tab" && !e.altKey && !e.ctrlKey && !e.metaKey) {
        const order = [...tableRef.current.querySelectorAll("input[data-grid-row]")].filter((el) => !el.disabled);
        const to = order[order.indexOf(t) + (e.shiftKey ? -1 : 1)];
        if (to) { e.preventDefault(); t.blur(); to.focus(); to.select?.(); }
        return;
      }
      const r = Number(t.dataset.gridRow), c = Number(t.dataset.gridCol);
      const atStart = t.selectionStart === 0 && t.selectionEnd === 0, atEnd = t.selectionStart === t.value.length;
      if ((e.key === "ArrowLeft" && !atStart) || (e.key === "ArrowRight" && !atEnd)) return;
      const cells = [...tableRef.current.querySelectorAll("input[data-grid-row]")];
      const matrix = [];
      for (const el of cells) (matrix[Number(el.dataset.gridRow)] ||= [])[Number(el.dataset.gridCol)] = el;
      const to = nextCell(matrix.map((row) => [0, 1, 2].map((col) => row?.[col] || null)), r, c, e.key);
      if (to) { e.preventDefault(); t.blur(); const el = matrix[to[0]][to[1]]; el.focus(); el.select?.(); }
      else if (e.key === "Enter") { e.preventDefault(); t.blur(); }
      return;
    }
    if (t.matches?.("input, select, textarea")) return;
    if (e.key === "j" || e.key === "J") { e.preventDefault(); move(1); }
    else if (e.key === "k" || e.key === "K") { e.preventDefault(); move(-1); }
    else if (e.key === "Enter" && selected) { e.preventDefault(); setInspecting(true); }
    else if ((e.key === "r" || e.key === "R") && selected?.line_key && canEdit && !locked) { e.preventDefault(); review([selected], !isReviewed(selected)); move(1); }
  }

  const checkedRows = view.rows.filter((r) => checked.has(r.id));
  // Delete on the selection bar: the inspector's own path for a line added in the estimate (deleteAddon, or only its
  // labor part), one confirm for the batch. A line measured on the canvas is changed there, never deleted here.
  const addonIdOf = (r) => r.addon_id || String(r.id).replace(/^ADD-/, "");
  const deletable = checkedRows.filter((r) => r.addon && deleteAddon && commitAddon);
  async function deleteChecked() {
    if (!deletable.length) return;
    const whole = new Set(deletable.filter((r) => r.addon_part !== "labor").map(addonIdOf));
    const laborOnly = [...new Set(deletable.filter((r) => r.addon_part === "labor").map(addonIdOf))].filter((aid) => !whole.has(aid));
    const stay = checkedRows.length - deletable.length;
    const ok = await confirmDialog({ title: tx("Remove {{plural}}?", { plural: plural(deletable.length, "line") }),
      body: tx("They leave the estimate and the bid total. You can add them again.") + (stay ? " " + tx("{{plural}} measured on the canvas stay: change them there.", { plural: plural(stay, "line") }) : ""),
      confirmLabel: tx("Remove lines"), danger: true });
    if (!ok) return;
    setInspecting(false); setChecked(new Set());
    for (const aid of whole) await deleteAddon(aid);
    for (const aid of laborOnly) await commitAddon(aid, { with_labor: false });
  }
  const toggleCheck = (rid, on) => setChecked((s) => { const n = new Set(s); if (on ?? !n.has(rid)) n.add(rid); else n.delete(rid); return n; });

  let gridRow = 0;
  // a press anywhere in a typed cell lands in its field (the empty "Add price" read like a label you could not click)
  const focusCell = (e) => {
    if (e.button !== 0 || e.target.tagName === "INPUT") return;
    const el = e.currentTarget.querySelector("input");
    if (el && !el.disabled) { e.preventDefault(); el.focus(); el.select?.(); }
  };
  const line = (row) => {
    const pend = pendingFor(row);
    const status = lineStatus(row, { pending: pend, current: !!priced });
    const state = stateOf(row);
    const kind = pricing && rateKind(row, method);
    const editableQty = !!row.line_key && !row.addon && !isFurnishedByOthers(row) && !String(row.id).startsWith("SUB") && canEdit && !locked;
    // a line added in the estimate: its own add-on; a library pick's labor sub-line is the same add-on's labor part
    const addonId = row.addon ? row.addon_id || String(row.id).replace(/^ADD-/, "") : "";
    const editAddon = !!addonId && !!commitAddon && canEdit && !locked;
    const addonLabor = row.addon_part === "labor";
    // the item's material is bought with its waste: a typed quantity is that purchase, kept as the net it covers
    const addonQty = (v) => (addonLabor || !row.waste_pct || v == null ? v ?? 1 : Math.round(v / (1 + row.waste_pct) * 10000) / 10000);
    const sub = row._sub;   // the labor half of an item whose material is the row above
    const r = gridRow++;
    const col = costColumn(row), amount = recon.lines.get(row.id)?.amount ?? null;
    const ph = isPlaceholder(row);
    const flag = flags.get(row.id);
    const sel = row.id === selectedId;
    const changed = row.review && !row.review.current && marking[row.line_key] == null;
    const amountCell = (which) => {
      if (col !== which) return null;
      if (isFurnishedByOthers(row)) return <span className="pw-faint">{row.by_owner ? "owner" : tx("by others")}</span>;
      if (ph) return <span className="eg-ph" title={tx("Placeholder total {{money}} — not a price", { money: money(amount) })}>{tx("unpriced")}</span>;
      const big = outliers.get(row.id);
      if (big && amount != null) return <span className="eg-outlier" title={tx("This line is {{big22}}× the rest of the estimate together — check its quantity and price", { big22: Math.round(big).toLocaleString(appLocale()) })}>
        <StatusMark status="needs" decorative size="sm" />{live(amount)}<span className="ot-sr"> {" "}<Tx k={"— check: <0/>× the rest of the estimate"} c={[Math.round(big)]} /></span></span>;
      return amount == null ? "" : live(amount);
    };
    // the price cell (under Material or Labor): focusing one that needs a price offers close Library items under the line
    const rateProps = { "data-eg-rate": row.id,
      onFocus: () => { if ((kind || editAddon) && canEdit && !locked && lineNeedsPrice(row)) setSimilarId(row.id); },
      onBlur: (e) => { if (!e.currentTarget.contains(e.relatedTarget) && !e.relatedTarget?.closest?.(`[data-eg-similar="${row.id}"]`)) setSimilarId((cur) => (cur === row.id ? "" : cur)); } };
    const rateCell = <>
          {editAddon
            ? <Cell format={rateCellText} value={row.unit_price} grid={[r, COLS.rate]} error={errors[`${row.id}:rate`]?.message} placeholder={tx("Add price")}
                label={tx("{{v1}} for {{item}} per {{unit}}", { v1: addonLabor ? tx("Labor rate") : tx("Unit cost"), item: row.item, unit: row.unit })}
                onCommit={(v, el) => commitAddonRate(row, v, el)} onPaste={(e) => pasteRates(e, row)} />
            : kind && canEdit && !locked
            ? <Cell format={rateCellText} value={ph ? null : row.unit_price} grid={[r, COLS.rate]} error={errors[`${row.id}:rate`]?.message} placeholder={tx("Add price")}
                label={tx("{{v1}} for {{item}} per {{unit}}{{v2}}{{v3}}", { v1: kind === "labor" ? tx("Labor rate") : kind === "installed" ? tx("Installed price") : tx("Material price"), item: row.item, unit: row.unit, v2: scoped(row, kind) ? ` on ${row.finish_tag}` : "", v3: ph ? " " + tx("— at the $1 placeholder, type a price") : "" })}
                onCommit={(v, el) => commitRate(row, kind, v, el)} onPaste={(e) => pasteRates(e, row)} />
            : ph ? <span className="eg-ph">{tx("placeholder")}</span> : row.unit_price == null ? "" : rateCellText(row.unit_price)}
          {row.matched_by === "override" && !ph && <span className="eg-ovr" title={tx("◆ Your price: it overrides the library price for this item")} aria-label={tx("Your price, overrides the library")}>◆</span>}
    </>;
    // where the price comes from, in a word: the company library, this bid only (typed here), or still needed
    const needsPrice = !isFurnishedByOthers(row) && (ph || row.unit_price == null);
    const pill = isFurnishedByOthers(row) ? null : row.unassigned ? ["need", tx("Assign a finish")] : needsPrice ? ["need", tx("needs a price")] : row.matched_by === "override" && inLibrary(row) ? ["lib", tx("in Library")] : row.matched_by === "override" || row.addon && !row.code ? ["bid", tx("this bid only")] : ["lib", tx("library")];
    const wastePct = row.waste_pct ? Math.round(row.waste_pct * 1000) / 10 : 0;
    return (
      <Fragment key={row.id}>
      <tr aria-selected={sel ? "true" : undefined} data-estimate-line={row.id} data-activity-kind="estimate_line" data-activity-id={row.id}
        data-state={state} data-sub={sub ? "" : undefined} data-twin={row._twin ? "" : undefined} className={[row.id === referenced && "ew-linked-row", highlight?.has(row.id) && "eg-new"].filter(Boolean).join(" ") || undefined}
        onClick={(e) => { if (e.target.closest("input, button, a, select")) return; setSelectedId(row.id); if (e.detail === 2) setInspecting(true); }}>
        <td data-check="">{row.line_key && canEdit && !locked && <input type="checkbox" checked={checked.has(row.id)} onChange={(e) => toggleCheck(row.id, e.target.checked)}
          aria-label={tx("Select {{v1}}", { v1: row.description || row.item })} />}</td>
        <td className="eg-item"><div className="eg-item-in">
          <button type="button" className="eg-item-btn" title={[row.finish_tag, row.description || row.item].filter(Boolean).join(" · ")} onClick={() => { setSelectedId(row.id); setInspecting(true); }} aria-label={tx("Open {{v1}} in the inspector", { v1: row.description || row.item })}>
            {/* the condition's code leads the row (its first word: "RB-1"), the item name follows; the full tag is in the inspector */}
            {/* the hours print once: in the Hrs column when the grid has one, else beside "Labor" */}
            {sub ? <span className="eg-sub-name">{tx("Labor")}{row.hours != null ? " " + tx("· {{hrs}} h", { hrs: fmtHrs(row.hours) }) : ""}</span> : <>
            {groupBy !== "condition" && lineTagLabel(row) && <span className="eg-tag" title={row.finish_tag}>{lineTagLabel(row)}</span>}
            {!row.finish_tag && row.code && <span className="eg-tag" title={tx("Library item {{code}}", { code: row.code })}>{row.code}</span>}
            <span className="eg-item-name">{lineName(row)}</span>
            {row.addon && <span className="eg-kind" title={tx("A line typed or picked in the estimate")}>{tx("added")}</span>}
            {!row._twin && twice.get(`${row.finish_tag}|${row.description || row.item}`) > 1 && <span className="eg-kind">{col === "labor" ? "labor" : col === "material" ? "material" : (row.cost_category || "other")}</span>}</>}
            {/* a phone shows the line's amount under its name (the amount columns scroll off to the right there) */}
            {amount != null && !ph && !isFurnishedByOthers(row) && <span className="eg-phone-amt" aria-hidden="true">{live(amount)}</span>}
          </button>
          {(changed || flag) && <Delta size="sm" count={(changed ? 1 : 0) + (flag ? flag.length : 0)}
            changes={[changed && `changed since ${row.review?.by || "it was"} reviewed`, ...(flag || []).map((f) => `answered: ${f.title} → ${f.answer}`)].filter(Boolean)}
            onClick={() => { setSelectedId(row.id); setInspecting(true); setInsTab("history"); }} />}</div>
          {/* under the name, one quiet line: where the price comes from, the waste, and where the line stands */}
          {!sub && <div className="es2-meta">
            {pill && <span className="es2-pill" data-kind={pill[0]}>{pill[1]}</span>}
            {wastePct > 0 && <span>{tx("+{{pct}}% waste", { pct: wastePct })}</span>}
            {/* a schedule condition's count until it is counted on the plans: said, so it is never read as a takeoff */}
            {qtyFromWord(row) && <span data-qty-from={row.qty_from}>{qtyFromWord(row)}</span>}
            {/* where the line stands, in every grouping: Draft · Needs a quantity · Needs review · Reviewed (lib/estimateGrid.js lineStateWord) */}
            {(() => { const w = lineStateWord({ state, locked, flag: !!flag, changed, needsQty: lineNeedsQty(row) }); return <span className={w.kind === "ok" ? "es2-ok" : w.kind === "warn" ? "es2-warn" : undefined} data-line-state={w.kind}>
              {w.kind === "ok" ? <StatusMark status="done" decorative size="sm" /> : w.kind === "draft" ? <StatusMark status="progress" decorative size="sm" /> : null}{w.text}</span>; })()}
          </div>}
          {/* labor priced from a Library item that waits for a rate (a price book's labor twin): its hours and the
              company's setup rate in one click, never applied by itself; with no setup rate, where to set one */}
          {canEdit && !locked && (lineTwinOffer(row, book, readiness?.labor) ? <div className="es2-meta" data-labor-offer="">
            <LaborRateOffer item={(book?.items || []).find((i) => i.id === row.cost_item_ref)} setup={book?.setup_labor_rate} choices={book?.labor_rate_choices} projectId={id} currency={currency} /></div>
            : (() => {   // any other labor line with hours and no rate: the same offer, through the readiness's own edit for it
              const o = lineSetupOffer(row, readiness?.labor), w = offerWords(o, currency);
              return o && <div className="es2-meta" data-labor-offer=""><span className="eg-labor-offer" data-testid="labor-rate-offer">
                <span>{w.what}</span>{" "}
                {o.edit ? <SetupLaborRateButton projectId={id} offer={readiness.labor.offer} only={row.id} label={w.use} />
                  : o.choose ? <WorkerLaborRateChoice projectId={id} choose={o.choose} only={row.id} currency={currency} />
                  : <><span className="ciw-muted">{w.none}</span>{" "}<Link className="ot-link" to={SETUP_LABOR_HREF}>{w.set}</Link></>}
              </span></div>;
            })())}
        </td>
        <td data-num="" className="eg-qty" onMouseDown={focusCell}>
          {row.qty_override && <span className="eg-ovr" title={tx("Your quantity · takeoff {{v1}}", { v1: row.takeoff_qty == null ? "none" : `${fmtQty(row.takeoff_qty)} ${row.unit}` })} aria-label={tx("Overridden")}>◆</span>}
          {editAddon
            ? <Cell value={row.qty} format={row.waste_pct || row.stored ? qtyText : typedQty} grid={[r, COLS.qty]} label={tx("Quantity for {{item}} in {{unit}}{{v1}}", { item: row.item, unit: row.unit, v1: row.waste_pct ? tx(", with {{v1}}% waste", { v1: Math.round(row.waste_pct * 1000) / 10 }) : "" })} error={errors[`${row.id}:qty`]?.message}
                title={row.waste_pct ? tx("{{qty}} {{unit}} + {{v1}}% waste", { qty: baseQtyText(row), unit: row.unit, v1: Math.round(row.waste_pct * 1000) / 10 }) : undefined}
                onCommit={async (v, el) => { if (!addonFigureOk(v) || (v != null && v < 0)) { refuseAddonFigure(row, "qty", el, (row.waste_pct || row.stored ? qtyText : typedQty)(row.qty), v); return; } if (v != null && !(await quantityLooksRight(row, v))) { if (el) el.value = (row.waste_pct || row.stored ? qtyText : typedQty)(row.qty); return; } attempt(`${row.id}:qty`, () => commitAddon(addonId, { qty: addonQty(toStoredQty(row, v)) })); }} />
            : editableQty
            ? <Cell value={row.qty} format={typedShown(row)} grid={[r, COLS.qty]} label={tx("Quantity for {{item}} in {{unit}}", { item: row.item, unit: row.unit })} error={errors[`${row.id}:qty`]?.message}
                onCommit={(v, el) => commitQty(row, v, el)} placeholder={row.qty == null ? tx("Add qty") : ""} />
            : <span className={row.qty == null ? "eg-ph" : undefined}>{row.qty == null ? tx("needs qty") : lineQtyText(row)}</span>}
        </td>
        <td className="es2-unit">{row.unit}</td>
        {/* the unit cost sits under the heading of what it buys: material (and anything else bought) or labor */}
        <td data-num="" className={`${ph ? "eg-rate is-ph" : "eg-rate"}${col !== "labor" && !ph && row.unit_price == null && !isFurnishedByOthers(row) ? " es2-need" : ""}`} onMouseDown={col !== "labor" ? focusCell : undefined} {...(col !== "labor" ? rateProps : {})}>{col !== "labor" && rateCell}</td>
        <td data-num="" className={`${ph ? "eg-rate is-ph" : "eg-rate"}${col === "labor" && !ph && row.unit_price == null && !isFurnishedByOthers(row) ? " es2-need" : ""}`} onMouseDown={col === "labor" || canAddLabor(row) ? focusCell : undefined} {...(col === "labor" ? rateProps : {})}>{col === "labor" ? rateCell
          : canAddLabor(row) ? <Cell format={rateCellText} value={null} grid={[r, COLS.labor]} error={errors[`${row.id}:labor`]?.message} placeholder={tx("Add labor")}
              label={tx("Labor rate for {{item}} per {{unit}} on {{tag}}", { item: row.item, unit: row.unit, tag: row.finish_tag })} onCommit={(v) => commitLineLabor(row, v)} /> : null}</td>
        <td data-num="" className="es2-total">{amountCell(col)}</td>
      </tr>
      {similarId === row.id && (kind || editAddon) && <SimilarPrices row={storedLine(row)} kind={editAddon ? addonKind(row) : kind} cols={nCols} money={unitMoney}
        onLeave={() => setSimilarId("")} onUse={(stored, item) => { setSimilarId(""); const price = toShownRate(row, stored); if (editAddon) commitAddonRate(row, price, null, { saveToLibrary: false });
          // a Library item sold in the line's own unit prices a takeoff material line as that item (its labor twin too)
          else if (kind === "material" && row.line_key && item?.id && item.category !== "labor" && item.converted_cost == null) attempt(`${row.id}:rate`, () => priceFromCompanyItem(row, item));
          else commitRate(row, kind, price, null, { saveToLibrary: false }); }} />}
      </Fragment>
    );
  };

  const reviewable = view.rows.filter((r) => r.line_key), reviewedCount = reviewable.filter(isReviewed).length;
  // columns with nothing in them on this bid are left out (no walls of empty cells): cost code, hours, other
  const cols = { code: view.rows.some((r) => r.cost_code), hrs: view.rows.some((r) => r.hours != null), other: view.rows.some((r) => costColumn(r) === "other") };
  const nCols = 7;   // select · item · qty · unit · material / unit · labor / unit · total
  const conditionCount = conditionCountOf(view.rows);   // add-ons are lines, not conditions
  // a group's figure is the sum of its lines as printed (whole cents, so it is exactly what a person adds up)
  // a line that dwarfs the rest of the bid together (a mistyped price that got through) is marked on its amount
  // (with each line, so only a line whose price is out of line with its own unit is flagged, lib/estimateGrid.js)
  const rowById = new Map(view.rows.map((x) => [x.id, x]));
  const outliers = outlierLines([...recon.lines.entries()].filter(([rid]) => !isPlaceholder(rowById.get(rid) || {})).map(([rid, l]) => [rid, l?.amount, rowById.get(rid)]));
  const groupSum = (g, which) => g.rows.reduce((n, r) => n + (costColumn(r) === which && !isPlaceholder(r) ? Math.round((recon.lines.get(r.id)?.amount || 0) * 100) : 0), 0) / 100;
  const groupHours = (g) => g.rows.reduce((n, r) => n + (Number(r.hours) || 0), 0);

  // ── the inspector for one line ─────────────────────────────────────────────────────────────────────────────────
  const si = selected ? scopeById.get(selected.scope_item_ref) : null;
  const selPend = selected ? pendingFor(selected) : null;
  const sourceHref = si ? scopeCiteHref(id, si) : "";
  const selKind = selected && pricing ? rateKind(selected, method) : null;
  const selBookItem = selected ? bookItemFor(storedLine(selected), book) : null;
  const selAge = selBookItem ? priceAge(selBookItem) : null;
  const selFlags = selected ? flags.get(selected.id) || [] : [];
  const selQuestions = selected ? (questions || []).filter((q) => (q.relates_to?.finish_tags || []).some((t) => norm(t) === norm(selected.finish_tag))) : [];
  const inspector = selected && (
    <Inspector open={inspecting} onClose={() => setInspecting(false)} placement="fixed" className="eg-insp" eyebrow={tx("Estimate line")}
      title={selected.description || selected.item} subtitle={[selected.finish_tag, selected.package_label, selected.cost_category].filter(Boolean).join(" · ")}
      tab={insTab} onTabChange={setInsTab}
      tabs={[
        { id: "details", label: tx("Details"), content: <>
          {(() => { const s = lineStatus(selected, { pending: selPend, current: !!priced }); return s.attention ? <p className="eg-insp-warn"><StatusMark status="needs" decorative size="sm" />{s.label}</p> : null; })()}
          {selected.rate_issue && <p className="eg-insp-warn" role="status">{selected.rate_issue}</p>}
          {selected.match_issue && <p className="eg-insp-warn">{selected.match_issue}</p>}
          {selected.qty_issue && <p className="eg-insp-warn" role="status">{selected.qty_issue}</p>}
          {selected.coverage_needed && <div className="eg-insp-block">
            <p className="eg-insp-warn"><StatusMark status="needs" decorative size="sm" /><Tx k={"Sold per <0/>: needs how much one covers before it is ordered."} c={[String(selected.unit || "").toUpperCase()]} /></p>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => askEstimatingAssistant(coverageLookupPrompt(selected), { record_kind: "estimate_line", record_id: selected.id })}>
              <Icon name="assistant" size={14} />{tx("Look up manufacturer coverage")}</button>
          </div>}
          {selected.coverage_source && <p className="pw-note">{selected.coverage_source}</p>}
          <dl className="set-fields">
            <dt>{tx("Takeoff item")}</dt><dd>{selected.item}</dd>
            <dt>{tx("Quantity")}</dt><dd data-num="">{lineQtyText(selected)} {selected.unit}{selected.qty_override && <span className="eg-ovr">{tx("◆ yours")}</span>}{qtyFromWord(selected) && <> · {qtyFromWord(selected)}</>}</dd>
            {selected.qty_override && <><dt>{tx("Takeoff quantity")}</dt><dd data-num="">{selected.takeoff_qty == null ? "none" : `${fmtQty(selected.takeoff_qty)} ${selected.unit}`}</dd></>}
            {selected.waste_pct ? <><dt>{tx("Waste")}</dt><dd data-num="">{Math.round(selected.waste_pct * 1000) / 10} %{selected.addon && selected.base_qty != null ? ` on ${baseQtyText(selected)} ${selected.unit}` : ""}</dd></> : null}
            {selected.addon && selected.code ? <><dt>{tx("Library item")}</dt><dd className="pw-mono">{selected.code}</dd></> : null}
            <dt>{tx("Unit cost")}</dt><dd data-num="">{isPlaceholder(selected) ? <span className="eg-ph">{tx("$1 placeholder — not a price")}</span> : selected.unit_price == null ? "—" : unitMoney(selected.unit_price)}</dd>
            <dt>{tx("Extended")}</dt><dd data-num="">{isPlaceholder(selected) ? <span className="eg-ph">{tx("unpriced")}</span> : money(recon.lines.get(selected.id)?.amount ?? null)}</dd>
            {selected.role === "labor" && <><dt>{tx("Labor hours")}</dt><dd data-num="">{selected.hours == null ? tx("not set — bind a production rate") : fmtHrs(selected.hours)}</dd></>}
            <dt>{tx("Category")}</dt><dd>{selected.cost_category || "—"}</dd>
          </dl>
          {selected.addon && deleteAddon && canEdit && !locked && (() => {
            const aid = selected.addon_id || selected.id.replace(/^ADD-/, "");
            const withLabor = selected.addon_part === "item" && view.rows.some((r) => r.addon_id === aid && r.addon_part === "labor");
            return <div className="eg-insp-block">{selected.addon_part === "labor"
              ? <button type="button" className="ot-btn ot-btn-sm" onClick={async () => {
                  if (await confirmDialog({ title: tx("Remove the labor of “{{item}}”?", { item: selected.item }), body: tx("Its labor line leaves the estimate; the material stays. Add the item again from the library to bring its labor back."), confirmLabel: tx("Remove labor"), danger: true })) {
                    setInspecting(false); commitAddon(aid, { with_labor: false });
                  } }}>{tx("Remove the labor")}</button>
              : <button type="button" className="ot-btn ot-btn-sm" onClick={async () => {
                  if (await confirmDialog({ title: tx("Remove “{{item}}”?", { item: selected.item }), body: (withLabor ? tx("The line and its labor leave the estimate and the bid total. You can add it again.") : tx("The line leaves the estimate and the bid total. You can add it again.")), confirmLabel: tx("Remove line"), danger: true })) {
                    setInspecting(false); deleteAddon(aid);
                  } }}>{tx("Remove this line")}</button>}</div>;
          })()}
          {selected.line_key && canEdit && !locked && <>
            <label className="eg-insp-field">{tx("Description on the proposal")}
              <input id="eg-line-description" className="ot-input ot-input-sm" defaultValue={selected.description || ""} key={`d-${selected.id}-${selected.description}`} placeholder={selected.item} maxLength={300}
                onBlur={(e) => { const v = e.target.value.trim(); if (v !== (selected.description || "")) attempt(`${selected.id}:name`, () => onEdit("line_override", { description: v === selected.item ? "" : v }, selected.line_key)); }} /></label>
            <label className="eg-insp-field">{tx("Cost code")}
              <CostCodeSelect book={book} className="ot-input ot-input-sm" disabled={!codes.length} value={codes.find((c) => c.id === selected.cost_code || c.code === selected.cost_code)?.id || ""}
                noneLabel={codes.length ? tx("None") : tx("No cost codes in the library")}
                onChange={(v) => attempt(`${selected.id}:code`, () => onEdit("cost_code_override", { cost_code: v, label: selected.item }, selected.id))} /></label>
            {selected.qty_override && <button type="button" className="ot-btn ot-btn-sm" onClick={() => commitQty(selected, null)}>{tx("Back to the takeoff quantity")}</button>}
          </>}
          {(selKind || selected.role === "labor") && canEdit && !locked && <div className="eg-insp-block">
            <p className="set-label">{selected.role === "labor" ? tx("Labor item (production rate)") : tx("Use a company price")}</p>
            <PriceItemPicker row={storedLine(selected)} book={book} projectId={id} onPick={(o) => attempt(`${selected.id}:rate`, () => selected.role === "labor"
              ? onEdit("labor_binding", { label: selected.item, productivity_id: o.id }, selected.id)
              : selected.line_key && (selKind || "material") === "material" ? priceFromCompanyItem(selected, o)
              : onRate(selKind || "material", selected.item, o.price, selected.finish_tag || null, o.price === 0))} />
          </div>}
        </> },
        { id: "source", label: tx("Source"), content: <>
          <LineProvenance projectId={id} revision={model?.rev} line={selected} />
          {si?.source_file && !String(si.source_file).includes(",") && <SourceSheetThumb projectId={id} file={String(si.source_file).replace(/\s*\(.*\)\s*$/, "")} page={si.source_page || 1}
            label={sourceSheetLabel(si, planSheets)} href={selected.scope_item_ref ? sourceHref || `/projects/${id}/canvas` : ""} />}
          <dl className="set-fields">
            <dt>{tx("Condition")}</dt><dd className="pw-mono">{selected.finish_tag || "—"}</dd>
            <dt>{tx("Read from")}</dt><dd title={si ? sourceFileLine(si) || undefined : undefined}>{si ? sourceSheetLabel(si, planSheets) || tx("the canvas") : tx("a project allowance")}</dd>
            {si?.measure?.source && <><dt>{tx("Measured")}</dt><dd>{si.measure.source}</dd></>}
          </dl>
          <div className="pw-row">
            {selected.scope_item_ref && <Link className="ot-btn ot-btn-sm" to={selPend?.count ? reviewLink(id, selPend.id, selPend.sheets[0]?.id) : sourceHref || `/projects/${id}/canvas`}>
              <Icon name="takeoff" size={14} />{selPend?.count ? tx("Review {{plural}} on the canvas", { plural: plural(selPend.count, "suggestion") }) : tx("Open the source on the canvas")}</Link>}
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => askEstimatingAssistant(`Explain estimate line ${selected.id}, including its quantity basis, rate source, labor and any unresolved inputs. Read the current saved records before answering.`, { record_kind: "estimate_line", record_id: selected.id })}>
              <Icon name="assistant" size={14} />{tx("Explain this line")}</button>
          </div>
          <p className="pw-note">{tx("The canvas's “← Project” link brings you back to this line. Quantities change on the canvas; a quantity typed here overrides this line only and never changes the takeoff.")}</p>
          {(selected.match_reason || selected.item_reason) && <p className="eg-why">{[selected.match_reason, selected.item_reason].filter(Boolean).join(" · ")}</p>}
        </> },
        { id: "history", label: tx("History"), count: (selected.review ? 1 : 0) + selFlags.length || undefined, content: <>
          <ul className="eg-hist">
            {selected.review ? <li><Stamp kind="reviewed" size="sm" date={formatDay(typeof selected.review.at === "number" ? new Date(selected.review.at * 1000).toISOString() : selected.review.at)} by={(selected.review.by || "").split(" ").map((w) => w[0]).join("")} />
              <span>{selected.review.current ? tx("Reviewed by {{v1}}", { v1: selected.review.by || "you" }) : tx("Reviewed by {{v1}}, then it changed — review it again", { v1: selected.review.by || "you" })}</span></li>
              : <li><StatusMark status="progress" decorative size="sm" /><span>{tx("Not reviewed yet")}</span></li>}
            {selected.qty_override && <li><span className="eg-ovr">◆</span><span><Tx k={"Quantity overridden: <0/> <1/> (takeoff"} c={[lineQtyText(selected), selected.unit]} />{" "} {selected.takeoff_qty == null ? "none" : fmtQty(selected.takeoff_qty)})</span></li>}
            {selected.matched_by === "override" && <li><span className="eg-ovr">◆</span><span>{tx("Your price")}{" "}{money(selected.unit_price)} / {selected.unit}{selected.library_price != null && !/^Placeholder/.test(selected.library_source || "") ? " " + tx("(library {{money}})", { money: money(selected.library_price) }) : ""}</span></li>}
            {selQuestions.map((q) => <li key={q.id}><Delta size="sm" count={1} changes={q.title} /><span>{q.status === "decided" ? tx("Answered: {{title}} → {{v1}}", { title: q.title, v1: (q.options || []).find((o) => o.key === q.choice)?.label || q.choice }) : tx("Open question: {{title}}", { title: q.title })}
              {" "}<button type="button" className="ot-link" onClick={() => onGo?.("questions", `q/${q.id}`)}>{tx("Open")}</button></span></li>)}
          </ul>
        </> },
        { id: "price", label: tx("Used price"), content: <>
          <dl className="set-fields">
            {(isPlaceholder(selected) || priceSourceWords(selected)) && <><dt>{tx("Price source")}</dt><dd>{isPlaceholder(selected) ? tx("None — the $1 placeholder") : priceSourceWords(selected)}</dd></>}
            {selected.library_price != null && <><dt>{tx("Library price")}</dt><dd data-num="">{/^Placeholder/.test(selected.library_source || "") ? "none" : money(selected.library_price)}</dd></>}
            {selBookItem && selected.matched_by !== "override" && !isPlaceholder(selected) && <><dt>{tx("Price from")}</dt><dd>{selAge.label}{selAge.old && <> <span className="ot-badge is-warning no-dot" title={tx("This price is older than your limit or its quote has run out. It still prices this estimate.")}>{tx("Old price")}</span></>}</dd></>}
            {selected.vendor && <><dt>{tx("Vendor")}</dt><dd>{selected.vendor}</dd></>}
            {selected.cost_item_ref && <><dt>{tx("Cost item")}</dt><dd className="pw-mono">{selected.cost_item_ref}</dd></>}
          </dl>
          <p className="pw-note">{selected.matched_by === "override" && !scoped(selected, selKind) ? tx("This price applies to every line named “{{item}}” in the project.", { item: selected.item }) : scoped(selected, selKind) ? tx("This price applies to “{{item}}” on {{finish_tag}} only.", { item: selected.item, finish_tag: selected.finish_tag }) : tx("Typing a unit cost in the grid sets your price for this item.")}</p>
          <Link className="ot-btn ot-btn-sm" to={`/library?tab=${selected.role === "labor" ? "labor_crews" : "cost_items"}&project=${encodeURIComponent(id)}`}>{tx("Open the cost library")}</Link>
          {(selected.role === "labor" || selected.cost_category === "labor" || selected.addon_part === "labor") && (selKind || isAddonLine(selected)) && canEdit && !locked && <LaborSentence key={selected.id} row={storedLine(selected)} unitMoney={unitMoney}
            onUse={async (stored, sentence) => { const perUnit = toShownRate(selected, stored);
              const ok = isAddonLine(selected) ? await commitAddonRate(selected, perUnit, null, { saveToLibrary: false, check: false }) : (await commitRate(selected, selKind, perUnit, null, { saveToLibrary: false }), true);
              if (ok) remember(selected, "labor", perUnit, sentence);
            }} />}
        </> },
      ]}
      footer={<>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => move(-1)} aria-label={tx("Previous line in the review queue")} title={tx("Previous (K)")}>‹</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => move(1)} aria-label={tx("Next line in the review queue")} title={tx("Next (J)")}>›</button>
        <span className="pw-spacer" />
        {selected.line_key && canEdit && !locked && (isReviewed(selected)
          ? <button type="button" className="ot-btn ot-btn-sm" onClick={() => review([selected], false)}>{tx("Clear reviewed")}</button>
          : <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => { review([selected], true); move(1); }} title={tx("Mark reviewed and go to the next (R)")}>{tx("Mark reviewed · next")}</button>)}
      </>} />
  );

  const unsent = canvasState?.unsent || [];
  const needN = locked || !pricing ? 0 : estimateNeeds(pricing.lines || [], flags);
  const share = locked || !pricing ? null : pricedShare(view.rows);
  const labor = share ? laborShare(view.rows) : null;   // material priced with no labor cost beside it
  const packages = (project.work_packages || []).filter((p) => p.trade !== "general" && p.id !== "general").map((p) => ({ id: p.id, label: p.label || p.trade }));
  const tradeChoices = addLineTradeOptions({ packages, projectPackages: project.work_packages || [], tabs: view.packages, tabPackageId: filters.packageId, companyTrades });
  const pkgOf = (g) => { const pid = g.rows.find((r) => r.package_id && r.package_id !== "__unassigned")?.package_id; return pid && tradeChoices.some((p) => p.id === pid) ? pid : ""; };
  // the toolbar's Add line: the trade the grid is filtered to; otherwise the top of the grid with the trade left to
  // choose and "Project costs" (general) picked — a hand-typed crane is not the first trade's (e2e4)
  const addTarget = () => {
    const pid = addLineTrade({ packages, tabPackageId: filters.packageId });
    const g = pid && groupBy === "trade" ? groups.find((x) => pkgOf(x) === pid) : null;
    // a hand-added line takes the trade tab it was added on (or the project's only trade); with none, the editor asks.
    // It used to take the project's active work package — the trade last used on the canvas — so "Floor install labor"
    // typed on the Estimate landed under Windows (live test 2026-12-14); lib/estimateGrid.js addLineTrade
    return g ? { group: g.key, pkg: pkgOf(g) } : { group: "__top", pkg: pid };
  };
  openAddRef.current = canEdit && !locked && commitAddon ? () => openAdd(addTarget()) : null;
  // the row at the top follows the trade tab on screen while it stays open (it kept the tab it was opened on)
  const editor = (a) => <AddLineEditor key={a.n} book={book} scopeItems={model.scope_items || []} conditionKinds={conditionKinds} packages={tradeChoices} projectPackages={project.work_packages || []} packageId={a.group === "__top" ? addTarget().pkg : a.pkg} currency={currency}
    autoFocusTakeoff={!!a.takeoff} onCancel={() => { setAdding(null); requestAnimationFrame(() => document.querySelector(`.ewg [aria-keyshortcuts="${ADD_LINE_KEYS}"]`)?.focus()); }}
    onAdd={async (fields) => { await commitAddon(`ln-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`, fields, { mint: true }); toast.success(tx("Added {{filter2}}{{v1}}.", { filter2: [fields.code, fields.name].filter(Boolean).join(" "), v1: fields.with_labor ? " " + tx("with its labor") : "" }), { key: "add-line" }); }} />;
  // no company prices yet and lines still waiting: the Bid total card's note says how to price the first estimate (it
  // used to be a banner over both cards, which broke their symmetry; owner, 2026-12-10)
  const firstPricing = showFirstPricing({ rows: view.rows, book, locked, canEdit });
  const workMissing = () => { update({ show: "attention", packageId: "", query: "" }); const row = view.rows.find((r) => lineNeedsQty(r) || r.unit_price == null || r.matched_by === "stub"); if (row) { setSelectedId(row.id); setInspecting(true); } };
  return (
    <section className="ewg es2" aria-label={tx("Estimate lines")} onKeyDown={onGridKey}>
      {canEdit && !locked && commitAddon && <a className="ot-skip eg-skip" href="#eg-add-line"
        onClick={(e) => { e.preventDefault(); openAdd(addTarget()); }}>{tx("Skip to Add line (")}{ADD_LINE_KEYS})</a>}
      <div className="eg-main">
      <EstimateTabsRow trades={view.packages} tradeId={filters.packageId || ""} onTrade={(packageId) => update({ packageId, show: "" })}
        pages={pages} openSheet={openSheet} onGo={onGo} />
      {/* Two cards of one height (owner, 2026-12-09): the lines on the left, the bid total on the right. Their headers are
          the same 60 px, so the rules under them line up. */}
      <div className="es2-grid">
      <div className="es2-card es2-main">
      <header className="es2-head">
        <div className="es2-titles"><h2 className="es2-h">{tx("Estimate")}</h2>
          {/* a filter or search narrowing the lines says so where the count is, with the way back to every line */}
          {rows.length !== view.rows.length ? <span className="eg-filtered">
            <span>{rows.length} {" "}<Tx k={"of <0/> lines shown"} c={[view.rows.length]} /></span>
            <button type="button" className="eg-filtered-x" onClick={() => setFilters({})}>{tx("Show every line")}<Icon name="close" size={12} /></button></span>
            : <p className="es2-sub">{view.rows.length ? `${plural(view.rows.length, "line")} · ${plural(conditionCount, "condition")}` : tx("Lines arrive as you measure")}</p>}</div>
        <span className="pw-spacer" />
        {/* The toolbar row that sat under this header now lives in it (owner, 2026-12-10, option F1): search here, grouping
            and the line filter behind the sliders, the chips under the Bid total, the trades on the tabs above the cards. */}
        <span className="eg-tools">
          <label className="eg-find"><Icon name="search" size={15} /><span className="ot-sr">{tx("Find lines")}</span>
            <input className="ot-input ot-input-sm" type="search" placeholder={tx("Find a line")} value={filters.query || ""} onChange={(e) => update({ query: e.target.value })} /></label>
          <ProjectMenu trigger={{ iconOnly: true, icon: "sliders", label: tx("Show lines"), testid: "estimate-view-menu", active: groupBy !== "condition" || !!filters.show }}
            items={[{ heading: tx("Group lines by") }, ...GROUPS.map(([k, label]) => ({ label: label(), checked: groupBy === k, run: () => setGroupBy(k) })),
              "sep", { heading: tx("Show") }, ...SHOWS.map(([k, label]) => ({ label: k === "" ? tx("Every line · {{length}}", { length: view.rows.length }) : k === "unreviewed" && reviewable.length ? `${label()} · ${reviewable.length - reviewedCount}` : label(),
                checked: (filters.show || "") === k, run: () => update({ show: k }) }))]} />
          <button type="button" className="ot-icon-btn" onClick={onRefresh} disabled={pricedBusy} aria-label={tx("Refresh prices")} title={pricedBusy ? tx("Pricing…") : tx("Refresh prices")}><Icon name="refresh" size={16} /></button>
          {/* while the add-line row is open the toolbar's button reads as pressed, not disabled, and the row's own Add
              line is the one primary */}
          {canEdit && !locked && commitAddon && <button type="button" id="eg-add-line" className={`ot-btn ot-btn-sm ${adding ? "eg-add-toggle" : "ot-btn-primary"}`} aria-expanded={!!adding}
            aria-keyshortcuts={ADD_LINE_KEYS} title={tx("Add line ({{ADD_LINE_KEYS}})", { ADD_LINE_KEYS })} onClick={() => openAdd(addTarget())}><Icon name="plus" size={15} />{tx("Add a line")}</button>}
          <ProjectMenu items={menu.map((item) => typeof item === "object" && item.run ? { ...item, run: () => { setInspecting(false); item.run(); } } : item)} />
        </span>
      </header>
      {locked && <p className="eg-note eg-note-slim" role="status">{tx("Locked as sent — these are the numbers that went out.")}</p>}
      {/* The price state line keeps ONE reserved, one-line slot once the estimate has been priced: "Re-pricing your
          change…" coming and going used to move the grid ~40 px under the cell being typed in (e2e ui-project-stability;
          docs/PROJECT_UI_STABILITY.md). Hidden, not removed, while the prices are current. */}
      {(() => {
        const note = priceError ? { error: true, text: tx("Prices could not refresh: {{priceError}}", { priceError }), action: <button type="button" className="ot-link" onClick={onRefresh}>{tx("Retry")}</button> }
          : pricing && !current ? (pricedBusy ? { text: tx("Re-pricing your change…") } : { text: tx("Prices are out of date."), action: <button type="button" className="ot-link" onClick={onRefresh}>{tx("Refresh")}</button> })
          : null;
        if (!note && !pricing) return null;
        return (
          <p className={`eg-note eg-note-slim${note?.error ? " is-error" : ""}`} role="status" data-price-note={note ? "" : undefined}
            style={{ height: 32, boxSizing: "border-box", flexWrap: "nowrap", overflow: "hidden", visibility: note ? undefined : "hidden" }}>
            <span title={note?.text} style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{note?.text || tx("Prices are current.")}</span>
            {note?.action}
          </p>
        );
      })()}

      <div className="eg-wrap" data-guide-room="" ref={tableRef} onScroll={onWrapScroll} style={wrapH ? { height: wrapH } : undefined} title={tx("J / K move through lines needing review · Enter opens one · R marks it reviewed · arrows move between typed cells · Esc undoes a typed cell")}>
        {/* the item keeps a real width (P1-3, e2e round 2): the number columns give way first; below that the grid
            scrolls sideways under a sticky item column (widths: workspace.css --eg-c-*) */}
        <table className="set-table eg-table es2-table" data-fixed="" data-locked={locked ? "" : undefined}>
          <colgroup><col className="es2-c-check" /><col className="es2-c-item" /><col className="es2-c-qty" data-fit="" /><col className="es2-c-unit" data-fit="" /><col className="es2-c-mat" data-fit="" /><col className="es2-c-lab" data-fit="" /><col className="es2-c-total" data-fit="" /></colgroup>
          <thead><tr>
            <th data-check=""><span className="ot-sr">{tx("Select")}</span></th><th scope="col" className="eg-item-h">{tx("Item")}</th><th scope="col" data-num="">{tx("Qty")}</th><th scope="col">{tx("Unit")}</th>
            <th scope="col" data-num="" title={tx("Your cost per unit, before markups")}>{tx("Material / unit")}</th><th scope="col" data-num="" title={tx("Your cost per unit, before markups")}>{tx("Labor / unit")}</th>
            <th scope="col" data-num="">{tx("Total")}</th>
          </tr></thead>
          {groups.map((g) => {
            const whole = wholeGroups.get(g.key) || g;
            const marks = whole.rows.filter((r) => r.line_key && (r.extended != null || r.by_others || r.by_owner));   // nothing to review on a line with no amount
            const allReviewed = marks.length > 0 && marks.every(isReviewed);
            const hrs = groupHours(whole);
            const gmeta = `${plural(whole.rows.length, "line")}${marks.length && !locked ? ` · ${tx("{{n}}/{{total}} reviewed", { n: marks.filter(isReviewed).length, total: whole.rows.length })}` : ""}${g.rows.length !== whole.rows.length ? ` · ${tx("{{n}} shown", { n: g.rows.length })}` : ""}`;
            // a condition's group says what was measured and where, and opens that sheet on the canvas
            const gsi = groupBy === "condition" ? scopeById.get(whole.rows.find((r) => r.scope_item_ref)?.scope_item_ref) : null;
            // the condition's own measured quantity and unit, not its first line's (#74: a 591 SF area read "59.13 EA")
            const gm = gsi ? metricMeasured(conditionMeasured(gsi, conditionKinds?.get?.(norm(gsi.finish_tag || g.label)) || ""), units) : null;
            // where its shapes are on the canvas (lib/estimateGrid.js measuredSheetsByTag), not where the item was first
            // read: the source sheet only when the canvas has none of it
            const gkeys = gsi ? conditionSheets?.get?.(norm(gsi.finish_tag || g.label)) || [] : [];
            const gsheet = !gsi ? "" : gkeys.length ? measuredOnText(gkeys, (k) => sheetLabelForKey(k, planSheets), (k) => planSheets?.get?.(k)?.no || sheetLabelForKey(k, planSheets)) : sheetLabel(gsi);
            const gmeasured = measuredWords(gm, gsheet, fmtQty);
            const gcanvas = gsi ? scopeCiteHref(id, gsi) || projectPath(id) : "";
            const gcolor = conditionColors?.get?.(norm(whole.rows[0]?.finish_tag || g.label)) || "";
            const gtotal = groupSum(whole, "material") + groupSum(whole, "labor") + groupSum(whole, "other");
            // a trade group prints in the app's language (R13); a condition's tag or a sheet's name stays as it is
            const gname = groupBy === "trade" ? tradeLabelText(g.label) : g.label;
            return (
              <tbody key={g.key} data-estimate-group={g.key}>
                <tr data-group="">
                  <td data-check="" />
                  {/* swatch, name, what was measured and where; Show on canvas at the row's right; the group's total in Total */}
                  <td className="eg-item eg-glabel" colSpan={5} title={`${g.label} · ${gmeta}`}><div className="es2-group">
                    <span className="es2-swatch" style={gcolor ? { background: gcolor } : undefined} aria-hidden="true" />
                    <span className="eg-gname">{gname}</span>
                    {/* a condition's group says what was measured, and how much of it is reviewed (#77) */}
                    <span className="eg-gmeta">{gmeasured ? [gmeasured, groupReviewWord(marks.filter(isReviewed).length, marks.length, locked)].filter(Boolean).join(" · ") : gmeta}</span>
                    <span className="pw-spacer" />
                    {marks.length > 0 && canEdit && !locked && <button type="button" className="eg-greview" aria-pressed={allReviewed}
                      title={allReviewed ? tx("Every priced line of {{label}} is reviewed — click to undo", { label: gname }) : tx("Mark every priced line of {{label}} reviewed", { label: gname })}
                      onClick={() => review(marks, !allReviewed)}>{allReviewed ? <><StatusMark status="done" decorative size="sm" />{tx("All reviewed")}</> : tx("Mark all reviewed")}</button>}
                    {gcanvas && <Link className="es2-show" to={gcanvas}>{tx("Show on canvas")}<Icon name="arrowRight" size={13} /></Link>}
                  </div></td>
                  <td data-num="" className="es2-total">{gtotal ? live(gtotal) : ""}</td>
                </tr>
                {g.rows.map(line)}
                {canAdd && groupBy === "trade" && (adding?.group === g.key
                  ? <tr className="eg-add-row"><td colSpan={nCols} data-wrap="">{editor(adding)}</td></tr>
                  : <tr className="eg-add-row"><td colSpan={nCols} data-wrap=""><button type="button" className="eg-add-btn" onClick={() => openAdd({ group: g.key, pkg: pkgOf(whole) })}>
                    <Icon name="plus" size={14} />{tx("Add a line to")}{" "}{gname}</button></td></tr>)}
              </tbody>
            );
          })}
          {adding && (adding.group === "__top" || groupBy !== "trade" || !groups.some((g) => g.key === adding.group)) && <tbody data-estimate-group="__new"><tr className="eg-add-row"><td colSpan={nCols} data-wrap="">{editor(adding)}</td></tr></tbody>}
          {!rows.length && !adding && <tbody><tr><td colSpan={nCols} className="eg-empty">{view.rows.length
            ? <>{{ placeholder: tx("Every line has a real price now: none is left at the $1 placeholder."), attention: unassigned ? tx("Assign a finish on the canvas. Unassigned areas are excluded from this total.") : "Every line has a quantity and a price.", unreviewed: "Every line is reviewed.", review: "Nothing needs review.", answered: "No line is waiting on an answered question.", sample: "No sample prices left." }[filters.show] || tx("No lines match.")} <button type="button" className="ot-link" onClick={() => setFilters({})}>{tx("Show every line")}</button></>
            : <div className="eg-starts"><p className="eg-starts-h">{tx("Start the estimate")}</p>
              <ol>
                <li><Link className="ot-btn ot-btn-sm" to={`/projects/${id}/canvas`}><Icon name="takeoff" size={14} />{tx("Take off on the plans")}</Link><span>{tx("Lines arrive here as you measure, priced from your library.")}</span></li>
                {canAdd && <li><button type="button" className="ot-btn ot-btn-sm" onClick={() => openAdd(addTarget())}><Icon name="plus" size={14} />{tx("Add lines from your library")}</button><span>{tx("Type a description or search your cost items; quantities can come from the takeoff.")}</span></li>}
                <li><Link className="ot-btn ot-btn-sm" to="/library?import=items" data-testid="import-price-list"><Icon name="upload" size={14} />{tx("Import a price list (CSV)")}</Link><span>{tx("Your prices and labor, from a spreadsheet: every line prices from them.")}</span></li>
                {menu.some((m) => m && m.id === "import") && <li><button type="button" className="ot-btn ot-btn-sm" onClick={() => menu.find((m) => m && m.id === "import").run()}><Icon name="upload" size={14} />{tx("Import a takeoff CSV")}</button><span>{tx("An “Item Cost By Type” export from another takeoff tool.")}</span></li>}
              </ol></div>}</td></tr></tbody>}
        </table>
      </div>

      {checkedRows.length > 0 && (
        <GlassBar label={`${plural(checkedRows.length, "line")} selected`} floating className="eg-bulk">
          <span className="set-glass-count">{plural(checkedRows.length, "line")}{" "}{tx("selected")}</span>
          <GlassButton primary onClick={() => { review(checkedRows, true); setChecked(new Set()); }}>{tx("Mark reviewed")}</GlassButton>
          <GlassButton onClick={() => { review(checkedRows, false); setChecked(new Set()); }}>{tx("Clear reviewed")}</GlassButton>
          <GlassRule />
          <label className="eg-bulk-price"><span className="ot-sr">{tx("Price for the selected lines")}</span>
            <input className="ot-input" inputMode="decimal" placeholder={tx("Set price…")} aria-label={tx("Unit price for the selected lines")} value={bulkPrice}
              onChange={(e) => setBulkPrice(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") setBulk(); }} style={{ width: 96 }} /></label>
          <GlassButton onClick={setBulk} disabled={!(parseAmountText(bulkPrice) > 0)} data-testid="bulk-set-price">{tx("Set price")}</GlassButton>
          {codes.length > 0 && <><GlassRule />
            <label className="eg-bulk-code"><span className="ot-sr">{tx("Set cost code")}</span>
              <CostCodeSelect book={book} className="ot-glass-select" aria-label={tx("Set cost code for the selected lines")} value="" noneLabel={tx("Set cost code…")} onChange={async (code) => {
                if (!code) return;
                for (const r of checkedRows) await attempt(`${r.id}:code`, () => onEdit("cost_code_override", { cost_code: code, label: r.item }, r.id));
                toast.success(tx("Cost code set on {{plural}}.", { plural: plural(checkedRows.length, "line") }), { key: "bulk-code" });
              }} /></label></>}
          <GlassRule />
          <GlassButton onClick={deleteChecked} disabled={!deletable.length} data-testid="bulk-delete"
            title={deletable.length ? undefined : tx("Lines measured on the canvas change there; only lines added in the estimate are deleted here")}><Icon name="trash" size={14} />{tx("Delete")}</GlassButton>
          <GlassRule />
          <GlassButton onClick={() => setChecked(new Set())} aria-label={tx("Clear the selection")}><Icon name="close" size={14} /></GlassButton>
        </GlassBar>
      )}

      {/* pinned to the card's foot: the lines' sum, before anything is added to it */}
      <footer className="es2-foot" ref={totalsRef}>
        <span>{tx("Subtotal")} · {plural(tabbed.length, "line")} · {plural(filters.packageId ? conditionCountOf(tabbed) : conditionCount, "condition")} · {tx("before tax and markups")}</span>
        <b>{live(filters.packageId ? linesSubtotal(tabbed, recon.lines) : tiles.cost)}</b>
      </footer>
      </div>

      {/* The bid total: what the lines cost, each step added to them, the figure the client gets, and the two ways on. */}
      <aside className="es2-card es2-side" data-guide-room="" aria-label={tx("Bid total")}>
        <header className="es2-head"><div className="es2-titles"><h2 className="es2-h">{tx("Bid total")}</h2></div></header>
        <dl className="es2-rows" data-guide="bid-markups">
          <div><dt>{tx("Material")}</dt><dd>{live(tiles.material)}</dd></div>
          <div><dt>{tx("Labor")}{priced && tiles.hours != null && tiles.hours > 0 && <small>{fmtHrs(tiles.hours)}{" "}{tx("h")}</small>}</dt><dd>{live(tiles.labor)}</dd></div>
          {tiles.other ? <div><dt>{tx("Other")}</dt><dd>{live(tiles.other)}</dd></div> : null}
          {sideSteps.map((st) => <div key={st.key}><dt>{st.label}{st.rate != null && <small>{st.rate}%</small>}</dt>
            <dd><button type="button" className="eg-tot-btn" onClick={() => { setInspecting(false); onOpenMarkups?.(); }} aria-haspopup="dialog" title={tx("Open the markups: every step, its rate and what it is taken of")}>{live(st.amount)}</button></dd></div>)}
          {priced && noMarkup && <div data-quiet=""><dt><button type="button" className="eg-tot-btn es2-nomarkup" onClick={() => { setInspecting(false); onOpenMarkups?.(); }} aria-haspopup="dialog">{tx("No markup on this bid")}</button></dt></div>}
        </dl>
        <div className="es2-total" data-open={needPriceN ? "" : undefined}>
          <span className="es2-total-l">{tx("Bid total")}</span>
          {/* a line still without a price or quantity: the bid is Not priced, its priced part a draft (as public main and the
              project head say), never a total that reads final ($2,257.95 one visit, $0.00 the next: live test 2026-12-14) */}
          {/* "Not priced", then the draft figure on its own small line (public main's eg-total is-unpriced): the two ran
              together as "Not priceddraft$X" (R2) */}
          {/* until the priced result for this model has arrived: a skeleton, never the empty estimate's $0.00 (R3) */}
          {totalShows === "loading" ? <b className="es2-total-v" role="status" aria-busy="true" aria-label={tx("Pricing…")}><span className="skeleton es2-total-skel" aria-hidden="true" /></b>
            : <b className={`es2-total-v${totalShows === "draft" ? " is-unpriced" : ""}`} style={totalShows === "draft" ? undefined : { "--es2-chars": String(totalShows === "empty" ? money(0) : live(tiles.total)).length }}>{totalShows === "empty" ? money(0) : totalShows === "draft" ? <Tx k={"Not priced<0>draft <1/></0>"} c={[<small className="es2-total-draft" />, live(tiles.total || 0)]} /> : live(tiles.total)}</b>}
          {totalShows === "loading" ? <span className="es2-total-n">{tx("Pricing…")}</span>
            : totalShows === "empty" ? <span className="es2-total-n">{tx("Nothing measured yet")}</span>
            : needPriceN ? <button type="button" className="es2-total-n is-open" onClick={() => { update({ show: "attention", packageId: "", query: "" }); focusFirstPrice(); }}><span className="es2-dot" aria-hidden="true" />{needWords(needPriceN - gaps.noQty - gaps.noOwner, gaps.noQty, gaps.noOwner)}</button>
            : unassigned ? <span className="es2-total-n">{tx("Unassigned areas are excluded from this total.")}</span>
            : <span className="es2-total-n">{tx("Every line has a quantity and a price.")}</span>}
        </div>
        {heldFocus && <Link className="ot-btn ot-btn-sm es2-held" data-testid="unassigned-held"
          to={projectPath(id) + "?focus=" + encodeFocus({ ...heldFocus, spots: heldFocus.spots.slice(0, 1) })}
          onClick={e => {
            if (!e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && requestOpenEvidence(id, heldFocus)) { e.preventDefault(); onGo("canvas"); }
          }}>{tx("Show unassigned areas")}<Icon name="arrowRight" size={13} /></Link>}
        {/* what needs you on this bid, under its total (they sat in the toolbar row over the lines) */}
        {/* what needs you, as chips — one each, never a banner and a button for the same thing */}
        {(unsent.length > 0 && !locked) || waiting.length > 0 || (waitingN > 0 && canEdit && !locked) || flaggedN > 0 || needN > 0 || (share && share.total > 0) || (canEdit && !locked && pricing) || (readiness && readiness.open > 0 && !locked) ? <div className="eg-chips es2-chips">
          {/* labor with no cost (QA 2026-11-30: "Labor $0 on every line"): said in the estimate, with the setup rate offered */}
          {readiness?.labor && !locked && <span className="eg-chip is-change" role="status" data-testid="labor-unpriced" title={readiness.labor.detail}>
            <StatusMark status="needs" decorative size="sm" />{tx("Labor not priced on {{pl}}", { pl: plural(readiness.labor.count, "line") })}
            {canEdit && readiness.labor.offer && <SetupLaborRateButton projectId={id} offer={readiness.labor.offer} />}
            {canEdit && !readiness.labor.offer && readiness.labor.choose && <WorkerLaborRateChoice projectId={id} choose={readiness.labor.choose} currency={currency} pick={false} />}</span>}
          {unsent.length > 0 && !locked && <button type="button" className="eg-chip is-change" disabled={sending} onClick={onSendUnsent}
            title={tx("Changed on the canvas, not in these numbers: {{map2}}", { map2: unsent.map((c) => c.tag).join(", ") })}>
            <span className="eg-chip-delta" aria-hidden="true">△</span>{sending ? tx("Bringing in…") : tx("{{plural}} · bring in", { plural: plural(unsent.length, "canvas change") })}</button>}
          {waiting.length > 0 && <Link className="eg-chip" to={reviewLink(id, waiting[0].id, waiting[0].sheets[0]?.id)} title={waiting.map((w) => `${w.tag}: ${waitingText(w)}`).join("\n")}>
            <StatusMark status="needs" decorative size="sm" />{plural(waiting.length, "condition")}{" "}{tx("waiting on the canvas")}</Link>}
          {keepN > 0 && canEdit && !locked && <button type="button" className="eg-chip" disabled={keeping} onClick={keepAllWaiting} data-testid="estimate-keep-all"
            title={tx("Keep the {{plural}} waiting on the canvas, as Keep on the canvas does; flagged ones stay for a look there", { plural: plural(keepN, "suggestion") })}>
            <StatusMark status="needs" decorative size="sm" />{keeping ? tx("Keeping…") : tx("Keep all · {{plural}}", { plural: plural(keepN, "suggestion") })}</button>}
          {justKept > 0 && <span className="eg-chip" role="status" data-testid="estimate-kept-now">
            <StatusMark status="progress" decorative size="sm" />{tx("Kept {{plural}} · updating the estimate…", { plural: plural(justKept, "suggestion") })}</span>}
          {flaggedN > 0 && flaggedRow && <Link className="eg-chip" to={reviewLink(id, "all", flaggedRow.sheets[0]?.id)} data-testid="estimate-flagged-review"
            title={tx("Suggestions with a flag (a revision changed the linework under them) are kept on the canvas, one look each")}>
            <StatusMark status="needs" decorative size="sm" />{flaggedN === 1 ? tx("1 flagged suggestion · check it on the canvas") : tx("{{n}} flagged suggestions · check them on the canvas", { n: flaggedN })}</Link>}
          {/* how much of the estimate has a price: lines priced / lines that need one (lib/estimateGrid.js pricedShare) */}
          {share && share.total > 0 && <span className="eg-chip" role="status" data-testid="estimate-priced-share" title={tx("{{priced}} of {{total}} lines that need a price have one", { priced: share.priced, total: share.total })}>
            <StatusMark status={share.pct === 100 && !labor?.laborMissing ? "done" : "progress"} decorative size="sm" />{pricedShareWords(share, labor)}</span>}
          {/* the same △ count as the Estimate tab (lib/projectWorkspace.js estimateNeeds): one number, one source */}
          {needN > 0 && <button type="button" className="eg-chip" aria-pressed={filters.show === "review"} onClick={() => update({ show: filters.show === "review" ? "" : "review" })}
            title={[placeholders.count && tx("{{lines}} at the $1 placeholder", { lines: plural(placeholders.count, "line") }), tx("lines without a price, changed since reviewed or touched by an answer")].filter(Boolean).join(" · ")}>
            <StatusMark status="needs" decorative size="sm" />{needN === 1 ? tx("1 line needs you") : tx("{{n}} lines need you", { n: needN })}{placeholders.count ? " " + tx("· {{countN}} at $1", { countN: placeholders.count }) : ""}</button>}
          {/* the bid's checklist (terms, markups, contact …) only when no line needs you: never two counts side by side */}
          {!needN && !locked && readiness && readiness.open > 0 && <button type="button" className="eg-chip" onClick={onOpenReadiness} title={tx("Open the readiness checklist")}>
            <StatusMark status={readiness.blocking ? "needs" : "progress"} decorative size="sm" />{tx("Before you bid:")}{" "}{readiness.blocking ? tx("{{n}} blocking", { n: readiness.blocking }) : tx("{{open}} to check", { open: readiness.open })} ›</button>}
          {canEdit && !locked && pricing && <label className="ot-check" title={tx("A price you type on a line that had none is also saved to your Library, so the next bid finds it")}>
          <input type="checkbox" checked={saveLib} onChange={(e) => toggleSaveLib(e.target.checked)} />{tx("Save to Library")}</label>}
        </div> : null}
        <div className="es2-actions">
          {exportMenu}
          {onProposal && <button type="button" className="ot-btn ot-btn-primary" data-testid="estimate-proposal" onClick={onProposal}>{tx("Proposal")}<Icon name="arrowRight" size={14} /></button>}
        </div>
        {firstPricing ? <div className="es2-note es2-first" aria-label={tx("Set up pricing")}>
          <b>{tx("Price your first estimate")}</b>
          <p>{tx("Import your company prices once, or type a price on a line for this bid. No prices or coverage are assumed.")}</p>
          <div className="es2-first-acts">
            <Link className="ot-link" to={`/library?tab=cost_items&project=${encodeURIComponent(id)}`}>{tx("Import company prices")}</Link>
            <button type="button" className="ot-link" onClick={workMissing}>{tx("Work through missing prices & quantities")}</button>
            <Link className="ot-link" to={`/projects/${id}/canvas`}>{tx("Review materials & coverage")}</Link>
          </div>
        </div> : <div className="es2-note">
          <b>{tx("Where these prices come from")}</b>
          <p>{saveLib && canEdit && !locked ? tx("Library prices come from your company cost library. A price typed on a line that had none is saved there too, so the next bid finds it.") : tx("Library prices come from your company cost library. A price typed here stays with this bid only.")}{" "}
            <Link className="ot-link" to={`/library?tab=cost_items&project=${encodeURIComponent(id)}`}>{tx("Open the cost library")}</Link></p>
        </div>}
      </aside>
      </div>
      </div>
      {inspector}
    </section>
  );
}

