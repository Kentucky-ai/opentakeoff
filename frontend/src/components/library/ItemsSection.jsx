// Library → 01 Items (docs/ui-rewrite/redesign-v2.md §3.1–3.2): the company's price book as one flat, faceted grid —
// one row per product (its material and labor prices side by side), saved views instead of folders, search over code,
// name, aliases and supplier ("/" or ⌘K focuses it). Cells edit in place and STAGE; "Review changes" shows the diff and
// what it reaches ("affects 2 assemblies, 3 open estimates") before anything is saved, and a saved review is one batch
// with Undo. Select rows for the glass bulk bar: price change with preview, waste, cost code / trade, supplier, tags,
// delete with impact. A row opens the inspector (details · prices · used in · activity); J / K move, Enter opens.
// Search, view, facets and the open item live in the URL, so they survive leaving and coming back (and Back works).
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { confirmDialog, promptDialog } from "../../lib/dialogs.js";
import { toast } from "../../lib/toast.js";
import { commitFailure } from "../../lib/reviewCommit.js";
import { parseDecimalInput } from "../../lib/numericInput.js";
import { DEFAULT_VIEWS, EDITABLE, FACETS, STATUS_LABEL, cellProblem, cellValue, facetCounts, facetsFromJSON, facetsToJSON,
  codeLabel, filterRows, hourRate, impactOf, impactWords, laborCost, loadViews, material, productRows, saveViews, stagedCount, stagedToChanges,
  wasteHint } from "../../lib/libraryItems.js";
import { GlassBar, GlassButton, GlassRule } from "../set/GlassBar.jsx";
import Inspector from "../set/Inspector.jsx";
import StatusMark from "../set/StatusMark.jsx";
import CostCodeSelect from "../CostCodeSelect.jsx";
import ItemInspector from "./ItemInspector.jsx";
import { EmptySheet, FacetMenu, SectionHead, Sheet, TableSkeleton } from "./parts.jsx";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const PAGE = 50;   // bounded page (owner sweep 2026-10-31: 200 rows made the Library a scroll marathon)
const newId = () => crypto.randomUUID().replaceAll("-", "").slice(0, 12);
const encodeFacets = (facets) => Object.entries(facetsToJSON(facets)).map(([k, v]) => `${k}:${v.map(encodeURIComponent).join(",")}`).join(";");
const decodeFacets = (text) => facetsFromJSON(Object.fromEntries(String(text || "").split(";").filter(Boolean)
  .map((part) => { const [k, v = ""] = part.split(":"); return [k, v.split(",").filter((x) => x !== "" || v === "").map(decodeURIComponent)]; })));
const storage = () => { try { return window.localStorage; } catch { return null; } };
const COLUMNS = [["code", "Code"], ["name", "Name"], ["unit", "Unit"], ["material", "Material"], ["labor", "Labor"], ["waste", "Waste %"], ["vendor", "Supplier"]];
const NUMERIC = new Set(["material", "labor", "waste"]);
const COLCLASS = { vendor: "lib-col-vendor", waste: "lib-col-waste", unit: "lib-col-unit" };

export default function ItemsSection({ book, setBook, reloadBook, canEdit, currency = "USD", usage, reloadUsage, params, setParams, onImport, loadError, onRetry }) {
  const money = (v) => formatMoney(v, currency);
  const rows = useMemo(() => (book ? productRows(book.items, { tags: book.item_tags || {}, codes: book.cost_codes }) : []), [book]);
  const query = params.get("q") || "";
  const viewId = params.get("view") || "all";
  const facets = useMemo(() => decodeFacets(params.get("f")), [params]);
  const openKey = params.get("item") || "";
  const setUrl = useCallback((patch) => setParams((p) => {
    const n = new URLSearchParams(p);
    for (const [k, v] of Object.entries(patch)) { if (v == null || v === "") n.delete(k); else n.set(k, v); }
    return n;
  }, { replace: true }), [setParams]);
  const [views, setViews] = useState(() => loadViews(storage()));
  const [staged, setStaged] = useState(() => new Map());
  const [selected, setSelected] = useState(() => new Set());
  const [shown, setShown] = useState(PAGE);
  const [review, setReview] = useState(null);       // { changes, preview?, errors?, busy }
  const [bulk, setBulk] = useState(null);           // { kind: "price" | "waste" | "code" | "vendor" | "tag" }
  const [creating, setCreating] = useState(false);
  const [cursor, setCursor] = useState(-1);
  const searchRef = useRef(null), tableRef = useRef(null);

  const filtered = useMemo(() => filterRows(rows, { query, facets }), [rows, query, facets]);
  const counts = useMemo(() => facetCounts(rows), [rows]);
  const nStaged = stagedCount(rows, staged);
  const byKey = useMemo(() => new Map(rows.map((r) => [r.key, r])), [rows]);
  const open = openKey ? byKey.get(openKey) : null;
  const allViews = [...DEFAULT_VIEWS, ...views];
  const needs = rows.filter((r) => r.statuses.includes("needs")).length;
  const samples = rows.filter((r) => r.statuses.includes("sample")).length;

  // "/" or ⌘K / Ctrl K focuses the search (the canvas palette owns ⌘K there; here it is the Library's search)
  useEffect(() => {
    const onKey = (e) => {
      const typing = e.target instanceof Element && e.target.closest("input, textarea, select, [contenteditable]");
      if ((e.key === "/" && !typing) || ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k")) {
        if (!searchRef.current) return;
        e.preventDefault(); searchRef.current.focus(); searchRef.current.select();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  // leaving with unsaved staged cells asks first
  useEffect(() => {
    if (!nStaged) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [nStaged]);

  const applyView = (view) => setUrl({ view: view.id === "all" ? "" : view.id, f: encodeFacets(facetsFromJSON(view.facets)) });
  const setFacet = (facet, next) => setUrl({ view: "", f: encodeFacets({ ...facets, [facet]: next }) });
  const stage = (key, column, value) => setStaged((m) => { const n = new Map(m); n.set(key, { ...(n.get(key) || {}), [column]: value }); return n; });
  const discard = async () => {
    if (!(await confirmDialog({ title: tx("Discard {{nStaged}} unsaved change{{v1}}?", { nStaged, v1: nStaged === 1 ? "" : "s" }), body: tx("The cells go back to their saved values."), confirmLabel: tx("Discard"), tone: "danger" }))) return;
    setStaged(new Map());
  };
  async function saveView() {
    const name = await promptDialog({ title: tx("Save this view"), label: tx("View name"), placeholder: tx("e.g. Drywall needs price"), confirmLabel: tx("Save view") });
    if (!name?.trim()) return;
    const next = [...views.filter((v) => v.name !== name.trim()), { id: `v${Date.now().toString(36)}`, name: name.trim(), facets: facetsToJSON(facets), q: query }];
    setViews(next); saveViews(storage(), next);
    toast.success(tx("View “{{name2}}” saved for you on this device", { name2: name.trim() }));
  }
  async function removeView(view) {
    const next = views.filter((v) => v.id !== view.id); setViews(next); saveViews(storage(), next);
    if (viewId === view.id) setUrl({ view: "", f: "" });
  }

  // ── review staged changes ──
  async function openReview() {
    const changes = stagedToChanges(rows, staged, newId);
    const problems = [...staged].flatMap(([key, cells]) => Object.entries(cells).map(([c, v]) => [key, c, cellProblem(c, v)]).filter(([, , p]) => p));
    if (problems.length) { toast.warn(tx("{{length}} cell{{v1}} need fixing first: {{v2}}", { length: problems.length, v1: problems.length === 1 ? "" : "s", v2: problems[0][2] })); return; }
    if (!changes.length) { setStaged(new Map()); return; }
    setReview({ changes, busy: true });
    try {
      if (!book.grid_enabled) { setReview({ changes, busy: false, direct: true }); return; }
      const r = await api.costbookGridPreview({ kind: "items", revision: book.revision, changes });
      setReview({ changes, busy: false, preview: r.preview, errors: r.errors || [], valid: r.valid });
    } catch (e) { setReview({ changes, busy: false, error: e.message }); }
  }
  async function saveReview() {
    setReview((r) => ({ ...r, busy: true }));
    try {
      if (review.direct) {   // the reviewed grid is off on this server: save row by row, in order
        for (const change of review.changes) {
          const base = book.items.find((x) => x.id === change.id) || {};
          await api.costbookPut("items", change.id, { ...base, ...change.fields });
        }
        await reloadBook();
        setStaged(new Map()); setReview(null);
        toast.success(`${review.changes.length} item${review.changes.length === 1 ? "" : "s"} saved`);
        reloadUsage?.();
        return;
      }
      const result = await api.costbookGridCommit(review.preview.preview_id);
      setBook(result.book); setStaged(new Map()); setReview(null); reloadUsage?.();
      const id = review.preview.preview_id;
      toast.success(`${nStaged} change${nStaged === 1 ? "" : "s"} saved`, { key: "lib-review", action: { label: tx("Undo"), onClick: async () => {
        try { await api.costbookRollback(id); await reloadBook(); toast.info(tx("Changes undone"), { key: "lib-review" }); }
        catch (e) { toast.error(e.message, { key: "lib-review" }); }
      } } });
    } catch (e) {
      // no response or a server error: the batch may have landed; the retry replays the same preview (never twice)
      const failure = commitFailure(e);
      setReview((r) => ({ ...r, busy: false, error: failure.message, retry: failure.retry }));
    }
  }

  // ── selection and keyboard ──
  const visible = filtered.slice(0, shown);
  const allSelected = visible.length > 0 && visible.every((r) => selected.has(r.key));
  const toggle = (key) => setSelected((s) => { const n = new Set(s); n.has(key) ? n.delete(key) : n.add(key); return n; });
  const openRow = (key) => setUrl({ item: key });
  const onTableKey = (e) => {
    if (e.target.tagName === "INPUT" && e.target.type !== "checkbox") return;
    const i = Math.max(0, cursor);
    if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); const n = Math.min(visible.length - 1, cursor + 1); setCursor(n); focusRow(n); if (open) openRow(visible[n].key); }
    else if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); const n = Math.max(0, cursor - 1); setCursor(n); focusRow(n); if (open) openRow(visible[n].key); }
    else if (e.key === "Enter" && visible[i]) { e.preventDefault(); openRow(visible[i].key); }
    else if (e.key === "x" && visible[i]) { e.preventDefault(); toggle(visible[i].key); }
  };
  const focusRow = (n) => tableRef.current?.querySelector(`tr[data-row="${n}"]`)?.focus();

  if (!book) return loadError
    ? <EmptySheet title={tx("Your items could not load")} actions={<button type="button" className="ot-btn ot-btn-primary" onClick={onRetry}>{tx("Try again")}</button>}>{loadError}</EmptySheet>
    : <><SectionHead number="01" title={tx("Items")} lead={tx("Loading your price book…")} /><TableSkeleton label={tx("Loading items")} /></>;

  const ids = (keys) => [...keys].flatMap((k) => byKey.get(k)?.ids || []);
  const selectionImpact = impactOf(usage || {}, ids(selected));

  return (
    <div className="lib-items" data-inspector={open || creating ? "" : undefined}>
      <div className="lib-items-main">
        <SectionHead number="01" title={tx("Items")} lead={rows.length
          ? tx("{{length2}} {{v1}}{{v2}}{{v3}}. Edit a cell, then review the changes before they save.", { length2: rows.length.toLocaleString(appLocale()), v1: rows.length === 1 ? tx("item") : tx("items"), v2: needs ? " " + tx("· {{needs}} need{{v1}} a price", { needs, v1: needs === 1 ? "s" : "" }) : "", v3: samples ? " " + tx("· {{samples}} on sample prices", { samples }) : "" })
          : tx("Materials, labor and other unit prices every estimate reads.")}>
          {canEdit && <button type="button" className="ot-btn" onClick={() => { setCreating(true); setUrl({ item: "" }); }}>{tx("Add item")}</button>}
          {canEdit && <button type="button" className="ot-btn" onClick={onImport}>{tx("Import price list")}</button>}
        </SectionHead>

        {!rows.length ? (
          <EmptySheet title={tx("Your price book is empty")} actions={canEdit ? <>
            <button type="button" className="ot-btn ot-btn-primary" onClick={onImport}>{tx("Import your price list")}</button>
            <button type="button" className="ot-btn" onClick={() => setCreating(true)}>{tx("Add an item by hand")}</button></> : null}>
            {tx("Bring your supplier's list (Excel or CSV): columns are matched for you, and every suspect row is shown before anything is saved.")}{" "}{canEdit ? "" : tx("A company admin adds items.")}
          </EmptySheet>
        ) : <>
          <div className="lib-views" role="tablist" aria-label={tx("Saved views")}>
            {allViews.map((v) => {
              const n = v.id === "needs" ? needs : v.id === "sample" ? samples : null;
              return (
                <span key={v.id} className="lib-view-wrap">
                  <button type="button" role="tab" className="lib-view" aria-selected={viewId === v.id} onClick={() => applyView(v)}>
                    {v.name}{n ? <StatusMark status="needs" count={n} size="sm" label={`${v.name}: ${n}`} /> : null}
                  </button>
                  {!DEFAULT_VIEWS.includes(v) && <button type="button" className="lib-view-x" aria-label={tx("Remove view {{name}}", { name: v.name })} onClick={() => removeView(v)}>×</button>}
                </span>
              );
            })}
            <button type="button" className="lib-view lib-view-save" onClick={saveView} disabled={!Object.values(facets).some((s) => s.size) && !query}>{tx("Save view")}</button>
          </div>
          <div className="lib-filter-bar">
            <label className="lib-search">
              <svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><circle cx="7" cy="7" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.4" /><path d="M10.4 10.4L14 14" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
              <input ref={searchRef} className="ot-flat" type="search" value={query} placeholder={tx("Search code, name, alias or supplier")} aria-label={tx("Search items")}
                onChange={(e) => { setUrl({ q: e.target.value }); setShown(PAGE); }} />
              <kbd className="lib-kbd" aria-hidden="true">/</kbd>
            </label>
            {FACETS.map(([facet, name]) => (
              <FacetMenu key={facet} label={name} values={counts[facet]} picked={facets[facet]} onChange={(next) => setFacet(facet, next)}
                format={(v) => (facet === "status" ? STATUS_LABEL[v] : facet === "cost_code" ? codeLabel(book, v) : v || "None")} />
            ))}
            {(Object.values(facets).some((s) => s.size) || query) && <button type="button" className="lib-clear" onClick={() => setUrl({ q: "", f: "", view: "" })}>{tx("Clear")}</button>}
            {filtered.length !== rows.length && <span className="lib-filter-n">{filtered.length.toLocaleString(appLocale())} {" "}<Tx k={"of <0/> shown"} c={[rows.length.toLocaleString(appLocale())]} /></span>}
          </div>

          <div className="set-table-wrap lib-grid-wrap" style={{ "--set-table-min": "980px" }}>
            <table ref={tableRef} className="set-table lib-grid" data-fixed="" aria-label={tx("Items")} aria-rowcount={filtered.length} onKeyDown={onTableKey}>
              <colgroup>
                <col style={{ width: 40 }} /><col style={{ width: 90 }} /><col /><col className="lib-col-unit" style={{ width: 50 }} /><col style={{ width: 82 }} />
                <col style={{ width: 82 }} /><col className="lib-col-waste" style={{ width: 74 }} /><col className="lib-col-vendor" style={{ width: 150 }} /><col className="lib-col-updated" style={{ width: 72 }} /><col className="lib-col-used" style={{ width: 84 }} />
              </colgroup>
              <thead><tr>
                <th data-check=""><input type="checkbox" aria-label={tx("Select all shown items")} checked={allSelected}
                  onChange={() => setSelected(allSelected ? new Set() : new Set(visible.map((r) => r.key)))} /></th>
                {COLUMNS.map(([c, name]) => <th key={c} data-num={NUMERIC.has(c) ? "" : undefined} className={COLCLASS[c]}>{name}</th>)}
                <th data-num="" className="lib-col-updated">{tx("Price set")}</th><th data-num="" className="lib-col-used">{tx("Used in")}</th>
              </tr></thead>
              <tbody>
                {visible.map((row, n) => {
                  const cells = staged.get(row.key) || {};
                  const used = impactOf(usage || {}, row.ids);
                  const usedN = used.assemblies.length + used.conditions.length + used.projects.length;
                  return (
                    <tr key={row.key} data-row={n} tabIndex={-1} aria-selected={open?.key === row.key || selected.has(row.key)}
                      data-staged={cells && Object.keys(cells).some((c) => String(cells[c]) !== String(cellValue(row, c) ?? "")) ? "" : undefined}
                      onFocus={() => setCursor(n)}>
                      <td data-check=""><input type="checkbox" aria-label={tx("Select {{name}}", { name: row.name })} checked={selected.has(row.key)} onChange={() => toggle(row.key)} /></td>
                      {COLUMNS.map(([c]) => <Cell key={c} row={row} column={c} value={c in cells ? cells[c] : cellValue(row, c)}
                        staged={c in cells && String(cells[c]) !== String(cellValue(row, c) ?? "")} canEdit={canEdit} money={money}
                        onStage={(v) => stage(row.key, c, v)} onOpen={() => openRow(row.key)} />)}
                      <td data-num="" data-muted="" className="lib-col-updated">{row.statuses.includes("sample") ? <span className="lib-sample-cell"><span className="lib-sample">{tx("Sample")}</span>
                        {canEdit && <button type="button" className="ot-btn ot-btn-xs lib-use-price" title={tx("Keep this number as your own price: the Sample mark is removed and bids can use it")}
                          onClick={async () => { try { await api.costbookTags({ ids: row.ids, remove: ["sample"] }); await reloadBook(); toast.success(tx("{{name}}: price kept as yours", { name: row.name })); } catch (e) { toast.error(e.message); } }}>{tx("Use this price")}</button>}</span>
                        : row.updated ? shortDate(row.updated) : tx("Not dated")}</td>
                      <td data-num="" className="lib-col-used">
                        <button type="button" className="lib-used" onClick={() => setUrl({ item: row.key, tab: "cost_items", it: "used" })} aria-label={`${row.name}: ${impactWords(used)}`}>
                          {usedN || <span className="lib-used-none" title={tx("Not in any assembly, condition or open project yet")}>{tx("Not used")}</span>}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {!filtered.length && <p className="lib-none">{tx("Nothing matches.")}{" "}<button type="button" className="lib-link" onClick={() => setUrl({ q: "", f: "", view: "" })}>{tx("Clear the search and filters")}</button></p>}
            {filtered.length > shown && <div className="lib-more"><button type="button" className="ot-btn ot-btn-sm" onClick={() => setShown(shown + PAGE)}><Tx k={"Show <0/> more"} c={[Math.min(PAGE, filtered.length - shown)]} /></button>
              <span className="lib-filter-n">{shown} {" "}<Tx k={"of <0/> shown"} c={[filtered.length.toLocaleString(appLocale())]} /></span></div>}
          </div>
        </>}

        {(nStaged > 0 || selected.size > 0) && (
          <div className="lib-bars">
            {nStaged > 0 && (
              <GlassBar label={tx("Unsaved changes")} floating className="lib-glass">
                <span className="set-glass-count">{nStaged}{" "}{tx("unsaved change")}{nStaged === 1 ? "" : "s"}</span>
                <GlassButton onClick={discard}>{tx("Discard")}</GlassButton>
                <GlassButton primary onClick={openReview}>{tx("Review changes")}</GlassButton>
              </GlassBar>
            )}
            {selected.size > 0 && canEdit && (
              <GlassBar label={tx("{{size}} items selected", { size: selected.size })} floating className="lib-glass">
                <span className="set-glass-count">{selected.size}{" "}{tx("selected")}</span>
                <GlassButton onClick={() => setBulk({ kind: "price" })}>{tx("Change price…")}</GlassButton>
                <GlassButton onClick={() => setBulk({ kind: "waste" })}>{tx("Waste…")}</GlassButton>
                <GlassButton onClick={() => setBulk({ kind: "code" })}>{tx("Cost code / trade…")}</GlassButton>
                <GlassButton onClick={() => setBulk({ kind: "vendor" })}>{tx("Supplier…")}</GlassButton>
                <GlassButton onClick={() => setBulk({ kind: "tag" })}>{tx("Tag…")}</GlassButton>
                <GlassRule />
                <GlassButton onClick={() => deleteSelected()}>{tx("Delete…")}</GlassButton>
                <GlassButton aria-label={tx("Clear the selection")} onClick={() => setSelected(new Set())}>×</GlassButton>
              </GlassBar>
            )}
          </div>
        )}
      </div>

      <Inspector placement="fixed" className="lib-insp-drawer" open={!!open || creating} onClose={() => { setCreating(false); setUrl({ item: "", it: "" }); }}
        eyebrow={creating ? tx("New item") : open?.type} title={creating ? tx("Add an item") : open ? open.name : ""}
        subtitle={open ? [open.code, open.unit && open.unit.toUpperCase(), open.trade].filter(Boolean).join(" · ") : tx("Material, labor or another unit price")}
        tab={params.get("it") || undefined} onTabChange={(t) => setUrl({ it: t === "details" ? "" : t })}
        tabs={(creating || open) ? ItemInspector.tabs({ row: creating ? null : open, book, usage, canEdit, money, onSaved: async (key) => {
          const next = await reloadBook(); reloadUsage?.(); setCreating(false); if (key) setUrl({ item: key }); return next;
        }, onDeleted: async () => { await reloadBook(); reloadUsage?.(); setUrl({ item: "" }); } }) : []} />

      {review && <ReviewSheet review={review} rows={rows} book={book} usage={usage} money={money} onClose={() => setReview(null)} onSave={saveReview} />}
      {bulk && <BulkSheet kind={bulk.kind} keys={[...selected]} byKey={byKey} book={book} money={money} impact={selectionImpact}
        onStage={(column, value) => { for (const k of selected) stage(k, column, value); setBulk(null); toast.info(tx("Staged for {{size}} item{{v1}}. Review the changes to save them.", { size: selected.size, v1: selected.size === 1 ? "" : "s" })); }}
        onDone={async (msg) => { setBulk(null); await reloadBook(); reloadUsage?.(); if (msg) toast.success(msg); }}
        onClose={() => setBulk(null)} />}
    </div>
  );

  async function deleteSelected() {
    const keys = [...selected];
    const words = impactWords(selectionImpact);
    if (!(await confirmDialog({ title: tx("Delete {{length}} item{{v1}}?", { length: keys.length, v1: keys.length === 1 ? "" : "s" }), tone: "danger", confirmLabel: tx("Delete"),
      body: tx("{{v1}} A submitted bid keeps the prices it went out with. This cannot be undone here — re-import or add them again.", { v1: words === tx("not used yet") ? tx("None of them is used yet.") : tx("They are in use: {{words}}. Assemblies and conditions that link them show “no cost linked”; open estimates price those lines as needs price.", { words }) }) }))) return;
    let n = 0;
    try {
      for (const id of ids(keys)) { await api.costbookDelete("items", id); n++; }
      toast.success(`${keys.length} item${keys.length === 1 ? "" : "s"} deleted`);
    } catch (e) { toast.error(tx("{{n}} deleted, then: {{message}}", { n, message: e.message })); }
    setSelected(new Set()); await reloadBook(); reloadUsage?.();
  }
}

const shortDate = (s) => new Date(s).toLocaleDateString(appLocale(), { month: "short", day: "numeric" });

/** One grid cell: text (name, code, supplier, unit) or number (prices, waste); an editable one is an input that looks
 *  like text until hovered or focused. Enter / Esc leave it; a staged cell carries a teal tick on its left. */
function Cell({ row, column, value, staged, canEdit, money, onStage, onOpen }) {
  const [focused, setFocused] = useState(false);
  const numeric = NUMERIC.has(column);
  const display = value == null || value === "" ? "" : String(value);
  const problem = staged ? cellProblem(column, value) : "";
  const hint = column === "waste" && staged ? wasteHint(value) : null;
  const fromHours = column === "labor" && laborCost(row) == null ? hourRate(row) : null;   // hours × the class's loaded rate
  const priceMissing = (column === "material" && row.primary.category !== "labor" && material(row) == null)
    || (column === "labor" && (row.labor || row.primary.category === "labor") && laborCost(row) == null && fromHours == null);
  const editable = canEdit && EDITABLE.includes(column) && !(column === "material" && row.primary.category === "labor");
  const Field = column === "name" ? "textarea" : "input";
  const n = Number(String(display).replace(/[$,%\s]/g, ""));
  const read = numeric ? (display === "" ? "" : !Number.isFinite(n) ? display : column === "waste" ? `${n} %` : money(n)) : column === "unit" ? display.toUpperCase() : display;
  if (!editable) {
    return <td className={COLCLASS[column]} data-num={numeric ? "" : undefined} data-code={column === "code" ? "" : undefined} data-muted={column === "material" && row.primary.category === "labor" ? "" : undefined}>
      {column === "name" ? <button type="button" className="lib-name" onClick={onOpen}>{display}</button> : read || (fromHours != null ? <span className="lib-muted-13" title={tx("Labor hours per unit × the labor class's loaded rate")}>{money(fromHours)}{" "}{tx("from hours")}</span> : priceMissing ? <span className="lib-needs" title={tx("Needs a price")}>{tx("No price")}</span> : column === "material" ? <span className="lib-muted-13">{tx("Labor only")}</span> : <span className="lib-muted-13">{tx("None")}</span>)}
    </td>;
  }
  return (
    <td data-num={numeric ? "" : undefined} data-code={column === "code" ? "" : undefined} data-staged={staged ? "" : undefined} data-problem={problem ? "" : undefined}
      className={column === "name" ? "lib-cell-name" : COLCLASS[column]}>
      {/* the name wraps to two lines (a one-line textarea that grows with its text); every other cell is one line */}
      <Field className={`lib-cell ot-flat${column === "name" ? " lib-cell-wrap" : ""}`} data-needs={priceMissing ? "" : undefined} value={focused || problem ? display : read} onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} inputMode={numeric ? "decimal" : undefined} spellCheck={false}
        {...(column === "name" ? { rows: 1 } : {})}
        placeholder={fromHours != null ? tx("{{money}} from hours", { money: money(fromHours) }) : priceMissing ? tx("No price") : column === "unit" ? tx("Unit") : column === "labor" ? tx("No labor") : column === "vendor" ? tx("No supplier") : ""}
        aria-label={`${COLUMNS.find(([c]) => c === column)[1]} for ${row.name}`} aria-invalid={problem ? "true" : undefined}
        title={problem || (hint ? tx("Did you mean {{hint}} %?", { hint }) : column === "name" ? display : undefined)}
        onChange={(e) => onStage(column === "name" ? e.target.value.replace(/[\r\n]+/g, " ") : e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); if (e.key === "Escape") onStage(cellValue(row, column) ?? ""); e.currentTarget.closest("tr")?.focus(); } }} />
      {hint && <button type="button" className="lib-hint" onClick={() => onStage(String(hint))}>{hint} %?</button>}
      {column === "name" && <button type="button" className="lib-open" aria-label={tx("Open {{name}}", { name: row.name })} onClick={onOpen}>
        <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M4.5 2.5L8 6l-3.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg></button>}
    </td>
  );
}

// ── review: the diff of staged cells and what each one reaches ─────────────────────────────────────────────────────
const FIELD_WORDS = { unit_cost: "price", suggested_waste: "waste %", hours_per_unit: "labor hours", vendor: "supplier", name: "name", code: "code", unit: "unit", category: "cost type", cost_code: "cost code" };
function ReviewSheet({ review, book, usage, money, onClose, onSave }) {
  const items = new Map(book.items.map((x) => [x.id, x]));
  const all = impactOf(usage || {}, review.changes.map((c) => c.id));
  const fmt = (field, v) => (v == null || v === "" ? (field === "unit_cost" ? tx("needs price") : "blank") : field === "unit_cost" ? money(v) : field === "suggested_waste" ? `${v} %` : String(v));
  const errors = review.errors || [];
  return (
    <Sheet eyebrow={tx("Items · review")} title={tx("Review changes")} onClose={onClose} busy={review.busy} width={820}
      footer={<>
        <span className="lib-sheet-note">{review.busy ? tx("Checking…") : errors.length ? tx("Fix these cells, then review again.") : tx("Saves as one batch you can undo. Open estimates use the new prices the next time they price; a submitted bid keeps its own.", {  })}</span>
        <button type="button" className="ot-btn" onClick={onClose} disabled={review.busy}>{tx("Keep editing")}</button>
        <button type="button" className="ot-btn ot-btn-primary" onClick={onSave} disabled={review.busy || errors.length > 0 || (!!review.error && !review.retry)}>{review.retry ? tx("Retry save") : tx("Save {{length}} item{{v1}}", { length: review.changes.length, v1: review.changes.length === 1 ? "" : "s" })}</button>
      </>}>
      <p className="lib-impact" data-tone={all.projects.length ? "needs" : undefined}>
        {all.projects.length || all.assemblies.length || all.conditions.length ? <StatusMark status="needs" decorative /> : null}
        {impactWords(all) === tx("not used yet") ? tx("Nothing else uses these items yet.") : tx("This change {{impactWords}}.", { impactWords: impactWords(all) })}
      </p>
      {review.error && <p className="ciw-error" role="alert">{review.error}</p>}
      <div className="set-table-wrap">
        <table className="set-table" data-density="compact">
          <thead><tr><th>{tx("Item")}</th><th>{tx("Change")}</th><th>{tx("Reaches")}</th></tr></thead>
          <tbody>{review.changes.map((c) => {
            const before = items.get(c.id);
            const errs = errors.filter((e) => e.id === c.id);
            return (
              <tr key={c.id}>
                <td>{c.fields.name || before?.name}<span className="ciw-muted"> · {c.create ? tx("new labor item") : before?.category}</span></td>
                <td data-wrap="">{Object.entries(c.fields).filter(([f]) => c.create ? ["unit_cost", "hours_per_unit"].includes(f) : true).map(([f, v]) => (
                  <span key={f} className="lib-diff-pair">{FIELD_WORDS[f] || f}: <s>{fmt(f, before?.[f])}</s> → <b>{fmt(f, v)}</b></span>))}
                  {errs.map((e, i) => <span key={i} className="lib-diff-err">{e.message}</span>)}</td>
                <td data-muted="">{impactWords(impactOf(usage || {}, [c.id]))}</td>
              </tr>
            );
          })}</tbody>
        </table>
      </div>
      {all.projects.length > 0 && <p className="ciw-muted"><Tx k={"Open estimates: <0/>. Each shows the new price when it next prices — nothing rewrites them silently."} c={[all.projects.map((p) => p.name).join(", ")]} /></p>}
    </Sheet>
  );
}

// ── bulk actions on the selection ─────────────────────────────────────────────────────────────────────────────────
function BulkSheet({ kind, keys, byKey, book, money, impact, onStage, onDone, onClose }) {
  const rows = keys.map((k) => byKey.get(k)).filter(Boolean);
  const [value, setValue] = useState(""), [scope, setScope] = useState("material"), [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const idsFor = (s) => rows.flatMap((r) => (s === "labor" ? [r.primary.category === "labor" ? r.primary : r.labor] : s === "material" ? [r.primary.category === "labor" ? null : r.primary] : [r.primary, r.labor]).filter(Boolean).map((x) => x.id));
  async function previewPrice() {
    const { value: pct, error } = parseDecimalInput(value, { grouping: false, allowNegative: true });
    if (error || pct == null || pct === 0) { setErr(tx("Type the change as a percentage: 5 raises prices 5 %, -3 lowers them 3 %.")); return; }
    const ids = idsFor(scope);
    // a scope that matches none of the selection changes nothing (it used to send ids: [] and reprice the whole library)
    if (!ids.length) { setErr(""); setPreview({ kind: "items", pct, rows: [], applied: false, empty: true }); return; }
    setBusy(true); setErr("");
    try { setPreview(await api.costbookBulkAdjust({ kind: "items", pct, ids })); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  }
  async function applyPrice() {
    const ids = preview?.rows?.map((r) => r.id) || [];
    if (!ids.length) return;   // never an empty list: nothing to change
    setBusy(true); setErr("");
    try {
      await api.costbookBulkAdjust({ kind: "items", pct: preview.pct, ids, apply: true });
      onDone(tx("{{length}} price{{v1}} changed by {{v2}}{{pct}} %", { length: preview.rows.length, v1: preview.rows.length === 1 ? "" : "s", v2: preview.pct > 0 ? "+" : "", pct: preview.pct }));
    } catch (e) { setErr(e.message); setBusy(false); }
  }
  async function applyTag(remove) {
    const tag = value.trim().toLowerCase();
    if (!tag) { setErr(tx("Type a tag.")); return; }
    setBusy(true);
    try { await api.costbookTags({ ids: idsFor("both"), [remove ? "remove" : "add"]: [tag] }); onDone(tx("{{v1}} “{{tag}}” on {{length}} item{{v2}}", { v1: remove ? tx("Removed") : tx("Tagged"), tag, length: rows.length, v2: rows.length === 1 ? "" : "s" })); }
    catch (e) { setErr(e.message); setBusy(false); }
  }
  const n = `${rows.length} item${rows.length === 1 ? "" : "s"}`;
  const titles = { price: `Change the price of ${n}`, waste: `Set waste on ${n}`, code: `Set cost code and trade on ${n}`, vendor: `Set the supplier of ${n}`, tag: `Tag ${n}` };
  const footer = kind === "price"
    ? <><span className="lib-sheet-note">{preview ? tx("Changes {{length}} saved price{{v1}}; {{impactWords}}.", { length: preview.rows.length, v1: preview.rows.length === 1 ? "" : "s", impactWords: impactWords(impact) }) : tx("Nothing changes until you apply.")}</span>
      <button type="button" className="ot-btn" onClick={onClose} disabled={busy}>{tx("Cancel")}</button>
      {preview ? <button type="button" className="ot-btn ot-btn-primary" onClick={applyPrice} disabled={busy || !preview.rows.length}>{tx("Apply to")}{" "}{preview.rows.length}</button>
        : <button type="button" className="ot-btn ot-btn-primary" onClick={previewPrice} disabled={busy}>{tx("Preview")}</button>}</>
    : kind === "tag"
      ? <><span className="lib-sheet-note">{tx("“sample” marks starter prices; a price you state removes it.")}</span><button type="button" className="ot-btn" onClick={() => applyTag(true)} disabled={busy}>{tx("Remove tag")}</button>
        <button type="button" className="ot-btn ot-btn-primary" onClick={() => applyTag(false)} disabled={busy}>{tx("Add tag")}</button></>
      : <><span className="lib-sheet-note">{tx("Staged with your other edits; review the changes to save.")}</span><button type="button" className="ot-btn" onClick={onClose}>{tx("Cancel")}</button>
        <button type="button" className="ot-btn ot-btn-primary" onClick={() => {
          const problem = kind === "waste" ? cellProblem("waste", value) : "";
          if (problem) { setErr(problem); return; }
          onStage(kind === "code" ? "cost_code" : kind === "vendor" ? "vendor" : "waste", value);
        }}>{tx("Stage for")}{" "}{rows.length}</button></>;
  return (
    <Sheet eyebrow={tx("Items · bulk")} title={titles[kind]} onClose={onClose} busy={busy} width={kind === "price" ? 760 : 520} footer={footer}>
      {kind === "price" && <>
        <div className="lib-form-row">
          <label className="ciw-field"><span>{tx("Change by")}</span>
            <span className="lib-pct"><input className="ot-input ciw-num" data-autofocus="" inputMode="decimal" aria-label={tx("Percentage change")} value={value}
              onChange={(e) => { setValue(e.target.value); setPreview(null); }} /> %</span>
            <small>{tx("5 raises 5 %, −3 lowers 3 %.")}</small></label>
          <div className="ciw-field"><span>{tx("Prices")}</span>
            <div className="ciw-choices" role="group" aria-label={tx("Which prices")}>
              {[["material", "Material"], ["labor", "Labor"], ["both", "Both"]].map(([id, name]) =>
                <button key={id} type="button" className="ciw-choice" aria-pressed={scope === id} onClick={() => { setScope(id); setPreview(null); }}>{name}</button>)}
            </div></div>
        </div>
        {preview && <div className="set-table-wrap lib-bulk-preview" data-scroll="">
          <table className="set-table" data-density="compact">
            <thead><tr><th>{tx("Item")}</th><th data-num="">{tx("Now")}</th><th data-num="">{tx("After")}</th></tr></thead>
            <tbody>{preview.rows.map((r) => <tr key={r.id}><td>{r.name}<span className="ciw-muted"> · {r.category}</span></td><td data-num="">{money(r.before)}</td><td data-num="" data-changed="">{money(r.after)}</td></tr>)}</tbody>
          </table>
          {preview.rows.length === 0 && <p className="ciw-muted" role="status">{preview.empty
            ? (scope === "labor" ? tx("None of the selected items has a labor price. Nothing will change.") : scope === "material" ? tx("None of the selected items has a material price. Nothing will change.") : tx("None of these has a saved price to change."))
            : tx("None of these has a saved price to change.")}</p>}
        </div>}
      </>}
      {kind === "waste" && <label className="ciw-field"><span>{tx("Waste %")}</span><input className="ot-input ciw-num" data-autofocus="" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} />
        <small>{wasteHint(value) ? tx("0–1 reads as a fraction of a percent. Did you mean {{wasteHint}} %?", { wasteHint: wasteHint(value) }) : tx("A percentage of the measured quantity, e.g. 10.")}</small></label>}
      {kind === "code" && <label className="ciw-field"><span>{tx("Cost code")}</span>
        <CostCodeSelect book={book} data-autofocus="" value={value} onChange={setValue} canAdd /><small>{tx("An item's trade is the trade its cost code belongs to (06 Cost codes).")}</small></label>}
      {kind === "vendor" && <label className="ciw-field"><span>{tx("Supplier")}</span><input className="ot-input" data-autofocus="" value={value} maxLength={200} onChange={(e) => setValue(e.target.value)} /></label>}
      {kind === "tag" && <label className="ciw-field"><span>{tx("Tag")}</span><input className="ot-input" data-autofocus="" list="lib-tags" value={value} maxLength={40} onChange={(e) => setValue(e.target.value)} placeholder={tx("e.g. sample, lobby, alternates")} />
        <datalist id="lib-tags">{[...new Set(Object.values(book.item_tags || {}).flat()), "sample"].map((t) => <option key={t} value={t} />)}</datalist></label>}
      {err && <p className="ciw-error" role="alert">{err}</p>}
    </Sheet>
  );
}
