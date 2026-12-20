// Library → setting it up by hand: five steps on a rail (trades, items, labor, assemblies, conditions), each step the
// Library's own section for that work (the same screens as the index opens), with a drop box beside them so files can
// still come in at any step. The first visit to an empty Library offers this beside the drop (HandCard).
import { useRef, useState } from "react";
import { api } from "../../api.js";
import TradePicker from "../TradePicker.jsx";
import { joinPicks, loadTradeCatalog, splitPicks, useTradeCatalog } from "../../lib/tradeCatalog.js";
import { saveSettings } from "../../pages/Setup/setupStore.js";
import { DROP_ACCEPT, readDropped } from "../../lib/libraryDrop.js";
import { toast } from "../../lib/toast.js";
import { tx } from "../../i18n/index.js";

export const HAND_STEPS = () => [
  { id: "trades", label: tx("Trades"), hint: tx("what you bid") },
  { id: "cost_items", label: tx("Items & prices"), hint: tx("type or paste") },
  { id: "labor_crews", label: tx("Labor"), hint: tx("your rates") },
  { id: "assembly", label: tx("Assemblies"), hint: tx("from recipes") },
  { id: "conditions", label: tx("Conditions"), hint: tx("ready for takeoff") },
];

// the right-hand card on the first visit: the same five steps, one button to start
export function HandCard({ onStart }) {
  return (
    <div className="lm-hand" data-testid="lm-hand">
      <span className="lm-eyebrow">{tx("No files to hand")}</span>
      <h2>{tx("Set it up yourself")}</h2>
      <p>{tx("Five short steps. Start with the trades you bid, then type your prices, labor and build-ups.")}</p>
      <ol className="lm-steps">{HAND_STEPS().map((s, i) => <li key={s.id}><span>{String(i + 1).padStart(2, "0")}</span><span>{s.label}</span><em>{s.hint}</em></li>)}</ol>
      <button type="button" className="ot-btn ot-btn-primary" data-testid="lm-hand-start" onClick={onStart}>{tx("Start with your trades")}</button>
      <p className="lm-hand-note">{tx("You can drop files in at any step, and skip any step. Your progress is kept.")}</p>
    </div>
  );
}

// `step` is the step id; `done` maps a step id to true when that work is in the Library; `render(id)` is the Library's
// section for a step (null for trades, drawn here).
export default function LibrarySetup({ step, done = {}, onStep, onClose, render, settings, onSettings, flow, counts = {} }) {
  const steps = HAND_STEPS();
  const i = Math.max(0, steps.findIndex((s) => s.id === step));
  const cur = steps[i];
  const next = steps[i + 1];
  return (
    <div className="lm-setup" data-testid="lm-setup">
      <nav className="lm-rail" data-guide-room="" aria-label={tx("Setup steps")}>
        <ol>{steps.map((s, n) => (
          <li key={s.id}><button type="button" aria-current={s.id === cur.id ? "step" : undefined} data-done={done[s.id] ? "" : undefined} onClick={() => onStep(s.id)}>
            <span>{String(n + 1).padStart(2, "0")}</span><span>{s.label}</span><em>{done[s.id] ? tx("done") : ""}</em></button></li>))}</ol>
        <p className="lm-rail-note">{tx("Skip any step; come back from the Library's index at any time.")}</p>
        <button type="button" className="ot-btn ot-btn-ghost ot-btn-sm lm-rail-close" onClick={onClose}>{tx("Leave setup")}</button>
      </nav>
      <div className="lm-step" data-guide-room="">
        {cur.id === "trades" ? <TradesStep settings={settings} onSettings={onSettings} onNext={() => onStep(next.id)} /> : render(cur.id)}
        <div className="lm-stepnav">
          {i > 0 && <button type="button" className="ot-btn" onClick={() => onStep(steps[i - 1].id)}>{tx("Back")}</button>}
          <span className="lm-sp" />
          <small>{tx("Step {{n}} of {{total}}", { n: i + 1, total: steps.length })}</small>
          {next ? <button type="button" className="ot-btn ot-btn-primary" data-testid="lm-step-next" onClick={() => onStep(next.id)}>{tx("Next: {{step}}", { step: next.label })}</button>
            : <button type="button" className="ot-btn ot-btn-primary" onClick={onClose}>{tx("Finish setup")}</button>}
        </div>
      </div>
      <SideDrop flow={flow} counts={counts} card={cur.id !== "cost_items"} />
    </div>
  );
}

function TradesStep({ settings, onSettings, onNext }) {
  const catalog = useTradeCatalog(api.trades);
  const ready = !!settings && catalog.loaded;
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const draft = d || (ready ? splitPicks(catalog.trades, settings?.trades_in_scope || []) : { picked: [], other: "" });
  const picks = joinPicks(draft.picked, draft.other);
  const saved = picks.length > 0 && JSON.stringify([...(settings?.trades_in_scope || [])].sort()) === JSON.stringify([...picks].sort());
  async function save() {
    if (!picks.length) { setErr(tx("Pick at least one trade you bid. Nothing is chosen for you.")); return; }
    setBusy(true); setErr("");
    try {
      const s = await saveSettings({ trades_in_scope: picks });
      loadTradeCatalog(api.trades, true);
      onSettings?.(s);
      setD(null);
      onNext();
    } catch (e) { toast(e.message, { tone: "danger", key: "lib-setup-trades" }); }
    setBusy(false);
  }
  return (
    <section aria-label={tx("Trades")}>
      <span className="lm-eyebrow">{tx("Step 1")}</span>
      <h2>{tx("Which trades do you bid?")}</h2>
      <p>{tx("Dropped prices are sorted into these trades, and each trade brings its usual assemblies to pick from.")}</p>
      <TradePicker trades={catalog.trades} picked={draft.picked} onPicked={(picked) => { setErr(""); setD({ ...draft, picked }); }}
        other={draft.other} onOther={(other) => setD({ ...draft, other })} idPrefix="lm" loaded={catalog.loaded} error={err} />
      <div className="lm-step-save">
        <button type="button" className="ot-btn ot-btn-primary" data-testid="lm-trades-save" disabled={busy || !picks.length} onClick={saved ? onNext : save}>
          {busy ? tx("Saving…") : saved ? tx("Saved · next") : tx("Save trades")}</button>
      </div>
    </section>
  );
}

// a small drop box beside every step: files dropped here open the full drop review
function SideDrop({ flow, counts, card = true }) {
  const ref = useRef(null);
  const [over, setOver] = useState(false);
  if (!flow?.canEdit) return <aside className="lm-side-drop" />;
  const pick = (files) => { if (files?.length) flow.start(files); };
  return (
    <aside className="lm-side-drop" data-guide-room="" aria-label={tx("Drop files")}>
      {card && <div className={`cv-drop-card ${over ? "is-over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); readDropped(e.dataTransfer).then(pick); }}>
        <b>{tx("Have a price sheet or an old bid?")}</b>
        <span>{tx("Drop it here at any step. It is read and sorted for you.")}</span>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => ref.current?.click()}>{tx("Browse files")}</button>
        <input ref={ref} type="file" hidden multiple accept={DROP_ACCEPT} aria-label={tx("Files with prices")} onChange={(e) => { pick(Array.from(e.target.files)); e.target.value = ""; }} />
      </div>}
      <h5>{tx("Your Library so far")}</h5>
      <ul>
        <li><span>{tx("Items")}</span><b>{counts.items ?? "…"}</b></li>
        <li><span>{tx("Labor rates")}</span><b>{counts.labor ?? "…"}</b></li>
        <li><span>{tx("Assemblies")}</span><b>{counts.assemblies ?? "…"}</b></li>
        <li><span>{tx("Conditions")}</span><b>{counts.conditions ?? "…"}</b></li>
      </ul>
    </aside>
  );
}
