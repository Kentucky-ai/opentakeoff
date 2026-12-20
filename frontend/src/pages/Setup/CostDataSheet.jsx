// G-003 Cost data: where prices come from. Four cards (sample prices only on a demo workspace) — import your price list (the default), start from labeled sample
// prices per trade, connect a source (not available yet, said plainly), or skip. Whatever is chosen, an unknown price
// stays UNPRICED and says so: a new company never gets silent $1 placeholders (company_setup.record saves
// stub_mode "unpriced" on the first sheet). Sample prices are marked "sample" everywhere and hold every client document
// until they are replaced (readiness "sample_prices").
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { useTradeCatalog } from "../../lib/tradeCatalog.js";
import { costDataNext } from "../../lib/setupModel.js";
import { confirmDialog } from "../../lib/dialogs.js";
import { toast } from "../../lib/toast.js";
import { ChoiceCards, SetupSheet, SheetFoot } from "./parts.jsx";
import { getDraft, putDraft, refreshSetup, setView } from "./setupStore.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function CostDataSheet({ flow }) {
  const v = flow.view;
  const s = flow.settings;
  const catalog = useTradeCatalog(api.trades);
  const counts = v?.counts || {};
  const trades = (s?.trades_in_scope || []).filter(Boolean);
  const withKit = trades.filter((t) => (v?.kits || []).includes(t));
  // sample prices are a demo setting (company setting demo_sample_prices / OTP_DEMO_SAMPLE_PRICES): a real company never
  // sees the option, and Import is the default choice
  const demo = !!v?.demo_samples;
  const [path, setPathState] = useState(() => {
    const p = getDraft("cost_data")?.path;
    return p && (p !== "sample" || demo) ? p : "import";
  });
  const setPath = (p) => { setPathState(p); putDraft("cost_data", { path: p }); };
  const [busy, setBusy] = useState(false);
  const label = (id) => catalog.trades.find((t) => t.id === id)?.label || id;

  async function go() {
    if (path === "import") { await flow.done("cost_data", { to: costDataNext(path) }); return; }
    if (path === "sample") {
      if (!withKit.length) { toast(tx("None of your trades has a sample kit. Import your price list instead."), { tone: "warn" }); return; }
      setBusy(true);
      try {
        const r = await api.sampleKitAdd(withKit);
        setView(r.setup);
        toast(r.added ? tx("{{added}} sample prices added, each marked sample. Replace them before you send a bid.", { added: r.added }) : tx("Your sample prices are already in."), { tone: "positive", key: "setup-save" });
        await flow.done("cost_data", { to: costDataNext(path) });
      } catch (e) { toast(e.message, { tone: "danger", key: "setup-save" }); }
      setBusy(false);
      return;
    }
    await flow.done("cost_data", { to: costDataNext(path) });   // skip: unpriced lines stay unpriced, and Conditions says so
  }
  async function removeSamples() {
    const ok = await confirmDialog({ title: tx("Remove {{sample_items}} sample prices?", { sample_items: counts.sample_items }), tone: "danger", confirmLabel: tx("Remove sample prices"),
      body: tx("Every cost item still marked sample is deleted. Prices you typed over a sample are yours and stay. Estimate lines priced from a sample become unpriced until you price them.") });
    if (!ok) return;
    setBusy(true);
    try { const r = await api.sampleKitRemove(); setView(r.setup); await refreshSetup(); toast(tx("{{removed}} sample prices removed.", { removed: r.removed }), { tone: "positive" }); }
    catch (e) { toast(e.message, { tone: "danger" }); }
    setBusy(false);
  }

  const options = [
    { value: "import", title: tx("Drop in the files you have"), badge: tx("Recommended"),
      body: tx("Price lists, quotes, invoices, old estimates and QuickBooks exports, a whole folder at once. Each is read and shown to you before anything is saved.") },
    demo && { value: "sample", title: tx("Start from sample prices"),
      body: withKit.length ? tx("Example prices for {{map2}}, each marked sample, to see how a bid fits together. A sample price never counts toward a bid: type your own on each line, or import your list, before you send.", { map2: withKit.map(label).join(", ") })
        : tx("None of your trades has a sample kit yet. Import your list instead.") , disabled: !withKit.length },
    { value: "connect", title: tx("Connect a supplier or accounting system"), badge: tx("Not yet"),
      body: tx("Not available yet. A QuickBooks or supplier export dropped in on the next step works today."), disabled: true },
    { value: "skip", title: tx("Skip for now"),
      body: tx("Estimates show quantities with lines marked unpriced, never a made-up price. Add prices in Library any time.") },
  ].filter(Boolean);
  const primary = path === "import" ? tx("Continue to your files") : path === "sample" ? tx("Add sample prices") : tx("Continue without prices");
  const preview = (
    <div className="setup-preview-stack">
      <dl className="set-fields">
        <dt>{tx("Your prices")}</dt><dd data-num="">{counts.priced_items ?? "—"}</dd>
        <dt>{tx("Sample prices in use")}</dt><dd data-num="">{counts.sample_items ?? "—"}</dd>
        <dt>{tx("Items without a price")}</dt><dd data-num="">{counts.unpriced_items ?? "—"}</dd>
      </dl>
      <p className="setup-note"><Tx k={"<0>An unknown price stays unpriced.</0> The estimate marks the line and the bid cannot be sent until it has a price. Nothing is filled with a placeholder."} c={[<b />]} /></p>
      {!!counts.sample_items && <div className="setup-callout" data-tone="needs">
        <p>{counts.sample_items} {" "}<Tx k={"sample price<0/> in your library. They are labeled sample on every estimate line and hold every client document until replaced."} c={[counts.sample_items === 1 ? "" : "s"]} /></p>
        <div className="setup-callout-actions">
          <Link className="ot-btn ot-btn-sm" to="/library?tab=cost_items">{tx("Replace in Library")}</Link>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={removeSamples} disabled={busy}>{tx("Remove them")}</button>
        </div>
      </div>}
    </div>
  );
  return (
    <SetupSheet flow={flow} id="cost_data" preview={preview} previewLabel={tx("Your cost library")}
      foot={flow.mode === "setup" ? <SheetFoot flow={flow} id="cost_data" onSave={go} busy={busy} label={primary} canSkip={false} />
        : <SheetFoot flow={flow} id="cost_data" hint={tx("Prices live in Library › Cost items.")} />}>
      {flow.mode === "setup"
        ? <ChoiceCards name="g3-path" label={tx("Where your prices come from")} value={path} onChange={setPath} options={options} />
        : <div className="setup-actions-list">
          <Link className="setup-action" to="/library?tab=imports&import=items"><b>{tx("Import a price list")}</b><span>{tx("Upload a spreadsheet; check every row before it is saved.")}</span></Link>
          <Link className="setup-action" to="/library?tab=cost_items"><b>{tx("Edit prices in Library")}</b><span>{tx("Cost items, labor, equipment, taxes and assemblies.")}</span></Link>
          {withKit.length > 0 && <button type="button" className="setup-action" disabled={busy} onClick={async () => {
            setBusy(true);
            try { const r = await api.sampleKitAdd(withKit); setView(r.setup); toast(r.added ? tx("{{added}} sample prices added, marked sample.", { added: r.added }) : tx("Your sample prices are already in."), { tone: "positive" }); }
            catch (e) { toast(e.message, { tone: "danger" }); }
            setBusy(false);
          }}><b>{tx("Add sample prices")}</b><span><Tx k={"For <0/>. Marked sample until you replace them."} c={[withKit.map(label).join(", ")]} /></span></button>}
        </div>}
    </SetupSheet>
  );
}
