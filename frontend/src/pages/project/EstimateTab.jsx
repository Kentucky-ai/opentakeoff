import { askEstimatingAssistant } from '../../lib/estimatingWorkspace.js';
import { DraftInput, DraftSelect } from "./DraftField.jsx";
import { blurNumber } from "../../lib/numericInput.js";
import RowPresence from "./RowPresence.jsx";
import { Empty } from "./shared.jsx";
import { altAmount, altOptions, altPatch, altValue } from "../../lib/alternates.js";
import { ApplyEstimateTemplate, TemplatePick } from "../../components/LibraryPicker.jsx";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router";
import { Icon } from "../../brand/icons.jsx";
import EstimateTabsRow from "../../components/EstimateTabsRow.jsx";
import EstimateWorkbench from "../../components/EstimateWorkbench.jsx";
import MarkupStack from "../../components/MarkupStack.jsx";
import { confirmDialog } from "../../lib/dialogs.js";
import { pendingByCondition } from "../../lib/estimateReviewQueue.js";
import { addonEntryRefusal, measuredSheetsByTag } from "../../lib/estimateGrid.js";
import { toast } from "../../lib/toast.js";
import { AddLineEditor, LibraryDrawer } from "../../components/EstimateAddLine.jsx";
import { Inspector } from "../../components/set/index.js";
import { formatDay, formatMoney } from "../../lib/displayFormat.js";
import { costResponsibility } from "../../lib/estimateView.js";
import { areaUnit, lenUnit, measureVal, measureInput, estimateUnits } from "../../lib/units.js";
import EstimatingControls from "../../components/EstimatingControls.jsx";
import BidLedgerPanel from "../../components/BidLedgerPanel.jsx";
import { Link } from "react-router";
import { isBidLocked } from "../../lib/bidLock.js";
import { EmptySheet } from "./Workspace.jsx";
import { VoidedNotice } from "../../components/SheetVoid.jsx";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
import { ExportMenu } from "../../components/EstimateExports.jsx";

export default function EstimateTab(props) {
  // still fetching: a loading sheet, not the "no lines yet" page (that one is for an estimate that really is empty)
  if (!props.model && props.modelKnown === false && !props.running)
    return <div data-tour="estimate-price" className="es" aria-busy="true"><EmptySheet title={tx("Loading…")} /></div>;
  if (!props.model || props.running) return <EstimateEmpty {...props} />;
  return <EstimateStage {...props} />;
}

// No estimate yet: three clear starts on the drafting grid (fix round F1) — take off on the plans, add lines from the
// library (the first line creates the estimate), or import a takeoff CSV; the company template stays one click away.
// The first line turns this empty page into the grid, which unmounts the form the person was typing in and drops keyboard
// focus on the page body. The grid opens its own Add line row on arrival instead, focus in its Description (a11y pass 2).
let continueAdding = false;

function EstimateEmpty({ id, running, libState, actionBusy, onEstimateApplied, setModel, onGo, docs, api, commitAddon, uploadTakeoffCsv, project, canEdit, canvasState, onSendUnsent, sending, pages, openSheet }) {
  const [adding, setAdding] = useState(false), [book, setBook] = useState(null);
  const csvRef = useRef(null), addBtn = useRef(null);
  const unsent = canvasState?.unsent || [];
  useEffect(() => { if (adding && !book) api.costbook().then(setBook).catch(() => setBook({ items: [] })); }, [adding, book, api]);
  const packages = (project?.work_packages || []).filter((p) => p.trade !== "general" && p.id !== "general").map((p) => ({ id: p.id, label: p.label || p.trade }));
  if (running) return <EmptySheet title={tx("Reading the documents…")}>{tx("The estimate opens when the reading finishes; you can measure on the canvas meanwhile.")}</EmptySheet>;
  // The same two cards as a priced estimate (owner, 2026-12-09), so nothing jumps when the first line lands: the lines'
  // card says there are none yet and sends you back to the canvas; the other ways to start sit quietly under it.
  const money0 = formatMoney(0, project?.currency || "USD");
  return (
    <div className="ewg es2 es2-empty">
      <EstimateTabsRow pages={pages} openSheet={openSheet} onGo={onGo} />
      <div className="es2-grid">
      <div className="es2-card es2-main">
        <header className="es2-head"><div className="es2-titles"><h2 className="es2-h">{tx("Estimate")}</h2><p className="es2-sub">{tx("Lines arrive as you measure")}</p></div></header>
        <div className="es2-blank">
          {/* measured on the canvas but never sent (the canvas sends a few seconds after the last change; closing it sooner
              left 21 measured shapes behind "No lines yet", trade check 2026-11-21) */}
          {unsent.length > 0 && isBidLocked(project) === false ? <>
            <b>{unsent.length === 1 ? tx("1 condition is") : tx("{{length}} conditions are", { length: unsent.length })}{" "}{tx("measured on the canvas but not in the estimate yet")}</b>
            <span>{unsent.slice(0, 6).map((c) => c.tag).join(", ")}{unsent.length > 6 ? " " + tx("and {{v1}} more", { v1: unsent.length - 6 }) : ""}</span>
            <button type="button" className="ot-btn ot-btn-primary" disabled={sending} onClick={onSendUnsent}>{sending ? tx("Bringing in…") : tx("Bring them in")}</button>
          </> : <>
            <b>{tx("No lines yet")}</b>
            <span>{tx("Measure on the canvas; each condition's materials and labor arrive here, priced from your cost library.")}</span>
            <button type="button" className="ot-btn ot-btn-primary" data-testid="estimate-back-to-canvas" onClick={() => onGo("canvas")}><Icon name="takeoff" size={15} />{tx("Back to the canvas")}</button>
          </>}
          <span className="es2-blank-more">
            {canEdit !== false && <button type="button" ref={addBtn} className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setAdding(true)}>{tx("Add a line")}</button>}
            <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => csvRef.current?.click()}>{tx("Import a CSV")}</button>
            <input ref={csvRef} type="file" accept=".csv,text/csv" hidden onChange={(e) => { uploadTakeoffCsv?.(e.target.files); e.target.value = ""; }} />
          </span>
        </div>
      {adding && <div className="es-empty-add"><AddLineEditor book={book} packages={packages} packageId={packages[0]?.id || ""} currency={project?.currency || "USD"} onCancel={() => { setAdding(false); requestAnimationFrame(() => addBtn.current?.focus()); }}
        onAdd={async (fields) => { continueAdding = true; try { await commitAddon(`ln-${Date.now().toString(36)}`, fields, { mint: true }); } catch (e) { continueAdding = false; throw e; } }} /></div>}
        <footer className="es2-foot es2-foot-tpl"><span>{tx("Or start from a company template:")}</span><span className="es2-tpl"><TemplatePick kind="estimate" label={tx("Template")} state={libState} />
          <ApplyEstimateTemplate projectId={id} client={api} state={libState} disabled={actionBusy} onApplied={(m) => { setModel(m); onEstimateApplied?.(m); }} /></span></footer>
      </div>
      <aside className="es2-card es2-side" aria-label={tx("Bid total")}>
        <header className="es2-head"><div className="es2-titles"><h2 className="es2-h">{tx("Bid total")}</h2></div></header>
        <dl className="es2-rows">
          {[tx("Material"), tx("Labor"), tx("Sales tax"), tx("Overhead"), tx("Profit")].map((label) => <div key={label}><dt>{label}</dt><dd>{money0}</dd></div>)}
        </dl>
        <div className="es2-total"><span className="es2-total-l">{tx("Bid total")}</span><b className="es2-total-v">{money0}</b><span className="es2-total-n">{tx("Nothing measured yet")}</span></div>
        <div className="es2-actions">
          <button type="button" className="ot-btn" disabled>{tx("Export")}</button>
          <button type="button" className="ot-btn ot-btn-primary" disabled>{tx("Proposal")}<Icon name="arrowRight" size={14} /></button>
        </div>
        <div className="es2-note"><b>{tx("Where these prices come from")}</b>
          <p>{tx("Library prices come from your company cost library. A price typed here stays with this bid only.")}</p></div>
      </aside>
      </div>
    </div>
  );
}

function EstimateStage({ actionBusy, addAlternate, api, buildEstimate, commitAddon, commitAlternate, commitProductivity, commitSettings, commitTravel, deleteAddon, deleteAlternate, distBusy, distMsg, estRules, estView, explodeBusy, flooringOn, getDistance, id, libState, model, priced, pricedBusy, project, saveAddress, setAtticStock, setContainerRounding, setErr, setEstView, setEstimatingRule, setModel, setPriced, setScopeMeasure, settings, showPricing, priceError, uploadTakeoffCsv, flags, questions, section, navTick, onGo, canvasState, onSendUnsent, sending, checks = [], onOpenReadiness, exportWithReadiness, pages, openSheet }) {
  // the stage is the grid; markups, bid settings and the library open as drawers beside it (fix round F1, owner 2026-10-31)
  const [drawer, setDrawer] = useState(""), [addRequest, setAddRequest] = useState(() => { const go = continueAdding; continueAdding = false; return go ? { takeoff: false, n: Date.now() } : null; });
  useEffect(() => {
    const first = String(section || "").split("/")[0];
    if (first === "markups") setDrawer("markups");
    else if (first === "settings" || first === "alternates" || first === "details") setDrawer("settings");
  }, [section, navTick]);
  const csvRef = useRef(null);
  const locked = isBidLocked(project) !== false;
  // Invalidating prices must not unmount the rate fields a person is tabbing through.
  // Retain their last structure; invalidate the dollars until fresh pricing arrives.
  const lastPricing = useRef(null);
  useEffect(() => { if (priced) lastPricing.current = { id, value: priced }; }, [id, priced]);
  const editorPricing = priced || (lastPricing.current?.id === id ? lastPricing.current.value : null);
  const pricingCurrent = !!priced;
  const location = useLocation();
  // The company costbook (cost codes, production rates, tax jurisdictions) and the canvas's waiting suggestions: what
  // the grid offers in its pickers and links to review (audit #31, #32, #34).
  const [book, setBook] = useState(null), [pending, setPending] = useState(null);
  const [conditionColors, setConditionColors] = useState(null);
  const [conditionKinds, setConditionKinds] = useState(null);   // each condition's measure kind, for its group's "N SF measured"
  const [areaDocument, setAreaDocument] = useState(null);
  const [conditionSheets, setConditionSheets] = useState(null);   // where each condition was measured, for "measured on A1-111"
  // the units the Estimate shows, decided as the canvas and the exports decide them (lib/units.js estimateUnits; tester W6)
  const [canvasUnits, setCanvasUnits] = useState(""), [companyUnits, setCompanyUnits] = useState("");
  useEffect(() => { let live = true; api.getSettings?.().then((c) => { if (live) setCompanyUnits(c?.units_system || ""); }).catch(() => {}); return () => { live = false; }; }, [api]);
  // a Keep made from here or from the chat (otp:assistant-wrote) re-reads them, so the waiting count follows it
  const [keptTick, setKeptTick] = useState(0);
  useEffect(() => {
    const again = (e) => { if (!e.detail?.projectId || e.detail.projectId === id) setKeptTick((n) => n + 1); };
    window.addEventListener("otp:assistant-wrote", again);
    return () => window.removeEventListener("otp:assistant-wrote", again);
  }, [id]);
  // the Library too: a labor rate taken from a line's offer changes its labor item (lib/laborOffer.js)
  useEffect(() => { let live = true; api.costbook().then((b) => { if (live) setBook(b); }).catch(() => { if (live) setBook(null); }); return () => { live = false; }; }, [api, id, keptTick]);
  useEffect(() => {
    let live = true;
    Promise.all([api.getAnnotations(id), api.planIndex(id, true).catch(() => null)])
      .then(([ann, index]) => { if (!live) return; setPending(pendingByCondition(ann, index?.sheets || []));
        // each condition's colour on the canvas, for its swatch in the estimate
        setConditionColors(new Map((ann?.conditions || []).filter((c) => c.color).map((c) => [String(c.finish_tag || c.name || "").trim().toLowerCase(), c.color])));
        setConditionKinds(new Map((ann?.conditions || []).filter((c) => c.measure_kind).map((c) => [String(c.finish_tag || c.name || "").trim().toLowerCase(), c.measure_kind])));
        setAreaDocument({ id, ann }); setConditionSheets(measuredSheetsByTag(ann)); setCanvasUnits(ann?.units || ""); })
      .catch(() => { if (live) setPending(null); });
    return () => { live = false; };
  }, [api, id, model?.rev, keptTick]);
  // Every grid write returns its promise, so its error is shown beside the field that made it (audit #33).
  const repriced = useCallback(async (m) => { setModel(m); setPriced(await api.pricedEstimate(id)); }, [api, id, setModel, setPriced]);
  const onEdit = useCallback(async (target, fields, itemId) => repriced(await api.edit(id, target, { fields, ...(itemId ? { id: itemId } : {}) })), [api, id, repriced]);
  const canEdit = project.collaboration?.can_edit !== false && !["owner", "reviewer", "viewer"].includes(project.current_role);
  // ?highlight=<finish tag>: an assembly was just applied to that condition — its lines are shown highlighted (audit #37).
  const highlightTag = new URLSearchParams(location.search).get("highlight") || "";
  const highlightLines = useMemo(() => new Set(highlightTag ? (editorPricing?.lines || []).filter((l) => (l.finish_tag || "").toUpperCase() === highlightTag.toUpperCase()).map((l) => l.id) : []), [highlightTag, editorPricing]);
  return (
    (() => {
      const lines = model.estimate_lines || [];
      const linesByScope = {};
      for (const ln of lines) (linesByScope[ln.scope_item_ref] ||= []).push(ln);
      const fmt = (n) => (n == null ? "—" : Number(n).toLocaleString(appLocale(), { maximumFractionDigits: 2 }));
      const onQty = (si, field, e) => {
        const v = e.target.value.trim();
        const n = v === "" ? null : measureInput(Number(v), field, model.units_system);
        if (v !== "" && !Number.isFinite(n)) { setErr(tx("Enter a finite quantity.")); return; }
        if (n !== (si.measure?.[field] ?? null)) setScopeMeasure(si.id, { [field]: n });
      };
      // Faithful "as imported" view: collapse the imported takeoff to one card
      // per surface (takeoff name), showing every assembly component verbatim.
      const to = project.takeoff;
      const surfaces = (() => {
        if (!to) return [];
        const by = {};
        for (const pg of to.pages) for (const it of pg.items) {
          const k = it.takeoff || "(untagged)";
          (by[k] ||= { name: k, plans: new Set(), items: [] });
          by[k].items.push(it); by[k].plans.add(pg.plan);
        }
        const num = (s) => parseFloat(String(s ?? "").replace(/,/g, "")) || 0;
        const isArea = (u) => /sq\s?ft|sqft|\bsf\b/i.test(u || "");
        const isLin = (u) => /ln\s?ft|\blf\b|lin/i.test(u || "");
        return Object.values(by).map((s) => {
          let area = 0, lin = 0;
          for (const it of s.items) {
            const m = num(it.meas_qty || it.qty);
            const u = it.meas_unit || it.unit;
            if (isArea(u)) area = Math.max(area, m);
            else if (isLin(u)) lin = Math.max(lin, m);
          }
          return { ...s, plans: [...s.plans], area, lin };
        });
      })();
      // Default view: the assembly explosion whenever recipe lines exist. Legacy CSV
      // imports used to win the default even on a project with a full assembly
      // takeoff — the tab opened on the imported list and read as "estimate is stale".
      const view = estView ?? (to && !lines.length ? "imported" : "spline");
          {/* GC bid alternates (modules/estimator_guide/alternates.py). Each is priced as the
              bid WITH it accepted minus the base bid — same margins, tax, freight — so an
              add reads +, a deduct −, a VE swap the difference. Never in the base total.
              Members are assigned where they live: the add-on's Alternate picker below the
              name, a build-up row's or condition's picker on the canvas, a single shape's
              in Select mode. Amounts come from the priced overlay (Price it). */}
      const alternatesCard = (() => {
            const alts = model.alternates || [];
            const pricedAlts = priced?.alternates || [];
            const byId = Object.fromEntries(pricedAlts.map((x) => [x.id, x]));
            const unlisted = pricedAlts.filter((x) => !x.registered);
            const cell = { padding: "4px 6px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-mono)", fontSize: 11 };
            const money = (n) => formatMoney(Number(n || 0), priced?.currency || model.currency || "USD");
            // an alternate whose every line is still unrated has no amount yet — "ADD $0.00"
            // would read as a price
            const amount = (pa) => (pa.unpriced && !pa.total
              ? (pa.lines.some((line) => line.needs_qty) ? tx("complete quantities to price it") : tx("set rates to price it"))
              : altAmount(pa.total));
            const row = (a, pa) => (
              <div key={a.id} data-activity-kind="alternate" data-activity-id={a.id} style={{ display: "flex", flexDirection: "column", gap: 4, paddingBottom: 6, borderBottom: "1px dashed var(--ink-faint)" }}>
                <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                  <DraftInput name="alternate-label" legacyKey={JSON.stringify(a.label)} defaultValue={a.label} placeholder={tx("ALT 1")} title={tx("The GC's own numbering, exactly as their bid form says it")}
                    disabled={!pa?.registered && !!pa && !alts.some((x) => x.id === a.id)}
                    onBlur={(e) => e.target.value !== a.label && commitAlternate(a.id, { label: e.target.value })}
                    style={{ ...cell, width: 96, fontWeight: 700 }} />
                  <DraftInput name="alternate-description" legacyKey={JSON.stringify(a.description)} defaultValue={a.description} placeholder={tx("what the GC reads — e.g. glue-down in lieu of stretch-in")}
                    onBlur={(e) => e.target.value !== a.description && commitAlternate(a.id, { description: e.target.value })}
                    style={{ ...cell, flex: "1 1 240px", minWidth: 180 }} />
                  <DraftSelect name="alternate-kind" value={a.kind || "add"} onChange={(e) => commitAlternate(a.id, { kind: e.target.value })}
                    title={tx("How the GC's form words it — the sign still comes from the arithmetic, and a mismatch is flagged")}
                    style={{ ...cell, width: 82, cursor: "pointer" }}>
                    <option value="add">{tx("add")}</option>
                    <option value="deduct">{tx("deduct")}</option>
                  </DraftSelect>
                  <span data-alt-total style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, fontWeight: 700, minWidth: 150, textAlign: "right",
                    color: !pa || (pa.unpriced && !pa.total) ? "var(--ink-muted)" : pa.total < 0 ? "var(--c-danger)" : "var(--c-positive, var(--ink))" }}>
                    {!priced ? tx("Price it to see") : !pa ? "—" : amount(pa)}
                  </span>
                  <button type="button" className="ot-btn ot-btn-sm" onClick={() => askEstimatingAssistant(`Explain alternate ${a.id}. Read the alternates and the current estimate. Describe changed scope, quantity basis, costs, selling-price impact and unresolved inputs. Distinguish replacement from additive work; do not change this alternate.`, { record_kind: 'alternate', record_id: a.id })}>{tx("Explain alternate")}</button>
                  {alts.some((x) => x.id === a.id) && (
                    <button type="button" className="ot-icon-btn" onClick={() => deleteAlternate(a)} aria-label={tx("Remove alternate {{v1}}", { v1: a.label || a.id })} title={tx("Remove this alternate from the list")}><Icon name="close" size={14} /></button>
                  )}
                </div>
                {pa && (pa.notes || []).map((n, i) => (
                  <div key={i} style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--c-warning)" }}>⚠ {n}</div>
                ))}
                {pa && pa.lines.length > 0 && (
                  <details>
                    <summary style={{ fontSize: 13, fontWeight: 500, color: "var(--cobalt)", cursor: "pointer" }}>
                      {pa.lines.length} {" "}<Tx k={"line<0/> · labor <1/> · material <2/> · tax"} c={[pa.lines.length === 1 ? "" : "s", money(pa.delta.labor_bid), money(pa.delta.hard_material_bid)]} />{" "} {money(pa.delta.tax)}
                    </summary>
                    <div style={{ marginTop: 6, display: "grid", gridTemplateColumns: "0.6fr 1.6fr 0.9fr 0.9fr 0.9fr", gap: "3px 8px", fontFamily: "var(--f-mono)", fontSize: 12 }}>
                      <span style={{ color: "var(--ink-muted)" }}>{tx("Condition")}</span><span style={{ color: "var(--ink-muted)" }}>{tx("Item")}</span>
                      <span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("Base → with alt")}</span><span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("Δ qty")}</span>
                      <span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("Δ cost")}</span>
                      {pa.lines.map((l, i) => (
                        <Fragment key={i}>
                          <span>{l.finish_tag || (l.addon ? "add-on" : "")}</span>
                          <span style={{ wordBreak: "break-word", color: l.unpriced ? "var(--c-danger)" : "var(--ink)" }}>{l.item}{l.needs_qty ? " " + tx("— needs quantity") : l.unpriced ? " " + tx("— set a rate") : ""}</span>
                          <span style={{ textAlign: "right", color: "var(--ink-muted)" }}>{fmt(l.base_qty)} → {fmt(l.alt_qty)} {l.unit}</span>
                          <span style={{ textAlign: "right" }}>{l.needs_qty ? "—" : `${l.delta_qty > 0 ? "+" : ""}${fmt(l.delta_qty)}`}</span>
                          <span style={{ textAlign: "right" }}>{l.unpriced ? "—" : money(l.delta_cost)}</span>
                        </Fragment>
                      ))}
                    </div>
                  </details>
                )}
              </div>
            );
            return (
              <div data-alternates-card style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "9px 14px", borderBottom: alts.length || unlisted.length ? "1px solid var(--ink-faint)" : "none", flexWrap: "wrap" }}>
                  <span className="ot-section-title">{tx("Alternates")}</span>
                  <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {alts.length || unlisted.length ? tx("the GC's bid alternates — priced separately, never in the base bid") : "none · the GC's bid alternates, priced separately from the base bid"}
                  </span>
                  {priced && pricedAlts.length > 0 && (
                    <span style={{ marginLeft: "auto", fontFamily: "var(--f-mono)", fontSize: 11 }}>{tx("base bid")}{" "}{money(priced.totals.bid_total)}</span>
                  )}
                  {!alts.length && !unlisted.length && (
                    <button type="button" name="add-alternate" className="ot-btn ot-btn-sm" style={{ marginLeft: "auto" }} onClick={addAlternate}><Icon name="plus" size={15} />{tx("Add alternate")}</button>
                  )}
                </div>
                {(alts.length > 0 || unlisted.length > 0) && (
                  <div style={{ padding: "8px 14px", display: "flex", flexDirection: "column", gap: 8 }}>
                    {alts.map((a) => row(a, byId[a.id]))}
                    {unlisted.map((pa) => row({ id: pa.id, label: pa.label, description: "", kind: pa.kind }, pa))}
                  </div>
                )}
                {(alts.length > 0 || unlisted.length > 0) && <div style={{ padding: "0 14px 10px" }}>
                  <button type="button" name="add-alternate" className="ot-btn ot-btn-sm" onClick={addAlternate}>
                    <Icon name="plus" size={15} />{tx("Add alternate")}
                  </button>
                </div>}
              </div>
            );
      })();
      // A price typed in a line writes the same project override the old rate lists wrote (same /edit targets and keys); a
      // line that already has its own finish price keeps it to that finish (finish_tags → "tag :: label").
      // zero: the person typed $0.00 on purpose (owner-furnished, no charge): a real price, not "clear mine"
      const onRate = (kind, label, value, finishTag, zero) => finishTag
        ? onEdit(kind === "labor" ? "labor_override" : "finish_price", { label, [kind === "labor" ? "rate" : "price"]: value, finish_tags: [finishTag], ...(zero ? { zero_ok: true } : {}) })
        : onEdit(kind === "labor" ? "labor_override" : kind === "installed" ? "installed_price" : "finish_price", { label, [kind === "labor" ? "rate" : "price"]: value, ...(zero ? { zero_ok: true } : {}) });
      // The takeoff exactly as a CSV imported it, one card per surface (quantities only). With no import, the CSV
      // is taken right here — the "Takeoffs tab" the old empty state pointed to no longer exists (audit #66).
      const importedView = to ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
                {to.item_count} {" "}<Tx k={"items · <0/> surfaces · <1/> — exactly as imported, quantities only"} c={[surfaces.length, to.source_csv || tx("“Item Cost By Type” CSV")]} />
              </div>
              {surfaces.map((s) => (
                <div key={s.name} style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "9px 14px", borderBottom: "1px solid var(--ink-faint)", flexWrap: "wrap" }}>
                    <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, fontWeight: 700, color: "var(--cobalt)" }}>{s.name}</span>
                    {s.area > 0 && <span style={{ fontFamily: "var(--f-mono)", fontSize: 11, fontWeight: 600 }}>{fmt(s.area)} sf</span>}
                    {s.lin > 0 && <span style={{ fontFamily: "var(--f-mono)", fontSize: 11, fontWeight: 600 }}>{fmt(s.lin)} lf</span>}
                    <span style={{ marginLeft: "auto", fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)" }}>{s.items.length}{" "}{tx("components ·")}{" "}{s.plans.join(", ")}</span>
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "1.4fr 0.7fr 110px 1fr", gap: 8, padding: "7px 14px", borderBottom: "1px solid var(--ink-faint)", fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)" }}>
                    <span>{tx("Item")}</span><span>{tx("Type")}</span><span style={{ textAlign: "right" }}>{tx("Qty")}</span><span>{tx("Assembly")}</span>
                  </div>
                  {s.items.map((it, j) => (
                    <div key={j} className="row" style={{ display: "grid", gridTemplateColumns: "1.4fr 0.7fr 110px 1fr", gap: 8, padding: "8px 14px", borderBottom: j === s.items.length - 1 ? "none" : "1px solid var(--ink-faint)", alignItems: "center" }}>
                      <span style={{ fontFamily: "var(--f-body)", fontSize: 12, wordBreak: "break-word" }}>{it.item}</span>
                      <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: it.cost_type === "Labor" ? "var(--c-warning)" : "var(--ink-muted)" }}>{it.cost_type}</span>
                      <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, textAlign: "right" }}>{it.qty} <span style={{ color: "var(--ink-muted)", fontSize: 11.5 }}>{it.unit}</span></span>
                      <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)", wordBreak: "break-word" }}>{it.assembly}</span>
                    </div>
                  ))}
                </div>
              ))}
              <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap", padding: "2px 0" }}>
                <button type="button" className="ot-btn ot-btn-primary" onClick={buildEstimate} disabled={explodeBusy}>
                  {explodeBusy ? tx("Rebuilding…") : tx("Rebuild from recipes")}
                </button>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
                  {tx("builds scope items from this import, breaks each into its materials and labor, and flags gaps")}
                </span>
              </div>
            </div>
      ) : (
        <Empty>{tx("No takeoff imported.")}{" "}<label className="ot-btn ot-btn-sm" style={{ marginLeft: 8 }}><Icon name="upload" size={14} />{tx("Import an “Item Cost By Type” CSV")}
          <input type="file" accept=".csv,text/csv" hidden onChange={(e) => { uploadTakeoffCsv?.(e.target.files); e.target.value = ""; }} /></label></Empty>
      );
      const open = checks.filter((c) => !c.done && !c.after);
      const labor = open.find((c) => c.id === "gate:labor_unpriced");
      const readiness = { open: open.length, blocking: open.filter((c) => c.blocking).length,
        labor: labor ? { count: labor.count || 0, detail: labor.detail || "", offer: labor.quick || null, hours: labor.hours || [], choose: labor.choose || null } : null };
      const menu = [
        { label: tx("Add from your library…"), icon: "plus", run: () => setDrawer("library"), disabled: locked || !canEdit },
        { label: tx("Add from the takeoff…"), icon: "takeoff", run: () => setAddRequest({ takeoff: true, n: Date.now() }), disabled: locked || !canEdit },
        "sep",
        { label: tx("Markups"), icon: "list", hint: tx("every step of the bid total"), run: () => setDrawer("markups") },
        { label: tx("Bid settings"), icon: "settings", hint: "alternates, add-ons, templates, travel, crews, rules", run: () => setDrawer("settings") },
        to && { label: view === "imported" ? tx("Priced estimate") : tx("Takeoff as imported"), icon: "document", run: () => setEstView(view === "imported" ? "spline" : "imported") },
        { id: "import", label: tx("Import a takeoff CSV…"), icon: "upload", run: () => csvRef.current?.click(), disabled: locked },
      ];
      const addLine = (fields) => commitAddon(`ln-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`, fields, { mint: true });
      return (
        <div data-tour="estimate-price" className="es">
          <input ref={csvRef} type="file" accept=".csv,text/csv" hidden onChange={(e) => { uploadTakeoffCsv?.(e.target.files); e.target.value = ""; }} />
          <VoidedNotice api={api} projectId={id} rev={model?.rev} Link={Link} />
          {view === "imported" ? <>
            <div className="eg-head"><h2 className="eg-title"><span className="eg-title-no" aria-hidden="true">03</span>{tx("Estimate · takeoff as imported")}</h2><span className="pw-spacer" />
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => setEstView("spline")}>{tx("Back to the priced estimate")}</button></div>
            {importedView}</>
          : <EstimateWorkbench key={id} exportMenu={<ExportMenu projectId={id} exportWithReadiness={exportWithReadiness} onMore={() => onGo("proposal", "track")} />}
            conditionColors={conditionColors} conditionKinds={conditionKinds} conditionSheets={conditionSheets} areaDocument={areaDocument?.id === id ? areaDocument.ann : null} units={estimateUnits({ model, canvas: canvasUnits, company: companyUnits })} onProposal={() => onGo("proposal")} pages={pages} openSheet={openSheet} {...{id, model, project, pricedBusy, priceError, pending, book, canEdit, onEdit, flags, questions, section, navTick, onGo, canvasState, onSendUnsent, sending, locked, menu, readiness, onOpenReadiness, addRequest, commitAddon, deleteAddon}} onRefresh={showPricing}
            pricing={editorPricing} current={pricingCurrent} onRate={onRate} highlight={highlightLines} onOpenMarkups={() => setDrawer("markups")} />}
          <Inspector open={drawer === "markups"} onClose={() => setDrawer("")} placement="fixed" eyebrow={tx("Estimate")} title={tx("Markups")} className="es-drawer es-drawer-wide"
            subtitle={tx("Every step of the bid total, in the order it is calculated. The running total ends on the Bid total.")}>
            <MarkupStack model={model} pricing={editorPricing} current={pricingCurrent} book={book} canEdit={canEdit && !locked}
              onRates={(fields) => onEdit("markup", fields)} onLaborOnly={(v) => onEdit("labor_only", { value: v })} onPricingMethod={(v) => onEdit("pricing_method", { value: v })} />
          </Inspector>
          <LibraryDrawer open={drawer === "library"} onClose={() => setDrawer("")} book={book} currency={editorPricing?.currency || model.currency || "USD"}
            packages={(project.work_packages || []).filter((p) => p.trade !== "general" && p.id !== "general").map((p) => ({ id: p.id, label: p.label || p.trade }))}
            packageId={(project.work_packages || []).find((p) => p.trade !== "general" && p.id !== "general")?.id || ""} onAdd={addLine} />
          <Inspector open={drawer === "settings"} onClose={() => setDrawer("")} placement="fixed" eyebrow={tx("Estimate")} title={tx("Bid settings")} className="es-drawer es-drawer-wide"
            subtitle={tx("Alternates, add-ons, templates, travel, crews, estimating rules and typed quantities.")}>
          <div className="es-settings" data-section="settings">
          <h3 className="set-h">{tx("Alternates")}</h3>
          {alternatesCard}
          <h3 className="set-h">{tx("This estimate")}</h3>
          <>
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
            <button type="button" className="ot-btn ot-btn-sm" onClick={async () => { if (await confirmDialog({ title: tx("Rebuild every quantity from the takeoff?"), body: tx("Each line's quantity is recomputed from the measured scope and its build-up. Your typed prices and quantity overrides stay; changed lines go back to Needs review."), confirmLabel: tx("Rebuild") })) buildEstimate(); }} disabled={explodeBusy || locked}>
              <Icon name="refresh" size={15} />{explodeBusy ? tx("Rebuilding…") : tx("Rebuild quantities from the takeoff…")}</button>
            <span className="pw-note">{lines.length} {" "}<Tx k={"line<0/> · prices are applied on top of the takeoff, never saved into it"} c={[lines.length === 1 ? "" : "s"]} /></span>
          </div>
          {/* Company Library: the estimate template this job follows (markups, default
              lines, sections) and the bid sheet its export fills. Applying previews first
              and never removes anything — see components/LibraryPicker.jsx. */}
          <div style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap", padding: "8px 12px", border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
            <TemplatePick kind="estimate" label={tx("Template")} state={libState} />
            <ApplyEstimateTemplate projectId={id} client={api} state={libState} disabled={actionBusy}
              onApplied={async (m) => { setModel(m); if (priced) setPriced(await api.pricedEstimate(id)); }} />
            <span style={{ marginLeft: "auto" }} />
            <TemplatePick kind="bidsheet" label={tx("Bid sheet")} state={libState} />
          </div>
          {/* Costs the takeoff cannot produce — supervision, a deployment, the job
              that is simply a pain to work. Nothing measures them, so nothing derives
              them: the estimator types the name, the count and the rate, and picks
              which half of the bid it lands in (labor takes labor margin; material
              takes material margin, tax and freight). They ride into the priced
              estimate and onto the bid sheet as their own lines. */}
          {(() => {
            const addons = model.addons || [];
            const UNITS = ["ls", "ea", "day", "wk", "mo", "hr", "sf", "lf"];
            const money = (n) => formatMoney(n, priced?.currency || model.currency || "USD");
            const ext = (a) => (a.unit_cost == null || a.unit_cost === "" ? null : Number(a.unit_cost) * (a.qty == null || a.qty === "" ? 1 : Number(a.qty)));
            // the header total is the BASE bid's add-ons — one that exists only in an alternate is priced there
            const total = addons.filter((a) => !a.alternate).reduce((n, a) => n + (ext(a) || 0), 0);
            const cell = { padding: "4px 6px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-mono)", fontSize: 11 };
            const num = (v) => (v === "" ? "" : v);
            return (
              <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12 }}>
                <div style={{ display: "flex", alignItems: "baseline", gap: 10, padding: "9px 14px", borderBottom: addons.length ? "1px solid var(--ink-faint)" : "none", flexWrap: "wrap" }}>
                  <span className="ot-section-title">{tx("Add-ons")}</span>
                  <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                    {tx("costs no measure implies — supervision, deployments, the difficulty of the job")}
                  </span>
                  {total > 0 && (
                    <span style={{ marginLeft: "auto", fontFamily: "var(--f-mono)", fontSize: 11 }}>{money(total)}{" "}{tx("cost")}</span>
                  )}
                </div>
                {addons.length > 0 && (
                  <div style={{ padding: "8px 14px", display: "flex", flexDirection: "column", gap: 6 }}>
                    {addons.map((a) => (
                      <div key={a.id} data-activity-kind="addon" data-activity-id={a.id} style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                        <RowPresence kind="addon" id={a.id} />
                        <DraftInput field="name" legacyKey={JSON.stringify(a.name)} defaultValue={a.name} placeholder={tx("what it is")} title={tx("What we have to provide or perform")}
                          onBlur={(e) => e.target.value !== a.name && commitAddon(a.id, { name: e.target.value })}
                          style={{ ...cell, flex: "1 1 190px", minWidth: 150 }} />
                        <DraftInput field="qty" legacyKey={JSON.stringify(num(a.qty))} defaultValue={num(a.qty)} placeholder={tx("qty")} inputMode="decimal" title={tx("How many — blank counts as one")}
                          onBlur={(e) => { if (String(num(a.qty) ?? "") === e.target.value) return; const why = addonEntryRefusal("qty", e.target.value);
                            if (why) { e.target.value = String(num(a.qty) ?? ""); toast.error(why, { key: `addon-qty-${a.id}` }); return; } commitAddon(a.id, { qty: e.target.value }); }}
                          style={{ ...cell, width: 62, textAlign: "right" }} />
                        <DraftSelect value={a.unit || "ls"} onChange={(e) => commitAddon(a.id, { unit: e.target.value })} style={{ ...cell, width: 62, cursor: "pointer" }}>
                          {UNITS.map((u) => <option key={u} value={u}>{u}</option>)}
                        </DraftSelect>
                        <label className="ot-label" style={{ display: "flex", gap: 4, alignItems: "center" }}><input type="checkbox" checked={!!a.credit} onChange={(e) => commitAddon(a.id, { credit: e.target.checked, ...(!e.target.checked && Number(a.unit_cost) < 0 ? { unit_cost: 0 } : {}) })} />{tx("Credit")}</label>
                        <DraftInput field="unit_cost" legacyKey={JSON.stringify(num(a.unit_cost))} defaultValue={num(a.unit_cost)} placeholder={tx("$ each")} inputMode="decimal" title={tx("Your cost per unit — margin is applied on top, by section")}
                          onBlur={(e) => { if (String(num(a.unit_cost) ?? "") === e.target.value) return; const why = addonEntryRefusal("unit_cost", e.target.value, { credit: !!a.credit });
                            if (why) { e.target.value = String(num(a.unit_cost) ?? ""); toast.error(why, { key: `addon-cost-${a.id}` }); return; } commitAddon(a.id, { unit_cost: e.target.value }); }}
                          style={{ ...cell, width: 84, textAlign: "right" }} />
                        <DraftSelect value={a.section || "labor"} onChange={(e) => commitAddon(a.id, { section: e.target.value })}
                          title={tx("Which half of the bid it lands in — labor takes labor margin; material takes material margin, tax and freight")}
                          style={{ ...cell, width: 82, cursor: "pointer" }}>
                          <option value="labor">{tx("labor")}</option>
                          <option value="material">{tx("material")}</option>
                          <option value="equipment">{tx("equipment")}</option><option value="subcontract">{tx("subcontract")}</option><option value="other">{tx("other")}</option>
                        </DraftSelect>
                        {((model.alternates || []).length > 0 || altValue(a)) && (
                          <DraftSelect name="addon-alternate" value={altValue(a)} onChange={(e) => commitAddon(a.id, altPatch(e.target.value))}
                            title={tx("Bid alternate — base bid, only in an alternate (priced there, never in the base), or a base add-on an alternate deducts")}
                            style={{ ...cell, maxWidth: 170, cursor: "pointer", borderColor: altValue(a) ? "var(--c-warning)" : "var(--ink-faint)" }}>
                            {altOptions(model.alternates, altValue(a)).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                          </DraftSelect>
                        )}
                        <span style={{ fontFamily: "var(--f-mono)", fontSize: 11, width: 92, textAlign: "right", color: ext(a) == null ? "var(--c-danger)" : "var(--ink)" }}>
                          {ext(a) == null ? tx("set a rate") : money(ext(a))}
                        </span>
                        <DraftInput field="note" legacyKey={JSON.stringify(a.note)} defaultValue={a.note} placeholder={tx("what it is for — the line a GC will ask about")}
                          onBlur={(e) => e.target.value !== a.note && commitAddon(a.id, { note: e.target.value })}
                          style={{ ...cell, flex: "1 1 200px", minWidth: 150, color: "var(--ink-muted)" }} />
                        <button type="button" className="ot-icon-btn" onClick={() => deleteAddon(a.id)} aria-label={`Remove add-on ${a.name || ""}`.trim()} title={tx("Remove this add-on")}><Icon name="close" size={14} /></button>
                      </div>
                    ))}
                  </div>
                )}
                <div style={{ padding: addons.length ? "0 14px 10px" : "0 14px 10px" }}>
                  <button type="button" className="ot-btn ot-btn-sm" onClick={() => commitAddon(`ad-${Date.now().toString(36)}`, { name: "", qty: 1, unit: "ls", section: "labor" }, { mint: true })}>
                    <Icon name="plus" size={15} />{tx("Add an add-on")}
                  </button>
                </div>
              </div>
            );
          })()}
          <BidLedgerPanel key={`bid-ledger-${id}`} id={id} project={project} priced={priced} onPriced={setPriced} />
          <EstimatingControls id={id} model={model} project={project} priced={priced} onModel={setModel} onPriced={setPriced} onError={setErr} />
          <details className="ew-settings-group" open={!!(model.travel?.one_way_miles || model.travel?.days || model.travel?.crew)}><summary>{tx("Travel")}{" "}<small>{model.travel?.one_way_miles ? tx("{{one_way_miles2}} mi one way · {{v12}} deployment(s) · {{v22}} day(s)", { one_way_miles2: Math.round(model.travel.one_way_miles), v12: Math.round(model.travel.deployments ?? 1), v22: Math.round(model.travel.days ?? 0) }) : "none · carried at cost"}</small></summary><div className="ew-settings-body">
                {(() => {
                  const cs = settings || {};
                  const t = model.travel || {};
                  // Crew/days estimator — total takeoff sqft ÷ productivity (sf per crew-day),
                  // split into days by the default crew size. Rates are editable company
                  // settings (placeholders until accounting supplies the real numbers).
                  const totalSqft = (model.scope_items || []).reduce((s, si) => s + (Number(si.measure?.area_sf) || 0), 0);
                  const sqftPerCD = Number(cs.sqft_per_crew_day) || 0;
                  const crewDays = sqftPerCD > 0 ? totalSqft / sqftPerCD : 0;
                  const defCrew = Math.max(1, Math.round(Number(cs.default_crew) || 3));
                  const suggDays = crewDays > 0 ? Math.ceil(crewDays / defCrew) : 0;
                  const nf = { width: 66, padding: "3px 5px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-mono)", fontSize: 11 };
                  const tf = { ...nf, width: 240 };
                  const lab = { display: "flex", alignItems: "center", gap: 6, fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" };
                  return (
                    <div style={{ padding: "10px 14px", borderBottom: "1px solid var(--ink-faint)", background: "var(--paper-bright)", display: "flex", flexDirection: "column", gap: 10 }}>
                      <div style={{ fontFamily: "var(--f-mono)", fontSize: 12, fontWeight: 700, color: "var(--ink)" }}><Tx k={"Travel <0>· carried at cost</0>"} c={[<span style={{ fontWeight: 400, color: "var(--ink-muted)" }} />]} /></div>
                      <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "center" }}>
                        <label style={lab}>{tx("Job address")}
                          <DraftInput type="text" legacyKey={JSON.stringify(project.address || "")} defaultValue={project.address || ""} onBlur={(e) => saveAddress(e.target.value)} placeholder={tx("street, city, ST")} style={tf} />
                        </label>
                        <button className="ot-btn ot-btn-sm" onClick={getDistance} disabled={distBusy}>{distBusy ? tx("Looking up…") : tx("Get driving distance")}</button>
                        {distMsg && <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)" }}>{distMsg}</span>}
                      </div>
                      <div style={{ display: "flex", gap: 14, flexWrap: "wrap" }}>
                        <label style={lab} title={tx("Base → job driving distance (auto via Google, or manual)")}>{tx("One-way mi")}<DraftInput legacyKey={`owm-${Math.round(t.one_way_miles ?? 0)}`} type="number" min="0" step="1" defaultValue={Math.round(t.one_way_miles ?? 0)} onBlur={(e) => { const v = blurNumber(e, Math.round(t.one_way_miles ?? 0)); if (v != null) commitTravel({ one_way_miles: v }); }} style={nf} /></label>
                        <label style={lab} title={tx("Round trips to the site")}>{tx("Deployments")}<DraftInput type="number" min="1" step="1" legacyKey={JSON.stringify(Math.round(t.deployments ?? 1))} defaultValue={Math.round(t.deployments ?? 1)} onBlur={(e) => { const v = blurNumber(e, Math.round(t.deployments ?? 1)); if (v != null) commitTravel({ deployments: v }); }} style={nf} /></label>
                        <label style={lab} title={tx("Guys on the job — drives room count")}>{tx("Crew")}<DraftInput legacyKey={`crew-${Math.round(t.crew ?? 0)}`} type="number" min="0" step="1" defaultValue={Math.round(t.crew ?? 0)} onBlur={(e) => { const v = blurNumber(e, Math.round(t.crew ?? 0)); if (v != null) commitTravel({ crew: v }); }} style={nf} /></label>
                        <label style={lab} title={tx("Days on site to completion (= nights lodged)")}>{tx("Days")}<DraftInput legacyKey={`days-${Math.round(t.days ?? 0)}`} type="number" min="0" step="1" defaultValue={Math.round(t.days ?? 0)} onBlur={(e) => { const v = blurNumber(e, Math.round(t.days ?? 0)); if (v != null) commitTravel({ days: v }); }} style={nf} /></label>
                      </div>
                      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
                        <button className="ot-btn ot-btn-sm" onClick={() => commitTravel({ crew: defCrew, days: suggDays })} disabled={!crewDays} title={tx("Fill crew & days from the takeoff square footage")}>{tx("Estimate crew & days from sqft")}</button>
                        <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)" }}>{totalSqft ? tx("{{totalSqft22}} sf · ~{{crewDays2}} crew-days → {{defCrew}} crew × {{suggDays}} days", { totalSqft22: Math.round(totalSqft).toLocaleString(appLocale()), crewDays2: crewDays.toFixed(1), defCrew, suggDays }) : tx("enter takeoff quantities first")}</span>
                      </div>
                      {/* Per-condition productivity → days to completion. SCHEDULING ONLY — sets
                          lodging nights on large jobs; never touches pricing. Unchanged blurs
                          don't commit (tab-through must not rewrite company settings). */}
                      {(() => {
                        const prodMap = (settings && settings.productivity_by_type) || {};
                        const nkey = (s) => (s || "").toLowerCase().replace(/\s+/g, " ").trim();
                        const src = priced ? priced.lines : (model.estimate_lines || []);
                        const byType = {};
                        for (const l of src) {
                          if (l.role !== "labor" || l.qty == null) continue;
                          (byType[l.item] ||= { unit: l.unit || "", qty: 0 });
                          byType[l.item].qty += l.qty;
                        }
                        const rows = Object.entries(byType);
                        if (!rows.length) return null;
                        const crew = Math.max(1, Math.round(t.crew || cs.default_crew || 1));
                        let totalGD = 0, allKnown = true;
                        const rowData = rows.map(([label, info]) => {
                          const p = Number(prodMap[nkey(label)]) || 0;
                          const gd = p > 0 ? info.qty / p : null;
                          if (gd == null) allKnown = false; else totalGD += gd;
                          return { label, ...info, p, gd };
                        });
                        const days = totalGD > 0 ? Math.ceil(totalGD / crew) : 0;
                        return (
                          <details>
                            <summary style={{ fontSize: 13, fontWeight: 500, color: "var(--cobalt)", cursor: "pointer" }}>{tx("Days to completion · by condition productivity → lodging")}</summary>
                            <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 5 }}>
                              {rowData.map((r) => (
                                <label key={r.label} style={{ display: "flex", alignItems: "center", gap: 8, fontFamily: "var(--f-mono)", fontSize: 11, color: "var(--ink-soft)" }}>
                                  <span style={{ flex: 1 }}>{r.label}<span style={{ color: "var(--ink-muted)" }}> · {Math.round(r.qty).toLocaleString(appLocale())} {r.unit}</span></span>
                                  <DraftInput legacyKey={`p-${r.label}-${r.p}`} type="number" min="0" step="5" defaultValue={r.p || ""} onBlur={(e) => { const v = Number(e.target.value || 0); if (v === (r.p || 0)) return; commitProductivity(r.label, v); }} style={{ width: 58, padding: "3px 5px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-mono)", fontSize: 11 }} />
                                  <span style={{ color: "var(--ink-muted)", width: 78, fontSize: 11.5 }}>{r.unit}/guy/day</span>
                                  <span style={{ minWidth: 62, textAlign: "right", color: r.gd == null ? "var(--c-warning)" : "var(--ink-soft)" }}>{r.gd != null ? `${r.gd.toFixed(1)} gd` : tx("set rate")}</span>
                                </label>
                              ))}
                              <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 4 }}>
                                <button className="ot-btn ot-btn-sm" disabled={!days} onClick={() => commitTravel({ days })} title={tx("Set the project days from per-condition productivity — drives lodging nights")}><Tx k={"Set days (<0/>) → lodging"} c={[days]} /></button>
                                <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)" }}>{totalGD > 0 ? tx("~{{totalGD2}} guy-days ÷ {{crew}} crew = {{days}} days{{v1}}", { totalGD2: totalGD.toFixed(1), crew, days, v1: allKnown ? "" : " " + tx("· partial (some types need a rate)") }) : tx("enter avg work per guy/day per type")}</span>
                              </div>
                            </div>
                          </details>
                        );
                      })()}
                      <details>
                        <summary style={{ fontSize: 13, fontWeight: 500, color: "var(--cobalt)", cursor: "pointer" }}>{tx("Company defaults — applies to every bid")}</summary>
                        <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 8 }}>
                          <label style={lab}>{tx("Home base")}
                            <DraftInput type="text" defaultValue={cs.home_base_address || ""} onBlur={(e) => commitSettings({ home_base_address: e.target.value })} placeholder={tx("company HQ address")} style={tf} />
                          </label>
                          <label style={lab} title={tx("Applied to round-trip miles")}>{tx("$/mi")}<DraftInput type="text" inputMode="decimal" defaultValue={cs.mileage_rate ?? 1.5} onBlur={(e) => { const v = blurNumber(e, cs.mileage_rate ?? 1.5); if (v != null) commitSettings({ mileage_rate: v }); }} style={nf} /></label>
                          <label style={lab} title={tx("One-way distance at/above which lodging applies")}>{tx("Lodging ≥ mi")}<DraftInput type="number" min="0" step="5" defaultValue={cs.lodging_threshold_mi ?? 120} onBlur={(e) => { const v = blurNumber(e, cs.lodging_threshold_mi ?? 120); if (v != null) commitSettings({ lodging_threshold_mi: v }); }} style={nf} /></label>
                          <label style={lab}>{tx("Guys/room")}
                            <DraftSelect value={Math.round(cs.guys_per_room ?? 2)} onChange={(e) => commitSettings({ guys_per_room: Number(e.target.value) })} style={{ ...nf, width: 54, cursor: "pointer" }}>
                              {[1, 2, 3, 4, 5, 6].map((n) => <option key={n} value={n}>{n}</option>)}
                            </DraftSelect>
                          </label>
                          <label style={lab} title={tx("Base nightly room rate (pre-tax)")}>{tx("Room $/nt")}<DraftInput type="text" inputMode="decimal" defaultValue={cs.room_rate ?? 0} onBlur={(e) => { const v = blurNumber(e, cs.room_rate ?? 0); if (v != null) commitSettings({ room_rate: v }); }} style={nf} /></label>
                          <label style={lab}>{tx("Room tax %")}<DraftInput type="text" inputMode="decimal" defaultValue={cs.room_tax_pct ?? 0} onBlur={(e) => { const v = blurNumber(e, cs.room_tax_pct ?? 0, { min: 0, grouping: false }); if (v != null) commitSettings({ room_tax_pct: v }); }} style={nf} /></label>
                          <label style={lab} title={tx("Blended install productivity, sf per crew per day — calibrate from past jobs (placeholder)")}>{tx("Sqft/crew-day")}<DraftInput type="number" min="0" step="10" defaultValue={cs.sqft_per_crew_day ?? 500} onBlur={(e) => { const v = blurNumber(e, cs.sqft_per_crew_day ?? 500); if (v != null) commitSettings({ sqft_per_crew_day: v }); }} style={nf} /></label>
                          <label style={lab} title={tx("Typical crew size — splits crew-days into days")}>{tx("Default crew")}
                            <DraftSelect value={Math.max(1, Math.round(cs.default_crew ?? 3))} onChange={(e) => commitSettings({ default_crew: Number(e.target.value) })} style={{ ...nf, width: 54, cursor: "pointer" }}>
                              {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => <option key={n} value={n}>{n}</option>)}
                            </DraftSelect>
                          </label>
                        </div>
                      </details>
                    </div>
                  );
                })()}
          </div></details>
          {/* Maintenance material. Real product the company buys and hands to the owner, so it
              shows here as its own quantity — a waste factor would hide it and the
              submittal gets missed at closeout. Read off the documents; editable,
              because a spec book carries clauses for trades that aren't ours. */}
          {flooringOn && (() => {
            const reqs = model.attic_stock || [];
            const atticLines = lines.filter((l) => l.attic_stock);
            const setPct = (i, pct) => setAtticStock({
              requirements: reqs.map((r, j) => (j === i ? { ...r, pct } : r)),
            });
            return (
              <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, padding: "10px 12px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <span className="ot-section-title">{tx("Attic stock")}</span>
                  <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
                    {reqs.length ? tx("{{length}} line{{v1}} · figured on the amount INSTALLED, no waste", { length: atticLines.length, v1: atticLines.length === 1 ? "" : "s" })
                      : tx("no stock rule configured here — check source requirements and separate allowance rows")}
                  </span>
                  <button className="ot-btn ot-btn-sm" style={{ marginLeft: "auto" }}
                    onClick={() => setAtticStock({ detect: true })} title={tx("Re-read the project documents for a maintenance-material submittal clause")}>
                    {tx("Re-read documents")}
                  </button>
                  {reqs.length > 0 && (
                    <button className="ot-btn ot-btn-sm"
                      onClick={() => setAtticStock({ requirements: [] })} title={tx("Drop every clause — no attic stock on this bid")}>
                      {tx("Clear")}
                    </button>
                  )}
                </div>
                {reqs.map((r, i) => (
                  <div key={i} style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 7, fontFamily: "var(--f-mono)", fontSize: 11, color: "var(--ink-soft)", flexWrap: "wrap" }}>
                    <DraftInput type="text" inputMode="decimal" defaultValue={r.pct}
                      onBlur={(e) => { const v = blurNumber(e, r.pct, { min: 0, grouping: false }); if (v != null && v !== r.pct) setPct(i, v); }}
                      style={{ width: 52, padding: "3px 5px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-mono)", fontSize: 11 }} />
                    <span>% · {r.label || tx("extra materials")}</span>
                    <span style={{ color: "var(--ink-muted)" }}>{(r.roles || []).join(" + ")}{r.match ? " " + tx("· “{{match}}” rows only", { match: r.match }) : ""}</span>
                    <span style={{ color: "var(--ink-muted)", fontSize: 11.5, flexBasis: "100%" }}>{r.source}</span>
                  </div>
                ))}
                {atticLines.length > 0 && (
                  <div style={{ marginTop: 8, borderTop: "1px solid var(--ink-faint)", paddingTop: 6, display: "flex", flexDirection: "column", gap: 3 }}>
                    {atticLines.map((l) => (
                      <div key={l.id} style={{ display: "flex", gap: 8, fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-soft)" }}>
                        <span style={{ flex: 1, wordBreak: "break-word" }}>{l.parent_item || l.item}</span>
                        <span style={{ color: "var(--ink-muted)" }}>{fmt(l.qty)} {l.unit}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })()}
          {/* Forward-only estimating rules (2026-09-27, pipeline.estimating_rules): what this
              project prices under, why, and the snapshot taken when an older project was
              stamped with its old behavior. Each rule switches on purpose, one at a time. */}
          {estRules?.modes && (() => {
            const m = estRules.modes;
            const retired = m.recipe_pricing === "retired", pat = m.pattern_waste === "decision";
            const submitted = project?.status && ["submitted", "won", "lost"].includes(project.status);
            const flip = async (rule, mode, msg) => { if (await confirmDialog({ title: tx("Change this estimating rule?"), body: msg + (submitted ? " " + tx("This bid has already been submitted.") : ""), confirmLabel: tx("Change rule") })) setEstimatingRule(rule, mode); };
            const pats = estRules.pattern || [];
            const needs = (model.estimate_lines || []).filter((l) => l.recipe === "_needs_takeoff").length;
            return (
            <div data-estimating-rules={`${m.recipe_pricing}/${m.pattern_waste}`} style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, padding: "10px 12px", display: "flex", flexDirection: "column", gap: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span className="ot-section-title">{tx("Estimating rules")}</span>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
                  {estRules.why || ""}{estRules.since ? ` · ${estRules.since}` : ""}
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12 }}>
                <span data-rule="recipe_pricing" style={{ minWidth: 0, flex: "1 1 280px" }}>
                  <b>{tx("Pricing without a build-up")}</b> — {retired
                    ? <>{tx("off: a scope item without a build-up is not priced and reads “needs takeoff”")}{needs ? " " + tx("({{needs}} now)", { needs }) : ""}</>
                    : <>{tx("on: a scope item without a build-up is priced from its assembly, as this bid always has been")}</>}
                </span>
                <button name="rule-recipe-pricing" className="ot-btn ot-btn-sm"
                  onClick={() => flip("recipe_pricing", retired ? "recipes" : "retired", retired
                    ? tx("Price scope items with no build-up from the assembly recipes again? Their lines come back at recipe quantities.")
                    : tx("Retire recipe pricing on this project? Every scope item with no build-up drops out of the total and reads needs takeoff."))}>
                  {retired ? tx("Use recipes") : tx("Retire recipes")}</button>
              </div>
              {flooringOn && model.scope_items.some(si => !si.excluded && /carpet/.test(si.flooring_type || '')) && (
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12 }}>
                <span data-rule="pattern_waste" style={{ minWidth: 0, flex: "1 1 280px" }}>
                  <b>{tx("Pattern carpet")}</b> — {pat
                    ? <>{tx("cut plan + 10%, a question per patterned carpet")}{pats.length ? ` (${pats.map((p) => `${p.finish_tag} ${p.status === "decided" ? p.choice : `carrying ${p.choice}`}`).join(" · ")})` : ""}</>
                    : <>{tx("orders the cut plan as figured — no 10% on top")}</>}
                </span>
                <button name="rule-pattern-waste" className="ot-btn ot-btn-sm"
                  onClick={() => flip("pattern_waste", pat ? "off" : "decision", pat
                    ? tx("Order patterned carpet at its cut plan with no 10% on top?")
                    : tx("Add 10% pattern waste to every patterned carpet's cut plan, each raised as a question (keep / leave off / on the net)?"))}>
                  {pat ? tx("Cut plan only") : tx("Add 10% as a question")}</button>
              </div>
              )}
              {estRules.snapshot?.model_snapshot && (
                <div style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
                  {tx("snapshot:")}{" "}{estRules.snapshot.name}{estRules.snapshot.takeoff_revision ? " " + tx("· in the canvas Revisions") : ""} · {estRules.snapshot.model_snapshot}
                </div>
              )}
            </div>
            );
          })()}
          {/* Job-wide container rounding (engines/takeoff.py _round_containers_job_wide):
              a pail / bag / carton / stick of one product is bought ONCE for the job, so
              its lines' partial containers are summed before the round. Every product this
              moved is listed with what per-scope rounding would have bought — the change
              is itemized, never silent. Hidden when nothing moved. */}
          {(() => {
            // per_line: every project that existed before job-wide rounding (forward only,
            // stamped at backend start — open or submitted) or the estimator's switch —
            // priced exactly as before; the list is a PREVIEW. The switch banks a snapshot
            // of the estimate first (Revisions) and the record keeps who and when.
            const perLine = model.container_rounding_mode === "per_line";
            const submitted = !!(project?.status && ["submitted", "won", "lost"].includes(project.status));
            const legacy = /existed before|already submitted/.test(project?.container_rounding_why || "");
            const lastSwitch = (project?.container_rounding_changes || []).slice(-1)[0];
            const rounds = model.container_rounding || [];
            const saved = -rounds.reduce((n, c) => n + (c.delta || 0), 0);
            if (!perLine && !rounds.length) return null;
            return (
            <div data-container-rounding={perLine ? "per_line" : "job"} style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, padding: "10px 12px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <span className="ot-section-title">{perLine ? tx("Containers · rounded per line{{v1}}", { v1: submitted ? " " + tx("(submitted bid)") : "" }) : tx("Containers · rounded once across the job")}</span>
                <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-muted)" }}>
                  {perLine
                    ? (submitted ? tx("submitted bid — priced as it went out") : legacy ? tx("existing project — kept as it was priced") : tx("each scope item rounds its own"))
                      + (rounds.length ? " " + tx("· once across the job would buy {{fmt}} fewer ({{length}} product{{v1}})", { fmt: fmt(saved), length: rounds.length, v1: rounds.length === 1 ? "" : "s" }) : "")
                    : tx("{{length}} product{{v1}} · {{fmt}} container{{v2}} fewer than rounding each scope item", { length: rounds.length, v1: rounds.length === 1 ? "" : "s", fmt: fmt(saved), v2: saved === 1 ? "" : "s" })}
                  {lastSwitch && " " + tx("· switched {{v1}}{{v2}}{{v3}}", { v1: formatDay(lastSwitch.at) || "earlier", v2: lastSwitch.by ? ` by ${lastSwitch.by}` : "", v3: lastSwitch.snapshot ? " " + tx("· snapshot banked") : "" })}
                </span>
                <button name="container-rounding-switch" className="ot-btn ot-btn-sm" style={{ marginLeft: "auto" }}
                  onClick={async () => {
                    const snapNote = " " + tx("A snapshot of the estimate as it stands is saved first (Versions).");
                    if (await confirmDialog({ title: perLine ? tx("Round containers once across the job?") : tx("Round each scope item's containers on its own?"),
                      body: tx("This changes this bid's quantities and total") + (perLine && submitted ? " " + tx("— it has already been submitted.") : ".") + snapNote,
                      confirmLabel: perLine ? tx("Round across the job") : tx("Round per line") })) {
                      setContainerRounding(perLine ? "job" : "per_line");
                    }
                  }}
                  title={perLine ? tx("Round each product's containers once across the job instead — the list shows what moves") : tx("Round each scope item's containers on its own, as bids were priced before job-wide rounding")}>
                  {perLine ? tx("Round once across the job") : tx("Round per line")}
                </button>
              </div>
              {rounds.length > 0 && (
              <div style={{ marginTop: 8, display: "grid", gridTemplateColumns: "minmax(0,1fr) auto auto auto auto", columnGap: 14, rowGap: 3, fontFamily: "var(--f-mono)", fontSize: 12, color: "var(--ink-soft)", opacity: perLine ? 0.75 : 1 }}>
                <span style={{ color: "var(--ink-muted)" }}>{tx("product")}</span>
                <span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("needs")}</span>
                <span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("per line")}{perLine ? " " + tx("(priced)") : ""}</span>
                <span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("job")}{perLine ? " " + tx("(if switched)") : ""}</span>
                <span style={{ color: "var(--ink-muted)", textAlign: "right" }}>{tx("Δ")}</span>
                {rounds.map((c) => (
                  <Fragment key={c.lines.join("|")}>
                    <span style={{ wordBreak: "break-word" }} title={tx("{{length}} lines · {{v12}}", { length: c.lines.length, v12: (c.finish_tags || []).join(", ") })}>{c.item} <span style={{ color: "var(--ink-muted)" }}>· {c.lines.length}{" "}{tx("lines")}</span></span>
                    <span style={{ textAlign: "right" }}>{fmt(c.need)}</span>
                    <span style={{ textAlign: "right", color: perLine ? "var(--ink)" : undefined, fontWeight: perLine ? 600 : undefined }}>{fmt(c.per_line)}</span>
                    <span style={{ textAlign: "right", color: perLine ? undefined : "var(--ink)", fontWeight: perLine ? undefined : 600 }}>{fmt(c.job)} {c.container}{c.job === 1 || /^(lf|sf|sy|gal|ea)$/.test(c.container) ? "" : "s"}</span>
                    <span style={{ textAlign: "right" }}>{fmt(c.delta)}</span>
                  </Fragment>
                ))}
              </div>
              )}
            </div>
            );
          })()}
          <details className="ew-settings-group" open={false}><summary><Tx k={"Typed quantities <0><1/> · the canvas measures these; type here only without a drawing</0>"} c={[<small />, model.scope_items.length]} /></summary><div className="ew-settings-body">
            <div style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: "var(--ink-muted)", margin: "6px 0" }}>
              {estRules?.modes?.recipe_pricing === "retired"
                ? tx("Measure the plan, key the area (and the perimeter where it is needed). Recipe pricing is retired on this project: a scope item prices from its build-up — build it from the documents on the canvas.")
                : tx("Measure the plan, key the area (and the perimeter where it is needed) — the assembly recipes recompute on the spot.")}
            </div>
            <div style={{ border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", borderRadius: 12, overflowX: "auto" }}>
              <div className="ot-legacy-thead" style={{ display: "grid", gridTemplateColumns: "0.8fr 0.85fr 0.4fr 96px 86px 86px 78px 60px", gap: 9, padding: "10px 14px", borderBottom: "1px solid var(--ink-faint)", fontSize: 12, color: "var(--ink-muted)", fontWeight: 500, minWidth: 720 }}>
                <span>{tx("Tag")}</span><span>{tx("Type")}</span><span>{tx("Rooms")}</span><span>{tx("Substrate")}</span><span>{tx("Area (")}{areaUnit(model.units_system)})</span><span>{tx("Perimeter (")}{lenUnit(model.units_system)})</span><span title={tx("Control and movement joints to fill (concrete)")}>{tx("Joints (")}{lenUnit(model.units_system)})</span><span>{tx("Source")}</span>
              </div>
              {model.scope_items.map((si, i) => {
                const inp = { width: "100%", padding: "5px 7px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", fontFamily: "var(--f-mono)", fontSize: 11.5 };
                return (
                <div key={si.id} data-activity-kind="scope_item" data-activity-id={si.id} className="row" style={{ display: "grid", gridTemplateColumns: "0.8fr 0.85fr 0.4fr 96px 86px 86px 78px 60px", gap: 9, padding: "8px 14px", borderBottom: i === model.scope_items.length - 1 ? "none" : "1px solid var(--ink-faint)", alignItems: "center", minWidth: 720 }}>
                  <span style={{ fontFamily: "var(--f-mono)", fontSize: 12, fontWeight: 600, color: "var(--cobalt)" }}>{si.finish_tag} <RowPresence kind="scope_item" id={si.id} /></span>
                  <span style={{ fontFamily: "var(--f-body)", fontSize: 12 }}>{si.trade || (flooringOn ? si.flooring_type.replace("_", " ") : "general")}</span>
                  <span style={{ fontFamily: "var(--f-mono)", fontSize: 11, color: "var(--ink-muted)" }}>{si.room_ids.length}</span>
                  {/* the subfloor a floor finish goes over: Flooring suite, flooring items only */}
                  {si.trade || !flooringOn ? <span style={{ fontFamily: "var(--f-mono)", fontSize: 11, color: "var(--ink-muted)" }}>—</span> :
                  <DraftSelect value={si.measure?.substrate || ""} onChange={(e) => { if (e.target.value !== (si.measure?.substrate || "")) setScopeMeasure(si.id, { substrate: e.target.value }); }}
                    title={tx("Auto reads it from the documents")} style={{ ...inp, padding: "4px 5px" }}>
                    <option value="">{tx("Auto")}</option>
                    <option value="concrete">{tx("Concrete")}</option>
                    <option value="gypcrete">{tx("Gypcrete")}</option>
                    <option value="wood">{tx("Wood")}</option>
                    <option value="existing">{tx("Existing")}</option>
                  </DraftSelect>}
                  <DraftInput field="measure.area_sf" aria-label={tx("Area for {{finish_tag}}", { finish_tag: si.finish_tag })} type="number" min="0" step="any" legacyKey={`a-${model.units_system}-${si.id}-${si.measure?.area_sf ?? ""}`} defaultValue={measureVal(si.measure?.area_sf, "area_sf", model.units_system) ?? ""} onBlur={(e) => onQty(si, "area_sf", e)} style={inp} />
                  <DraftInput field="measure.perimeter_lf" aria-label={tx("Perimeter for {{finish_tag}}", { finish_tag: si.finish_tag })} type="number" min="0" step="any" legacyKey={`p-${model.units_system}-${si.id}-${si.measure?.perimeter_lf ?? ""}`} defaultValue={measureVal(si.measure?.perimeter_lf, "perimeter_lf", model.units_system) ?? ""} onBlur={(e) => onQty(si, "perimeter_lf", e)} style={inp} />
                  <DraftInput field="measure.joint_lf" aria-label={tx("Joints for {{finish_tag}}", { finish_tag: si.finish_tag })} type="number" min="0" step="any" legacyKey={`j-${model.units_system}-${si.id}-${si.measure?.joint_lf ?? ""}`} defaultValue={measureVal(si.measure?.joint_lf, "joint_lf", model.units_system) ?? ""} onBlur={(e) => onQty(si, "joint_lf", e)} style={inp} />
                  <span style={{ fontFamily: "var(--f-mono)", fontSize: 11.5, color: si.measure?.source === "manual" ? "var(--cobalt)" : "var(--ink-muted)" }}>{si.measure?.source || "—"}</span>
                </div>
                );
              })}
            </div>
          </div></details>
          </>
          </div>
          </Inspector>
        </div>
      );
    })()
  );
}
