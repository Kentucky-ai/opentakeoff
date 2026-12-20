// The Library's rate lists other than Items (docs/ui-rewrite/redesign-v2.md §3): Labor (classes → crews → productivity,
// all three on one sheet — no hidden select, audit S2), Equipment, Cost codes (a tree) and Tax jurisdictions (shown in
// Pricing rules). Each list is a ruled set-table; a row opens the inspector to edit, and the inspector saves only on
// Save. Productivity reads both ways ("40 SF/crew-hr = 0.025 crew-hr/SF") and can be typed either way.
// Every list imports through the same wizard as Items (CostImportWizard), and the reviewed spreadsheet grid stays one
// click away ("Edit as a table").
import { lazy, Suspense, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { formatMoney } from "../lib/displayFormat.js";
import { confirmDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import { productivityBoth, unitsPerHourFromHours } from "../lib/libraryItems.js";
import { checkedLoadedRate, laborClassProblems, laborClassUses, laborClassUseWords } from "../lib/setupModel.js";
import Inspector from "./set/Inspector.jsx";
import CostImportWizard, { FIELD_LABELS } from "./CostImportWizard.jsx";
import { EmptySheet, SectionHead, TableSkeleton } from "./library/parts.jsx";
import ListMore from "./ListMore.jsx";
import { draftIds, newDraftIds } from "../lib/draftIds.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// Bounded (owner, 2026-10-31: pages must not grow without end): a rate list shows 25 rows, 25 more at a time; the
// selected row always shows. "Edit as a table" opens every row at once.
const RATES_PAGE = 25;
const CostbookGrid = lazy(() => import("./CostbookGrid.jsx"));

const TITLES = { labor_classes: tx("Labor classes"), crews: tx("Crews"), productivity: tx("Productivity"), equipment: tx("Equipment rates"), cost_codes: tx("Cost codes"), taxes: tx("Tax jurisdictions") };
const SINGULAR = { labor_classes: "labor class", crews: "crew", productivity: "productivity rate", equipment: "equipment rate", cost_codes: "cost code", taxes: "tax jurisdiction" };
const WHY = {
  labor_classes: tx("A wage with burden and fringe gives the loaded hourly rate a crew is priced at."),
  crews: tx("A crew mixes labor classes (and equipment) into one crew-hour rate."),
  productivity: tx("How much a crew installs per hour — it turns takeoff quantities into labor hours and cost."),
  equipment: tx("Rentals and owned machines, by the hour, day, week or month."),
  cost_codes: tx("Group estimate lines the way your accounting does; a code's trade is the trade of the items under it."),
  taxes: tx("A rate and the cost types it applies to. An estimate picks its jurisdiction."),
};
const CATEGORIES = ["material", "labor", "equipment", "subcontract", "other", "travel"];
const NUMBERS = new Set(["base_wage", "burden_pct", "fringe", "overtime_multiplier", "rate", "hours_per_period", "units_per_hour", "rate_pct"]);
const label = (f) => FIELD_LABELS[f] || f.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

// ── per-kind table columns ────────────────────────────────────────────────────────────────────────────────────────
function columns(kind, book, money) {
  const name = (rows, id) => rows.find((r) => r.id === id)?.name;
  switch (kind) {
    case "labor_classes": return [["Class", (r) => r.name], [tx("Base wage"), (r) => money(r.base_wage), 1], ["Burden", (r) => `${r.burden_pct} %`, 1], ["Fringe", (r) => money(r.fringe), 1],
      // overtime is part of the loaded rate (wage × (1 + burden) × overtime + fringe): its own column (tester W18)
      [tx("Overtime ×"), (r) => `× ${Number(r.overtime_multiplier) > 0 ? Number(r.overtime_multiplier) : 1}`, 1], [tx("Loaded / hr"), (r) => <b>{money(r.loaded_rate)}</b>, 1]];
    case "crews": return [["Crew", (r) => r.name], ["Members", (r) => r.members.map((m) => `${m.count} × ${name(book.labor_classes, m.labor_class_id) || tx("missing class")}`).join(", ") || tx("No members yet")],
      ["Equipment", (r) => r.equipment.map((m) => `${m.count} × ${name(book.equipment, m.equipment_id) || tx("missing rate")}`).join(", ") || "None"], ["Crew-hour", (r) => <b>{money(r.hourly_rate)}</b>, 1]];
    case "productivity": return [["Rate", (r) => r.name], [tx("Labor line"), (r) => r.labor_label || "Any"], ["Crew", (r) => name(book.crews, r.crew_id) || tx("No crew yet")],
      ["Output", (r) => productivityBoth(r.units_per_hour, r.unit) || tx("Not set"), 0, true]];
    case "equipment": return [["Equipment", (r) => r.name], ["Rate", (r) => `${money(r.rate)} / ${r.period}`, 1], [tx("Per hour"), (r) => money(r.rate / (r.hours_per_period || 1)), 1], ["Supplier", (r) => r.vendor || "Own"]];
    case "cost_codes": return [["Code", (r) => <span className="lib-code" style={{ paddingLeft: (r.depth || 0) * 18 }}>{r.code || tx("No code")}</span>], ["Name", (r) => r.name], ["Trade", (r) => r.trade || tx("Any trade")]];
    case "taxes": return [["Jurisdiction", (r) => r.name], ["Rate", (r) => `${r.rate_pct} %`, 1], [tx("Applies to"), (r) => r.categories.join(", ")], [tx("Taxed on"), (r) => (r.basis === "cost" ? "Cost" : tx("Sell price"))]];
    default: return [["Name", (r) => r.name]];
  }
}

function ordered(kind, rows) {
  if (kind !== "cost_codes") return [...rows].sort((a, b) => a.name.localeCompare(b.name));
  const out = [];
  const walk = (parent, depth) => rows.filter((r) => (r.parent_id || "") === parent).sort((a, b) => String(a.code || a.name).localeCompare(String(b.code || b.name)))
    .forEach((r) => { out.push({ ...r, depth }); walk(r.id, depth + 1); });
  walk("", 0);
  return out;
}

/**
 * @param {object} p
 * @param {string[]} p.kinds   the lists this sheet shows, top to bottom (Labor: labor_classes, crews, productivity)
 * @param {string} p.number    index number ("02") and p.title, p.lead for the section head (omit both to embed a list)
 */
export default function CostbookPanel({ kinds, number, title, lead, canEdit, book, setBook, reload, loadError, onRetry, currency = "USD", embedded = false }) {
  const money = (v) => formatMoney(v, currency);
  const [edit, setEdit] = useState(null);         // { kind, row }
  const [importing, setImporting] = useState(null), [grid, setGrid] = useState(null);
  if (!book) return loadError
    ? <EmptySheet title={tx("These rates could not load")} actions={<button type="button" className="ot-btn ot-btn-primary" onClick={onRetry}>{tx("Try again")}</button>}>{loadError}</EmptySheet>
    : <>{title && <SectionHead number={number} title={title} lead={lead} />}<TableSkeleton /></>;
  const add = (kind) => setEdit({ kind, row: null });
  return (
    <div className="lib-rates" data-inspector={edit ? "" : undefined}>
      <div className="lib-rates-main">
        {title && <SectionHead number={number} title={title} lead={lead}>
          {canEdit && kinds.length === 1 && <button type="button" className="ot-btn" onClick={() => setImporting(kinds[0])}>{tx("Import")}</button>}
          {canEdit && kinds.length === 1 && <button type="button" className="ot-btn" onClick={() => add(kinds[0])}>{tx("Add")}{" "}{SINGULAR[kinds[0]]}</button>}
        </SectionHead>}
        {kinds.map((kind, i) => <RateList key={kind} kind={kind} step={kinds.length > 1 ? i + 1 : null} book={book} money={money} canEdit={canEdit}
          selected={edit?.kind === kind ? edit.row?.id : null} onOpen={(row) => setEdit({ kind, row })} onAdd={() => add(kind)}
          onImport={() => setImporting(kind)} onGrid={book.grid_enabled ? () => setGrid(kind) : null} showActions={kinds.length > 1 || embedded} />)}
      </div>
      <Inspector placement="fixed" className="lib-insp-drawer" open={!!edit} onClose={() => setEdit(null)} eyebrow={edit ? TITLES[edit.kind] : ""}
        title={edit?.row ? edit.row.name : edit ? tx("Add {{v1}} {{v2}}", { v1: /^[aeiou]/i.test(SINGULAR[edit.kind] || "") ? "an" : "a", v2: SINGULAR[edit.kind] }) : ""}>
        {edit && <RateForm key={`${edit.kind}-${edit.row?.id || "new"}`} kind={edit.kind} row={edit.row} book={book} money={money} canEdit={canEdit}
          onSaved={async () => { await reload(); setEdit(null); }} onCancel={() => setEdit(null)} />}
      </Inspector>
      {importing && <CostImportWizard kind={importing} book={book} currency={currency} onBookChange={setBook} onClose={() => setImporting(null)} />}
      {grid && <Suspense fallback={null}><CostbookGrid book={book} kind={grid} label={label} onReload={setBook} onClose={() => setGrid(null)}
        onSaved={(next) => { setBook(next); setGrid(null); toast.success(tx("Reviewed table edits saved")); }} /></Suspense>}
    </div>
  );
}

function RateList({ kind, step, book, money, canEdit, selected, onOpen, onAdd, onImport, onGrid, showActions }) {
  const rows = useMemo(() => ordered(kind, book[kind] || []), [kind, book]);
  const cols = columns(kind, book, money);
  const [limit, setLimit] = useState(RATES_PAGE);
  const reach = Math.max(limit, rows.findIndex((r) => r.id === selected) + 1);
  // the why above already says what each is made of: the block is only the missing step
  const blocked = kind === "crews" && !(book.labor_classes || []).length ? "Add a labor class first."
    : kind === "productivity" && !(book.crews || []).length ? "Add a crew first." : "";
  return (
    <section className="lib-list" aria-label={TITLES[kind]}>
      {/* a one-list section (Equipment, Cost codes) has said all of this in its own head: no second title and lead */}
      {showActions && <><header className="lib-list-head">
        <h2 className="set-h">{step && <span className="set-h-n">{String(step).padStart(2, "0")}</span>}{TITLES[kind]}<span className="lib-list-n">{rows.length || ""}</span></h2>
        {showActions && canEdit && <div className="lib-list-actions">
          {onGrid && rows.length > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onGrid}>{tx("Edit as a table")}</button>}
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onImport}>{tx("Import")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={onAdd} disabled={!!blocked} title={blocked || undefined}>{tx("Add")}{" "}{SINGULAR[kind]}</button>
        </div>}
      </header>
      <p className="lib-list-why">{WHY[kind]}{blocked && rows.length === 0 ? ` ${blocked}` : ""}</p></>}
      {rows.length > 0 ? (
        <div className="set-table-wrap" style={{ "--set-table-min": "640px" }}>
          <table className="set-table lib-rate-table" data-kind={kind}>
            <thead><tr>{cols.map(([h, , n]) => <th key={h} data-num={n ? "" : undefined}>{h}</th>)}<th aria-label={tx("Actions")} /></tr></thead>
            <tbody>{rows.slice(0, reach).map((r) => (
              <tr key={r.id} aria-selected={selected === r.id} onClick={(e) => { if (!e.target.closest("button, a")) onOpen(r); }}>
                {cols.map(([h, fn, n, wide], i) => <td key={h} data-num={n ? "" : undefined} data-wrap={wide ? "" : undefined} className={i === 0 ? "lib-rate-name" : undefined}>
                  {/* a long name ends in an ellipsis, whole in its title, so the rate columns stay in view (tester: a 200-character class name) */}
                  {i === 0 ? (() => { const v = fn(r); return <span className="lib-rate-name-in" title={typeof v === "string" ? v : undefined}>{v}</span>; })() : fn(r)}</td>)}
                <td className="lib-row-act"><button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => onOpen(r)} aria-label={`${canEdit ? "Edit" : "Open"} ${r.name}`}>{canEdit ? tx("Edit") : tx("Open")}</button></td>
              </tr>))}</tbody>
          </table>
          <ListMore shown={Math.min(reach, rows.length)} total={rows.length} page={RATES_PAGE} onLimit={setLimit} noun={TITLES[kind].toLowerCase()} />
        </div>
      ) : <p className="lib-list-empty"><Tx k={"No <0/> yet."} c={[TITLES[kind].toLowerCase()]} />{canEdit && !blocked ? <> <button type="button" className="lib-link" onClick={onAdd}>{tx("Add the first one")}</button>{" "}{tx("or")}{" "}<button type="button" className="lib-link" onClick={onImport}>{tx("import a list")}</button>.</> : ""}</p>}
    </section>
  );
}

// ── the inspector's form for one rate ────────────────────────────────────────────────────────────────────────────
const DEFAULTS = { labor_classes: { overtime_multiplier: 1 }, equipment: { period: "hour", hours_per_period: 1 }, taxes: { basis: "sell", categories: ["material"] }, crews: { members: [], equipment: [] } };
function RateForm({ kind, row, book, money, canEdit, onSaved, onCancel }) {
  const heldIds = useRef(newDraftIds());
  const [d, setD] = useState(() => ({ ...(DEFAULTS[kind] || {}), name: "", ...(row || {}) }));
  const [hoursMode, setHoursMode] = useState(false);
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const fields = book.fields[kind];
  const set = (patch) => setD((v) => ({ ...v, ...patch }));
  async function save() {
    // a labor class is held to Company setup › Labor's rule (W4: this drawer saved a wage of 0, 1e9 and a 400 % burden)
    const problem = kind === "labor_classes" ? Object.values(laborClassProblems(d))[0] : "";
    if (problem) { setErr(problem); return; }
    setBusy(true); setErr("");
    try {
      // one id per new draft, reused by every save attempt: a retry after a lost response updates the same rate
      // instead of adding a twin (lib/draftIds.js, the Library › Add item fix)
      const id = draftIds(row ? { primary: row } : null, heldIds.current, () => crypto.randomUUID().replaceAll("-", "").slice(0, 12)).primary;
      await api.costbookPut(kind, id, d);
      toast.success(tx("{{name}} saved", { name: d.name || tx("Entry") }));
      await onSaved();
    } catch (e) { setErr(e.message); setBusy(false); }
  }
  // what prices from this labor class, said while it is edited and when it is deleted (tester W18)
  const usedBy = kind === "labor_classes" && row ? laborClassUseWords(laborClassUses(book, row.id)) : "";
  async function remove() {
    if (!(await confirmDialog({ title: tx("Delete {{name}}?", { name: row.name }), tone: "danger", confirmLabel: tx("Delete"),
      body: kind === "labor_classes" ? (usedBy ? tx("In use by {{uses}}. Crews made of it must be changed first; Library items priced from it lose their labor price.", { uses: usedBy })
        : tx("Nothing prices from it yet.")) : kind === "crews" ? tx("Productivity rates that use it must be changed first.") : tx("Open estimates that use it price those lines without it the next time they price.") }))) return;
    setBusy(true);
    try { await api.costbookDelete(kind, row.id); toast.success(tx("{{name}} deleted", { name: row.name })); await onSaved(); }
    catch (e) { setErr(e.message); setBusy(false); }
  }
  const input = (f) => {
    if (f === "members" || f === "equipment") return <Components key={f} field={f} value={d[f] || []} book={book} onChange={(v) => set({ [f]: v })} />;
    if (f === "categories") return <div key={f} className="lib-f"><span>{tx("Applies to")}</span><div className="lib-checks">{CATEGORIES.map((c) => (
      <label key={c} className="lib-check"><input type="checkbox" checked={(d.categories || []).includes(c)} onChange={(e) => set({ categories: e.target.checked ? [...(d.categories || []), c] : d.categories.filter((x) => x !== c) })} />{c}</label>))}</div></div>;
    if (f === "units_per_hour") {
      const uph = Number(d.units_per_hour);
      return <div key={f} className="lib-f"><span>{tx("Output")}</span>
        <div className="ciw-choices" role="group" aria-label={tx("Type the output as")}>
          <button type="button" className="ciw-choice" aria-pressed={!hoursMode} onClick={() => setHoursMode(false)}>{(d.unit || "units").toUpperCase()}{" "}{tx("per crew-hour")}</button>
          <button type="button" className="ciw-choice" aria-pressed={hoursMode} onClick={() => setHoursMode(true)}>{tx("Crew-hours per")}{" "}{(d.unit || "unit").toUpperCase()}</button>
        </div>
        <input className="ot-input lib-num" inputMode="decimal" aria-label={hoursMode ? tx("Crew-hours per unit") : tx("Units per crew-hour")}
          value={hoursMode ? (uph > 0 ? +(1 / uph).toPrecision(4) : "") : d.units_per_hour ?? ""}
          onChange={(e) => set({ units_per_hour: hoursMode ? unitsPerHourFromHours(e.target.value) ?? "" : e.target.value })} />
        <small>{productivityBoth(d.units_per_hour, d.unit) || tx("Stored as units per crew-hour; the other way round is always shown.")}</small></div>;
    }
    let options = null;
    if (f === "period") options = ["hour", "day", "week", "month"].map((v) => [v, v]);
    if (f === "basis") options = [["sell", "Sell price"], ["cost", "Cost"]];
    if (f === "cost_code" || f === "parent_id") options = [["", "None"], ...book.cost_codes.filter((c) => c.id !== row?.id).map((c) => [c.id, `${c.code ? `${c.code} · ` : ""}${c.name}`])];
    if (f === "crew_id") options = [["", "Choose a crew"], ...book.crews.map((c) => [c.id, c.name])];
    return <label key={f} className="lib-f"><span>{label(f)}</span>{options
      ? <select className="ot-input" value={d[f] ?? ""} onChange={(e) => set({ [f]: e.target.value, ...(f === "period" ? { hours_per_period: { hour: 1, day: 8, week: 40, month: 160 }[e.target.value] } : {}) })}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
      : <input className={`ot-input ${NUMBERS.has(f) ? "lib-num" : ""}`} inputMode={NUMBERS.has(f) ? "decimal" : undefined} value={d[f] ?? ""} onChange={(e) => set({ [f]: e.target.value })} />}</label>;
  };
  // an invalid figure is never computed: the loaded rate reads "—" until the rate passes the rule
  const loaded = kind === "labor_classes" ? checkedLoadedRate(d) : null;
  return (
    <form className="lib-insp-form" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <fieldset disabled={busy || !canEdit}>{fields.map(input)}</fieldset>
      {kind === "labor_classes" && <p className="lib-derived"><Tx k={"Loaded rate <0><1/> / hr</0> = wage × (1 + burden) × overtime + fringe"} c={[<b />, loaded == null ? "—" : money(loaded)]} /></p>}
      {kind === "labor_classes" && row && <p className="lib-derived" data-labor-class-uses="">{usedBy ? tx("A change here reprices {{uses}}.", { uses: usedBy }) : tx("Nothing prices from it yet.")}</p>}
      {err && <p className="ciw-error" role="alert">{err}</p>}
      {canEdit && <div className="lib-insp-actions">
        {row && <button type="button" className="ot-btn ot-btn-ghost ot-btn-danger" onClick={remove} disabled={busy}>{tx("Delete")}</button>}
        <button type="button" className="ot-btn" onClick={onCancel} disabled={busy}>{tx("Cancel")}</button>
        <button type="submit" className="ot-btn ot-btn-primary" disabled={busy || !String(d.name || "").trim()}>{busy ? tx("Saving…") : row ? tx("Save") : tx("Add {{v1}}", { v1: SINGULAR[kind] })}</button>
      </div>}
    </form>
  );
}

function Components({ field, value, book, onChange }) {
  const member = field === "members", ref = member ? "labor_class_id" : "equipment_id", source = book[member ? "labor_classes" : "equipment"];
  return (
    <div className="lib-f"><span>{member ? tx("Crew members") : tx("Crew equipment")}</span>
      {value.map((c, i) => (
        <div key={i} className="lib-comp">
          <input className="ot-input lib-num lib-comp-n" inputMode="decimal" aria-label={`${member ? "Member" : "Equipment"} ${i + 1} count`} value={c.count}
            onChange={(e) => onChange(value.map((x, n) => (n === i ? { ...x, count: e.target.value } : x)))} />
          <span aria-hidden="true">×</span>
          <select className="ot-input" aria-label={`${member ? "Member" : "Equipment"} ${i + 1}`} value={c[ref]} onChange={(e) => onChange(value.map((x, n) => (n === i ? { ...x, [ref]: e.target.value } : x)))}>
            <option value="">{tx("Choose…")}</option>{source.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-label={tx("Remove {{v1}} {{v2}}", { v1: member ? tx("member") : tx("equipment"), v2: i + 1 })} onClick={() => onChange(value.filter((_, n) => n !== i))}>{tx("Remove")}</button>
        </div>))}
      <button type="button" className="ot-btn ot-btn-sm" disabled={!source.length} onClick={() => onChange([...value, { [ref]: source[0]?.id || "", count: 1 }])}>
        {source.length ? tx("Add {{v1}}", { v1: member ? tx("a member") : "equipment" }) : tx("Add {{v1}} first", { v1: member ? tx("labor classes") : tx("equipment rates") })}</button>
    </div>
  );
}
