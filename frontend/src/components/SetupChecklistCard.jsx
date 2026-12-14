// The dashboard's Setup checklist (redesign v2 §2): what the company has left to set up, admins only. Every item comes
// from the one setup model on the server (backend/company_setup.py) — the same list and count as the sidebar's
// "Finish setup", Library › Setup and Settings › Company › Setup checklist — and ticks only when the work is real
// ("Replace 23 sample prices" stays open until they are replaced). Dismissible, with Undo; always reachable from
// Settings › Company. Gone once everything is done.
//
//   <SetupChecklistCard />   (pages/Dashboard.jsx)
import { Link } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { SetupChecklist } from "./set/index.js";
import { checklistItems } from "../lib/setupModel.js";
import { toast } from "../lib/toast.js";
import { openAddCard } from "../lib/billing.js";
import { setView, useSetup } from "../pages/Setup/setupStore.js";
import "../pages/Setup/setup.css";
import { tx } from "../i18n/index.js";

export default function SetupChecklistCard() {
  const { isManager } = useAuth() || {};
  const { view } = useSetup(!!isManager);
  if (!isManager || !view || view.dismissed) return null;
  const items = checklistItems(view, { firstRun: !view.finished }).map((x) => (x.action === "add_card" ? { ...x, href: undefined, onClick: () => openAddCard("checklist") } : x));
  if (!items.length || items.every((x) => x.done)) return null;
  async function dismiss(hide) {
    try {
      setView(await api.companySetupChecklist(hide));
      if (hide) toast(tx("Setup checklist hidden. It is always in Settings › Company."), { tone: "info", key: "setup-dismiss",
        action: { label: tx("Undo"), onClick: () => dismiss(false) } });
    } catch (e) { toast(e.message, { tone: "danger" }); }
  }
  const next = items.find((x) => !x.done);
  return (
    <div className="setup-card" data-setup-checklist="">
      <SetupChecklist title={tx("Finish setting up")} items={items} linkAs={Link} onDismiss={() => dismiss(true)} />
      {next && <div className="setup-card-foot">
        <span className="setup-help">{tx("Every step is saved as you go. Nothing here stops you from starting a bid.")}</span>
        {/* an outline button: the page it sits on (Projects) has its own one primary, New project */}
        <Link className="ot-btn ot-btn-sm" to={next.href}>{view.started ? tx("Continue setup") : tx("Start setup")}</Link>
      </div>}
    </div>
  );
}
