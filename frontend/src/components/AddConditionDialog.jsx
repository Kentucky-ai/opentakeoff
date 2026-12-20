// Add a condition — adopt a finish the parser already found, or name a new one.
//
// This replaced `window.prompt("Finish tag for this condition")`, which is where
// duplicate scope items were born: a free-text box with the parsed finish schedule
// sitting invisibly one layer away. The estimator typed `lvt`, the model held
// LVT-1/LVT-2/LVT-3, and Send to Scope had no way to know they were the same
// finish — so it made a fourth. Showing the parsed finishes at the moment of
// naming is the cheapest possible fix: adopt one and the condition carries its
// scope_item_id from birth.
//
// UI rewrite 2026-10-30 (audit #57, #56): one dialog asks for the tag, the measure type (Area / Linear / Count —
// "count" and "each" are one choice now; Volume for another trade) with its unit, and a colour that no other
// condition uses yet. Flooring may be counted (thresholds, transition pieces) when it is created as a count. The
// dialog is modal for assistive tech (aria-modal, focus kept inside, Escape closes, focus returns to the opener).
//
// My conditions (2026-10-31): the dialog opens on "Your <trade> conditions" — the company's saved conditions for the
// trade being added (backend/condition_library.py). One click adds one ready to measure: its measure, look, height or
// depth, pitch and price-list pricing (lib/conditionLibrary.js libraryAddition). "Add all" brings the whole trade in on
// request, never on its own. A condition typed here is saved there for next time unless "Save to my conditions" is off.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { genericConditionSpec } from "../lib/genericConditions.js";
import { normTag } from "../lib/tags.js";
import { parsedFinishes } from "../lib/addConditionScopes.js";
import { MEASURES, measureChoices, measureFromName, measureUnit, nextColor, HIGH_CONTRAST } from "../lib/conditionDefaults.js";
import { entriesForTrade, entryPriceStatus, shownLibraryRows, libraryAddition, PRICE_STATUS_LABEL, pricingLabel, selectedTrades, tradeCounts } from "../lib/conditionLibrary.js";
import { toast } from "../lib/toast.js";
import LengthInput from "./LengthInput.jsx";
import { parseHeight } from "../lib/lengthInput.js";
import { tradeLabelText, tradeOfWord, tradeWord } from "../lib/tradeWords.js";
import { findTrade, useTradeCatalog } from "../lib/tradeCatalog.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
const SHOWN = 8;   // library rows listed before "Show all"

// packageTrades: this project's work-package trades (lib/conditionLibrary.js packageTrade). The trades offered — the
// trade-name suggestions and the "Your other trades" shortcuts — are only the project's and the company's selected
// trades (GET /company/trade-packages company_packages); no fixed list, and nothing of a trade nobody selected.
export default function AddConditionDialog({ conditions = [], scopes = [], scheduleOnly = [], taken = new Set(), linked = new Set(), defaultTrade = 'general', workPackageId = '', allowFlooring = false, units = "imperial", packageTrades = [], packageOf = null, onCreate, onClose }) {
  // Flooring is offered only when THIS project has a Flooring work package (the canvas passes suiteOn(capabilities,
  // "flooring")), never from the company switch alone. Without it the finish-schedule / flooring-tag path does not
  // exist, so the typed trade condition is the only kind on offer (no Flooring choice, no schedule lists).
  const flooringOn = allowFlooring === true;
  // opens on the active package's kind: a General (or other trade) package starts on its own trade, Flooring on finishes
  const [pickedMode, setMode] = useState(defaultTrade === "flooring" ? "flooring" : "generic");
  const mode = flooringOn ? pickedMode : "generic";
  // the field shows the trade's words ("Doors & windows"); the condition stores its id ("doors_windows", lib/tradeWords.js)
  const [tradeText, setTradeText] = useState(() => tradeWord(defaultTrade === 'flooring' ? 'general' : defaultTrade));
  const trade = tradeOfWord(tradeText);
  const setTrade = (t) => setTradeText(tradeWord(t));
  const [measureKind, setMeasure] = useState("area");
  // a new condition starts on its trade's own measure (plumbing and electrical count, casework runs linear, concrete is
  // volume), until the person picks one: a plumber's first condition is never an area by accident
  const catalog = useTradeCatalog(api.trades);
  const measureTouched = useRef(false);
  const setMeasureKind = (m) => { measureTouched.current = true; setMeasure(m); };
  const tradeMeasure = mode === "flooring" ? "area" : (() => { const t = findTrade(catalog.trades, trade); return t?.draw || t?.measure; })();   // drywall: drawn as wall runs
  const [color, setColor] = useState(() => nextColor(conditions));
  const [paramsText, setParamsText] = useState("");
  const [height, setHeight] = useState('');
  const [heightErr, setHeightErr] = useState('');   // the height box's reason while it holds text it cannot use (W4)
  const [depth, setDepth] = useState('');
  const [err, setErr] = useState("");
  const [free, setFree] = useState("");
  // ...and a name that says what it is ("Remove doors" → Count, "Wall base" → Linear) leads the trade's measure, still
  // only until the person picks one themselves (lib/conditionDefaults.js measureFromName)
  const suggestedMeasure = measureFromName(free) || tradeMeasure || "area";   // General is not in the catalog: area
  useEffect(() => { if (!measureTouched.current && suggestedMeasure) setMeasure(suggestedMeasure); }, [suggestedMeasure]);
  const [q, setQ] = useState("");
  const [showSched, setShowSched] = useState(false);
  const inputRef = useRef(null), dialogRef = useRef(null);
  const choices = measureChoices(mode === "flooring" ? "flooring" : trade);
  // the package the new condition is filed in: its type's trade (lib/projectPackages.js newConditionPackageId), not the
  // trade on screen; a Flooring tag is taken, adoptable or new against the Flooring package (trades tester 2026-12-16)
  const targetPackageId = packageOf ? packageOf(mode === "flooring" ? "" : trade) : workPackageId;
  const measure = choices.includes(measureKind) ? measureKind : "area";
  // the height box leaves with the measure that asks for it (a count, a volume): its unusable text goes with it
  const heightShown = mode === "generic" && ['area', 'linear'].includes(measure);
  useEffect(() => { if (!heightShown) setHeightErr(''); }, [heightShown]);

  // ── your conditions ──
  const [library, setLibrary] = useState(null);           // { conditions, can_save } once loaded
  const [libErr, setLibErr] = useState("");
  const [showAllLib, setShowAllLib] = useState(false);
  const [saveToLibrary, setSaveToLibrary] = useState(true);
  const pricing = useRef(null);                          // the cost library + assemblies the one-click add prices from
  useEffect(() => {
    let live = true;
    api.libraryConditions().then((v) => { if (live) setLibrary(v); }).catch((e) => { if (live) { setLibrary({ conditions: [] }); setLibErr(e.message); } });
    pricing.current = Promise.all([api.costbook().catch(() => null), api.libraryTemplates("assembly").then((v) => v.templates || []).catch(() => [])]);
    api.tradePackages().then((v) => { if (live) setCompanyTrades((v.company_packages || []).map((p) => p.trade)); }).catch(() => {});
    return () => { live = false; };
  }, []);
  const [companyTrades, setCompanyTrades] = useState([]);
  const allowed = useMemo(() => selectedTrades(packageTrades, companyTrades, flooringOn), [packageTrades, companyTrades, flooringOn]);
  const libTrade = mode === "flooring" ? "flooring" : trade.trim().toLowerCase();
  // "doors_windows" reads "Doors & windows", in the app's language ("Puertas y ventanas"); a typed trade stays as typed
  const tradeLabel = tradeLabelText(library?.trade_labels?.[libTrade] || tradeWord(libTrade));
  const libRows = useMemo(() => entriesForTrade(library?.conditions, libTrade, conditions), [library, libTrade, conditions]);
  const libFresh = libRows.filter((e) => !e.onJob && !e.tagTakenBy);
  // shortcuts to your conditions in the other trades this project or company selected — never a trade nobody chose
  const otherTrades = useMemo(() => tradeCounts(library?.conditions, packageTrades).filter((t) => t.trade !== libTrade && allowed.includes(t.trade)),
    [library, packageTrades, libTrade, allowed]);
  const tradeList = allowed.filter((t) => t !== "flooring");
  const pickTrade = (t) => {
    if (t === "flooring") { setMode("flooring"); } else { setMode("generic"); setTrade(t); }
    setShowAllLib(false); setErr("");
  };
  async function addFromLibrary(entries) {
    try {
      const [book, assemblies] = await pricing.current;
      const made = [];
      for (const entry of entries) {
        const add = libraryAddition(entry, { book, assemblies, conditions: [...conditions, ...made] });
        // filed by its trade at the mint (lib/projectPackages.js newConditionPackageId), never the trade on screen
        onCreate(add.tag, null, add.generic, add.meta);
        made.push({ color: add.meta.color, measure_kind: add.meta.measure });
        if (add.warning) toast.warn(add.warning, { key: `lib-warn-${entry.id}` });
      }
      const priced = entries.filter((e) => entryPriceStatus(e, book) === "priced").length;
      const waiting = entries.filter((e) => ["needs", "sample", "missing"].includes(entryPriceStatus(e, book))).length;
      toast.success(entries.length === 1
        ? tx("{{tag}} added from your conditions{{v1}}.", { tag: entries[0].tag, v1: priced ? " " + tx("— priced with {{pricingLabel}}", { pricingLabel: pricingLabel(entries[0], book) }) : waiting ? ` — ${PRICE_STATUS_LABEL[entryPriceStatus(entries[0], book)]}` : "" })
        : tx("Added {{length}} of your {{tradeLabel}} conditions{{v1}}.", { length: entries.length, tradeLabel, v1: priced ? " " + tx("({{priced}} priced{{v1}})", { priced, v1: waiting ? tx(", {{waiting}} need{{v1}} a price", { waiting, v1: waiting === 1 ? "s" : "" }) : "" }) : waiting ? " " + tx("({{waiting}} need{{v1}} a price)", { waiting, v1: waiting === 1 ? "s" : "" }) : "" }), { key: "lib-add" });
    } catch (e) { setErr(e.message); }
  }

  // focus in on open, back to the opener on close
  useEffect(() => {
    const opener = document.activeElement;
    inputRef.current?.focus();
    return () => { if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus({ preventScroll: true }); };
  }, []);
  // Escape and the Tab trap live on the dialog itself — a window-capture Escape used to swallow the key for every
  // field inside it (a native select's own Escape included).
  const onKeyDown = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); onClose(); return; }
    if (e.key !== "Tab") return;
    const nodes = [...(dialogRef.current?.querySelectorAll(FOCUSABLE) || [])].filter((n) => n.offsetParent !== null);
    if (!nodes.length) return;
    const first = nodes[0], last = nodes[nodes.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };

  // Adoptable = a parsed finish that isn't already drawn as a condition, by tag
  // identity OR by an existing link (a condition labeled anything can already own
  // a scope item — offering it again would be offering a duplicate).
  // the finishes waiting, apart from the filter: an empty list is "all adopted" only when none is (W14)
  const finishes = useMemo(() => parsedFinishes(scopes, { taken, linked, packageId: targetPackageId, q }), [scopes, taken, linked, q, targetPackageId]);
  const available = finishes.available;

  const freeTag = free.trim();
  // A free-typed tag that matches a parsed finish isn't new — say so, and adopt it.
  const freeMatch = mode === "flooring" && freeTag ? scopes.find((s) => !s.trade &&
    (!s.work_package_id || s.work_package_id === targetPackageId) && normTag(s.finish_tag) === normTag(freeTag)) : null;
  const freeTaken = freeTag && conditions.some(c => (c.work_package_id || '') === targetPackageId &&
    (mode === 'flooring' ? !c.trade : c.trade === trade.trim().toLowerCase()) && normTag(c.finish_tag) === normTag(freeTag));

  const meta = (via) => ({ via, measure, color });
  const submitFree = () => {
    if (!freeTag || freeTaken || heightErr) return;
    try {
      const standard = [['area', 'linear'].includes(measure) && height !== '' ? `height_ft = ${height}` : '',
        measure === 'volume' && depth !== '' ? `depth_ft = ${depth}` : ''].filter(Boolean).join('\n');
      const parameter_metadata = {};
      if (['area', 'linear'].includes(measure) && height !== '') parameter_metadata.height_ft = { dimension: 'length', unit: 'ft', origin: 'user' };
      if (measure === 'volume' && depth !== '') parameter_metadata.depth_ft = { dimension: 'length', unit: 'ft', origin: 'user' };
      const typed = !freeMatch;
      // a typed condition goes into your conditions on the next save (condition_library.remember_from_save) unless
      // the estimator turned that off here; the job's condition carries the choice, so it can be changed later
      const keep = library?.can_save && saveToLibrary;
      onCreate(freeMatch ? freeMatch.finish_tag : freeTag, freeMatch || null,
        mode === "generic" ? { ...genericConditionSpec(trade, measure, [standard, paramsText].filter(Boolean).join('\n')), parameter_metadata } : { suite_id: 'flooring' },
        { ...meta(typed ? "typed" : "plans"), ...(typed && library?.can_save && !saveToLibrary ? { patch: { library_opt_out: true } } : {}) });
      if (typed && keep) toast.info(tx("{{freeTag}} is saved to your conditions — on your next project it's one click under “Your {{tradeLabel}} conditions”.", { freeTag, tradeLabel }), { key: "lib-saved" });
    } catch (e) { setErr(e.message); }
  };

  return (
    <div onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
      className="ot-overlay" style={{ zIndex: 60 }}>
      <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="add-cond-title" className="ot-dialog cv-add-dialog" onKeyDown={onKeyDown}>
        <div className="cv-add-head">
          <strong id="add-cond-title">{tx("Add a condition")}</strong>
          <button type="button" onClick={onClose} aria-label={tx("Close")} className="ot-icon-btn cv-add-close">×</button>
        </div>

        <div className="cv-add-fields">
          {flooringOn && <label className="ot-label">{tx("Condition type")}
            <select className="ot-input" value={mode} onChange={(e) => { setMode(e.target.value); setErr(""); }}>
              <option value="flooring">{tx("Flooring")}</option><option value="generic">{tx("Another trade…")}</option>
            </select></label>}
          {mode === "generic" && <label className="ot-label">{tx("Trade name")}
            <input className="ot-input" list="cv-trade-list" value={tradeText} onChange={(e) => setTradeText(e.target.value)} placeholder={tx("e.g. paint")} maxLength={80} />
            <datalist id="cv-trade-list">{tradeList.map((t) => <option key={t} value={tradeWord(t)} />)}</datalist></label>}
          {library && (libRows.length > 0 || otherTrades.length > 0) && <LibrarySection units={units} trade={libTrade} tradeWord={tradeLabel} rows={libRows} fresh={libFresh} others={otherTrades}
            showAll={showAllLib} onShowAll={() => setShowAllLib(true)} onAdd={(e) => addFromLibrary([e])} onAddAll={() => addFromLibrary(libFresh)} onPickTrade={pickTrade} />}
          {libErr && <span className="cv-add-hint">{tx("Your saved conditions could not load (")}{libErr}).</span>}
          {libRows.length > 0 && <span className="cv-dlg-label cv-lib-or"><Tx k={"Or set up a new <0/> condition"} c={[tradeLabel]} /></span>}
          <div className="cv-add-measure">
            <span className="cv-dlg-label" id="add-cond-measure">{tx("Measure")}</span>
            <div role="radiogroup" aria-labelledby="add-cond-measure" className="ot-seg cv-add-seg">
              {choices.map((m) => (
                <button key={m} type="button" role="radio" aria-checked={measure === m} onClick={() => setMeasureKind(m)}
                  title={`${measureWord(m)} — ${measureUnit(m, units)}${MEASURES[m].note ? ` (${tx("area × depth")})` : ""}`}>
                  {measureWord(m)} <span className="cv-add-unit">{measureUnit(m, units)}</span>
                </button>
              ))}
            </div>
          </div>
          {mode === "flooring" && measure === "count" && <span className="cv-add-hint">{tx("Counts suit thresholds, transition pieces and stair nosings. Floor finishes measured in area stay area-only.")}</span>}
          {mode === "generic" && ['area', 'linear'].includes(measure) && <label className="ot-label">{units === "metric" ? tx("Height (m)") : tx("Height (ft)")} <span className="ot-opt">{tx("optional")}</span><LengthInput parse={parseHeight} keepInvalid onError={setHeightErr} wrapperStyle={{ display: "flex", alignItems: "stretch" }} style={{ width: "100%" }} value={height === "" ? null : Number(height)} units={units} onCommit={(v) => setHeight(v == null ? "" : String(v))} /></label>}
          {mode === "generic" && measure === 'volume' && <label className="ot-label">{units === "metric" ? tx("Depth (m)") : tx("Depth (ft)")}<LengthInput wrapperStyle={{ display: "flex", alignItems: "stretch" }} style={{ width: "100%" }} value={depth === "" ? null : Number(depth)} units={units} onCommit={(v) => setDepth(v == null ? "" : String(v))} /></label>}
          {mode === "generic" && <details><summary>{tx("Additional assembly parameters")}</summary><label className="ot-label">{tx("Custom parameters")}<textarea className="ot-input" value={paramsText} onChange={(e) => setParamsText(e.target.value)} placeholder={tx("pitch_rise = 6")} rows={3} /></label></details>}
          <div className="cv-add-measure">
            <span className="cv-dlg-label" id="add-cond-color">{tx("Color")}</span>
            <div role="radiogroup" aria-labelledby="add-cond-color" className="cv-add-swatches">
              {HIGH_CONTRAST.map((c, i) => {
                const used = conditions.some((x) => String(x.color || "").toLowerCase() === c);
                return <button key={c} type="button" role="radio" aria-checked={color === c} aria-label={tx("Color {{v1}}{{v2}}", { v1: i + 1, v2: used ? " " + tx("(already used)") : "" })}
                  onClick={() => setColor(c)} className="cv-add-swatch" data-used={used || undefined} style={{ "--swatch": c }} />;
              })}
            </div>
          </div>
          {mode === "generic" && measureKind === "volume" && <span className="cv-add-hint">{units === "metric" ? tx("Volume = measured area × depth (feet), shown in m³") : tx("Volume = measured area × depth ÷ 27")}{tx("; a missing depth stays unresolved. Apply your company assembly after creating.")}</span>}
        </div>

        {mode === "flooring" && scopes.length > 0 && (
          <div className="cv-add-section">
            <div className="cv-add-section-head">
              <span className="cv-dlg-label">{tx("From the plans")}</span>
              {(finishes.waiting > 6 || q) && (
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tx("Filter…")} aria-label={tx("Filter the parsed finishes")} className="ot-input cv-add-filter" />
              )}
            </div>
            {/* Capped, not free-flexing: an uncapped list sized to its content pushed the
                sections BELOW it out of the dialog's 80vh — on a short window the schedule
                section and the name-a-finish box were unreachable. */}
            <div className="cv-add-list">
              {available.length === 0 ? (
                <div className="cv-add-empty">
                  {/* Never claim the schedule is fully covered while rows below are still
                      unclaimed — this line read "Every parsed finish is already a condition"
                      unconditionally, which is what stopped the search for PTW1/PTW2. */}
                  {!scopes.length ? tx("Nothing parsed yet.")
                    : finishes.filtered ? tx("No parsed finish matches the filter.")
                    : finishes.elsewhere === 1 ? tx("One parsed finish is not a condition yet: it is filed under another package.")
                    : finishes.elsewhere > 1 ? tx("{{count}} parsed finishes are not conditions yet: they are filed under another package.", { count: finishes.elsewhere })
                    : scheduleOnly.length ? tx("Every finish in the parsed scope is already a condition — but the schedule holds more, below.")
                    : tx("Every parsed finish is already a condition.")}
                </div>
              ) : available.map((s) => (
                <button key={s.id} type="button" className="cv-add-row" onClick={() => onCreate(s.finish_tag, s, { suite_id: 'flooring' }, meta("plans"))}
                  title={tx("Adopt {{finish_tag}} — the condition takes this finish's tag, type and its place in the scope, so Send to Scope never creates a duplicate for it", { finish_tag: s.finish_tag })}>
                  <b>{s.finish_tag}</b>
                  <span className="cv-add-row-sub">{(s.flooring_type || "").replace(/_/g, " ")}</span>
                  {s.measure?.area_sf ? <span className="cv-add-row-qty">{Math.round(s.measure.area_sf).toLocaleString(appLocale())} SF</span> : null}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* On the schedule, in no scope item. The parsed scope above is what the extraction
            enumerated; this is what the finish SCHEDULE named and nothing covered. Other
            trades (paint / ceiling / casework) never reach this list — crossref grades
            them `other_trade` and the canvas filter drops them; reclaiming one is the
            Finish Schedule panel's "↺ this is ours". Adopting mints on the tag alone;
            Send to Scope creates the scope item. Collapsed so the common case stays one
            short list. */}
        {mode === "flooring" && scheduleOnly.length > 0 && (
          <div className="cv-add-section">
            <button type="button" onClick={() => setShowSched((v) => !v)} aria-expanded={showSched} className="cv-add-disclosure"
              title={tx("Finishes the schedule names that no scope item covers — nothing can measure these until one is a condition")}>
              <span className="cv-dlg-label">{tx("On the schedule, not in scope")}</span>
              <span className="ot-badge is-warning no-dot" style={{ padding: "1px 7px", fontSize: "var(--fs-xs)", flexShrink: 0 }}>{scheduleOnly.length}</span>
              <span style={{ flex: 1 }} />
              <span aria-hidden className="cv-add-row-sub">{showSched ? "▾" : "▸"}</span>
            </button>
            {showSched && (
              <div className="cv-add-list">
                <div className="cv-add-empty">{tx("Nothing measures these yet — flooring-trade rows only; other trades are already deducted as by-others.")}</div>
                {scheduleOnly.map((s) => (
                  // si stays NULL on purpose: there is no scope item to link, and a made-up
                  // scope_item_id would be a stale link the commit has to fall back out of.
                  <button key={s.id} type="button" className="cv-add-row" onClick={() => onCreate(s.finish_tag, null, { suite_id: 'flooring' }, meta("schedule"))}
                    title={tx("Adopt {{finish_tag}}{{v1}}{{v2}} · Send to Scope will create its scope item", { finish_tag: s.finish_tag, v1: s.description ? ` — ${s.description}` : "", v2: s.location ? ` (${s.location})` : "" })}>
                    <b>{s.finish_tag}</b>
                    <span className="cv-add-row-sub">{s.description}</span>
                    {s.room_count ? <span className="cv-add-row-qty">{s.room_count}{" "}{tx("room")}{s.room_count === 1 ? "" : "s"}</span> : null}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        <div className="cv-add-foot">
          <label className="cv-dlg-label" htmlFor="add-cond-tag">{tx("New condition tag")}</label>
          {mode === "flooring" && scopes.length > 0 && <span className="cv-add-hint">{tx("Or adopt a finish from the plans above — it keeps its place in the scope.")}</span>}
          <div style={{ display: "flex", gap: "var(--sp-2)" }}>
            <input id="add-cond-tag" ref={inputRef} value={free} maxLength={60} onChange={(e) => setFree(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submitFree(); } }}
              placeholder={mode === "generic" ? tx("e.g. P-1") : tx("e.g. LVT-1")} className="ot-input" style={{ flex: 1, minWidth: 0 }} />
            <button type="button" className="ot-btn ot-btn-primary" onClick={submitFree} disabled={!freeTag || !!freeTaken || !!heightErr}>{tx("Create")}</button>
          </div>
          {library?.can_save && !freeMatch && <label className="cv-add-hint cv-lib-keep">
            <input type="checkbox" checked={saveToLibrary} onChange={(e) => setSaveToLibrary(e.target.checked)} />
            {tx("Save to my conditions, so the next project adds it in one click")}
          </label>}
          {err && <span role="alert" style={{ color: "var(--c-danger)" }}>{err}</span>}
          {freeTaken ? (
            <span role="status" style={{ fontSize: "var(--fs-xs)", color: "var(--c-danger)" }}>{tx("Already a condition — pick it in the rail instead.")}</span>
          ) : freeMatch ? (
            <span role="status" style={{ fontSize: "var(--fs-xs)", color: "var(--cobalt)" }}>
              <Tx k={"Same finish as <0/> in the plans — it'll be created as that, and linked."} c={[<b>{freeMatch.finish_tag}</b>]} />
            </span>
          ) : null}
        </div>
      </div>
    </div>
  );
}

// A measure's name in the app's language (lib/conditionDefaults.js MEASURES stays English: the MCP engines read it)
const MEASURE_WORDS = { area: tx("Area"), linear: tx("Linear"), count: tx("Count"), volume: tx("Volume") };
const measureWord = (m) => MEASURE_WORDS[m === "each" ? "count" : m] || MEASURE_WORDS.area;

// A trade chip's words: the catalog label as written ("Doors & windows", not CSS-capitalized "Doors & Windows"); a typed
// trade gets a capital first letter only.
const chipWord = (t) => { const w = tradeLabelText(tradeWord(t)); return w.charAt(0).toUpperCase() + w.slice(1); };

// "Your <trade> conditions": one row per saved condition (one click adds it), "Add all" for a fresh job, and the
// other trades you have conditions in.
function LibrarySection({ units = "imperial", trade, tradeWord: tradeWordShown = trade, rows, fresh, others, showAll, onShowAll, onAdd, onAddAll, onPickTrade }) {
  const shown = shownLibraryRows(rows, { showAll, limit: SHOWN });
  return <div className="cv-lib" role="group" aria-labelledby="cv-lib-title">
    <div className="cv-lib-head">
      <span className="cv-dlg-label" id="cv-lib-title"><Tx k={"Your <0/> conditions"} c={[tradeWordShown]} /></span>
      {fresh.length > 1 && <button type="button" className="ot-btn ot-btn-sm" onClick={onAddAll}
        title={tx("Adds each of your {{tradeWordShown}} conditions not on this job yet, ready to measure and priced", { tradeWordShown })}>{tx("Add all")}{" "}{fresh.length}</button>}
    </div>
    {rows.length === 0 ? <div className="cv-add-empty"><Tx k={"None saved for <0/> yet — the one you create below is saved for next time."} c={[tradeWordShown]} /></div>
      : <div className="cv-add-list cv-lib-list">
        {shown.map((e) => {
          const unit = measureUnit(e.measure_kind, units);
          const status = entryPriceStatus(e);   // from the item's real price, never from the pricing kind alone
          const priced = status === "priced";
          const blocked = e.onJob || !!e.tagTakenBy;
          return <button key={e.id} type="button" className="cv-add-row cv-lib-row" disabled={blocked} onClick={() => onAdd(e)}
            title={e.onJob ? tx("{{tag}} is already on this job", { tag: e.tag })
              : e.tagTakenBy ? tx("This job already has a {{tagTakenBy}} condition tagged {{tag}} — the estimate groups by tag, so rename one before adding this", { tagTakenBy: e.tagTakenBy, tag: e.tag })
              : tx("Add {{tag}}: {{v1}} ({{unit}}), {{pricingLabel}}", { tag: e.tag, v1: measureWord(e.measure_kind), unit, pricingLabel: pricingLabel(e) })}>
            <span className="cv-lib-swatch" style={{ "--swatch": e.look?.color || "var(--ink-faint)" }} aria-hidden />
            <b>{e.tag}</b>
            <span className="cv-add-row-sub">{e.name && e.name !== e.tag ? e.name.replace(new RegExp(`^${e.tag.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*`), "") : ""}</span>
            <span className="cv-add-unit">{unit}</span>
            <span className={`cv-lib-price${priced && !blocked ? " is-priced" : ""}`} data-status={status}
              style={!blocked && (status === "needs" || status === "sample" || status === "missing") ? { color: "var(--c-warning)" } : undefined}>
              {e.onJob ? tx("on this job") : e.tagTakenBy ? tx("tag used ({{tagTakenBy}})", { tagTakenBy: e.tagTakenBy }) : PRICE_STATUS_LABEL[status]}</span>
          </button>;
        })}
        {rows.length > shown.length && <button type="button" className="ot-btn ot-btn-sm cv-lib-more" onClick={onShowAll}>{tx("Show all")}{" "}{rows.length}</button>}
      </div>}
    {others.length > 0 && <div className="cv-lib-others">
      <span className="cv-add-hint">{tx("Your other trades:")}</span>
      {others.map((t) => <button key={t.trade} type="button" className="ot-chip cv-lib-chip" onClick={() => onPickTrade(t.trade)}>{chipWord(t.trade)} · {t.count}</button>)}
    </div>}
  </div>;
}
