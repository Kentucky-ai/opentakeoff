// G-005 Conditions: "Make conditions from your items" (the condition library, backend/condition_library.py), grouped by
// trade, one click. One condition per material item (its labor twin rides with it), measured by the item's unit and
// priced from it. They go into the company's conditions — every project's Add condition lists them under their trade —
// never into a project. An item's trade comes from its cost code (or its division), a sample kit's code, the words of
// its name, its code prefix (E-, R-, P- …) or the company's only trade (lib/setupModel.js guessTrades); otherwise the
// group asks. "Filed under" lists the company's trades first; any other trade is one step away behind "Other trades…".
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { madeMessage } from "../../components/MakeConditionsDialog.jsx";
import { MEASURES, measureUnit } from "../../lib/conditionDefaults.js";
import { useTradeCatalog } from "../../lib/tradeCatalog.js";
import { guessTrades, savedCondition, splitSaved } from "../../lib/setupModel.js";
import { isLumpSum, measureWords } from "../../lib/conditionLibrary.js";
import { plural } from "../../lib/vocabulary.js";
import { StatusMark } from "../../components/set/index.js";
import { toast } from "../../lib/toast.js";
import { PlanDrawing, SetupSheet, SheetFoot, SheetSkeleton } from "./parts.jsx";
import { lastImport, refreshSetup } from "./setupStore.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const KINDS = ["area", "linear", "count", "volume"];
const OTHER = "__other";
// what the item prices with, in words; a placeholder imported as needs price says so (never "priced", e2e P0-6)
const PRICED = { needs: "Needs price", sample: "Sample price", missing: "Item missing" };

export default function ConditionsSheet({ flow }) {
  const v = flow.view;
  const s = flow.settings;
  const catalog = useTradeCatalog(api.trades);
  const [rows, setRows] = useState(null);
  const [err, setErr] = useState("");
  const [off, setOff] = useState(() => new Set());          // item ids unticked
  const [groupTrade, setGroupTrade] = useState({});          // "?" group → chosen trade
  const [wide, setWide] = useState({});                      // groups whose "Filed under" lists every trade
  const [measure, setMeasure] = useState({});
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState(null);                    // after Make: what was made, shown before moving on
  const company = (s?.trades_in_scope || []).filter(Boolean);
  const kitCodes = v?.kit_codes || {};
  const [conds, setConds] = useState([]);                    // the company's saved conditions (what "Saved" is read from)
  useEffect(() => {
    let live = true;
    const all = () => api.libraryConditionsFromItemsPreview({});
    const since = lastImport();
    Promise.all([
      since ? api.libraryConditionsFromItemsPreview({ preview_id: since }).catch(all) : all(),
      api.libraryConditions().then((r) => r?.conditions || []).catch(() => []),
    ]).then(([r, saved]) => {
      if (!live) return;
      const list = r.suggestions || [];
      setConds(saved); setRows(list);
      // an item already in the company's conditions (under its own trade or any of the company's) starts unticked: it
      // shows Saved in its trade's group and is updated only when ticked
      const trades = [...new Set([...(s?.trades_in_scope || []), ""])];
      // conditions built from assemblies already measure the work (a wall, a ceiling): a single item's own condition
      // (a box of screws counted EA) is then something to add on purpose, so none starts ticked
      const fromAssemblies = saved.some((c) => c?.source === "assembly");
      setOff(new Set(list.filter((x) => fromAssemblies || x.needs_measure || isLumpSum(x.unit) || x.existing_id || [x.trade, ...trades].some((t) => savedCondition(x, t, saved)))
        .map((x) => x.item_id)));
    }).catch((e) => { if (live) { setRows([]); setErr(e.message); } });
    return () => { live = false; };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const guessed = useMemo(() => guessTrades(rows || [], { company, catalog: catalog.trades, kitCodes }),
    [rows, kitCodes, company.join("|"), catalog.trades]);   // eslint-disable-line react-hooks/exhaustive-deps
  // ONE group per trade: an item filed by its cost code, one matched by its name and one already saved are the same
  // trade's group (guessTrades names every trade by its catalog id), and a group whose trade the admin changes joins
  // the group already filed there instead of showing a second "Roofing". The group says how its items were matched.
  const keyOf = (x) => (guessed[x.item_id] || {}).trade || "?";
  const tradeLabel = (t) => catalog.trades.find((x) => x.id === t)?.label || (t ? t.replace(/\b\w/g, (c) => c.toUpperCase()) : "");
  const filed = (key) => (key in groupTrade ? groupTrade[key] : key === "?" ? "" : key);   // a guessed key's trade, as the admin left it
  // the company's trades first (in its order), then other trades, "not known" last
  const rank = (t) => { const i = company.indexOf(t); return t === "?" ? 9999 : i < 0 ? 999 : i; };
  const groups = useMemo(() => {
    const by = new Map();   // filed trade → { keys: guessed keys filed there, list }
    for (const x of rows || []) {
      const k = keyOf(x), t = filed(k) || "?";
      if (!by.has(t)) by.set(t, { keys: new Set(), list: [] });
      by.get(t).keys.add(k); by.get(t).list.push(x);
    }
    return [...by.entries()].map(([t, g]) => [t, g.list, [...g.keys]]).sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b));
  }, [rows, guessed, groupTrade]);   // eslint-disable-line react-hooks/exhaustive-deps
  const savedOf = (x) => savedCondition(x, filed(keyOf(x)), conds);
  // a group's name is the trade it is filed under NOW (a group's key is that trade): choosing a trade renames "Trade not
  // known" at once — or folds it into that trade's group when there already is one
  const label = (t) => (t === "?" ? "" : tradeLabel(t)) || tx("Trade not known");
  const groupFiled = (t) => (t === "?" ? "" : t);
  const how = (list) => {
    const h = new Set(list.map((x) => guessed[x.item_id]?.how));
    return h.has("only") ? tx("Filed under your only trade. Change it if these belong to another.")
      : h.has("name") && h.has("prefix") ? tx("Matched by the item names and code prefixes. Change it if it is wrong.")
      : h.has("name") ? tx("Matched by the item names. Change it if it is wrong.")
      : h.has("prefix") ? tx("Matched by the code prefix. Change it if it is wrong.") : "";
  };
  const picks = (rows || []).filter((x) => !off.has(x.item_id)).map((x) => {
    const t = filed(keyOf(x));
    return { item_id: x.item_id, trade: t, measure_kind: measure[x.item_id] || x.measure_kind };
  });
  const missing = picks.filter((p) => !p.trade).length;
  const updates = (rows || []).filter((x) => !off.has(x.item_id) && savedOf(x)).length;
  const fresh = picks.length - updates;
  const makeLabel = !picks.length ? tx("Continue")
    : !updates ? tx("Make {{plural}}", { plural: plural(fresh, "condition") })
    : !fresh ? tx("Update {{plural}}", { plural: plural(updates, "condition") })
    : tx("Make {{fresh}}, update {{updates}}", { fresh, updates });

  const toggle = (ids, on) => setOff((prev) => { const n = new Set(prev); for (const id of ids) on ? n.delete(id) : n.add(id); return n; });

  async function make() {
    if (!picks.length) { await flow.done("conditions"); return; }
    if (missing) { toast(tx("Choose a trade for the {{missing}} item{{v1}} under \"Trade not known\".", { missing, v1: missing === 1 ? "" : "s" }), { tone: "warn" }); return; }
    setBusy(true);
    try {
      const r = await api.libraryConditionsFromItems({ items: picks, preview_id: lastImport() || "" });
      if (r.errors?.length || flow.mode !== "setup") toast(madeMessage(r), { tone: r.errors?.length ? "warn" : "positive", key: "setup-save" });
      await refreshSetup();
      // the first run says what was made, and where it shows up, before it moves on (e2e: "Make 10 conditions" jumped
      // to Labor with no word); Settings › Company stays on the sheet with the toast
      if (flow.mode === "setup") {
        const per = {};
        for (const pk of picks) per[pk.trade] = (per[pk.trade] || 0) + 1;
        setMade({ ...r, trades: Object.entries(per).sort(([a], [b]) => rank(a) - rank(b)).map(([t, n]) => [tradeLabel(t), n]) });
      }
    } catch (e) { toast(e.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }

  const counts = v?.counts || {};
  // the sheet is one wide table (e2e: a preview card squeezed the item names onto two lines); what will be made, per
  // trade as filed, is said once in the footer beside the one action
  const byFiled = groups.map(([t, list]) => [label(t), list.filter((x) => !off.has(x.item_id) && !savedOf(x)).length]).filter(([, n]) => n);
  const summary = picks.length ? [byFiled.map(([name, n]) => `${name} ${n}`).join(" · "), updates ? `${updates} to update` : "",
    counts.conditions ? `you have ${plural(counts.conditions, "condition")}` : ""].filter(Boolean).join(" · ") : "";
  const empty = rows && !rows.length;
  if (made) {
    const total = (made.created || 0) + (made.updated || 0);
    return (
      <SetupSheet flow={flow} id="conditions" full
        foot={<SheetFoot flow={flow} id="conditions" canSkip={false} onSave={() => flow.done("conditions")} label={tx("Continue to Labor")}
          hint={tx("Saved to your condition library")} />}>
        <div className="setup-made set-grid" role="status">
          <span className="set-stamp" data-tone="accent"><span className="set-stamp-word">{tx("Made")}</span></span>
          <p className="setup-made-title">{[made.created && plural(made.created, "condition") + " made", made.updated && `${made.updated} updated`].filter(Boolean).join(", ")
            || tx("Your conditions are up to date")}{" "}{tx("— on every project's Add condition")}</p>
          {total > 0 && made.trades.length > 0 && <ul className="setup-mini-list">{made.trades.map(([name, n]) => (
            <li key={name}><span>{name}</span><span className="setup-num-text">{n}</span></li>))}</ul>}
          {made.errors?.length > 0 && <p className="setup-error" role="alert">{plural(made.errors.length, "item")}{" "}{tx("skipped:")}{" "}{made.errors[0].message}</p>}
          <p className="setup-help"><Tx k={"On a project, press Add condition: each one is listed under its trade, priced from its item. <0>See them in Library</0>"} c={[<Link to="/library?tab=conditions" className="ot-link" />]} /></p>
        </div>
      </SetupSheet>
    );
  }
  return (
    <SetupSheet flow={flow} id="conditions" full
      foot={<SheetFoot flow={flow} id="conditions" onSave={empty && flow.mode !== "setup" ? undefined : make} busy={busy || rows === null} dirty={picks.length > 0}
        label={empty ? tx("Continue") : makeLabel}
        hint={missing ? tx("Choose a trade for {{missing}}", { missing }) : summary} />}>
      {rows === null ? <SheetSkeleton rows={5} /> : empty ? (
        <div className="setup-empty set-grid">
          <PlanDrawing />
          <p><b>{tx("No items to make conditions from yet.")}</b></p>
          <p>{err || (v?.demo_samples ? tx("Conditions are made from your priced items. Import your price list or add sample prices first.")
            : tx("Conditions are made from your priced items. Import your price list first."))}</p>
          <div className="setup-callout-actions">
            <button type="button" className="ot-btn" onClick={() => flow.go("import")}>{tx("Import a price list")}</button>
            <button type="button" className="ot-btn ot-btn-ghost" onClick={() => flow.go("cost_data")}>{tx("Other ways to add prices")}</button>
          </div>
        </div>
      ) : <div className="cond-groups">
        {conds.some((c) => c?.source === "assembly") && <p className="setup-help" role="note">{tx("You have {{n}} conditions from your assemblies, ready for takeoff. Tick an item below only if you measure it on its own.", { n: conds.filter((c) => c?.source === "assembly").length })}</p>}
        {groups.map(([t, list, keys]) => {
          // the group's tick-all covers the items to MAKE; the already-saved ones sit in the same group, quietly marked
          // Saved, and are updated only when ticked one by one (or by the tick-all when everything is saved)
          const { fresh: news, saved } = splitSaved(list, savedOf);
          const scope = (news.length ? news : list).map((x) => x.item_id), on = scope.filter((id) => !off.has(id)).length;
          const ft = groupFiled(t);
          return <section key={t} className="cond-group" aria-label={`${label(t)} items`}>
            <header className="cond-group-head">
              <label className="cond-group-all">
                <input type="checkbox" checked={on === scope.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < scope.length; }}
                  onChange={(e) => toggle(scope, e.target.checked)} aria-label={news.length ? tx("Make every new {{label}} condition", { label: label(t) }) : tx("Update every saved {{label}} condition", { label: label(t) })} />
                <span className="cond-group-name">{label(t)}</span>
              </label>
              <span className="cond-group-n">{news.length ? tx("{{on}} of {{length}} new", { on, length: news.length }) : on ? tx("{{on}} of {{length}} to update", { on, length: saved.length }) : `${saved.length} saved`}{news.length && saved.length ? " " + tx("· {{length}} saved", { length: saved.length }) : ""}</span>
              <label className="cond-group-filed">
                <span>{tx("Filed under")}</span>
                <select className="ot-input cond-group-trade" aria-label={tx("Trade for the {{label}} items", { label: label(t) })} value={ft}
                  aria-invalid={!ft || undefined} onChange={(e) => {
                    const v = e.target.value;
                    if (v === OTHER) { setWide((w) => ({ ...w, [t]: true })); const el = e.target; requestAnimationFrame(() => el.showPicker?.()); return; }
                    // every guessed key in this group moves together (into that trade's group when there is one)
                    setGroupTrade((g) => ({ ...g, ...Object.fromEntries(keys.map((k) => [k, v])) }));
                  }}>
                  {!ft && <option value="">{tx("Choose a trade")}</option>}
                  <optgroup label={tx("Your trades")}>
                    {company.map((c) => <option key={c} value={c}>{tradeLabel(c)}</option>)}
                  </optgroup>
                  {wide[t] || (ft && !company.includes(ft))
                    ? <optgroup label={tx("Other trades")}>
                      {catalog.trades.filter((c) => !company.includes(c.id)).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
                    </optgroup>
                    : <option value={OTHER}>{tx("Other trades…")}</option>}
                </select>
              </label>
            </header>
            {how(list) && <p className="setup-help cond-group-how">{how(list)}</p>}
            {/* the same columns in every trade group, so the groups line up; a long price list scrolls inside its own
                frame with the header kept (owner: pages must not grow without end) */}
            <div className="ot-bounded" data-scroll="" tabIndex={0} aria-label={`${label(t)} items`}>
            <table className="set-table cond-table" data-density="compact" data-fixed="">
              <colgroup><col style={{ width: 40 }} /><col style={{ width: 96 }} /><col /><col className="cond-col-measure" style={{ width: 160 }} /><col className="cond-col-priced" style={{ width: 132 }} /></colgroup>
              <thead><tr><th data-check=""><span className="set-sr">{tx("Make")}</span></th><th>{tx("Tag")}</th><th>{tx("Item")}</th><th>{tx("Measures")}</th><th>{tx("Priced with")}</th></tr></thead>
              <tbody>{[...news, ...saved].map((x) => {
                const checked = !off.has(x.item_id);
                const isSaved = !!savedOf(x);
                return <tr key={x.item_id} aria-selected={checked} data-saved={isSaved ? "" : undefined}>
                  <td data-check=""><input type="checkbox" checked={checked} onChange={(e) => toggle([x.item_id], e.target.checked)}
                    aria-label={isSaved ? tx("Update your saved {{tag}} condition from {{name}}", { tag: x.tag, name: x.name }) : tx("Make a condition from {{name}}", { name: x.name })} /></td>
                  <td data-code="">{x.tag}</td>
                  <td data-wrap="">{x.name.replace(x.tag, "").trim() || x.name}
                    {(PRICED[x.price_status] || isSaved) && <span className="cond-item-note">
                      {PRICED[x.price_status] && <span className="setup-needs">{PRICED[x.price_status]}</span>}
                      {PRICED[x.price_status] && isSaved && <span className="setup-muted"> · </span>}
                      {isSaved && <span className="cond-saved" title={checked ? tx("Already in your conditions: it will be updated from this item") : tx("Already in your conditions. Tick it to update it from this item.")}>
                        <StatusMark status="done" decorative size="sm" />{checked ? tx("Saved · will update") : tx("Saved")}</span>}</span>}</td>
                  <td>{x.needs_measure
                    ? <select className="ot-input cond-measure" value={measure[x.item_id] || ""} aria-label={tx("What {{tag}} measures", { tag: x.tag })}
                      onChange={(e) => { setMeasure((m) => ({ ...m, [x.item_id]: e.target.value })); toggle([x.item_id], true); }}>
                      <option value=""><Tx k={"Priced per <0/>: choose"} c={[x.unit]} /></option>
                      {KINDS.map((k) => <option key={k} value={k}>{MEASURES[k].label} ({measureUnit(k)})</option>)}
                    </select>
                    : measureWords({ unit: x.unit, chosen: !!measure[x.item_id] }, measure[x.item_id] || x.measure_kind,
                      MEASURES[measure[x.item_id] || x.measure_kind]?.label, measureUnit(measure[x.item_id] || x.measure_kind))}</td>
                  <td data-muted="" className="cond-priced">{x.category === "labor" ? tx("Labor only") : x.labor_name ? tx("Item + labor") : tx("Item, no labor")}</td>
                </tr>;
              })}</tbody>
            </table>
            </div>
          </section>;
        })}
        <p className="setup-help"><Tx k={"Tick off anything you do not measure on plans (a delivery charge, a lump sum). <0>All your conditions</0>"} c={[<Link to="/library?tab=conditions" className="ot-link" />]} /></p>
      </div>}
    </SetupSheet>
  );
}
