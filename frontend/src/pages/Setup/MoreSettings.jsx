// Settings › Company › More settings: every company setting that is not a setup sheet, moved here unchanged in what it
// saves (backend settings.py keys) from the old Company tab: units and currency overrides, what an unpriced item shows,
// service area, mail and RFQs, purchase order numbers, the time zone, the shared mailbox, the trade suites, and the
// flooring-only options (shown only to a company whose flooring suite is on).
import { companyDoes } from "../../lib/companyTrades.js";
import { useEffect, useState } from "react";
import { api } from "../../api.js";
import MailboxSettings from "../../components/MailboxSettings.jsx";
import { findTrade, useTradeCatalog } from "../../lib/tradeCatalog.js";
import { setSuites, useSuite } from "../../lib/suites.js";
import { toast } from "../../lib/toast.js";
import { Field, SetupSheet, SheetFoot, SheetSkeleton, useSheetDraft } from "./parts.jsx";
import { saveSettings } from "./setupStore.js";
import { TIME_ZONES, timeZoneFor } from "../../lib/setupModel.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { tx } from "../../i18n/index.js";

const KEYS = ["currency", "units_system", "stub_mode", "supporting_waste", "service_area", "auto_floor_takeoff", "inbox_actions",
  "inbox_auto_import", "rfq_send", "rfq_quantity_breakdown", "rfq_carpet_unit", "mail_send_mode", "po_prefix", "po_start_number", "time_zone"];
const fromSaved = (s, saved = true) => ({
  ...Object.fromEntries(KEYS.map((k) => [k, s[k] == null ? "" : String(s[k])])),
  stub_mode: s.stub_mode || "unpriced", units_system: s.units_system || "imperial", supporting_waste: s.supporting_waste || "own",
  auto_floor_takeoff: s.auto_floor_takeoff || "auto", po_prefix: s.po_prefix ?? "PO-", po_start_number: s.po_start_number == null ? "" : String(Math.round(s.po_start_number)),
  // Eastern was preset for every company; one in a region of several zones that never chose one now picks it (tester W24)
  time_zone: timeZoneFor(s, saved),
});

function Select({ id, value, onChange, options, ...rest }) {
  return <select id={id} className="ot-input" value={value} onChange={(e) => onChange(e.target.value)} {...rest}>
    {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>;
}

export default function MoreSettings({ flow }) {
  const s = flow.settings;
  const tzSaved = flow.view?.time_zone_saved !== false;   // an older server says nothing: the saved setting, as before
  const [d, update, draft] = useSheetDraft("more", () => fromSaved(s || {}, tzSaved), !!s);
  const [busy, setBusy] = useState(false);
  // the flooring rows show only to a company that does flooring (its saved trades), with the flooring suite on
  const flooringCo = useSuite("flooring") && companyDoes(s, "flooring");
  const set = (k) => (v) => update({ [k]: v });
  async function save() {
    setBusy(true);
    const base = fromSaved(s, tzSaved);
    const body = Object.fromEntries(KEYS.filter((k) => d[k] !== base[k]).map((k) => [k, d[k]]));
    // a zone the region preset is the company's once it saves the sheet; none chosen ("") is never sent
    if (!tzSaved && d.time_zone && !("time_zone" in body)) body.time_zone = d.time_zone;
    if (body.time_zone === "") delete body.time_zone;
    const sent = d;   // typing during the save is kept (parts.jsx useSheetDraft saved)
    try { await saveSettings(body); draft.saved(sent); await flow.done("more"); }
    catch (e) { toast(e.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }
  // the placeholder in the company's currency (tester W24: "$1.00" for a CAD company)
  const placeholderPrice = d ? formatMoney(1, d.currency || s?.currency || "USD") : "";
  return (
    <SetupSheet flow={flow} id="more" title={tx("More settings")} lead={tx("Everything else your company sets once: units, unpriced items, mail and RFQs, purchase orders, the time zone and your trade tools.")}
      foot={<SheetFoot flow={flow} id="more" onSave={save} busy={busy} dirty={draft.dirty} onDiscard={draft.reset} />}>
      {!d ? <SheetSkeleton rows={8} /> : <>
        <h2 className="set-h">{tx("Estimating")}</h2>
        <div className="setup-row-2">
          <Field id="m-units" label={tx("Measured units")} help={tx("Display on new work. Your region sets this; change it here if you measure differently.")}>
            <Select id="m-units" value={d.units_system} onChange={set("units_system")} options={[["imperial", tx("Imperial (ft, SF)")], ["metric", tx("Metric (m, m²)")]]} />
          </Field>
          <Field id="m-currency" label={tx("Currency")} help={tx("Three letters. New projects price in it; amounts are never converted.")}>
            <input id="m-currency" className="ot-input setup-input-code" maxLength={3} value={d.currency} onChange={(e) => update({ currency: e.target.value.toUpperCase() })} />
          </Field>
          <Field id="m-stub" label={tx("When an item has no price")} help={tx("Unpriced lines are marked and hold the bid until priced. A {{price}} placeholder only makes the quantity visible as money; it is never a real price.", { price: placeholderPrice })}>
            <Select id="m-stub" value={d.stub_mode} onChange={set("stub_mode")} options={[["unpriced", tx("Leave the line unpriced (recommended)")], ["flat", tx("Show a {{price}} placeholder price", { price: placeholderPrice })]]} />
          </Field>
          <Field id="m-area" label={tx("Service area")} optional help={tx("Where you work. The assistant reads it; it is not printed.")}>
            <input id="m-area" className="ot-input" value={d.service_area} onChange={(e) => update({ service_area: e.target.value })} />
          </Field>
          {flooringCo && <Field id="m-supporting" label={tx("Flooring: supporting material waste")} help={tx("Order reports gross supporting materials (adhesive, grout) up by the primary material's waste, or each row keeps its own.")}>
            <Select id="m-supporting" value={d.supporting_waste} onChange={set("supporting_waste")} options={[["finish", tx("Primary material's waste plus each row's")], ["own", tx("Each row's own waste")]]} />
          </Field>}
          {flooringCo && <Field id="m-auto" label={tx("Flooring: suggest the floor takeoff automatically")} help={tx("When plans are read or a sheet's scale is confirmed, OpenTakeoff suggests rooms, base and transitions for review. Automatic skips paid room reading until someone asks.")}>
            <Select id="m-auto" value={d.auto_floor_takeoff} onChange={set("auto_floor_takeoff")} options={[["auto", "Automatic"], ["on", tx("On, including paid room reading")], ["off", tx("Off: nothing until someone asks")]]} />
          </Field>}
        </div>
        <h2 className="set-h">{tx("Mail and RFQs")}</h2>
        <div className="setup-row-2">
          <Field id="m-inbox" label={tx("Inbox actions")} help={tx("Bid invites, addenda and vendor quotes in your inbox get a one-click action.")}>
            <Select id="m-inbox" value={d.inbox_actions || "on"} onChange={set("inbox_actions")} options={[["on", tx("Offer them")], ["off", "Off"]]} />
          </Field>
          <Field id="m-auto-import" label={tx("Auto-import bid invites")} help={tx("A bid invite with its plans attached becomes a project and its documents are read. Verified senders only.")}>
            <Select id="m-auto-import" value={d.inbox_actions === "off" ? "off" : d.inbox_auto_import || "on"} onChange={set("inbox_auto_import")} disabled={d.inbox_actions === "off"}
              options={[["on", tx("On: read them before I open the app")], ["off", tx("Off: wait for my click")]]} />
          </Field>
          <Field id="m-rfq-send" label={tx("Send RFQs from OpenTakeoff")} help={tx("Off: copy each draft into your own email. On: a Send button on each draft.")}>
            <Select id="m-rfq-send" value={d.rfq_send || "off"} onChange={set("rfq_send")} options={[["off", tx("Drafts only")], ["on", tx("Send from OpenTakeoff")]]} />
          </Field>
          <Field id="m-rfq-qty" label={tx("RFQ quantities")} help={tx("Each line's net takeoff quantity and waste beside the order total.")}>
            <Select id="m-rfq-qty" value={d.rfq_quantity_breakdown || "on"} onChange={set("rfq_quantity_breakdown")} options={[["on", tx("Net, waste and attic stock separately")], ["off", tx("Order total only")]]} />
          </Field>
          {flooringCo && <Field id="m-carpet" label={tx("Flooring: carpet on RFQs")} help={tx("The unit carpet is quoted in.")}>
            <Select id="m-carpet" value={d.rfq_carpet_unit || "SY"} onChange={set("rfq_carpet_unit")} options={[["SY", tx("Square yards (SY)")], ["SF", tx("Square feet (SF)")]]} />
          </Field>}
          <Field id="m-mail-mode" label={tx("Email from a connected mailbox")} help={tx("RFIs and RFQs leave from the person's own mailbox when connected.")}>
            <Select id="m-mail-mode" value={d.mail_send_mode || "draft"} onChange={set("mail_send_mode")} options={[["draft", tx("Create a draft in my mailbox")], ["send", tx("Send it")]]} />
          </Field>
          <Field id="m-po" label={tx("Purchase order numbers")} help={tx("Prefix and the first number. A number is never reused.")}>
            <div className="setup-inline">
              <input id="m-po" className="ot-input" aria-label={tx("PO number prefix")} value={d.po_prefix} maxLength={12} onChange={(e) => update({ po_prefix: e.target.value })} style={{ maxWidth: 110 }} />
              <input className="ot-input" aria-label={tx("First PO number")} type="number" min="1" step="1" value={d.po_start_number} onChange={(e) => update({ po_start_number: e.target.value })} style={{ maxWidth: 140 }} />
            </div>
          </Field>
          <Field id="m-tz" label={tx("Time zone")} help={tx("When bid-due reminders and morning summaries go out.")}>
            <Select id="m-tz" value={d.time_zone} onChange={set("time_zone")} options={[...(d.time_zone === "" ? [["", tx("Choose your time zone")]] : []),
              ...TIME_ZONES.map(([v, l]) => [v, `${l} (${v})`]),
              ...(d.time_zone === "" || TIME_ZONES.some(([v]) => v === d.time_zone) ? [] : [[d.time_zone, d.time_zone]])]} />
          </Field>
        </div>
        <h2 className="set-h">{tx("Shared mailbox")}</h2>
        <MailboxSettings scope="shared" />
        <SuitesBlock />
      </>}
    </SetupSheet>
  );
}

// A trade's tools, on or off for the whole company; saves on click. Only the suites of the trades the company bids.
function SuitesBlock() {
  const catalog = useTradeCatalog(api.trades);
  const bid = new Set(catalog.company.trades.map((t) => findTrade(catalog.trades, t)?.suite).filter(Boolean));
  const [list, setList] = useState(null);
  const [busy, setBusy] = useState(false);
  // a failed read says why, with Retry, where the switches would be (e2e ui-settings-recovery: it was a passing toast
  // and a skeleton that never ended)
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setLoadError("");
    api.companySuites().then((r) => { if (live) setList(r.suites); }).catch((e) => { if (live) setLoadError(e.message || tx("Trade tools could not load.")); });
    return () => { live = false; };
  }, [attempt]);
  async function flip(name, to) {
    setBusy(true);
    try { const r = await api.setCompanySuites(list.filter((x) => (x.name === name ? to : x.on)).map((x) => x.name)); setList(r.suites); setSuites(r.suites.filter((x) => x.on).map((x) => x.name)); }
    catch (e) { toast(e.message, { tone: "danger" }); }
    setBusy(false);
  }
  const mine = (list || []).filter((x) => bid.has(x.name));
  return <>
    <h2 className="set-h">{tx("Trade tools")}</h2>
    {!list && loadError ? <div role="alert" className="setup-note">{tx("Trade tools could not load:")}{" "}{loadError} <button type="button" className="ot-btn ot-btn-sm" onClick={() => setAttempt((n) => n + 1)}>{tx("Retry trade tools")}</button></div>
      : !list ? <div className="skeleton" style={{ height: 48 }} /> : !mine.length
      ? <p className="setup-help">{tx("None of the trades you bid has a specialist tool set. General measuring and your conditions cover them.")}</p>
      : <div className="setup-switches">{mine.map((x) => (
        <label key={x.name} className="setup-switch">
          <input type="checkbox" role="switch" checked={x.on} disabled={busy} onChange={(e) => flip(x.name, e.target.checked)} />
          <span><b>{x.label}</b><span className="setup-help">{x.description}</span></span>
        </label>))}</div>}
  </>;
}
