// Library → "Build from your prices" (docs/library-import/design.md, backend/library_assemblies.py). The assemblies and the
// conditions the Library's items can make, across every trade: chosen here, then saved in one step. Parts with no item or
// no price are listed and never block saving. Same look as the drop's review: a sticky bar, collapsible trades, set tables.
import { useEffect, useState } from "react";
import { api } from "../../api.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { toast } from "../../lib/toast.js";
import { bidNote, buildPicks, byTrade, chosenCounts, initialChoices, offered, savedCounts } from "../../lib/libraryBuild.js";
import Notice from "../Notice.jsx";
import ListMore from "../ListMore.jsx";
import { TableSkeleton } from "./parts.jsx";
import { tx, appLocale } from "../../i18n/index.js";
import "../CostImportWizard.css";

const num = (n) => Number(n || 0).toLocaleString(appLocale());
const plural = (n) => (Number(n) === 1 ? "" : "s");
const MEASURE = () => ({ area: tx("Area"), linear: tx("Linear"), count: tx("Count"), volume: tx("Volume"), area_sf: tx("Area"), perimeter_lf: tx("Linear"), wall_sf: tx("Wall area"), volume_cy: tx("Volume") });
const STATUS = () => ({ priced: tx("Priced"), needs: tx("Needs price"), sample: tx("Sample price"), missing: tx("Item missing"), none: tx("No price") });
const unitOf = (u) => String(u || "").toUpperCase();

export default function LibraryBuild({ dropId = "", currency = "USD", onClose, onSaved, onGo }) {
  const [build, setBuild] = useState(null);
  const [err, setErr] = useState("");
  const [choices, setChoices] = useState(null);
  const [open, setOpen] = useState(() => new Set());
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null);
  const [savedKey, setSavedKey] = useState("");   // the picks last saved: the button reads Saved until they change
  const money = (v) => formatMoney(v, currency);

  useEffect(() => {
    let live = true;
    api.libraryBuild({ dropId }).then((b) => { if (live) { setBuild(b); setChoices(initialChoices(b)); } })
      .catch((e) => { if (live) setErr(e.message || tx("The builder could not load.")); });
    return () => { live = false; };
  }, [dropId]);

  const flip = (key, id) => setChoices((c) => { const set = new Set(c[key]); set.has(id) ? set.delete(id) : set.add(id); return { ...c, [key]: set }; });
  const toggleOpen = (id) => setOpen((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const setName = (id, v) => setChoices((c) => ({ ...c, names: { ...c.names, [id]: v } }));
  const setParam = (id, key, v) => setChoices((c) => ({ ...c, params: { ...c.params, [id]: { ...(c.params[id] || {}), [key]: v } } }));

  async function save() {
    const picks = buildPicks(build, choices);
    if (!picks.length) return;
    setSaving(true); setErr("");
    try {
      const r = await api.libraryBuildSave(picks);
      setResult(r); setSavedKey(JSON.stringify(picks));
      const n = savedCounts(r);
      toast.success(tx("Saved {{a}} assembl{{v1}} and {{c}} condition{{v2}}", { a: num(n.assemblies), v1: n.assemblies === 1 ? "y" : "ies", c: num(n.conditions), v2: plural(n.conditions) }));
      await onSaved?.();
    } catch (e) { setErr(e.message || tx("Not saved. Try again.")); }
    setSaving(false);
  }

  if (err && !build) return <div className="ldrop"><Notice tone="danger" onClose={onClose}>{err}</Notice></div>;
  if (!build || !choices) return <div className="ldrop"><TableSkeleton rows={5} label={tx("Looking at your prices")} /></div>;
  const have = offered(build), chosen = chosenCounts(choices);
  const isSaved = !!savedKey && savedKey === JSON.stringify(buildPicks(build, choices));
  const groups = byTrade(build);
  const saved = result ? savedCounts(result) : null;

  return (
    <section className="ldrop" aria-label={tx("Build from your prices")} data-testid="library-build">
      <div className="ldrop-bar" role="group" aria-label={tx("Save chosen")}>
        <h3 data-testid="lbuild-headline">{tx("{{a}} assembl{{v1}} and {{c}} condition{{v2}} can be built from your prices", { a: num(have.assemblies), v1: have.assemblies === 1 ? "y" : "ies", c: num(have.conditions), v2: plural(have.conditions) })}</h3>
        <div className="ldrop-actions">
          <button type="button" className="ot-btn ot-btn-primary" disabled={saving || isSaved || !(chosen.assemblies + chosen.conditions)} onClick={save}>
            {saving ? tx("Saving…") : isSaved ? tx("Saved") : tx("Save chosen")}</button>
          <button type="button" className="ot-btn" disabled={saving} onClick={onClose}>{result ? tx("Close") : tx("Cancel")}</button>
        </div>
      </div>
      <p className="lib-muted-13">{tx("{{a}} assembl{{v1}} and {{c}} condition{{v2}} chosen. A part with no item or no price is listed below it; it never stops a save.", { a: num(chosen.assemblies), v1: chosen.assemblies === 1 ? "y" : "ies", c: num(chosen.conditions), v2: plural(chosen.conditions) })}</p>
      {err && <Notice tone="danger" onClose={() => setErr("")}>{err}</Notice>}
      {result && (
        <Notice tone="positive">
          <b>{tx("Saved {{a}} assembl{{v1}} and {{c}} condition{{v2}}", { a: num(saved.assemblies), v1: saved.assemblies === 1 ? "y" : "ies", c: num(saved.conditions), v2: plural(saved.conditions) })}</b>{" "}
          <span className="ldrop-actions">
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo?.("assembly")}>{tx("View assemblies")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo?.("conditions")}>{tx("View conditions")}</button>
          </span>
          {(result.errors || []).length > 0 && <ul className="ldrop-lines">{result.errors.map((e, i) => <li key={i}>{e.message || String(e)}</li>)}</ul>}
        </Notice>)}

      {!groups.length && !(build.conditions || []).length && <p className="lib-list-empty">{tx("Nothing can be built yet. Drop price lists first, and assemblies and conditions show up here.")}</p>}

      {groups.map((g, i) => (
        <details key={g.trade || "none"} className="ldrop-trade" open={i === 0 || undefined}>
          <summary><b>{g.label}</b> <span className="lib-list-n">{num(g.items.length)}</span></summary>
          <div className="set-table-wrap" style={{ "--set-table-min": "680px" }}>
            <table className="set-table" data-density="compact">
              <thead><tr><th data-check=""><span className="ot-sr">{tx("Build")}</span></th><th>{tx("Assembly")}</th><th>{tx("Measures")}</th><th data-num="">{tx("Cost per unit")}</th><th aria-label={tx("Details")} /></tr></thead>
              <tbody>{g.items.map((p) => <Proposal key={p.id} p={p} choices={choices} open={open.has(p.id)} money={money}
                onPick={() => flip("assemblies", p.id)} onOpen={() => toggleOpen(p.id)} onName={(v) => setName(p.id, v)} onParam={(k, v) => setParam(p.id, k, v)} />)}</tbody>
            </table>
          </div>
        </details>))}

      <Conditions list={build.conditions || []} choices={choices} onPick={(id) => flip("conditions", id)} />
    </section>
  );
}

function Proposal({ p, choices, open, money, onPick, onOpen, onName, onParam }) {
  const bid = bidNote(p);
  const unit = unitOf(p.unit);
  const parts = p.components || [];
  const unbound = parts.filter((c) => !c.bound);
  return (
    <>
      <tr aria-selected={choices.assemblies.has(p.id) || undefined}>
        <td data-check=""><input type="checkbox" checked={choices.assemblies.has(p.id)} onChange={onPick} aria-label={tx("Build {{name}}", { name: p.name })} /></td>
        <td data-wrap="">
          <input className="ot-input ot-input-sm lbuild-name" value={choices.names[p.id] ?? p.name} onChange={(e) => onName(e.target.value)} aria-label={tx("Name of {{name}}", { name: p.name })} />
          {bid && <span className="lib-sub">{bid.pct == null ? tx("Your bid: {{price}} / {{unit}}", { price: money(bid.bid), unit: unitOf(bid.unit) })
            : tx("Your bid: {{price}} / {{unit}} ({{pct}}% {{dir}} these parts)", { price: money(bid.bid), unit: unitOf(bid.unit), pct: bid.pct, dir: bid.dir === "under" ? tx("under") : tx("over") })}</span>}
          {unbound.length > 0 && <span className="lib-sub"><span className="lib-needs">{tx("Needs an item")}</span>{": "}{unbound.map((c) => c.wants || c.role || c.key).join(", ")}</span>}
        </td>
        <td className="lbuild-measure">{MEASURE()[p.measure] || p.measure}{" · "}{unit}</td>
        <td data-num="">{p.cost_per_unit == null ? <span className="lib-needs">{tx("Needs prices")}</span> : `${money(p.cost_per_unit)} / ${unit}`}</td>
        <td className="lib-row-act"><button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-expanded={open} onClick={onOpen}>{open ? tx("Hide parts") : tx("Parts")}</button></td>
      </tr>
      {open && (
        <tr><td /><td colSpan={4} data-wrap="">
          <div className="lbuild-detail">
            <table className="set-table" data-density="compact">
              <thead><tr><th>{tx("Part")}</th><th data-num="">{tx("Per {{unit}}", { unit })}</th><th>{tx("Rule")}</th><th data-num="">{tx("Cost")}</th></tr></thead>
              <tbody>{parts.map((c) => (
                <tr key={c.key}>
                  <td data-wrap="">{c.bound ? <b>{c.item || c.role}</b> : <span className="lib-needs">{tx("Needs an item: {{what}}", { what: c.wants || c.role || c.key })}</span>}</td>
                  <td data-num="">{c.qty_per == null ? "" : `${Number(c.qty_per).toLocaleString(appLocale(), { maximumFractionDigits: 4 })} ${c.unit || ""}`}</td>
                  <td data-wrap="" data-muted="">{c.rule}</td>
                  <td data-num="">{c.cost_per == null ? (c.bound ? <span className="lib-needs">{tx("Needs price")}</span> : "") : money(c.cost_per)}</td>
                </tr>))}</tbody>
            </table>
            {Object.keys(p.params || {}).length > 0 && (
              <div className="lbuild-params">{Object.entries(p.params).map(([key, par]) => (
                <label key={key} className="ciw-field"><span>{par.label || key}{par.unit ? ` (${par.unit})` : ""}</span>
                  <input className="ot-input ot-input-sm" inputMode="decimal" value={choices.params[p.id]?.[key] ?? String(par.value ?? "")} onChange={(e) => onParam(key, e.target.value)} />
                  <small>{par.read ? tx("read from your file") : tx("assumed")}</small></label>))}</div>)}
            {p.qty_note && <p className="lib-muted-13">{p.qty_note}</p>}
            {(p.missing || []).length > 0 && <p className="lib-muted-13">{tx("Missing: {{what}}", { what: p.missing.join(", ") })}</p>}
            {(p.unpriced || []).length > 0 && <p className="lib-muted-13">{tx("No price yet: {{what}}", { what: p.unpriced.join(", ") })}</p>}
          </div>
        </td></tr>)}
    </>
  );
}

function Conditions({ list, choices, onPick }) {
  const [limit, setLimit] = useState(50);
  if (!list.length) return null;
  return (
    <details className="ldrop-trade">
      <summary><b>{tx("Conditions from single items")}</b> <span className="lib-list-n">{num(list.length)}</span></summary>
      <div className="set-table-wrap" style={{ "--set-table-min": "640px" }}>
        <table className="set-table" data-density="compact">
          <thead><tr><th data-check=""><span className="ot-sr">{tx("Build")}</span></th><th>{tx("Condition")}</th><th>{tx("Trade")}</th><th>{tx("Measures")}</th><th>{tx("Price")}</th></tr></thead>
          <tbody>{list.slice(0, limit).map((c) => (
            <tr key={c.item_id} aria-selected={choices.conditions.has(c.item_id) || undefined}>
              <td data-check=""><input type="checkbox" checked={choices.conditions.has(c.item_id)} onChange={() => onPick(c.item_id)} aria-label={tx("Build {{name}}", { name: c.name })} /></td>
              <td data-wrap=""><b>{c.name}</b>{c.existing_id && <span className="lib-sub">{tx("already a condition")}</span>}</td>
              <td>{c.trade || <span className="lib-needs">{tx("No trade")}</span>}</td>
              <td>{MEASURE()[c.measure_kind] || c.measure_kind}</td>
              <td>{c.price_status === "priced" ? STATUS().priced : <span className="lib-needs">{STATUS()[c.price_status] || c.price_status}</span>}</td>
            </tr>))}</tbody>
        </table>
        <ListMore shown={Math.min(limit, list.length)} total={list.length} page={50} onLimit={setLimit} noun="conditions" />
      </div>
    </details>
  );
}
