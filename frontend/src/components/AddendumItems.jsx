// What an addendum SAYS, item by item, and where it stands (revisions plan 1.6). Real addenda are lists of items — a
// revised sheet, a spec section, a bid-form change, Q&A, a moved bid date — and many carry no drawing at all. Each item
// names its sheets and six-digit spec sections; suggestions come FREE from the addendum's own page text (or the text
// typed into the record) by a regex, and nothing is saved until the person saves. Progress: received → read → priced →
// subs notified → acknowledged (acknowledged is the proposal's own act, never ticked here).
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { ITEM_KINDS, blankItem, itemFromSuggestion, parseList, progressLabel, sameItems } from "../lib/addendumItems.js";
import { tx } from "../i18n/index.js";

export function AddendumProgress({ rec, readOnly, onMark }) {
  const steps = rec.progress || [];
  const [over, setOver] = useState({});      // a tick shows at once; the record's answer replaces it
  useEffect(() => { setOver({}); }, [JSON.stringify(steps)]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!steps.length) return null;
  return (
    <ol className="adi-steps" data-addendum-progress aria-label={tx("Where {{label}} stands", { label: rec.label })}>
      {steps.map((s) => {
        const can = !readOnly && (s.step === "read" || s.step === "subs_notified");
        return (
          <li key={s.step} data-step={s.step} data-done={s.done ? "1" : "0"}>
            {can ? (
              <label title={(over[s.step] ?? s.done) ? tx("Untick") : tx("Tick when done")}>
                <input type="checkbox" checked={over[s.step] ?? !!s.done} onChange={(e) => { const on = e.target.checked; setOver((o) => ({ ...o, [s.step]: on })); onMark?.(s.step, on); }} name={`step-${rec.id}-${s.step}`} />
                {progressLabel(s.step)}
              </label>
            ) : <span title={s.not_required ? tx("Not needed after award") : undefined}>{s.done ? "✓ " : ""}{progressLabel(s.step)}{s.not_required ? " " + tx("(not needed)") : ""}</span>}
          </li>
        );
      })}
    </ol>
  );
}

export default function AddendumItems({ projectId, rec, readOnly, onSaved }) {
  const saved = rec.items || [];
  const [items, setItems] = useState(saved);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => { setItems(rec.items || []); }, [JSON.stringify(rec.items || [])]);   // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = !sameItems(items, saved);

  async function suggest() {
    setBusy("suggest"); setErr(""); setMsg("");
    try {
      const fromFiles = (rec.files || []).length > 0;
      const got = fromFiles ? await api.addendumItemSuggestions(projectId, rec.id) : await api.suggestAddendumItems(projectId, rec.description || "");
      let rows = (got.items || []).map(itemFromSuggestion);
      if (!rows.length && (got.sheets?.length || got.spec_sections?.length)) {
        rows = [itemFromSuggestion({ kind: got.spec_sections?.length && !got.sheets?.length ? "spec_section" : "drawing",
          sheets: (got.sheets || []).map((s) => s.sheet || s.text || s), spec_sections: (got.spec_sections || []).map((s) => s.section || s.text || s),
          text: "" })];
      }
      const have = new Set(items.map((i) => `${i.kind}|${i.text}`));
      const fresh = rows.filter((i) => !have.has(`${i.kind}|${i.text}`));
      setItems([...items, ...fresh]);
      setMsg(fresh.length ? tx("{{n}} suggested from the addendum's text — check them, then Save.", { n: fresh.length }) : tx("Nothing new to suggest from the addendum's text."));
    } catch (e) { setErr(String(e?.message || e)); }
    finally { setBusy(""); }
  }
  async function save() {
    setBusy("save"); setErr(""); setMsg("");
    try { const r = await api.updateAddendum(projectId, rec.id, { items }); onSaved?.(r); setMsg(tx("Saved.")); }
    catch (e) { setErr(String(e?.message || e)); }
    finally { setBusy(""); }
  }
  const set = (i, patch) => setItems(items.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  return (
    <details className="adi" data-record-items open={!saved.length && !(rec.files || []).length ? true : undefined}>
      <summary>{tx("What it says")} <span className="adi-count">{saved.length === 1 ? tx("1 item") : saved.length ? tx("{{n}} items", { n: saved.length }) : tx("no items yet")}</span></summary>
      <div className="adi-body">
        {items.length === 0 && <p className="ot-help" style={{ margin: "0 0 8px" }}>{tx("List what the addendum changes, item by item: sheets, spec sections, bid form, dates, questions and answers.")}</p>}
        {items.map((it, i) => (
          <div key={it.id || i} className="adi-row" data-item={it.id || i}>
            <select className="ot-input ot-input-sm" aria-label={tx("Item kind")} value={it.kind} disabled={readOnly} onChange={(e) => set(i, { kind: e.target.value })}>
              {ITEM_KINDS().map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <input className="ot-input ot-input-sm adi-text" aria-label={tx("What the item says")} value={it.text} disabled={readOnly} placeholder={tx("What it says")}
              onChange={(e) => set(i, { text: e.target.value })} />
            <input className="ot-input ot-input-sm adi-list" aria-label={tx("Sheets")} value={(it.sheets || []).join(", ")} disabled={readOnly} placeholder={tx("Sheets: A2.1, A1.1")}
              onChange={(e) => set(i, { sheets: parseList(e.target.value) })} />
            <input className="ot-input ot-input-sm adi-list" aria-label={tx("Spec sections")} value={(it.spec_sections || []).join(", ")} disabled={readOnly} placeholder={tx("Sections: 08 80 00")}
              onChange={(e) => set(i, { spec_sections: parseList(e.target.value) })} />
            <label className="adi-flag"><input type="checkbox" checked={!!it.impacts_takeoff} disabled={readOnly} onChange={(e) => set(i, { impacts_takeoff: e.target.checked })} />{tx("changes takeoff")}</label>
            <label className="adi-flag"><input type="checkbox" checked={!!it.priced} disabled={readOnly} onChange={(e) => set(i, { priced: e.target.checked })} />{tx("priced")}</label>
            {it.source === "regex" && <span className="adi-src" title={tx("Suggested from the addendum's text: check it")}>{tx("suggested")}</span>}
            {!readOnly && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-label={tx("Remove item")} onClick={() => setItems(items.filter((_, j) => j !== i))}>✕</button>}
          </div>
        ))}
        {!readOnly && <div className="adi-acts">
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => setItems([...items, blankItem(items.length)])} disabled={!!busy}>{tx("Add an item")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={suggest} disabled={!!busy} data-suggest-items
            title={tx("Read the sheet numbers and spec sections the addendum's own text names (free, on this computer)")}>{busy === "suggest" ? "…" : tx("Suggest from its text")}</button>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={save} disabled={!!busy || !dirty} data-save-items>{busy === "save" ? "…" : tx("Save items")}</button>
          {msg && <span role="status" className="ot-help" style={{ margin: 0 }}>{msg}</span>}
          {err && <span role="alert" style={{ color: "var(--c-danger)", fontSize: 13 }}>{err}</span>}
        </div>}
      </div>
    </details>
  );
}
