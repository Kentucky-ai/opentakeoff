// Library → 04 Assemblies (docs/ui-rewrite/redesign-v2.md §3.4): a company build-up turns one measured quantity into its
// materials and labor, linked to the price book. Simple first: each component is "per measured unit × factor", a wall
// surface (length × height × sides × layers) or a spacing count; a custom formula is the option, with the test
// calculator beside it showing quantities, purchase-unit rounding and cost per measured unit as you type.
// Fixes from the audit: a recipe opens as an unsaved DRAFT (nothing is saved until it is complete and you save it), the
// built-in pieces are read-only and say so ("Duplicate to edit"), and engine words never reach the screen.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { formatMoney, formatPrice } from "../lib/displayFormat.js";
import { confirmDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import { costItemLabel } from "../lib/costbookLabels.js";
import { MEASURE_LABEL, MEASURE_OF, MEASURE_WORD, applyForm, basisMismatch, basisWords, draftProblems, formOf, inputUnitFor, inputsFor, namesIn, pricedFromChoices, remeasure, typeMismatches, testAssembly, testInputNames, typedFormula, unpricedParts, heldTestValues, testDraftKey } from "../lib/assemblyCalc.js";
import { updateSummary, usesPrompt } from "../lib/assemblies.js";
import { madeMessage } from "./MakeConditionsDialog.jsx";
import TemplateTransfer from "./TemplateTransfer.jsx";
import LibraryAssistant from "./LibraryAssistant.jsx";
import { Icon } from "../brand/icons.jsx";
import StatusMark from "./set/StatusMark.jsx";
import { EmptySheet, SectionHead, TableSkeleton } from "./library/parts.jsx";
import { tradeLabelText, tradeOfLabelText } from "../lib/tradeWords.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const KINDS = [["area", "Area (SF)"], ["linear", "Length (LF)"], ["count", "Count (EA)"], ["volume", "Volume (CY)"]];
const CATEGORIES = [["material", "Material"], ["labor", "Labor"], ["equipment", "Equipment"], ["subcontract", "Subcontract"], ["other", "Other"]];
const FORMS = [["per", "Per measured unit"], ["wall", "Wall surface"], ["spacing", "Spacing along a run"], ["fixed", "Fixed quantity"], ["custom", "Custom formula"]];
const editKey = () => crypto.randomUUID();
const withKeys = (a) => (a ? { ...a, components: (a.components || []).map((c) => ({ ...c, _k: c._k || editKey() })) } : null);
const clean = (a) => { const { _k, _draft, _starter, _assistant, builtin, default: _d, ...rest } = a; return { ...rest, components: a.components.map(({ _k: _, ...c }) => c) }; };
const shape = (a) => JSON.stringify(clean(a || { components: [] }));

export default function AssemblyLibraryPanel({ canEdit, book, currency = "USD", params, setParams, trades = [], tradeIds = [], onConditionsMade, onBuild, onChanged }) {
  const money = (v) => formatMoney(v, currency);
  const [rows, setRows] = useState(null), [starters, setStarters] = useState([]);
  const [draft, setDraft] = useState(null), [saved, setSaved] = useState(null);
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const [assist, setAssist] = useState(false);
  const [others, setOthers] = useState(false);   // recipes of trades the company did not pick, shown only on request
  // where the open assembly is used (backend/assembly_uses.py): conditions keep their copy until they are updated
  const [uses, setUses] = useState(null);
  const usesFor = draft && !draft._draft && !draft.builtin ? draft.id : "";
  useEffect(() => {
    setUses(null);
    if (!usesFor) return undefined;
    let live = true;
    api.libraryAssemblyUses(usesFor).then((u) => { if (live) setUses(u); }).catch(() => { /* the editor works without the count */ });
    return () => { live = false; };
  }, [usesFor]);
  const wanted = params?.get("id") || "";
  const select = useCallback((a) => { const v = withKeys(a); setDraft(v); setSaved(v); setErr(""); }, []);
  const load = useCallback(async (id) => {
    const [lib, recipes] = await Promise.all([api.libraryTemplates("assembly"), api.assemblyStarters()]);
    const list = (lib.templates || []).filter((t) => !t.builtin);
    setRows(list); setStarters(recipes.starters || []);
    return list.find((t) => t.id === id) || null;
  }, []);
  // the Library index's "04 Assemblies" count reads the page's own copy of the Library: a save, delete or import here
  // refreshes it (QA walk 2026-12-15: the count stayed at what the page opened with)
  const changed = () => { onChanged?.(); };
  useEffect(() => { load(wanted).then((hit) => { if (hit) select(hit); }).catch((e) => setErr(e.message)); }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = draft && (draft._draft || shape(draft) !== shape(saved));
  const picked = new Set(tradeIds.map((t) => String(t).toLowerCase()));
  const mineOf = (r) => !picked.size || picked.has(String(r.trade || "").toLowerCase());
  const mine = starters.filter(mineOf), theirs = starters.filter((r) => !mineOf(r));
  // a trade prints as the trade catalogue names it ("Mechanical / HVAC"), never its id title-cased ("Mechanical / Hvac")
  const tradeName = (t) => tradeLabelText(t);
  const ro = !canEdit || draft?.builtin;
  const setId = (id) => setParams?.((p) => { const n = new URLSearchParams(p); if (id) n.set("id", id); else n.delete("id"); return n; }, { replace: true });

  async function leave() {
    if (!dirty) return true;
    return confirmDialog({ title: tx("Discard this unsaved assembly?"), body: draft._draft ? tx("It was never saved.") : tx("Your edits since the last save are lost."), confirmLabel: tx("Discard"), tone: "danger" });
  }
  async function open(a) { if (await leave()) { select(a); setId(a?.id || ""); } }
  async function startFrom(recipe) {
    if (!(await leave())) return;
    const d = recipe ? { name: recipe.name, trade: recipe.trade, measure_kind: recipe.measure_kind, description: recipe.description, params: { ...(recipe.params || {}) },
      parameter_definitions: recipe.parameter_definitions || {}, components: recipe.components, starter_ref: recipe.id, starter_version: recipe.version, _draft: true, _starter: recipe.name }
      : { name: "", trade: tradeOfLabelText(trades[0] || ""), measure_kind: "area", description: "", params: {}, components: [{ item: "", unit: "sf", basis: "area_sf", cost_category: "material", role: "finish", waste_pct: 0 }], _draft: true };
    setDraft(withKeys(d)); setSaved(null); setErr(""); setId("");
  }
  async function save() {
    const problems = draftProblems(draft);
    if (problems.length) { setErr(problems[0]); return; }
    setBusy(true); setErr("");
    try {
      // the trade id, also for one saved before as its label ("mechanical / hvac")
      const body = { ...clean(draft), trade: tradeOfLabelText(draft.trade || "") };
      const result = draft._assistant ? await api.applyLibraryAssembly(draft.id, body)
        : draft._draft ? await api.libraryCreateTemplate("assembly", body) : await api.librarySaveTemplate("assembly", draft.id, body);
      const hit = await load(result.id);
      changed();
      select(hit || result); setId(result.id);
      if (result.uses) setUses(result.uses);
      const ask = usesPrompt(result.uses);
      toast.success(ask ? tx("{{name}} saved. {{title}}", { name: body.name, title: ask.title }) : tx("{{name}} saved", { name: body.name }));
    } catch (e) { setErr(e.message); }
    setBusy(false);
  }
  async function duplicate() {
    if (!(await leave())) return;
    setDraft(withKeys({ ...clean(draft), id: undefined, name: `${draft.name} (copy)`, _draft: true })); setSaved(null); setId("");
  }
  async function remove() {
    if (!(await confirmDialog({ title: tx("Delete {{name}}?", { name: draft.name }), tone: "danger", confirmLabel: tx("Delete"), body: tx("Conditions already priced with it keep their own copy. Conditions in your library that link it lose the link.") }))) return;
    setBusy(true);
    try { await api.libraryDeleteTemplate("assembly", draft.id); await load(); changed(); setDraft(null); setSaved(null); setId(""); toast.success(tx("Assembly deleted")); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  }
  async function updateUses() {
    setBusy(true); setErr("");
    try {
      const out = await api.libraryUpdateAssemblyUses(draft.id);
      (out.failed?.length ? toast.info : toast.success)(updateSummary(out));
      setUses(await api.libraryAssemblyUses(draft.id).catch(() => null));
    } catch (e) { setErr(e.message); }
    setBusy(false);
  }
  async function makeCondition() {
    setBusy(true);
    try { const r = await api.libraryConditionsFromAssemblies([draft.id]); toast.success(madeMessage(r)); onConditionsMade?.(r); }
    catch (e) { setErr(e.message); }
    setBusy(false);
  }

  return (
    <div className="lib-asm">
      <SectionHead number="04" title={tx("Assemblies")} lead={tx("A build-up turns one measured quantity into its materials and labor, priced from your items. Applying one prices a condition in the estimate. A condition keeps the version it was applied with: when you save a change here, you are offered to update the projects that use it.")}>
        {canEdit && <button type="button" className="ot-btn" onClick={() => setAssist(true)} aria-pressed={assist} disabled={assist}><Icon name="assistant" size={15} />{tx("Draft with the assistant")}</button>}
        {canEdit && onBuild && <button type="button" className="ot-btn" onClick={() => onBuild("")}>{tx("Build from your prices")}</button>}
        {canEdit && <button type="button" className="ot-btn" onClick={() => startFrom(null)}>{tx("New assembly")}</button>}
      </SectionHead>
      {assist && canEdit && <LibraryAssistant purpose="assembly" disabled={busy} onClose={() => setAssist(false)} onUse={async (s, requestId) => {
        if (!(await leave())) return;
        setDraft(withKeys({ ...s.assembly, id: requestId, _draft: true, _assistant: true })); setSaved(null); setAssist(false);
        toast.info(tx("Assistant draft opened. Check every component and input before saving."));
      }} />}
      {rows === null ? <TableSkeleton rows={6} label={tx("Loading assemblies")} /> : (
        <div className="lib-asm-grid">
          <nav className="lib-asm-list" aria-label={tx("Assemblies")}>
            {rows.length > 0 && <h2 className="set-h">{tx("Company assemblies")}<span className="lib-list-n">{rows.length}</span></h2>}
            <ul>{rows.map((a) => {
              const unlinked = unpricedParts(a.components, book);
              return <li key={a.id}><button type="button" className="lib-asm-item" aria-current={draft?.id === a.id && !draft?._draft ? "true" : undefined} onClick={() => open(a)}>
                <span className="lib-asm-name">{a.name}</span>
                <span className="lib-asm-meta">{a.trade ? tradeName(a.trade) : tx("Any trade")} · {(a.components || []).length}{" "}{tx("part")}{(a.components || []).length === 1 ? "" : "s"}</span>
                {unlinked > 0 && <StatusMark status="needs" count={unlinked} size="sm" label={tx("{{unlinked}} without a cost", { unlinked })} />}
              </button></li>;
            })}</ul>
            {draft?._draft && <p className="lib-asm-draft"><StatusMark status="progress" size="sm" decorative />{" "}{tx("Unsaved:")}{" "}{draft.name || tx("new assembly")}</p>}
            <h2 className="set-h">{tx("Start from a recipe")}</h2>
            <p className="lib-list-why">{tx("Quantity recipes with no prices: they open as a draft for you to link to your items.")}</p>
            {/* only the company's trades' recipes (e2e: Drywall, Paint and Concrete offered to a roofer + electrician);
                another trade's are one explicit click away */}
            {mine.length === 0 && <p className="lib-list-empty">{tradeIds.length ? tx("No recipes for your trades yet. Start a blank one.") : tx("No recipes yet.")}</p>}
            <ul>{[...mine, ...(others ? theirs : [])].map((r) => <li key={r.id}><button type="button" className="lib-asm-item" onClick={() => canEdit && startFrom(r)} disabled={!canEdit}>
              <span className="lib-asm-name">{r.name}</span><span className="lib-asm-meta">{tradeName(r.trade)}{" "}{tx("· recipe")}</span></button></li>)}</ul>
            {theirs.length > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost lib-asm-others" aria-expanded={others} onClick={() => setOthers((o) => !o)}>
              {others ? tx("Hide other trades") : tx("Show other trades ({{length}})", { length: theirs.length })}</button>}
          </nav>
          <div className="lib-asm-main">
            {!draft ? <EmptySheet title={rows.length ? tx("Choose an assembly") : tx("No assemblies yet")}
              actions={!rows.length && canEdit ? <>
                <button type="button" className="ot-btn ot-btn-primary" onClick={() => startFrom(null)}>{tx("New assembly")}</button>
                {!assist && <button type="button" className="ot-btn" onClick={() => setAssist(true)}><Icon name="assistant" size={15} />{tx("Draft with the assistant")}</button>}
              </> : null}>
              {rows.length ? tx("Pick one on the left to edit it and test what it costs.") : tx("Start blank, describe it to the assistant, or pick a recipe on the left. Nothing is saved until you save it.")}
            </EmptySheet>
              : <Editor draft={draft} setDraft={setDraft} book={book} money={money} ro={ro} trades={trades} busy={busy} err={err} dirty={dirty}
                onSave={save} onDiscard={async () => { if (await leave()) { if (draft._draft) { setDraft(null); setId(""); } else select(saved); } }}
                onDuplicate={duplicate} onDelete={remove} onMakeCondition={makeCondition} canEdit={canEdit}
                notice={<UsesNotice uses={uses} canEdit={canEdit} busy={busy} dirty={dirty} onUpdate={updateUses} onDismiss={() => setUses(null)} />}
                transfer={<TemplateTransfer kind="assembly" template={draft} canEdit={canEdit} disabled={busy || dirty} onImported={async (row) => { const hit = await load(row.id); changed(); select(hit || row); setId(row.id); }} />} />}
          </div>
        </div>
      )}
    </div>
  );
}

// "Used in N projects — update them?": after a save (and on opening one) when conditions are priced with an older
// version. Update re-applies it everywhere it is used; a submitted bid is skipped and named.
function UsesNotice({ uses, canEdit, busy, dirty, onUpdate, onDismiss }) {
  const ask = usesPrompt(uses);
  if (!ask) return null;
  return (
    <div className="lib-ro-note lib-asm-uses" role="status">
      <StatusMark status="needs" decorative />
      <span className="lib-asm-uses-say"><b>{ask.title}</b>{" "}{ask.body}</span>
      {canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={onUpdate} disabled={busy || dirty || !ask.open}
        title={dirty ? tx("Save it first") : undefined}>{tx("Update them")}</button>}
      <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onDismiss}>{tx("Not now")}</button>
    </div>
  );
}

function Editor({ draft, setDraft, book, money, ro, trades, busy, err, dirty, onSave, onDiscard, onDuplicate, onDelete, onMakeCondition, canEdit, transfer, notice }) {
  const set = (patch) => setDraft((d) => ({ ...d, ...patch }));
  const measure = MEASURE_OF[draft.measure_kind] || "area_sf";
  const line = (i, patch) => setDraft((d) => ({ ...d, components: d.components.map((c, j) => (j === i ? { ...c, ...patch } : c)) }));
  const addInputs = (defs) => setDraft((d) => ({ ...d, parameter_definitions: { ...defs, ...(d.parameter_definitions || {}) } }));
  const problems = draftProblems(draft);
  const unlinked = unpricedParts(draft.components, book);
  const priceable = [...(book?.items || []), ...(book?.equipment || [])];
  // a Labor line linked to a material-only item prices that material as labor: never "Complete." (retest 16)
  const mismatched = typeMismatches(draft.components, priceable);
  const TYPE_WORD = { material: tx("material"), labor: tx("labor"), equipment: tx("equipment"), subcontract: tx("subcontract"), other: tx("other") };
  return (
    <div className="lib-asm-editor">
      {draft.builtin && <p className="lib-ro-note"><StatusMark status="none" decorative />{" "}{tx("Built-in and read-only.")}{" "}<button type="button" className="lib-link" onClick={onDuplicate}>{tx("Duplicate to edit")}</button></p>}
      {notice}
      {draft._draft && <p className="lib-ro-note"><StatusMark status="progress" decorative /> {" "}<Tx k={"Draft<0/> — nothing is saved until you save it."} c={[draft._starter ? " " + tx("from the recipe “{{_starter}}”", { _starter: draft._starter }) : ""]} /></p>}
      <fieldset className="lib-asm-head" disabled={ro || busy}>
        <label className="lib-f lib-f-wide"><span>{tx("Name")}</span><input className="ot-input" value={draft.name} maxLength={80} onChange={(e) => set({ name: e.target.value })} placeholder={tx("e.g. Interior partition, one layer each side")} /></label>
        <TradeField key={draft.id || "draft"} trade={draft.trade} trades={trades} onChange={(trade) => set({ trade })} />
        <label className="lib-f"><span>{tx("Measured as")}</span><select className="ot-input" value={draft.measure_kind} onChange={(e) => setDraft((d) => ({ ...d, ...remeasure(d, e.target.value) }))}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="lib-f lib-f-wide"><span>{tx("What it includes")}</span><input className="ot-input" value={draft.description || ""} maxLength={200} onChange={(e) => set({ description: e.target.value })} placeholder={tx("One line a reviewer reads before applying it")} /></label>
      </fieldset>

      <Inputs draft={draft} set={set} ro={ro || busy} />

      <section className="lib-asm-parts" aria-label={tx("Components")}>
        <h2 className="set-h">{tx("Components")}<span className="lib-list-n">{draft.components.length}</span></h2>
        {draft.components.map((c, i) => <Component key={c._k} c={c} i={i} kind={draft.measure_kind} measure={measure} line={line} priceable={priceable} book={book} ro={ro || busy}
          onRemove={() => set({ components: draft.components.filter((_, j) => j !== i) })} addInputs={addInputs} />)}
        {!ro && <button type="button" className="ot-btn ot-btn-sm" onClick={() => set({ components: [...draft.components, { _k: editKey(), item: "", unit: MEASURE_WORD[measure]?.toLowerCase() === "wall sf" ? "sf" : (MEASURE_WORD[measure] || "ea").toLowerCase(), basis: measure, cost_category: "material", role: "finish", waste_pct: 0 }] })}>{tx("Add a component")}</button>}
      </section>

      <TestCalculator draft={draft} book={book} money={money} />

      {err && <p className="ciw-error" role="alert">{err}</p>}
      <footer className="lib-asm-foot" data-sticky={!ro && dirty ? "" : undefined}>
        <span className="lib-asm-check">{problems.length ? <><StatusMark status="needs" decorative /> {problems[0]}{problems.length > 1 ? " " + tx("(+{{v1}} more)", { v1: problems.length - 1 }) : ""}</>
          : unlinked ? <><StatusMark status="needs" decorative /> {unlinked} {" "}<Tx k={"component<0/> no cost linked — <1/> as needs price."} c={[unlinked === 1 ? " has" : "s have", unlinked === 1 ? tx("it prices") : tx("they price")]} /></>
          : mismatched.length ? <><StatusMark status="needs" decorative /> {tx("Component {{n}} is a {{type}} line priced from a {{other}} item: link a {{type}} item.", { n: mismatched[0].i + 1, type: TYPE_WORD[mismatched[0].type] || mismatched[0].type, other: TYPE_WORD[mismatched[0].other] || mismatched[0].other })}{mismatched.length > 1 ? " " + tx("(+{{v1}} more)", { v1: mismatched.length - 1 }) : ""}</>
          : <><StatusMark status="done" decorative />{" "}{tx("Complete.")}</>}</span>
        {!draft._draft && !draft.builtin && <span className="lib-asm-more">{transfer}
          {canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onDuplicate} disabled={busy}>{tx("Duplicate")}</button>}
          {canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onMakeCondition} disabled={busy || dirty} title={dirty ? tx("Save it first") : undefined}>{tx("Make a condition")}</button>}
          {canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost ot-btn-danger" onClick={onDelete} disabled={busy}>{tx("Delete")}</button>}</span>}
        {!ro && dirty && <button type="button" className="ot-btn" onClick={onDiscard} disabled={busy}>{tx("Discard")}</button>}
        {!ro && <button type="button" className="ot-btn ot-btn-primary" onClick={onSave} disabled={busy || !dirty || problems.length > 0}>{busy ? tx("Saving…") : draft._draft ? tx("Save assembly") : dirty ? tx("Save changes") : tx("Saved")}</button>}
      </footer>
    </div>
  );
}

// The trade as the catalogue prints it ("Mechanical / HVAC", "Flooring"), stored as its trade id ("mechanical",
// "flooring"); a trade outside the catalogue is kept as typed. The text is the field's own while it is typed in.
function TradeField({ trade, trades, onChange }) {
  const [text, setText] = useState(() => tradeLabelText(trade));
  useEffect(() => { setText((t) => (tradeOfLabelText(t) === String(trade || "") ? t : tradeLabelText(trade))); }, [trade]);
  return <label className="lib-f"><span>{tx("Trade")}</span><input className="ot-input" list="lib-asm-trades" value={text} maxLength={80}
    onChange={(e) => { setText(e.target.value); onChange(tradeOfLabelText(e.target.value)); }} placeholder={tx("Choose a trade")} />
    <datalist id="lib-asm-trades">{[...new Set(trades.map((t) => tradeLabelText(t)))].map((t) => <option key={t} value={t} />)}</datalist></label>;
}

// typed inputs: label, unit, default (blank = asked on every condition)
const INPUT_UNITS = [["ft", "ft", "length"], ["in", "in", "length"], ["1", "number", "scalar"], ["ft2", "SF", "area"], ["each", "each", "count"]];
function Inputs({ draft, set, ro }) {
  const defs = draft.parameter_definitions || {};
  // inputs whose unit the person has not picked: their unit follows the name / label (lib/assemblyCalc inputUnitFor)
  const auto = useRef(new Set());
  const legacy = Object.keys(draft.params || {}).filter((k) => !defs[k]);
  const names = [...Object.keys(defs), ...legacy];
  const setDef = (name, patch) => set({ parameter_definitions: { ...defs, [name]: { label: name, dimension: "scalar", unit: "1", required: true, ...defs[name], ...patch } } });
  const setDefault = (name, v) => { const p = { ...(draft.params || {}) }; if (v === "") delete p[name]; else p[name] = Number(v); set({ params: p }); };
  const inferred = (name, label) => inputUnitFor(name, label) || { unit: "", dimension: "" };
  const relabel = (name, label) => setDef(name, { label, ...(auto.current.has(name) ? inferred(name, label) : {}) });
  const rename = (from, to) => {
    const key = to.trim().toLowerCase().replace(/[^a-z0-9_]/g, "_");
    if (!key || key === from || names.includes(key)) return;
    const d = { ...defs }; if (d[from]) { d[key] = d[from]; delete d[from]; }
    if (auto.current.has(from)) { auto.current.delete(from); auto.current.add(key); if (d[key]) d[key] = { ...d[key], ...inferred(key, d[key].label) }; }
    const p = { ...(draft.params || {}) }; if (from in p) { p[key] = p[from]; delete p[from]; }
    set({ parameter_definitions: d, params: p });
  };
  return (
    <section className="lib-asm-inputs" aria-label={tx("Inputs")}>
      <h2 className="set-h">{tx("Inputs")}<span className="lib-list-n">{names.length || ""}</span></h2>
      <p className="lib-list-why">{tx("Numbers the formulas use — a height, a spacing, a number of coats. Leave the default blank and every condition asks for it; nothing is assumed.")}</p>
      {names.length > 0 && <div className="set-table-wrap"><table className="set-table lib-asm-in-table">
        <thead><tr><th>{tx("Name in formulas")}</th><th>{tx("Label")}</th><th>{tx("Unit")}</th><th data-num="">{tx("Default")}</th><th aria-label={tx("Remove")} /></tr></thead>
        <tbody>{names.map((n) => {
          const d = defs[n] || { label: n, unit: "1" };
          return <tr key={n}>
            <td><input className="ot-input lib-mono lib-cell-in" aria-label={tx("Name of input {{n}}", { n })} defaultValue={n} disabled={ro} onBlur={(e) => rename(n, e.target.value)} /></td>
            <td><input className="ot-input lib-cell-in" aria-label={tx("Label of {{n}}", { n })} value={d.label} disabled={ro} maxLength={80} onChange={(e) => relabel(n, e.target.value || n)} /></td>
            <td><select className="ot-input lib-cell-in" aria-label={tx("Unit of {{n}}", { n })} value={d.unit} disabled={ro} aria-invalid={!d.unit || undefined}
              onChange={(e) => { const u = INPUT_UNITS.find(([v]) => v === e.target.value); if (!u) return; auto.current.delete(n); setDef(n, { unit: u[0], dimension: u[2] }); }}>
              {!d.unit && <option value="">{tx("Choose a unit…")}</option>}
              {INPUT_UNITS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></td>
            <td data-num=""><input className="ot-input lib-num lib-cell-in" inputMode="decimal" aria-label={tx("Default {{n}}", { n })} value={draft.params?.[n] ?? ""} placeholder={tx("asked")} disabled={ro} onChange={(e) => setDefault(n, e.target.value)} /></td>
            <td className="lib-row-act">{!ro && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => {
              const dd = { ...defs }; delete dd[n]; const p = { ...(draft.params || {}) }; delete p[n]; set({ parameter_definitions: dd, params: p });
            }}>{tx("Remove")}</button>}</td>
          </tr>;
        })}</tbody>
      </table></div>}
      {!ro && <button type="button" className="ot-btn ot-btn-sm" onClick={() => { let i = names.length + 1; while (names.includes(`input_${i}`)) i++; auto.current.add(`input_${i}`);
        setDef(`input_${i}`, { label: tx("Input {{i}}", { i }), unit: "", dimension: "" }); }}>{tx("Add an input")}</button>}
    </section>
  );
}

function Component({ c, i, kind, measure, line, priceable, book, ro, onRemove, addInputs }) {
  const f = formOf(c, measure);
  const [form, setForm] = useState(f.form);
  const [custom, setCustom] = useState(f.form === "custom");
  const shown = custom ? "custom" : form;
  const unknown = c.basis === "formula" ? namesIn(c.qty_formula) : [];
  const pick = (next) => {
    setCustom(next === "custom"); setForm(next);
    if (next === "custom") { line(i, { basis: "formula", qty_formula: c.qty_formula || (c.basis !== "formula" && c.basis !== "manual" ? c.basis : measure) }); return; }
    const opts = next === "per" ? { measure: f.measure || measure, factor: f.factor || 1 } : next === "wall" ? { sides: false, layers: false } : { param: "spacing" };
    line(i, { ...applyForm(next, opts), ...(f.form === "spacing" && next !== "spacing" ? { coverage: null } : {}) }); addInputs(inputsFor(next, opts));
  };
  const item = priceable.find((x) => x.id === c.cost_item_ref);
  const prod = (book?.productivity || []).find((p) => p.id === c.productivity_ref);
  return (
    <fieldset className="lib-asm-part" disabled={ro} aria-label={tx("Component {{v1}}", { v1: i + 1 })}>
      <div className="lib-asm-part-row">
        <span className="lib-asm-part-n">{String(i + 1).padStart(2, "0")}</span>
        <label className="lib-f lib-f-wide"><span>{tx("Component")}</span><input className="ot-input" value={c.item} maxLength={200} onChange={(e) => line(i, { item: e.target.value })} placeholder={tx("e.g. 5/8 in. board")} /></label>
        <label className="lib-f"><span>{tx("Cost type")}</span><select className="ot-input" value={c.cost_category || (c.role === "labor" ? "labor" : "material")}
          onChange={(e) => line(i, { cost_category: e.target.value, role: e.target.value === "material" ? "finish" : e.target.value })}>{CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <label className="lib-f lib-f-unit"><span>{tx("Unit")}</span><input className="ot-input lib-mono" value={c.unit} maxLength={20} onChange={(e) => line(i, { unit: e.target.value })} /></label>
        {!ro && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost lib-asm-x" onClick={onRemove} aria-label={tx("Remove component {{v1}}", { v1: i + 1 })}>{tx("Remove")}</button>}
      </div>
      <div className="lib-asm-part-row">
        <label className="lib-f"><span>{tx("Quantity")}</span><select className="ot-input" value={shown} onChange={(e) => pick(e.target.value)}>{FORMS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        {shown === "per" && <><label className="lib-f lib-f-num"><span>{tx("× factor")}</span><input className="ot-input lib-num" inputMode="decimal" value={f.form === "per" ? f.factor : 1}
          onChange={(e) => line(i, applyForm("per", { measure: f.measure || measure, factor: e.target.value }))} /></label>
          <label className="lib-f"><span>{tx("of the")}</span><select className="ot-input" value={f.measure || measure} onChange={(e) => line(i, applyForm("per", { measure: e.target.value, factor: f.factor || 1 }))}>
            {["area_sf", "wall_sf", "perimeter_lf", "count", "volume_cy"].map((m) => <option key={m} value={m}>{MEASURE_LABEL[m].toLowerCase()} ({MEASURE_WORD[m]})</option>)}</select></label></>}
        {shown === "wall" && <div className="lib-f"><span>{tx("Length × height")}</span><div className="lib-asm-toggles">
          {[["sides", "× sides"], ["layers", "× layers"]].map(([k, l]) => <label key={k} className="lib-check"><input type="checkbox" checked={!!f[k]}
            onChange={(e) => { const o = { sides: f.sides, layers: f.layers, [k]: e.target.checked }; line(i, applyForm("wall", o)); addInputs(inputsFor("wall", o)); }} />{l}</label>)}
        </div></div>}
        {shown === "spacing" && <p className="lib-asm-say"><Tx k={"Length × 12 ÷ <0>spacing</0> (in) — one piece per spacing along the run."} c={[<b />]} /></p>}
        {shown === "fixed" && <label className="lib-f lib-f-num"><span>{tx("Quantity")}</span><input className="ot-input lib-num" inputMode="decimal" value={c.manual_qty ?? ""} onChange={(e) => line(i, { manual_qty: e.target.value === "" ? null : Number(e.target.value) })} /></label>}
        {shown === "custom" && <label className="lib-f lib-f-wide"><span>{tx("Formula")}</span><input className="ot-input lib-mono" value={c.qty_formula || ""} spellCheck={false}
          onChange={(e) => line(i, typedFormula(e.target.value))} placeholder={tx("perimeter_lf * height_ft / 32")} list={`lib-asm-names-${i}`} />
          <datalist id={`lib-asm-names-${i}`}>{["area_sf", "wall_sf", "perimeter_lf", "count", "volume_cy"].map((n) => <option key={n} value={n} />)}</datalist>
          <small><Tx k={"Names: <0/> and your inputs. The test below reads it."} c={[["area_sf", "wall_sf", "perimeter_lf", "count", "volume_cy"].join(", ")]} /></small></label>}
        <label className="lib-f lib-f-num"><span>{tx("Waste %")}</span><input className="ot-input lib-num" inputMode="decimal" value={+((Number(c.waste_pct) || 0) * 100).toFixed(4)}
          onChange={(e) => { const v = Number(e.target.value); if (Number.isFinite(v) && v >= 0 && v <= 100) line(i, { waste_pct: v / 100 }); }} /></label>
        <label className="lib-f lib-f-num"><span>{String(c.unit || "").trim() ? String(c.unit).trim().toUpperCase() : tx("Unit")}{" "}{tx("covers")}</span><input className="ot-input lib-num" inputMode="decimal" value={c.coverage ?? ""} placeholder="1:1"
          onChange={(e) => line(i, { coverage: e.target.value === "" ? null : Number(e.target.value) })} /></label>
      </div>
      <div className="lib-asm-part-row">
        <label className="lib-f lib-f-wide"><span>{tx("Priced from")}</span>
          <select className="ot-input" value={c.cost_item_ref || ""} onChange={(e) => {
            const x = priceable.find((v) => v.id === e.target.value);
            line(i, { cost_item_ref: e.target.value, ...(x ? { item: c.item || x.name, unit: x.unit || x.period || c.unit, cost_category: x.category || "equipment", role: x.category === "labor" ? "labor" : x.category === "material" ? "finish" : x.category || "equipment",
              ...(Number(x.suggested_waste) > 0 && !(Number(c.waste_pct) > 0) ? { waste_pct: Number(x.suggested_waste) / 100 } : {}) } : {}) });
          }}><option value="">{tx("No item linked — needs price")}</option>{pricedFromChoices(c, priceable).map((x) => <option key={x.id} value={x.id}>{costItemLabel(x)}</option>)}</select></label>
        {/* a picker that offers only "None" is no choice (retest 16): with no production rates, it says so */}
        {(c.cost_category === "labor" || c.role === "labor") && ((book?.productivity || []).length || c.productivity_ref
          ? <label className="lib-f lib-f-wide"><span>{tx("Or a productivity rate")}</span>
            <select className="ot-input" value={c.productivity_ref || ""} onChange={(e) => line(i, { productivity_ref: e.target.value, ...(e.target.value ? { role: "labor", cost_category: "labor" } : {}) })}>
              <option value="">{tx("None")}</option>{(book?.productivity || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
          : <div className="lib-f lib-f-wide" data-no-productivity=""><span>{tx("Or a productivity rate")}</span><small>{tx("No production rates in the company library yet.")}</small></div>)}
        <span className="lib-asm-src">{item ? `${item.name}: ${formatPrice(item.unit_cost ?? item.rate)} / ${(item.unit || item.period || "").toUpperCase()}` : prod ? tx("{{name}}: {{units_per_hour}} {{v122}}/crew-hr", { name: prod.name, units_per_hour: prod.units_per_hour, v122: String(prod.unit || "").toUpperCase() }) : c.unit_cost != null ? tx("typed price {{money}}", { money: formatPrice(c.unit_cost) }) : ""}</span>
      </div>
      {basisMismatch(c, kind).length > 0 && <p className="lib-asm-say" role="note" data-needs-basis=""><StatusMark status="needs" decorative />{" "}{basisWords(i, basisMismatch(c, kind), kind)}</p>}
      {unknown.length > 0 && shown === "custom" && <p className="lib-asm-say">{tx("Reads:")}{" "}{unknown.join(", ")}</p>}
    </fieldset>
  );
}

function TestCalculator({ draft, book, money }) {
  const measure = MEASURE_OF[draft.measure_kind] || "area_sf";
  const names = useMemo(() => testInputNames(draft), [draft]);
  // what was typed here belongs to this assembly: another one opened starts from its own measure (W3)
  const [held, setHeld] = useState(null);
  const values = heldTestValues(held, draft);
  const setValues = (fn) => setHeld({ key: testDraftKey(draft), values: fn(values) });
  // a blank test input is left out, so the calculator names it instead of reading it as 0
  const env = Object.fromEntries(names.map((n) => [n, values[n] ?? draft.params?.[n] ?? ""]).filter(([, v]) => v !== "" && v != null).map(([n, v]) => [n, Number(v)]));
  const result = testAssembly(draft, env, book);
  const label = (n) => MEASURE_LABEL[n] ? `${MEASURE_LABEL[n]} (${MEASURE_WORD[n]})` : `${draft.parameter_definitions?.[n]?.label || n.replaceAll("_", " ")}${draft.parameter_definitions?.[n]?.unit && draft.parameter_definitions[n].unit !== "1" ? ` (${draft.parameter_definitions[n].unit})` : ""}`;
  return (
    <section className="lib-asm-test" aria-label={tx("Test")}>
      <h2 className="set-h">{tx("Test it")}</h2>
      <div className="lib-asm-test-in">{names.map((n) => (
        <label key={n} className="lib-f lib-f-num"><span>{label(n)}</span>
          <input className="ot-input lib-num" inputMode="decimal" value={values[n] ?? draft.params?.[n] ?? ""} placeholder={tx("enter")}
            onChange={(e) => setValues((v) => ({ ...v, [n]: e.target.value }))} /></label>))}</div>
      <div className="set-table-wrap"><table className="set-table" data-density="compact">
        <thead><tr><th>{tx("Component")}</th><th data-num="">{tx("Quantity")}</th><th data-num="">{tx("Order")}</th><th data-num="">{tx("Unit cost")}</th><th data-num="">{tx("Cost")}</th></tr></thead>
        <tbody>{result.rows.map((r, i) => (
          <tr key={i}>
            <td>{r.component.item || tx("Component {{v1}}", { v1: i + 1 })}</td>
            {r.net == null ? <td colSpan={4} data-muted="">{tx("This")}{" "}{r.problem}</td> : <>
              <td data-num="">{fmtQty(r.qty)}</td>
              <td data-num="">{fmtQty(r.order)} {r.orderUnit.toUpperCase()}{r.rounded ? <span className="lib-rounded" title={tx("{{qty}} rounded up to whole {{orderUnit2}}", { qty: fmtQty(r.exactOrder), orderUnit2: r.orderUnit.toUpperCase() })}> ↑</span> : ""}</td>
              <td data-num="">{r.unitCost == null ? tx("Needs price") : money(r.unitCost)}</td>
              <td data-num="">{r.extended == null ? tx("Needs price") : money(r.extended)}</td></>}
          </tr>))}</tbody>
        <tfoot><tr><td>{tx("Total")}</td><td colSpan={3} data-num="">{result.perUnit != null ? `${money(result.perUnit)} per ${MEASURE_WORD[measure]}` : ""}{result.fixed > 0 ? " " + tx("+ {{money}} per condition", { money: money(result.fixed) }) : ""}</td><td data-num="">{money(result.total)}</td></tr></tfoot>
      </table></div>
      {result.missing > 0 && <p className="ciw-muted">{result.missing} {" "}<Tx k={"component<0/> not in the total yet. A project prices it the same way once each condition states its inputs."} c={[result.missing === 1 ? "" : "s"]} /></p>}
    </section>
  );
}
const fmtQty = (n) => (n == null ? "" : Number(n).toLocaleString(appLocale(), { maximumFractionDigits: 2 }));
