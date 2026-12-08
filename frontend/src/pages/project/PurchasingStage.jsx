// Purchasing (redesign v2 §4): before award, vendor quote requests (RFQs) built from the takeoff; after award, purchase
// orders and the buyout, and change orders (moved here from the old More menu).
// One layer (2026-10-31): a segmented control Vendor quotes · Purchase orders · Change orders (the Documents views'
// control) with the open view's tools at the right. A won bid opens on Purchase orders.
import { useEffect, useState } from "react";
import RfqTab from "./RfqTab.jsx";
import PurchasingPanel from "../../components/PurchasingPanel.jsx";
import ChangeOrdersPanel, { PurchaseOrdersExports } from "../../components/ChangeOrdersPanel.jsx";
import { Icon } from "../../brand/icons.jsx";
import { isBidLocked } from "../../lib/bidLock.js";
import { EmptySheet } from "./Workspace.jsx";
import { tx } from "../../i18n/index.js";

const VIEWS = { rfq: "rfq", orders: "orders", changes: "changes" };

export default function PurchasingStage({ id, project, model, running, rfq, section, navTick }) {
  const won = project.status === "won";
  const pick = (sec) => VIEWS[String(sec || "").split("/")[0]] || (won ? "orders" : "rfq");
  const [view, setView] = useState(() => pick(section));
  useEffect(() => { if (section) setView(pick(section)); }, [section, navTick]);   // eslint-disable-line react-hooks/exhaustive-deps
  const drafts = model?.vendor_rfq?.drafts?.length || 0;
  const views = [["rfq", tx("Vendor quotes"), drafts || null], ["orders", tx("Purchase orders"), null], ["changes", tx("Change orders"), null]];
  return (
    <div className="pw-purchasing ds">
      <div className="ds-bar">
        <div className="ds-views" role="tablist" aria-label={tx("Purchasing")}>
          {views.map(([k, label, n]) => <button key={k} type="button" role="tab" aria-selected={view === k} className="ds-view" onClick={() => setView(k)}>{label}{n != null && <span>{n}</span>}</button>)}
        </div>
        <div className="ds-tools">
          {view === "rfq" && drafts > 0 && <>
            {rfq.rfqBusy && <span className="pw-note" role="status">{tx("Saving…")}</span>}
            <button type="button" className="ot-btn ot-btn-sm" onClick={rfq.buildRfq} title={tx("Rebuild every request from the current takeoff")}><Icon name="refresh" size={14} />{tx("Rebuild")}</button>
          </>}
          {view === "orders" && <PurchaseOrdersExports id={id} bare />}
        </div>
      </div>
      <div hidden={view !== "rfq"} data-section="rfq">
        {model && !running ? <RfqTab {...rfq} model={model} />
          : <EmptySheet title={tx("No materials to quote yet")}>{tx("Requests are built from the measured scope.")}</EmptySheet>}
      </div>
      <div hidden={view !== "orders"} data-section="orders">
        {won ? <PurchasingPanel key={`purchasing-${id}`} id={id} project={project} />
          : <EmptySheet title={tx("Purchase orders follow the award")}>{tx("Mark the bid won under Proposal › Track to draft them.")}</EmptySheet>}
      </div>
      <div hidden={view !== "changes"} data-section="changes">
        <ChangeOrdersPanel key={`change-orders-${id}`} id={id} project={project} />
        {!isBidLocked(project) && <EmptySheet title={tx("Change orders follow the award")}>{tx("They are numbered, priced and tracked once the bid is won.")}</EmptySheet>}
      </div>
    </div>
  );
}
