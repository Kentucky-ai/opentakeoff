// G-006 Labor: worker rates with burden → the loaded rate, live (costbook labor classes, the same formula as
// backend costbook.loaded_rate), or one blended rate for a small shop. Saved to Library › Labor & crews, where crews
// and production rates per trade build on them. Done only when a rate is actually there (audit: "SAVED" with none).
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { loadedRate } from "../../lib/setupModel.js";
import { toast } from "../../lib/toast.js";
import DecimalInput from "../../components/DecimalInput.jsx";
import { Field, Segmented, SetupSheet, SheetFoot, SheetSkeleton, UnitInput } from "./parts.jsx";
import { getDraft, putDraft, clearDraft, refreshSetup } from "./setupStore.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(8)), (b) => b.toString(16).padStart(2, "0")).join("");
const BLENDED = "Blended labor rate";
const blank = () => ({ id: newId(), name: "", base_wage: "", burden_pct: "", fringe: "", isNew: true });
const asRow = (r) => ({ id: r.id, name: r.name, base_wage: String(r.base_wage ?? ""), burden_pct: String(r.burden_pct ?? ""), fringe: String(r.fringe ?? ""),
  overtime_multiplier: r.overtime_multiplier });

export default function LaborSheet({ flow }) {
  const currency = flow.settings?.currency || "USD";
  const [saved, setSaved] = useState(null);       // labor classes in the library
  const [d, setD] = useState(() => getDraft("labor"));
  const [busy, setBusy] = useState(false);
  const [errs, setErrs] = useState({});
  const [focus, setFocus] = useState(0);
  useEffect(() => {
    api.costbook().then((b) => {
      const list = (b.labor_classes || []).map(asRow);
      setSaved(list);
      setD((cur) => cur || (list.length === 1 && list[0].name === BLENDED
        ? { mode: "blended", blended: list[0].base_wage, rows: [blank()] }
        : { mode: "crew", blended: "", rows: list.length ? list : [blank(), blank()] }));
    }).catch((e) => { setSaved([]); toast(e.message, { tone: "danger" }); });
  }, []);
  const update = (patch) => setD((cur) => { const next = { ...cur, ...patch }; putDraft("labor", next); return next; });
  const setRow = (i, patch) => update({ rows: d.rows.map((r, j) => (j === i ? { ...r, ...patch } : r)) });
  const dirty = !!(d && saved && JSON.stringify(d.rows.filter((r) => r.name || r.base_wage)) !== JSON.stringify(saved));

  async function save() {
    const e = {};
    let writes = [];
    if (d.mode === "blended") {
      const rate = Number(d.blended);
      if (!(rate > 0)) e.blended = "Enter your blended hourly rate.";
      else {
        const existing = saved.find((r) => r.name === BLENDED);
        writes = [{ id: existing?.id || newId(), name: BLENDED, base_wage: rate, burden_pct: 0, fringe: 0 }];
      }
    } else {
      d.rows.forEach((r, i) => {
        if (!r.name.trim() && r.base_wage === "") return;
        if (!r.name.trim()) e[`n${i}`] = "Name this rate.";
        if (!(Number(r.base_wage) > 0)) e[`w${i}`] = "Enter the hourly wage.";
        if (r.burden_pct !== "" && !(Number(r.burden_pct) >= 0 && Number(r.burden_pct) <= 300)) e[`b${i}`] = "0 to 300 %.";
        writes.push({ id: r.id, name: r.name.trim(), base_wage: Number(r.base_wage), burden_pct: Number(r.burden_pct || 0), fringe: Number(r.fringe || 0),
          overtime_multiplier: r.overtime_multiplier || 1 });
      });
      if (!writes.length && !Object.keys(e).length) e.rows = "Enter at least one rate, or skip for now.";
    }
    setErrs(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    try {
      const before = Object.fromEntries((saved || []).map((r) => [r.id, r]));
      for (const w of writes) {
        const was = before[w.id];
        if (was && Number(was.base_wage) === w.base_wage && Number(was.burden_pct || 0) === w.burden_pct && Number(was.fringe || 0) === w.fringe && was.name === w.name) continue;
        await api.costbookPut("labor_classes", w.id, w);
      }
      clearDraft("labor");
      const b = await api.costbook();
      const list = (b.labor_classes || []).map(asRow);
      setSaved(list); setD({ ...d, rows: d.mode === "crew" ? list : d.rows });
      await refreshSetup();
      await flow.done("labor");
    } catch (err) { toast(err.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }

  // the remove control has its own column only while a new, unsaved row can be removed (saved rates are removed in Library)
  const removable = d?.mode === "crew" && d.rows.length > 1 && d.rows.some((r) => r.isNew);
  const row = d?.mode === "crew" ? d.rows[Math.min(focus, d.rows.length - 1)] : null;
  const wage = Number(row?.base_wage) || 0, burden = Number(row?.burden_pct) || 0, fringe = Number(row?.fringe) || 0;
  const preview = !d ? null : d.mode === "blended" ? (
    <div className="setup-preview-stack">
      <div className="setup-big"><span className="setup-big-label">{tx("Every labor hour prices at")}</span>
        <span className="setup-big-value">{Number(d.blended) > 0 ? formatMoney(Number(d.blended), currency) : "—"}<small>/hr</small></span></div>
      <p className="setup-note">{tx("A blended rate already carries burden and fringe. Switch to worker rates when you price crews.")}</p>
    </div>
  ) : (
    <div className="setup-preview-stack">
      <p className="setup-preview-cap">{row?.name?.trim() || tx("This worker")}</p>
      <dl className="set-fields">
        <dt>{tx("Wage")}</dt><dd data-num="">{formatMoney(wage, currency)}</dd>
        <dt>{tx("+ Burden")}{" "}{burden ? `${burden} %` : ""}</dt><dd data-num="">{formatMoney(wage * burden / 100, currency)}</dd>
        <dt>{tx("+ Fringe")}</dt><dd data-num="">{formatMoney(fringe, currency)}</dd>
        <dt><b>{tx("Loaded rate")}</b></dt><dd data-num=""><b>{formatMoney(loadedRate(row || {}), currency)}/hr</b></dd>
      </dl>
      <p className="setup-note"><Tx k={"Burden is taxes, insurance and benefits on top of the wage. Crews and production rates per trade build on these in <0>Library › Labor & crews</0>"} c={[<Link to="/library?tab=labor_crews" className="ot-link" />]} />.</p>
    </div>
  );
  return (
    <SetupSheet flow={flow} id="labor" preview={preview} previewLabel={tx("Loaded rate")} roomy
      foot={<SheetFoot flow={flow} id="labor" onSave={save} busy={busy || !d} dirty={dirty || (d?.mode === "blended" && !!d.blended)} onDiscard={() => { clearDraft("labor"); setD(null); setSaved(null); api.costbook().then((b) => { const list = (b.labor_classes || []).map(asRow); setSaved(list); setD({ mode: "crew", blended: "", rows: list.length ? list : [blank()] }); }); }} />}>
      {!d ? <SheetSkeleton rows={4} /> : <>
        <Segmented label={tx("How you price labor")} value={d.mode} onChange={(m) => update({ mode: m })} options={[
          { value: "crew", label: tx("Worker rates") }, { value: "blended", label: tx("One blended rate") }]} />
        {d.mode === "blended" ? (
          <Field id="g6-blended" label={tx("Blended hourly rate")} error={errs.blended} help={tx("What one labor hour costs you, burden included.")}>
            <UnitInput id="g6-blended" value={d.blended} onChange={(v) => update({ blended: v })} unit="/hr" step="0.25" width={200} error={errs.blended} />
          </Field>
        ) : <>
          {/* a long rate list scrolls inside its frame, header kept (owner: pages must not grow without end) */}
          <div className="set-table-wrap ot-bounded" data-scroll="" style={{ "--set-table-min": "520px" }}>
            <table className="set-table labor-table" data-fixed="">
              {/* the worker name takes what is left (e2e: 26 px "WO" at 1440); numbers fit a 4-digit wage and "Burden %" (G3) */}
              <colgroup><col /><col style={{ width: 80 }} /><col style={{ width: 76 }} /><col style={{ width: 84 }} /><col style={{ width: 88 }} />{removable && <col style={{ width: 36 }} />}</colgroup>
              <thead><tr><th>{tx("Worker")}</th><th data-num="">{tx("Wage /hr")}</th><th data-num="">{tx("Burden %")}</th><th data-num="">{tx("Fringe /hr")}</th><th data-num="">{tx("Loaded /hr")}</th>{removable && <th><span className="set-sr">{tx("Remove")}</span></th>}</tr></thead>
              <tbody>{d.rows.map((r, i) => (
                <tr key={r.id} onFocusCapture={() => setFocus(i)} aria-selected={focus === i}>
                  <td><input className="ot-input" aria-label={tx("Worker {{v1}} name", { v1: i + 1 })} value={r.name} placeholder={i === 1 ? "e.g. Apprentice" : "e.g. Journeyman"} onChange={(e) => setRow(i, { name: e.target.value })} aria-invalid={!!errs[`n${i}`] || undefined} /></td>
                  <td data-num="" data-label="Wage /hr"><DecimalInput className="ot-input setup-num" percent={false} aria-label={tx("{{v1}} hourly wage", { v1: r.name || tx("Worker {{v1}}", { v1: i + 1 }) })} value={r.base_wage} onChange={(v) => setRow(i, { base_wage: v })} aria-invalid={!!errs[`w${i}`] || undefined} /></td>
                  <td data-num="" data-label="Burden %"><DecimalInput className="ot-input setup-num" percent={true} aria-label={tx("{{v1}} burden percent", { v1: r.name || tx("Worker {{v1}}", { v1: i + 1 }) })} value={r.burden_pct} onChange={(v) => setRow(i, { burden_pct: v })} aria-invalid={!!errs[`b${i}`] || undefined} /></td>
                  <td data-num="" data-label="Fringe /hr"><DecimalInput className="ot-input setup-num" percent={false} aria-label={tx("{{v1}} fringe per hour", { v1: r.name || tx("Worker {{v1}}", { v1: i + 1 }) })} value={r.fringe} onChange={(v) => setRow(i, { fringe: v })} /></td>
                  <td data-num="" data-label="Loaded /hr" className="labor-loaded">{Number(r.base_wage) > 0 ? formatMoney(loadedRate(r), currency) : "—"}</td>
                  {removable && <td>{r.isNew && <button type="button" className="ot-icon-btn" aria-label={tx("Remove {{v1}}", { v1: r.name || `worker ${i + 1}` })} onClick={() => update({ rows: d.rows.filter((_, j) => j !== i) })}>×</button>}</td>}
                </tr>
              ))}</tbody>
            </table>
          </div>
          {Object.entries(errs).filter(([k]) => k !== "blended").slice(0, 1).map(([k, m]) => <p key={k} className="setup-error" role="alert">{m}</p>)}
          <div><button type="button" className="ot-btn ot-btn-sm" onClick={() => update({ rows: [...d.rows, blank()] })}>{tx("Add a worker rate")}</button></div>
          <p className="setup-help">{tx("Rates already in your library are listed; removing one is done in Library, where it shows what uses it.")}</p>
        </>}
      </>}
    </SetupSheet>
  );
}
