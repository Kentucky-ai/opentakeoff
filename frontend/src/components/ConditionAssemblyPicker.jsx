import { useEffect, useId, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { appliedAssembly, assemblyChanged, assemblyPatch, assemblyPriceWrites, assemblyRollup, itemUnitCost, listAssembly, listChoices, laborChoices, laborTwin, listPriceNote, listUnitWarning, LIST_PREFIX, pickerState, priceWithGroups, rankForCondition, replacedRows, scopeToTrade, typedPriceWith, filterPriceWith } from "../lib/assemblies.js";
import { confirmDialog } from "../lib/dialogs.js";
import { formatMoney } from "../lib/displayFormat.js";
import { libraryOfferWhy } from "../lib/libraryCodePrice.js";
import { editedParameterMetadata } from "../lib/genericConditions.js";
import { lengthUnitWord } from "../lib/lengthInput.js";
import LengthInput from "./LengthInput.jsx";
import { useSuite } from "../lib/suites.js";
import { toast } from "../lib/toast.js";
import { plural } from "../lib/vocabulary.js";
import { tradeLabelText } from "../lib/tradeWords.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// what a line is, as "No Library item for 8in round duct" names it (lib/libraryCodePrice.js lineKind)
const KIND_WORDS = { round_duct: () => tx("round duct"), flex_duct: () => tx("flex duct"), rect_duct: () => tx("rectangular duct"),
  diffuser: () => tx("diffuser"), grille: () => tx("grille"), register: () => tx("register"), damper: () => tx("damper"), door: () => tx("door"),
  window: () => tx("window"), frame: () => tx("frame"), ceramic_tile: () => tx("ceramic tile"), gypsum_board: () => tx("gypsum board") };
const feetInches = (n) => `${Math.floor(n / 12)}'-${n % 12}"`;
// a size as the line printed it: 8in, 24x24, a door's 3'-0" x 6'-8"
const sizeWords = (kind, size) => {
  if (!size) return "";
  const m = ["door", "window", "frame"].includes(kind) && size.match(/^(\d+)x(\d+)$/);
  return m ? `${feetInches(+m[1])} x ${feetInches(+m[2])}` : size;
};
/** Why a line waiting for a price has no one-click Library offer, in one short line ("" when it has one). */
function offerWhyText(w) {
  if (!w) return "";
  if (w.why === "several") return tx("{{n}} Library items could fit — pick one", { n: w.n });
  if (w.why === "unit") return tx("1 Library item could fit, sold per {{unit}} — pick it if it fits", { unit: w.unit || "?" });
  const kind = KIND_WORDS[w.kind]?.() || w.kind;
  if (!w.size && ["round_duct", "flex_duct", "rect_duct", "diffuser", "grille", "register", "damper", "door", "window", "frame"].includes(w.kind))
    return tx("No size on this line to match a Library {{what}} by", { what: kind });
  return tx("No Library item for {{what}}", { what: [sizeWords(w.kind, w.size), kind].filter(Boolean).join(" ") });
}

const NUM = { textAlign: "right", whiteSpace: "nowrap", paddingLeft: "var(--sp-2)", verticalAlign: "top" };
const fmtQty = (n) => (n == null ? tx("per formula") : Number(n.toPrecision(4)).toLocaleString(appLocale(), { maximumFractionDigits: 4 }));

// Applying a company assembly to a condition (audit #37): before Apply it shows what one measured unit costs —
// "$/SF = material + labor + other" — and the lines it will create, each with its quantity per unit, unit cost and
// where that cost comes from. After Apply it confirms, keeps any component's typed cost as this condition's price,
// and links to the estimate with the new lines highlighted.
export default function ConditionAssemblyPicker({ condition, onApply, units = "imperial" }) {
  const { id: projectId } = useParams();
  const navigate = useNavigate();
  const flooringOn = useSuite("flooring");
  const [rows, setRows] = useState(null);
  const [book, setBook] = useState(null);
  const [selected, setSelected] = useState("");
  const [err, setErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [inputs, setInputs] = useState({});
  // the labor the estimator picked for a price-list material when several could go with it (undefined = not asked)
  const [laborPick, setLaborPick] = useState(undefined);
  // the condition rail's H box edits this height (lib/conditionHeight.js): one box, never a second that disagrees with it
  const heightBoxed = ["area", "linear"].includes(condition.measure_kind);
  const wallInputs = new Set(condition.drywall ? ["sides", "layers", "sheet_width_ft", "sheet_length_ft", "insulation_layers"] : []);
  const refresh = () => {
    setLoadErr("");
    api.libraryTemplates("assembly").then((data) => setRows((data.templates || []).filter((row) => row.components?.length))).catch((e) => { setRows([]); setLoadErr(e.message); });
    api.costbook().then(setBook).catch(() => setBook(null));
  };
  useEffect(() => { refresh(); }, []);
  useEffect(() => { setSelected(condition.assembly_id || ""); setErr(""); setInputs(condition.params || {}); }, [condition.id, condition.assembly_id, condition.params]);
  // Price-list items price a condition directly (no assembly per item): "list:<cost item id>" (lib/assemblies listAssembly).
  const items = book?.items || [];
  // only this condition's trade (and items of no known trade): the server reads each item's trade (costbook item_trades)
  const itemTradeOf = (x) => (book?.item_trades || {})[x.id] || "";
  const isApplied = (x) => `${LIST_PREFIX}${x.id}` === condition.assembly_id || x.id === condition.assembly_id;
  const listItems = rankForCondition(scopeToTrade(listChoices(items), condition, itemTradeOf, isApplied), condition, itemTradeOf);
  const assemblyRows = scopeToTrade(rows || [], condition, (x) => x.trade, isApplied);
  // each item once: those named for the condition first, the rest of the price list after (lib/assemblies.js)
  const { matches, rest: otherItems } = priceWithGroups(listItems, condition.finish_tag || condition.name);
  const listItem = selected.startsWith(LIST_PREFIX) ? items.find((x) => `${LIST_PREFIX}${x.id}` === selected) : null;
  const laborOptions = listItem ? laborChoices(listItem, items) : [];
  const chosen = selected.startsWith(LIST_PREFIX)
    ? listAssembly(listItem, items, condition, laborPick === undefined ? {} : { laborId: laborPick })
    : (rows || []).find((row) => row.id === selected);
  const itemLabel = (x) => {
    const labor = laborTwin(x, items);
    const cost = (n) => (n == null ? tx("no price") : formatMoney(n, "USD"));
    return `${x.code ? `${x.code} · ` : ""}${x.name} · ${x.category === "labor" ? `labor ${cost(itemUnitCost(x))}` : `${cost(itemUnitCost(x))}${labor ? " " + tx("+ labor {{cost}}", { cost: cost(itemUnitCost(labor)) }) : ""}`} / ${x.unit || "ea"}`;
  };
  const typed = Object.fromEntries(Object.entries(inputs).filter(([name, v]) => !wallInputs.has(name) && v !== "" && Number.isFinite(Number(v))).map(([k, v]) => [k, Number(v)]));
  const shown = appliedAssembly(chosen, condition);   // what the condition prices at now, once it was applied
  const unitWarning = listUnitWarning(shown);
  const roll = shown && !unitWarning ? assemblyRollup(shown, book, typed) : null;
  const money = (n) => (n == null ? "—" : formatMoney(n, "USD"));
  async function apply(target = chosen) {
    const warning = listUnitWarning(target);
    if (warning) { setErr(warning); return; }
    // the rows this replaces that the assembly does not bring back (by name): confirmed, never dropped silently
    const coming = new Set((target?.components || []).map((c) => String(c.item || "").trim().toLowerCase()));
    const gone = replacedRows(condition, target).filter((name) => !coming.has(String(name).trim().toLowerCase()));
    if (gone.length && !(await confirmDialog({ title: tx("Replace {{plural}} on {{v1}}?", { plural: plural(gone.length, "build-up row"), v1: condition.finish_tag || tx("this condition") }),
      body: <div><p style={{ margin: "0 0 6px" }}>{target?.name}{" "}{tx("replaces:")}</p><ul style={{ margin: 0, paddingLeft: 18 }}>{gone.map((g, i) => <li key={i}>{g}</li>)}</ul>
        <p className="ot-help" style={{ margin: "6px 0 0" }}>{tx("Rows a trade card measured stay. Undo puts the old rows back.")}</p></div>,
      confirmLabel: tx("Replace and apply") }))) return;
    try {
      const patch = assemblyPatch(condition, target, undefined, Object.fromEntries(Object.entries(inputs).filter(([name]) => !wallInputs.has(name))));
      onApply(patch);
      setErr("");
      // a condition made from a schedule row: the company remembers "rows reading like this are priced with this
      // assembly", so the next schedule's rows that read the same come priced (backend/schedule_assemblies.py)
      const row = condition.schedule_row;
      if (row?.text && target?.id && !String(target.id).startsWith(LIST_PREFIX) && condition.trade) {
        api.saveScheduleMap({ trade: condition.trade, text: row.text, assembly_id: target.id, assembly_name: target.name || "" })
          .then(() => toast.info(tx("Saved: {{trade}} rows reading “{{text}}” get {{name}} from now on.", { trade: condition.trade, text: row.text.slice(0, 60), name: target.name || "" }), { key: "schedule-map" }))
          .catch(() => { /* a seat that cannot change the library still prices this condition */ });
      }
      // A component's own typed cost is this condition's price (scoped to its finish), so the estimate carries it. The
      // writes are awaited (R11): "applied" was said, and "See the new lines" opened the estimate, before they had saved.
      const writes = projectId ? assemblyPriceWrites(condition, target) : [];
      const failed = (await Promise.all(writes.map((w) => api.edit(projectId, w.target, { fields: w.fields })
        .then(() => null, (e) => ({ item: w.fields.label, message: e.message }))))).filter(Boolean);
      for (const f of failed) toast.error(tx("{{item}}: its assembly price was not saved — {{message}}", f));
      toast.success(tx("{{name}} applied to {{v1}}: {{plural}}{{v2}}", { name: target.name, v1: condition.finish_tag || tx("this condition"), plural: plural(patch.buildup.length, "line"), v2: target === chosen && roll?.total ? " " + tx("· {{money}} per {{unit}}", { money: money(roll.total), unit: roll.unit }) : "" }), {
        key: `assembly-${condition.id}`,
        action: projectId ? { label: tx("See the new lines"), onClick: () => navigate(`/projects/${projectId}?highlight=${encodeURIComponent(condition.finish_tag || "")}#estimate`) } : null,
      });
    } catch (e) { setErr(e.message); }
  }
  // "Price with" is a combobox (time-to-value 2026-12-15): what is typed filters the list as it is typed, best match first
  // (lib/assemblies.js filterPriceWith), each row with its code and price; up / down move, Esc closes, a click picks it.
  // Enter applies what it names, as Apply does (QA 2026-12-15: TS-01, CPT-1 and DR-WD-3068 typed and Enter read in the
  // field and saved nothing, with no word): the one typed exactly (typedPriceWith), else the row highlighted; a name the
  // list does not offer is said, with why.
  const listId = useId();
  const [query, setQuery] = useState(null);   // null: not typing (the field shows the choice)
  const [open, setOpen] = useState(false);
  const [hi, setHi] = useState(0);
  const [moved, setMoved] = useState(false);  // the highlight was moved with the arrows: Enter applies that row
  const inputRef = useRef(null);
  const rankedAssemblies = rankForCondition(assemblyRows, condition);
  const asmPrice = (row) => { const r = assemblyRollup(row, book, {}); return r.total ? `${money(r.total)} / ${r.unit}` : ""; };
  const itemPrice = (x) => {
    const labor = laborTwin(x, items);
    const cost = (n) => (n == null ? tx("no price") : formatMoney(n, "USD"));
    return x.category === "labor" ? `labor ${cost(itemUnitCost(x))} / ${x.unit || "ea"}` : `${cost(itemUnitCost(x))}${labor ? " " + tx("+ labor {{cost}}", { cost: cost(itemUnitCost(labor)) }) : ""} / ${x.unit || "ea"}`;
  };
  const matchesLabel = tx("Matches {{v1}}", { v1: condition.finish_tag || tx("this condition") });
  const choices = [...matches.map((x) => ({ value: `${LIST_PREFIX}${x.id}`, code: x.code, name: x.name, label: itemLabel(x), price: itemPrice(x), group: matchesLabel })),
    ...rankedAssemblies.map((row) => ({ value: row.id, code: row.code, name: row.name, label: row.name, price: asmPrice(row), group: tx("Company assemblies"),
      note: <>{row.name} · {tradeLabelText(row.trade || (flooringOn ? "flooring" : "")) || tx("no trade")}</> })),
    ...otherItems.map((x) => ({ value: `${LIST_PREFIX}${x.id}`, code: x.code, name: x.name, label: itemLabel(x), price: itemPrice(x), group: tx("Your price list (material + its labor)") }))];
  const typing = query != null && query.trim() !== "";
  const shownOptions = typing ? filterPriceWith(query, choices) : choices;
  const current = choices.find((c) => c.value === selected);
  const targetFor = (value) => (value === selected ? chosen : value.startsWith(LIST_PREFIX)
    ? listAssembly(items.find((x) => `${LIST_PREFIX}${x.id}` === value), items, condition, {}) : (rows || []).find((row) => row.id === value));
  const choose = (value) => {
    if (value !== selected) { setSelected(value); setLaborPick(undefined); setInputs(condition.params || {}); }
    setErr(""); setQuery(null); setOpen(false); setMoved(false);
  };
  function onPriceWithKey(e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault(); e.stopPropagation();
      const n = shownOptions.length;
      if (!open) { setOpen(true); setHi(Math.max(0, shownOptions.findIndex((c) => c.value === selected))); setMoved(true); return; }
      if (n) { setHi((h) => (Math.min(h, n - 1) + (e.key === "ArrowDown" ? 1 : -1) + n) % n); setMoved(true); }
      return;
    }
    if (e.key === "Escape") {
      if (open || query != null) { e.preventDefault(); e.stopPropagation(); setOpen(false); setQuery(null); setMoved(false); }
      return;
    }
    if (e.key !== "Enter" || e.repeat) return;
    e.preventDefault(); e.stopPropagation();
    const typed = typing ? query.trim() : "";
    const row = open && moved ? shownOptions[Math.min(hi, shownOptions.length - 1)] : null;
    setOpen(false); setMoved(false);
    const tag = condition.finish_tag || tx("this condition");
    if (row) { choose(row.value); const target = targetFor(row.value); if (target) apply(target); return; }
    if (typed) {
      if (!book) { setErr(tx("The price list is still loading. Press Enter again in a moment.")); return; }
      const hit = typedPriceWith(typed, choices) || shownOptions[0] || null;
      if (!hit) {
        const other = typedPriceWith(typed, listChoices(items).map((x) => ({ value: x.id, code: x.code, name: x.name, label: itemLabel(x) })));
        const trade = other ? tradeLabelText(itemTradeOf(items.find((x) => x.id === other.value) || {})) : "";
        setErr(other && trade ? tx("{{typed}} is a {{trade}} item in the Library: Price with offers {{tag}} its own trade's items only.", { typed, trade, tag })
          : tx("No Library item or assembly “{{typed}}” to price {{tag}} with. Choose one from the list, or add it in the Library.", { typed, tag }));
        return;
      }
      choose(hit.value);
      const target = targetFor(hit.value);
      if (target) apply(target);
      return;
    }
    if (chosen) { apply(chosen); return; }
    setErr(tx("Choose an assembly or a price-list item for {{tag}}, then press Enter or Apply assembly.", { tag }));
  }
  // no one-click Library price for this line: why, in one line (several could fit, nothing does, another unit)
  const offerWhy = book && rows ? libraryOfferWhy(condition, items, rows) : null;
  // the Library assembly this condition was priced with has been changed since (backend/assembly_uses.py, #73)
  const changed = assemblyChanged(condition, rows || []);
  // the Library empty, or holding nothing for this condition's trade: said apart (retest 15)
  const state = pickerState({ assemblies: rows || [], tradeAssemblies: assemblyRows, items, tradeItems: listItems });
  const noneForTrade = state === "none_for_trade" && !loadErr;
  return <div style={{ marginTop: 10 }}>
    {changed && <div data-assembly-changed="" style={{ display: "flex", alignItems: "center", gap: "var(--sp-2)", flexWrap: "wrap", marginBottom: "var(--sp-2)" }}>
      <span className="ot-badge is-warning no-dot">{tx("Assembly changed")}</span>
      <span className="ot-help" style={{ margin: 0, flex: "1 1 140px", minWidth: 0 }}>{tx("{{name}} was changed in the Library after it was applied here.", { name: changed.name })}</span>
      <button type="button" className="ot-btn ot-btn-sm" onClick={() => apply(changed)}>{tx("Update")}</button>
    </div>}
    {rows === null ? <p role="status" className="ot-help">{tx("Loading company assemblies…")}</p>
      : noneForTrade ? <p className="ot-help" data-none-for-trade="">{offerWhy ? offerWhyText(offerWhy) : tx("No Library item for {{what}}", { what: tradeLabelText(condition.trade) || condition.finish_tag || tx("this condition") })}.{" "}
          <Link to={`/library?tab=cost_items${projectId ? `&project=${encodeURIComponent(projectId)}` : ""}`}>{tx("Add it in the Library")}</Link></p>
      : state === "empty" && !loadErr ? <p className="ot-help"><Tx k={"No assemblies or price list yet. <0>Import your price list or build an assembly in the Library</0>"} c={[<Link to={`/library?tab=assembly${projectId ? `&project=${encodeURIComponent(projectId)}` : ""}`} />]} />.</p>
      : <div className="ot-label cap-combo" data-price-with="">
          <label htmlFor={`${listId}-in`}>{tx("Price with")}</label>
          <input id={`${listId}-in`} ref={inputRef} className="ot-input" aria-label={tx("Company assembly")} role="combobox" aria-autocomplete="list" aria-expanded={open && !!shownOptions.length}
            aria-controls={`${listId}-list`} aria-activedescendant={open && shownOptions.length ? `${listId}-o-${Math.min(hi, shownOptions.length - 1)}` : undefined} autoComplete="off" spellCheck={false}
            placeholder={tx("Choose an assembly or a price-list item…")} value={query ?? (current ? current.label : "")} onKeyDown={onPriceWithKey}
            onChange={(e) => { setQuery(e.target.value); setOpen(true); setHi(0); setMoved(false); setErr(""); }}
            onFocus={(e) => e.target.select()} onClick={() => { setOpen(true); setHi(Math.max(0, shownOptions.findIndex((c) => c.value === selected))); }}
            onBlur={() => setTimeout(() => { setOpen(false); setQuery(null); setMoved(false); }, 150)} />
          {open && <ul id={`${listId}-list`} className="cap-combo-list" role="listbox" aria-label={tx("Price with")}>
            {shownOptions.length === 0 && <li className="cap-combo-none" role="presentation">{tx("No Library item or assembly matches “{{typed}}”.", { typed: (query || "").trim() })}</li>}
            {shownOptions.map((c, i) => {
              const head = !typing && (i === 0 || shownOptions[i - 1].group !== c.group) ? <li key={`g-${c.group}`} className="cap-combo-group" role="presentation">{c.group}</li> : null;
              return [head, <li key={c.value} id={`${listId}-o-${i}`} role="option" aria-selected={i === Math.min(hi, shownOptions.length - 1)} data-value={c.value} data-current={c.value === selected ? "" : undefined}
                onMouseDown={(e) => { e.preventDefault(); choose(c.value); }} onMouseEnter={() => setHi(i)}>
                <span className="cap-combo-name">{c.code && <b>{c.code}</b>}{c.note || c.name}</span>{c.price && <small>{c.price}</small>}</li>];
            })}
          </ul>}
        </div>}
    {!chosen && offerWhy && !noneForTrade && <p className="ot-help" style={{ marginTop: 4 }} data-offer-why={offerWhy.why}>{offerWhyText(offerWhy)}</p>}
    {unitWarning && <p role="alert" className="ot-help" style={{ color: "var(--c-danger)" }}>{unitWarning}</p>}
    {chosen?.fromList && !unitWarning && <p className="ot-help" style={{ marginTop: 4 }}>{listPriceNote(chosen, roll?.unit)}</p>}
    {/* labor items that could go with this material, none its own twin (or several): one click picks it, never attached by itself */}
    {chosen?.fromList && (laborOptions.length > 1 || (laborOptions.length === 1 && !laborTwin(listItem, items))) && <div role="group" aria-label={tx("Labor for this material")} data-labor-choice style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6, alignItems: "center" }}>
      <span className="ot-help" style={{ margin: 0 }}>{laborPick === undefined ? tx("Which labor goes with it?") : tx("Labor:")}</span>
      {laborOptions.slice(0, 6).map((x) => <button key={x.id} type="button" className="ot-btn ot-btn-sm" aria-pressed={laborPick === x.id} onClick={() => setLaborPick(x.id)}>
        {x.name} · {itemUnitCost(x) == null ? tx("no price") : formatMoney(itemUnitCost(x), "USD")}/{x.unit || "ea"}</button>)}
      <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-pressed={laborPick === ""} onClick={() => setLaborPick("")}>{tx("No labor")}</button>
    </div>}
    {loadErr && <p role="alert" style={{ color: "var(--c-danger)", fontSize: "var(--fs-s)" }}>{tx("Assemblies could not be loaded:")}{" "}{loadErr} <button type="button" className="ot-btn ot-btn-sm" onClick={refresh}>{tx("Retry")}</button></p>}
    {Object.entries(chosen?.parameter_definitions || {}).filter(([name]) => !wallInputs.has(name)).map(([name, definition]) => <label key={name} className="ot-label" style={{ display: "block", marginTop: 8 }}>{definition.label}{definition.unit !== "1" ? ` (${definition.unit})` : ""}{definition.required ? " · required" : ""}<input className="ot-input" type="number" min="0" aria-label={tx("Assembly parameter") + " " + name} value={inputs[name] ?? ""} onChange={event => setInputs(previous => ({ ...previous, [name]: event.target.value }))} /></label>)}
    {condition.drywall && <p className="ot-help">{tx("Sides, layers and board size come from the wall inputs below.")}</p>}
    {roll && <div className="ot-help" style={{ marginTop: 8, padding: "var(--sp-2)", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)" }} aria-label={shown?.applied ? tx("What this condition prices at now") : tx("What this assembly prices at")}>
      <strong style={{ color: "var(--ink)" }}>{money(roll.total)} / {roll.unit}{roll.fixed > 0 ? " " + tx("+ {{money}} per condition", { money: money(roll.fixed) }) : ""}</strong> {" "}<Tx k={"= material <0/> + labor <1/> + other"} c={[money(roll.material), money(roll.labor)]} />{" "} {money(roll.other)}
      {roll.needsHeight ? <span style={{ color: "var(--c-warning)" }}>{" "}{tx("· enter this condition's wall height to price its wall surface")}</span>
        : roll.missing > 0 && <span style={{ color: "var(--c-warning)" }}> · {plural(roll.missing, "line")}{" "}{tx("with no cost yet")}</span>}
      <table style={{ width: "100%", marginTop: 6, fontSize: "var(--fs-xs)", borderCollapse: "collapse" }}>
        <thead><tr><th style={{ textAlign: "left" }}>{tx("Line it creates")}</th><th style={NUM}>{tx("Per")}{" "}{roll.unit}</th><th style={NUM}>{tx("Unit cost")}</th><th style={NUM}>$ / {roll.unit}</th></tr></thead>
        <tbody>{roll.rows.map((r, i) => <tr key={i} title={r.source}><td>{r.item} <span style={{ color: "var(--text-faint)" }}>· {r.category}</span></td><td style={NUM}>{fmtQty(r.qty)} {r.unit}</td><td style={NUM}>{r.unitCost == null ? "—" : money(r.unitCost)}</td><td style={NUM}>{r.fixed && r.cost != null ? tx("{{money}} per condition", { money: money(r.cost) }) : money(r.perUnit)}</td></tr>)}</tbody>
      </table>
    </div>}
    {/* one row spanning the column: Apply fills it, the reload sits beside it as a square icon button of the same height */}
    <div style={{ display: "flex", gap: "var(--sp-2)", marginTop: "var(--sp-2)" }}>
      <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!chosen || !!unitWarning} style={{ flex: 1, minWidth: 0, justifyContent: "center" }} onClick={() => apply()}>{tx("Apply assembly")}</button>
      <button type="button" className="ot-btn ot-btn-sm" style={{ width: 30, padding: 0, justifyContent: "center", flexShrink: 0 }} onClick={refresh}
        aria-label={tx("Refresh the assembly list")} title={tx("Reload the company assemblies — picks up one you just added in the Library")}><Icon name="refresh" size={14} /></button>
    </div>
    {condition.trade && Object.entries(condition.params || {}).filter(([name]) => !wallInputs.has(name) && !(name === "height_ft" && heightBoxed)).map(([name, value]) => {
      const write = (next) => { onApply({ params: { ...condition.params, [name]: next }, ...(condition.parameter_metadata?.[name] ? { parameter_metadata: { ...condition.parameter_metadata, [name]: editedParameterMetadata(condition.parameter_metadata[name], value === next) } } : {}) }); setErr(""); };
      // a length in feet shows in the job's unit, rounded, like the rail's boxes (a metric job showed 29.5275590551 ft)
      if (/_ft$/.test(name)) return <label key={condition.id + "-" + name} className="ot-label" style={{ display: "block", marginTop: 8 }}>{name.slice(0, -3).replaceAll("_", " ")} ({lengthUnitWord(units, "ft")})<LengthInput aria-label={tx("Condition parameter") + " " + name} value={value} units={units} wrapperStyle={{ display: "flex", alignItems: "stretch" }}
        onCommit={(next) => { if (next == null) { setErr(tx("Enter a non-negative parameter value.")); return; } write(next); }} /></label>;
      return <label key={condition.id + "-" + name + "-" + value} className="ot-label" style={{ display: "block", marginTop: 8 }}>{name.replaceAll("_", " ")}<input className="ot-input" aria-label={tx("Condition parameter") + " " + name} type="number" min="0" defaultValue={value} onBlur={(e) => { const next = Number(e.target.value); if (!Number.isFinite(next) || next < 0 || e.target.value === "") { setErr(tx("Enter a non-negative parameter value.")); return; } write(next); }} /></label>;
    })}
    {err && err !== unitWarning && <p role="alert" style={{ color: "var(--c-danger)" }}>{err}</p>}
    {/* My conditions (backend/condition_library.py): a condition you set up or priced here is saved for your next
        project on the next save — this is the per-condition opt-out (turning it off removes the one it saved). */}
    {(["typed", "library"].includes(condition.created_via) || condition.assembly_id || (condition.buildup || []).some((r) => r.cost_item_ref)) &&
      <label className="ot-help" style={{ display: "flex", alignItems: "center", gap: "var(--sp-2)", marginTop: "var(--sp-2)", cursor: "pointer" }}>
        <input type="checkbox" checked={!condition.library_opt_out} onChange={(e) => onApply({ library_opt_out: e.target.checked ? undefined : true })} />
        {condition.library_opt_out ? tx("Not saved to my conditions") : tx("Saved to my conditions — one click on your next project")}
      </label>}
  </div>;
}
