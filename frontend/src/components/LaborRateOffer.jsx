// The company's setup labor rate offered on a Library labor item that waits for a rate (lib/laborOffer.js): on the
// estimate line (EstimateWorkbench) and in the Library item inspector. Its own file, free of page styles, so the
// Library's inspector does not pull in the readiness panel.
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { toast } from "../lib/toast.js";
import { SETUP_LABOR_HREF, offerWords, rateOffer, withLaborClass } from "../lib/laborOffer.js";
import { formatMoney } from "../lib/displayFormat.js";
import { tx } from "../i18n/index.js";

/** A Library labor item that waits for a rate (lib/laborOffer.js): "Labor 1.5 h/EA" and the company's setup rate in one
 *  click ("Use the company rate $60.00/h"), which gives the item that labor class; with no setup rate, says so and links
 *  to where one is set. Never applied by itself (founder rule 2026-11-30). `item` is the Library's row for it. */
export default function LaborRateOffer({ item, setup, choices = null, projectId = "", currency = "USD", onDone }) {
  const [busy, setBusy] = useState(false);
  const offer = rateOffer(item, setup, choices);
  const words = offerWords(offer, currency);
  if (!offer) return null;
  const changed = () => { window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId, source: "labor-rate" } })); onDone?.(); };
  const put = (classId) => api.costbookPut("items", item.id, withLaborClass(item, classId)).then(changed);
  const apply = async () => {
    setBusy(true);
    try {
      await put(offer.classId);
      toast(tx("{{name}}: labor {{hours}} h at the company rate {{rate}}/h.", { name: item.name, hours: offer.hours, rate: formatMoney(offer.rate, currency) }),
        { tone: "success", key: `labor-rate-${item.id}`, action: { label: tx("Undo"), onClick: () => put("").catch((err) => toast.error(err.message)) } });
    } catch (err) { toast.error(err.message); }
    setBusy(false);
  };
  // no setup rate, several worker rates: one of them in one pick (QA 2026-12-15: "No company labor rate yet" beside them)
  const pickWorker = async (w) => {
    setBusy(true);
    try {
      await put(w.id);
      toast(tx("{{name}}: labor {{hours}} h at the {{worker}} rate {{rate}}/h.", { name: item.name, hours: offer.hours, worker: w.name, rate: formatMoney(w.rate, currency) }),
        { tone: "success", key: `labor-rate-${item.id}`, action: { label: tx("Undo"), onClick: () => put("").catch((err) => toast.error(err.message)) } });
    } catch (err) { toast.error(err.message); }
    setBusy(false);
  };
  return <span className="eg-labor-offer" data-testid="labor-rate-offer">
    <span>{words.what}</span>{" "}
    {words.use ? <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={apply} disabled={busy}>{busy ? tx("Pricing…") : words.use}</button>
      : offer.workers?.length ? <select className="ot-input ot-input-sm" data-testid="pick-worker-labor-rate" aria-label={words.pick} value="" disabled={busy}
        onChange={(e) => { const w = offer.workers.find((x) => x.id === e.target.value); if (w) pickWorker(w); }}>
        <option value="">{words.pick}</option>
        {offer.workers.map((w) => <option key={w.id} value={w.id}>{words.worker(w)}</option>)}
      </select>
      : <><span className="ciw-muted">{words.none}</span>{" "}<Link className="ot-link" to={SETUP_LABOR_HREF}>{words.set}</Link></>}
  </span>;
}
