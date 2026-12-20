// G-002 Trades: the full catalog as chips (none preselected), GC / sub / both, and the primary trade. The preview says,
// per picked trade, what picking it sets up: the measures, the trade's tools, the AI takeoffs that will run, the
// schedules read for it and the starters. Saving also turns each picked trade's suite on (and off when no picked trade
// carries it), so a trade's tools follow the picks (audit area 1 #10).
import { useEffect, useState } from "react";
import { api } from "../../api.js";
import TradePicker from "../../components/TradePicker.jsx";
import { joinPicks, splitPicks, useTradeCatalog } from "../../lib/tradeCatalog.js";
import { TRADES as SCHEDULE_TRADES } from "../../lib/scheduleTrades.js";
import { toast } from "../../lib/toast.js";
import { Field, Segmented, SetupSheet, SheetFoot, SheetSkeleton, useSheetDraft } from "./parts.jsx";
import { saveCompanyTrades } from "./setupStore.js";
import { tx } from "../../i18n/index.js";

const MEASURE_WORDS = { area: "Area", linear: "Linear", count: "Count", volume: "Volume" };

// The schedules the plan reader files under a catalog trade (lib/scheduleTrades.js), by the trade's id and words.
export function schedulesFor(trade) {
  if (!trade) return [];
  const words = new Set([trade.id, trade.label, ...(trade.aliases || [])].map((w) => String(w).toLowerCase()));
  const hit = SCHEDULE_TRADES.filter((t) => t.id !== "general" && t.id !== "other" && (t.aliases || []).some((a) => words.has(a)));
  return [...new Set(hit.flatMap((t) => (t.subs || []).map((s) => s.label)))];
}

export default function TradesSheet({ flow }) {
  const s = flow.settings;
  const catalog = useTradeCatalog(api.trades);
  const [preview, setPreview] = useState(null);
  useEffect(() => { api.setupTradePreview().then(setPreview).catch(() => setPreview({ trades: {} })); }, []);
  const ready = !!s && catalog.loaded;
  const [d, update, draft] = useSheetDraft("trades", () => {
    const split = splitPicks(catalog.trades, s?.trades_in_scope || []);
    return { picked: split.picked, other: split.other, trade_role: s?.trade_role || "", primary_trade: s?.primary_trade || "" };
  }, ready);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const picks = d ? joinPicks(d.picked, d.other) : [];
  const pickedTrades = (d?.picked || []).map((id) => catalog.trades.find((t) => t.id === id)).filter(Boolean);
  const primary = picks.includes(d?.primary_trade) ? d.primary_trade : picks.length === 1 ? picks[0] : "";
  const pickPrimary = (e) => { const v = e.target.value; if (v !== (d?.primary_trade || "")) update({ primary_trade: v }); };

  async function save() {
    if (!picks.length) { setErr(tx("Pick at least one trade you bid. Nothing is chosen for you.")); return; }
    setBusy(true);
    try {
      await saveCompanyTrades(picks, primary, { trade_role: d.trade_role || "" });
      draft.saved(d);   // settle only what this save sent: text typed while it ran stays unsaved (parts.jsx, lib/sheetDraft.js)
      await flow.done("trades");
    } catch (e) { toast(e.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }

  const previewBody = !pickedTrades.length
    ? <p className="setup-note">{tx("Pick a trade to see what it sets up: its measures, tools, AI takeoffs, schedules and starters. Nothing shows for a trade you did not pick.")}</p>
    : <div className="trade-preview">
      {pickedTrades.map((t) => {
        const p = preview?.trades?.[t.id];
        const sched = schedulesFor(t);
        return <section key={t.id} className="trade-preview-block" aria-label={t.label}>
          <h3 className="trade-preview-name">{t.label}{primary === t.id && <span className="setup-badge">{tx("Primary")}</span>}</h3>
          <dl className="set-fields">
            <dt>{tx("Measures")}</dt><dd>{(p?.measures || [t.measure]).map((m) => MEASURE_WORDS[m] || m).join(" · ")}</dd>
            <dt>{tx("Tools")}</dt><dd>{p ? p.tools || tx("General measuring") : "…"}</dd>
            <dt>{tx("AI takeoffs")}</dt><dd data-wrap="">{p ? (p.ai_takeoffs.length ? p.ai_takeoffs.join(" · ") : tx("Counts and linear runs")) : "…"}</dd>
            <dt>{tx("Schedules read")}</dt><dd data-wrap="">{sched.length ? sched.join(" · ") : tx("Every schedule is read; none is filed under this trade")}</dd>
            <dt>{tx("Starters")}</dt><dd data-wrap="">{p ? [p.sample_items.length && `${p.sample_items.length} sample prices`, p.starters.length && `${p.starters.length} assembly recipe${p.starters.length === 1 ? "" : "s"}`, p.conditions && `${p.conditions} saved conditions`].filter(Boolean).join(" · ") || tx("None yet") : "…"}</dd>
          </dl>
        </section>;
      })}
      {(d?.other || "").trim() && <p className="setup-note">{tx("Typed trades get general measuring, counts and linear runs, and your own conditions.")}</p>}
    </div>;

  return (
    <SetupSheet flow={flow} id="trades" preview={previewBody} previewLabel={tx("What each trade sets up")}
      foot={<SheetFoot flow={flow} id="trades" onSave={save} busy={busy} canSkip={false} dirty={draft.dirty} onDiscard={draft.reset}
        hint={flow.mode === "setup" && picks.length ? `${picks.length} trade${picks.length === 1 ? "" : "s"}` : ""} />}>
      {!d ? <SheetSkeleton rows={5} /> : <>
        <TradePicker idPrefix="g2" trades={catalog.trades} loaded={catalog.loaded} picked={d.picked} error={err}
          onPicked={(p) => { update({ picked: p }); setErr(""); }} other={d.other} onOther={(v) => { update({ other: v }); setErr(""); }} />
        <Segmented label={tx("How you work")} value={d.trade_role} onChange={(v) => update({ trade_role: v })} options={[
          { value: "sub", label: tx("Subcontractor"), title: tx("You self-perform your trades") },
          { value: "gc", label: tx("General contractor"), title: tx("You manage subcontractors") },
          { value: "both", label: tx("Both"), title: tx("Self-perform some, sub out others") },
        ]} />
        {picks.length > 1 && (
          <Field id="g2-primary" label={tx("Primary trade")} help={tx("New projects and your dashboard lead with it. Every picked trade still works.")}>
            {/* the choice is taken from the input event as well as change (one is enough; the same value twice is a no-op) */}
            <select id="g2-primary" className="ot-input" value={primary} onChange={pickPrimary} onInput={pickPrimary}>
              <option value="">{tx("Choose one")}</option>
              {picks.map((id) => <option key={id} value={id}>{catalog.trades.find((t) => t.id === id)?.label || id}</option>)}
            </select>
          </Field>
        )}
      </>}
    </SetupSheet>
  );
}
