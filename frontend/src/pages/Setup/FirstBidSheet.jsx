// G-010 First bid: upload a plan set (the new project form, the company's trades already in it), open the sample
// project, or re-bid a past job you know the number for. Choosing finishes setup; anything still open stays on the
// dashboard's Setup checklist, listed here so nothing is a surprise.
//
// The sample project is the company's own (backend modules/demo_tour.py, e2e round 2 P0-1): built from its library
// conditions for the trades it picked and priced from its cost library. With no conditions for its trades there is no
// faithful sample, so the choice is off and says why (never a flooring job for a roofing company).
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../../api.js";
import { StatusMark } from "../../components/set/index.js";
import { checklistItems } from "../../lib/setupModel.js";
import { SAMPLE_PROJECT_ID } from "../../lib/tourPref.js";
import { toast } from "../../lib/toast.js";
import { ChoiceCards, SetupSheet, SheetFoot } from "./parts.jsx";
import { markSheet } from "./setupStore.js";
import ServicesStatus from "./ServicesStatus.jsx";
import { tx } from "../../i18n/index.js";

// What the sample choice says: what it is built from, which picked trades it leaves out, or why there is none.
export function sampleBody(sample) {
  if (sample && !sample.available) return sample.message;
  const from = sample?.trades?.length ? `built from your own ${sample.trades.join(" and ")} conditions and priced from your library` : "built from your own conditions";
  const missing = sample?.missing || [];
  const left = missing.length ? ` ${missing.join(" and ")} ${missing.length === 1 ? "has" : "have"} no conditions in your library yet, so ${missing.length === 1 ? "it is" : "they are"} not in it.` : "";
  return tx("A finished sample job with a takeoff, an estimate and a proposal, {{from}}, to see the whole loop before your own.{{left}}", { from, left });
}

export default function FirstBidSheet({ flow }) {
  const nav = useNavigate();
  const [path, setPath] = useState("upload");
  const [busy, setBusy] = useState(false);
  const open = checklistItems(flow.view, { firstRun: true }).filter((x) => !x.done && x.id !== "first_bid");
  const [sample, setSample] = useState(null);   // { available, trades, missing, message }: GET /demo/sample
  useEffect(() => {
    let live = true;
    api.demoSample().then((s) => { if (live) setSample(s); }).catch(() => { if (live) setSample(null); });
    return () => { live = false; };
  }, []);

  async function go() {
    setBusy(true);
    try {
      await markSheet("first_bid", "saved");
      if (path === "sample") {
        const made = await api.resetDemo();
        if (!made?.ok) {   // nothing of the company's own to build it from: say so and stay here
          toast(made?.message || tx("There is no sample project for your trades yet."), { tone: "warn" });
          setSample(made || null);
          setPath("upload");
          setBusy(false);
          return;
        }
        nav(`/projects/${SAMPLE_PROJECT_ID}`);
      } else nav(path === "rebid" ? "/projects/new?mode=rebid&from=setup" : "/projects/new?from=setup");
    } catch (e) { toast(e.message, { tone: "danger" }); setBusy(false); }
  }
  const label = path === "sample" ? tx("Open the sample project") : path === "rebid" ? tx("Re-bid a past job") : tx("Upload plans");
  const preview = (
    <div className="setup-preview-stack">
      {open.length ? <>
        <p className="setup-preview-cap">{tx("Still open · on your dashboard")}</p>
        <ul className="setup-open-list">{open.map((x) => (
          <li key={x.id}><Link to={x.href} className="setup-open-item"><StatusMark status={x.count ? "needs" : "none"} count={x.count} decorative size="sm" /><span>{x.label}</span></Link></li>))}</ul>
        <p className="setup-note">{tx("None of these stops you from starting a bid. A bid cannot be sent while it has unpriced lines or sample prices.")}</p>
      </> : <p className="setup-note"><StatusMark status="done" decorative size="sm" />{" "}{tx("Everything is set up.")}</p>}
      <ServicesStatus compact />
    </div>
  );
  return (
    <SetupSheet flow={flow} id="first_bid" preview={preview} previewLabel={tx("Before you bid")}
      foot={<SheetFoot flow={flow} id="first_bid" onSave={go} busy={busy} label={label} canSkip={false} />}>
      <ChoiceCards name="g10" label={tx("How to start")} value={path} onChange={setPath} options={[
        { value: "upload", title: tx("Upload plans for a bid"), badge: "Recommended", body: tx("Name the job, drop the PDFs or a .zip. Your trades are already on it; you choose when the AI reads the plans.") },
        { value: "sample", title: tx("Open the sample project"), disabled: sample ? !sample.available : false, body: sampleBody(sample) },
        { value: "rebid", title: tx("Re-bid a past job"), body: tx("Upload the plans of a job you already bid and compare our number with yours: the quickest way to trust your setup.") },
      ]} />
    </SetupSheet>
  );
}
