// Library → 05 Conditions: your company's reusable takeoff conditions, by trade (backend/condition_library.py). Saved
// automatically from jobs (a condition you create or price), made from a price list or from your assemblies; edited
// or deleted here. Every project's Add condition lists them under "Your <trade> conditions". ?id= opens one in context.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { HIGH_CONTRAST, MEASURES, measureUnit } from "../lib/conditionDefaults.js";
import { entryPriceStatus, pricingLabel, recoloredLook } from "../lib/conditionLibrary.js";
import { laborChoices, laborTwin } from "../lib/assemblies.js";
import { confirmDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import MakeConditionsDialog, { madeMessage } from "./MakeConditionsDialog.jsx";
import { EmptySheet, SectionHead, TableSkeleton } from "./library/parts.jsx";
import ListMore from "./ListMore.jsx";
import LengthInput from "./LengthInput.jsx";
import { formatLength, lengthUnitWord } from "../lib/lengthInput.js";
import { tx, appLocale } from "../i18n/index.js";

// Bounded (owner, 2026-10-31): each trade lists 25 conditions, 25 more at a time; a search finds any one.
const CONDS_PAGE = 25;

const KINDS = ["area", "linear", "count", "volume"];
// i18n: translate values
const SOURCES = { project: "Saved from a job", import: "From your price list", assembly: "From an assembly", manual: "Added here", schedule: "From a schedule" };
const fmtDate = (s) => { if (!s) return ""; const d = new Date(s); return d.toLocaleDateString(appLocale(), { month: "short", day: "numeric", ...(d.getFullYear() === new Date().getFullYear() ? {} : { year: "numeric" }) }); };
const titleCase = (s) => String(s || "").replace(/\b\w/g, (c) => c.toUpperCase());

export default function ConditionLibraryPanel({ book, params, setParams, onChanged, onImport, units = "imperial" }) {
  const [data, setData] = useState(null), [err, setErr] = useState("");
  const tradeName = (t) => tx(data?.trade_labels?.[t] || titleCase(t));   // "doors_windows" prints "Doors & windows"
  const [q, setQ] = useState("");
  const [limits, setLimits] = useState({});
  const trade = params?.get("trade") || "";
  const focus = params?.get("id") || "";
  const setUrl = (patch) => setParams?.((p) => { const n = new URLSearchParams(p); for (const [k, v] of Object.entries(patch)) { if (v) n.set(k, v); else n.delete(k); } return n; }, { replace: true });
  const [editing, setEditing] = useState(null), [making, setMaking] = useState(false), [busy, setBusy] = useState(false);
  const focusRef = useRef(null);
  const load = useCallback(() => api.libraryConditions().then((v) => { setData(v); setErr(""); onChanged?.(v); }).catch((e) => setErr(e.message)), [onChanged]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (focus && data) focusRef.current?.scrollIntoView({ block: "center" }); }, [focus, data]);
  const rows = data?.conditions || [];
  const trades = useMemo(() => [...new Set(rows.map((r) => r.trade))].sort(), [rows]);
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return rows.filter((r) => (!trade || r.trade === trade) && (!needle || `${r.tag} ${r.name}`.toLowerCase().includes(needle)));
  }, [rows, trade, q]);
  const byTrade = useMemo(() => {
    const groups = new Map();
    for (const r of shown) { if (!groups.has(r.trade)) groups.set(r.trade, []); groups.get(r.trade).push(r); }
    return [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0]));
  }, [shown]);
  const canSave = !!data?.can_save;
  const hasItems = (book?.items || []).length > 0;
  // from each condition's items as they are now (price_status): a condition made from a needs-price item is not priced
  const unpriced = rows.filter((r) => entryPriceStatus(r, book) === "none").length;
  const needsPrice = rows.filter((r) => ["needs", "missing"].includes(entryPriceStatus(r, book))).length;
  const onSample = rows.filter((r) => entryPriceStatus(r, book) === "sample").length;
  async function fromAssemblies() {
    setBusy(true);
    try { const r = await api.libraryConditionsFromAssemblies(); toast.success(madeMessage(r)); await load(); }
    catch (e) { toast.error(e.message); }
    setBusy(false);
  }
  async function importProfile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    try {
      let profile;
      try { profile = JSON.parse(await file.text()); } catch { throw new Error(tx("Couldn't apply profile: the file isn't valid JSON.")); }
      const plan = await api.libraryProfilePreview(profile, trade);
      const add = plan.conditions.filter((c) => c.action === "create").length, upd = plan.conditions.length - add;
      const asm = plan.assemblies.filter((a) => a.action === "create").length;
      const matched = plan.materials.filter((m) => m.status === "matched");
      const open = plan.materials.filter((m) => m.status === "needs_choice");
      const lines = [
        `${add} condition${add === 1 ? "" : "s"} to add, ${upd} to update (by trade and tag).`,
        `${asm} assembl${asm === 1 ? "y" : "ies"} to add${plan.assemblies.length - asm ? `, ${plan.assemblies.length - asm} already in your library` : ""}${asm && !plan.can_import_assemblies ? " — only a company admin can add assemblies" : ""}.`,
        ...(matched.length ? [`${matched.length} material${matched.length === 1 ? "" : "s"} matched to your cost items by code, or by name and unit: ${matched.map((m) => `${m.name} → ${m.candidates.find((c) => c.item_id === m.item_id)?.name || m.item_id}`).join("; ")}.`] : []),
        ...(open.length ? [`${open.length} material${open.length === 1 ? "" : "s"} with no confident match will be SKIPPED (nothing is guessed): ${open.map((m) => m.name).join(", ")}. To price them, add them to your cost library (or check their names, units and codes) and import the profile again.`] : []),
        ...plan.not_mapped.map((n) => tx("Not imported: {{replaceN}} ({{why}}).", { replaceN: n.section.replace(/_/g, " "), why: n.why })),
        ...(plan.skipped.length ? [`${plan.skipped.length} entr${plan.skipped.length === 1 ? "y" : "ies"} skipped: ${plan.skipped.map((k) => `${k.tag || k.name || String(k.section || "").replace(/_/g, " ")} (${k.why})`).join("; ")}.`] : []),
        "Nothing in your library is replaced or deleted.",
      ];
      if (!(await confirmDialog({ title: tx("Import {{v1}}?", { v1: plan.name || file.name }), body: <div className="lib-profile-plan">{lines.map((l, i) => <p key={i} style={{ margin: "0 0 8px" }}>{l}</p>)}</div>,
        confirmLabel: open.length ? tx("Import, skip {{length}} unmatched", { length: open.length }) : tx("Import") }))) return;
      const out = await api.libraryProfileImport(profile, trade, Object.fromEntries(open.map((m) => [m.key, { skip: true }])));
      const a = out.applied;
      toast.success(tx("Profile imported: {{conditions_created}} condition{{v1}} added, {{conditions_updated}} updated, {{assemblies_created}} assembl{{v2}} added, {{materials_matched}} material{{v3}} matched, {{materials_skipped}} skipped", { conditions_created: a.conditions_created, v1: a.conditions_created === 1 ? "" : "s", conditions_updated: a.conditions_updated, assemblies_created: a.assemblies_created, v2: a.assemblies_created === 1 ? "y" : "ies", materials_matched: a.materials_matched, v3: a.materials_matched === 1 ? "" : "s", materials_skipped: a.materials_skipped }));
      await load();
    } catch (err) { toast.error(err.message); }
    finally { setBusy(false); }
  }
  async function remove(row) {
    if (!(await confirmDialog({ title: tx("Delete {{tag}}?", { tag: row.tag }), body: tx("It leaves your {{trade}} conditions. Projects that already use it keep their own copy.", { trade: row.trade }), confirmLabel: tx("Delete"), tone: "danger" }))) return;
    try { await api.libraryDeleteCondition(row.id); toast.success(tx("{{tag}} deleted from your conditions", { tag: row.tag })); await load(); }
    catch (e) { toast.error(e.message); }
  }
  async function save(row, patch) {
    setBusy(true);
    try { await api.libraryUpdateCondition(row.id, patch); setEditing(null); toast.success(`${patch.tag || row.tag} saved`); await load(); }
    catch (e) { toast.error(e.message); }
    setBusy(false);
  }
  return (
    <div className="lib-conds">
      <SectionHead number="05" title={tx("Conditions")} lead={rows.length
        ? tx("{{length}} condition{{v1}} in {{length2}} trade{{v2}}{{v3}}{{v4}}{{v5}}. Every project's Add condition lists them under their trade.", { length: rows.length, v1: rows.length === 1 ? "" : "s", length2: trades.length, v2: trades.length === 1 ? "" : "s", v3: needsPrice ? " " + tx("· {{needsPrice}} need{{v1}} a price", { needsPrice, v1: needsPrice === 1 ? "s" : "" }) : "", v4: onSample ? " " + tx("· {{onSample}} on sample prices", { onSample }) : "", v5: unpriced ? " " + tx("· {{unpriced}} not priced yet", { unpriced }) : "" })
        : tx("Set a condition up once — trade, what it measures, its look and pricing — and every project adds it in one click.")}>
        {/* an empty library's own sheet below offers these: the head carries them once there are conditions */}
        {canSave && <label className="ot-btn" title={tx("Add the condition templates and assemblies of an estimator profile (.otprofile) to your library. Nothing here is replaced or deleted.")}>
          {tx("Import .otprofile")}<input type="file" name="otprofile-file" accept=".otprofile,application/json" hidden disabled={busy} onChange={importProfile} /></label>}
        <button type="button" className="ot-btn" name="otprofile-export" disabled={busy} onClick={() => api.libraryProfileExport().catch((e) => toast.error(e.message))}
          title={tx("Download your conditions and assemblies as an estimator profile (.otprofile). Prices stay in your cost library.")}>{tx("Export .otprofile")}</button>
        {canSave && rows.length > 0 && <button type="button" className="ot-btn" disabled={busy} onClick={fromAssemblies}>{tx("Make from my assemblies")}</button>}
        {canSave && rows.length > 0 && hasItems && <button type="button" className="ot-btn" disabled={busy} onClick={() => setMaking(true)}
          title={tx("One condition per item of your price list")}>{tx("Make from my price list")}</button>}
      </SectionHead>
      {err && <p className="ciw-error" role="alert">{tx("Your conditions could not load:")}{" "}{err} <button type="button" className="ot-btn ot-btn-sm" onClick={load}>{tx("Try again")}</button></p>}
      {data === null && !err ? <TableSkeleton label={tx("Loading your conditions")} />
        : !rows.length ? <EmptySheet title={tx("No conditions saved yet")}
          actions={!canSave ? null : hasItems ? <>
            <button type="button" className="ot-btn ot-btn-primary" disabled={busy} onClick={() => setMaking(true)}>{tx("Make them from your price list")}</button>
            <button type="button" className="ot-btn" disabled={busy} onClick={fromAssemblies}>{tx("Make from my assemblies")}</button>
          </> : <>
            {onImport && <button type="button" className="ot-btn ot-btn-primary" onClick={onImport}>{tx("Import your price list")}</button>}
            <button type="button" className="ot-btn" disabled={busy} onClick={fromAssemblies}>{tx("Make from my assemblies")}</button>
          </>}>
          {hasItems ? tx("A condition you create on any job is saved here for the next one. Or make them all at once from the items in your price book.")
            : tx("A condition you create on any job is saved here for the next one. Import your price list and they can be made all at once, one per item.")}
        </EmptySheet>
        : <>
          <div className="lib-filter-bar">
            <div className="lib-views" role="tablist" aria-label={tx("Trade")}>
              <button type="button" role="tab" className="lib-view" aria-selected={!trade} onClick={() => setUrl({ trade: "" })}>{tx("Every trade")}{" "}<span className="lib-view-n">{rows.length}</span></button>
              {trades.map((t) => <button key={t} type="button" role="tab" className="lib-view" aria-selected={trade === t} onClick={() => setUrl({ trade: t })}>
                {tradeName(t)} <span className="lib-view-n">{rows.filter((r) => r.trade === t).length}</span></button>)}
            </div>
            <label className="lib-search lib-search-sm">
              <input className="ot-flat" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tx("Find a tag or name")} aria-label={tx("Find a condition")} type="search" />
            </label>
          </div>
          {byTrade.map(([t, list]) => { const reach = Math.max(limits[t] || CONDS_PAGE, list.findIndex((r) => r.id === focus || r.id === editing) + 1); return (
            <section key={t} className="lib-cond-trade" aria-label={tx("{{trade}} conditions", { trade: tradeName(t) })}>
              <h2 className="set-h">{tradeName(t)}<span className="lib-list-n">{list.length}</span></h2>
              <div className="set-table-wrap" style={{ "--set-table-min": "760px" }}>
                <table className="set-table lib-cond-table" data-fixed="">
                  <colgroup><col /><col style={{ width: 124 }} /><col style={{ width: "26%" }} /><col style={{ width: 156 }} /><col style={{ width: 136 }} /></colgroup>
                  <thead><tr><th>{tx("Condition")}</th><th>{tx("Measures")}</th><th>{tx("Priced with")}</th><th>{tx("Came from")}</th><th aria-label={tx("Actions")} /></tr></thead>
                  <tbody>{list.slice(0, reach).map((r) => editing === r.id
                    ? <tr key={r.id}><td colSpan={5} data-wrap=""><ConditionEditor row={r} book={book} units={units} busy={busy} onSave={(patch) => save(r, patch)} onCancel={() => setEditing(null)} /></td></tr>
                    : <tr key={r.id} ref={focus === r.id ? focusRef : undefined} aria-selected={focus === r.id}>
                      <td data-wrap="" className="lib-cond-name" title={r.name}><span className="cond-lib-dot" style={{ "--swatch": r.look?.color || "var(--ink-faint)" }} aria-hidden /><b className={/\s/.test(r.tag) ? "lib-cond-tag" : "lib-mono-tag"}>{r.tag}</b>
                        {r.name !== r.tag && <span className="lib-cond-sub">{r.name.startsWith(r.tag) ? r.name.slice(r.tag.length).trim() : r.name}</span>}</td>
                      <td data-wrap="">{MEASURES[r.measure_kind]?.label ? tx(MEASURES[r.measure_kind].label) : r.measure_kind} ({measureUnit(r.measure_kind, units)}){r.params?.height_ft ? " " + tx("· {{length}} {{lengthUnitWord}} high", { length: formatLength(r.params.height_ft, { units }), lengthUnitWord: lengthUnitWord(units, "ft") }) : ""}{r.params?.depth_ft ? " " + tx("· {{length}} {{lengthUnitWord}} deep", { length: formatLength(r.params.depth_ft, { units }), lengthUnitWord: lengthUnitWord(units, "ft") }) : ""}{r.pitch_rise ? " " + tx("· {{pitch_rise}}/12 pitch", { pitch_rise: r.pitch_rise }) : ""}</td>
                      <td data-wrap="" title={pricingLabel(r, book)}><PricedWith row={r} book={book} /></td>
                      <td data-muted="" data-wrap="">{r.source_ref === "otprofile" ? tx("From an estimator profile") : SOURCES[r.source] ? tx(SOURCES[r.source]) : r.source}{r.updated_at && <span className="lib-cond-when">{fmtDate(r.updated_at)}</span>}</td>
                      <td className="lib-row-act">{canSave && <>
                        <button type="button" className="ot-btn ot-btn-sm" onClick={() => setEditing(r.id)} aria-label={tx("Edit {{tag}}", { tag: r.tag })}>{tx("Edit")}</button>
                        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => remove(r)} aria-label={tx("Delete {{tag}}", { tag: r.tag })}>{tx("Delete")}</button></>}</td>
                    </tr>)}</tbody>
                </table>
                <ListMore shown={Math.min(reach, list.length)} total={list.length} page={CONDS_PAGE} onLimit={(n) => setLimits((m) => ({ ...m, [t]: n }))} noun={tx("{{trade}} conditions", { trade: tradeName(t).toLowerCase() })} />
              </div>
            </section>
          ); })}
          {!shown.length && <p className="lib-none">{tx("Nothing matches “")}{q}”.</p>}
        </>}
      {making && <MakeConditionsDialog itemIds={null} onClose={() => setMaking(false)} onDone={async (r) => { setMaking(false); toast.success(madeMessage(r)); await load(); }} />}
    </div>
  );
}

// What a condition is priced with, and — when its item has no price yet, is a sample or is gone — that, first.
const STATUS_WORDS = { needs: "Needs price", sample: "Sample price", missing: "Its item is gone" };
function PricedWith({ row, book }) {
  const status = entryPriceStatus(row, book);
  if (status === "none") return <span className="lib-needs">{tx("Not priced yet")}</span>;
  const label = pricingLabel(row, book);
  const what = row.pricing?.kind === "list" && label.startsWith(row.name) ? `Its price-list item${label.slice(row.name.length)}` : label;
  if (!STATUS_WORDS[status]) return what;
  return <><span className="lib-needs" data-status={status}>{STATUS_WORDS[status]}</span><span className="lib-sub-inline">{what}</span></>;
}

// Inline editor: tag, name, trade, measure, colour, height / depth, pitch and (for a price-list condition) waste.
function ConditionEditor({ row, book = null, units = "imperial", busy, onSave, onCancel }) {
  const items = book?.items || [];
  const materials = items.filter((x) => x.category !== "labor"), labors = items.filter((x) => x.category === "labor");
  const [d, setD] = useState(() => ({ tag: row.tag, name: row.name, trade: row.trade, measure_kind: row.measure_kind, color: row.look?.color || "",
    height: row.params?.height_ft ?? "", depth: row.params?.depth_ft ?? "", pitch: row.pitch_rise ?? "",
    waste: row.pricing?.kind === "list" && row.pricing.waste_pct != null ? +(row.pricing.waste_pct * 100).toFixed(4) : "",
    item_id: row.pricing?.kind === "list" ? row.pricing.item_id || "" : "", labor_item_id: row.pricing?.kind === "list" ? row.pricing.labor_item_id || "" : "" }));
  const set = (patch) => setD((v) => ({ ...v, ...patch }));
  // "Price with" here as on the canvas (trade check 2026-11-21: a saved condition could only be priced from a job):
  // a material, and the labor that goes with it — its twin, or the one labor item in its unit (lib/assemblies.js)
  const chooseMaterial = (id) => {
    const item = items.find((x) => x.id === id);
    set({ item_id: id, labor_item_id: id ? laborTwin(item, items)?.id || "" : "" });
  };
  const laborOptions = d.item_id ? laborChoices(items.find((x) => x.id === d.item_id), items) : [];
  const laborList = [...laborOptions, ...labors.filter((x) => !laborOptions.includes(x))];
  const submit = () => {
    const params = { ...(row.params || {}) };
    for (const [name, value] of [["height_ft", d.height], ["depth_ft", d.depth]]) { if (value === "" || value == null) delete params[name]; else params[name] = Number(value); }
    const look = recoloredLook(row.look, d.color);
    const wasted = (p) => (p?.kind === "list" && d.waste !== "" ? { ...p, waste_pct: Number(d.waste) / 100,
      ...(p.rows ? { rows: p.rows.map((r) => (r.role === "labor" ? r : { ...r, waste_pct: Number(d.waste) / 100 })) } : {}) } : p);
    const was = row.pricing?.kind === "list" ? [row.pricing.item_id || "", row.pricing.labor_item_id || ""] : ["", ""];
    const changed = d.item_id !== was[0] || d.labor_item_id !== was[1];
    // a new material or labor prices from the items themselves (the saved rows were the old pick)
    const pricing = !changed ? wasted(row.pricing)
      : d.item_id ? wasted({ kind: "list", item_id: d.item_id, ...(d.labor_item_id ? { labor_item_id: d.labor_item_id } : {}) })
      : row.pricing?.kind === "list" ? { kind: "none" } : row.pricing;
    onSave({ tag: d.tag, name: d.name, trade: d.trade, measure_kind: d.measure_kind, look, params, pitch_rise: d.pitch === "" ? null : Number(d.pitch), pricing });
  };
  return <div className="cond-lib-edit" role="group" aria-label={tx("Edit {{tag}}", { tag: row.tag })}>
    <label className="lib-f"><span>{tx("Tag")}</span><input className="ot-input" value={d.tag} maxLength={60} onChange={(e) => set({ tag: e.target.value })} /></label>
    <label className="lib-f"><span>{tx("Name")}</span><input className="ot-input" value={d.name} maxLength={120} onChange={(e) => set({ name: e.target.value })} /></label>
    <label className="lib-f"><span>{tx("Trade")}</span><input className="ot-input" value={d.trade} maxLength={80} onChange={(e) => set({ trade: e.target.value })} /></label>
    <label className="lib-f"><span>{tx("Measures")}</span><select className="ot-input" value={d.measure_kind} onChange={(e) => set({ measure_kind: e.target.value })}>
      {KINDS.map((k) => <option key={k} value={k}>{MEASURES[k].label} ({measureUnit(k, units)})</option>)}</select></label>
    {(d.measure_kind === "area" || d.measure_kind === "linear") && <label className="lib-f"><span>{tx("Height (")}{lengthUnitWord(units, "ft")})</span><LengthInput className="ot-input lib-num" units={units} value={d.height === "" ? null : Number(d.height)} onCommit={(v) => set({ height: v == null ? "" : String(v) })} /></label>}
    {d.measure_kind === "volume" && <label className="lib-f"><span>{tx("Depth (")}{lengthUnitWord(units, "ft")})</span><LengthInput className="ot-input lib-num" units={units} value={d.depth === "" ? null : Number(d.depth)} onCommit={(v) => set({ depth: v == null ? "" : String(v) })} /></label>}
    {d.measure_kind === "area" && <label className="lib-f"><span>{tx("Pitch (in / 12)")}</span><input className="ot-input lib-num" type="number" min="0" max="48" step="0.5" value={d.pitch} onChange={(e) => set({ pitch: e.target.value })} placeholder={tx("flat")} /></label>}
    {row.pricing?.kind !== "assembly" && items.length > 0 && <>
      <label className="lib-f"><span>{tx("Price with")}</span><select className="ot-input" aria-label={tx("Price with material")} value={d.item_id} onChange={(e) => chooseMaterial(e.target.value)}>
        <option value="">{tx("Not priced")}</option>
        {materials.map((x) => <option key={x.id} value={x.id}>{x.code ? `${x.code} · ` : ""}{x.name} · {x.unit_cost == null ? tx("no price") : `$${x.unit_cost}`}/{x.unit || "ea"}</option>)}</select></label>
      {d.item_id && <label className="lib-f"><span>{tx("Labor")}{laborOptions.length > 1 && !d.labor_item_id ? " " + tx("— choose one") : ""}</span><select className="ot-input" aria-label={tx("Price with labor")} value={d.labor_item_id} onChange={(e) => set({ labor_item_id: e.target.value })}>
        <option value="">{tx("No labor")}</option>
        {laborList.map((x) => <option key={x.id} value={x.id}>{x.name} · {x.unit_cost == null ? tx("no price") : `$${x.unit_cost}`}/{x.unit || "ea"}</option>)}</select></label>}
    </>}
    {(row.pricing?.kind === "list" || d.item_id) && <label className="lib-f"><span>{tx("Waste %")}</span><input className="ot-input lib-num" type="number" min="0" max="100" step="any" value={d.waste} onChange={(e) => set({ waste: e.target.value })} /></label>}
    <div className="lib-f"><span>{tx("Color")}</span><div className="cond-lib-colors">{HIGH_CONTRAST.map((c, i) => <button key={c} type="button" className="cond-lib-color" aria-label={tx("Color {{v1}}", { v1: i + 1 })} aria-pressed={d.color === c}
      style={{ "--swatch": c }} onClick={() => set({ color: c })} />)}</div></div>
    <div className="cond-lib-edit-actions">
      <button type="button" className="ot-btn ot-btn-sm" onClick={onCancel} disabled={busy}>{tx("Cancel")}</button>
      <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy || !d.tag.trim() || !d.trade.trim()} onClick={submit}>{tx("Save")}</button>
    </div>
  </div>;
}
