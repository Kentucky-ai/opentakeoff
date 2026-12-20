// Settings › Company: company setup after the first run, in ONE place, made of the same setup sheets (audit area 1 #2:
// company configuration was spread over five surfaces, tax over four, profit missing from Settings). The sheet index
// lists the sections with the same ○ ◐ ● △ marks the setup flow and the dashboard's Setup checklist show; the section is
// in the URL (?section=markups#company) so links and Back work. "More settings" holds every other company setting;
// "Setup checklist" is always here, even after the dashboard's is dismissed.
//
// Inside Settings the company sheets are ONE index across the top of the area, never a third column beside Settings'
// own sections (e2e). Import and Conditions are library work, not settings: they live in Library (Price lists &
// imports, Conditions), and an old ?section=import / ?section=conditions link lands there.
import { useEffect, useMemo } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { SetupChecklist } from "../../components/set/index.js";
import { checklistItems, hiddenSheets, sheetIndexItems } from "../../lib/setupModel.js";
import { toast } from "../../lib/toast.js";
import { api } from "../../api.js";
import { refreshSetup, setView, useSetup } from "./setupStore.js";
import { SHEET_COMPONENTS } from "./sheets.js";
import MoreSettings from "./MoreSettings.jsx";
import { SetupSheet, SheetSkeleton } from "./parts.jsx";
import "./setup.css";
import { tx } from "../../i18n/index.js";

const SECTIONS = ["company", "trades", "cost_data", "labor", "markups", "proposal", "team"];
export const COMPANY_SECTIONS = SECTIONS;   // Settings lists these in its one index (pages/Settings.jsx)
// the sections this workspace offers: no Team outside a hosted workspace (lib/setupModel.js hiddenSheets)
export const companySections = (view) => SECTIONS.filter((id) => !hiddenSheets(view).includes(id));
const IN_LIBRARY = { import: "/library?tab=imports&import=items", conditions: "/library?tab=conditions" };

function ChecklistSection({ flow }) {
  const v = flow.view;
  async function toggle(dismissed) {
    try { setView(await api.companySetupChecklist(dismissed)); toast(dismissed ? tx("Setup checklist hidden from the dashboard.") : tx("Setup checklist is back on the dashboard."), { tone: "info" }); }
    catch (e) { toast(e.message, { tone: "danger" }); }
  }
  return (
    <SetupSheet flow={flow} id="checklist" title={tx("Setup checklist")} lead={tx("What is left to set up. An item ticks off only when the work is really done.")}
      foot={<><span className="setup-foot-hint">{v?.dismissed ? tx("Hidden from the dashboard") : tx("Shown on the dashboard")}</span>
        <div className="setup-foot-go"><button type="button" className="ot-btn" onClick={() => toggle(!v?.dismissed)}>{v?.dismissed ? tx("Show on the dashboard") : tx("Hide from the dashboard")}</button>
          <Link className="ot-btn ot-btn-primary" to={`/setup/${v?.resume || "company"}`}>{tx("Walk through setup")}</Link></div></>}>
      <SetupChecklist title={tx("Finish setting up")} items={checklistItems(v)} linkAs={Link} level={3} />
    </SetupSheet>
  );
}

// `only`: draw that one section whatever the address says (the Library's Setup checklist shows the company's checklist).
export default function CompanyArea({ only = "" } = {}) {
  const loc = useLocation();
  const nav = useNavigate();
  const { view, settings, error } = useSetup(true);
  const want = only || new URLSearchParams(loc.search).get("section") || "company";
  const section = [...companySections(view), "more", "checklist"].includes(want) ? want : "company";
  const flow = useMemo(() => {
    const go = (id) => nav({ search: `?section=${id}`, hash: "company" });
    const items = sheetIndexItems(view).filter((x) => SECTIONS.includes(x.id)).map((x, i) => ({ ...x, number: String(i + 1).padStart(2, "0") }));
    const open = (view?.checklist || []).filter((x) => !x.done).length;
    return {
      mode: "company", view, settings, indexLabel: tx("Company"),
      steps: [...items, { id: "more", number: String(items.length + 1).padStart(2, "0"), label: tx("More settings") },
        { id: "checklist", number: String(items.length + 2).padStart(2, "0"), label: tx("Setup checklist"), status: open ? "needs" : "done", count: open || undefined }],
      select: go, go, prev: () => null,
      async done() { await refreshSetup(); toast(tx("Saved."), { tone: "positive", key: "setup-save" }); },
      skip: () => {},
    };
  }, [view, settings, nav]);
  // ?field=<input id> (a readiness link, e.g. "Set the proposal terms" → Proposal › Terms): once the sheet is drawn, the
  // field is scrolled into view, focused and outlined for a moment, so the person lands on the one thing to fill in
  // (e2e 2026-10-31: the link opened sheet 01 with nothing marked).
  const field = new URLSearchParams(loc.search).get("field") || "";
  const ready = !!(view && settings);
  useEffect(() => {
    if (!field || !ready) return undefined;
    let tries = 0, frame = 0, clear = 0;
    const land = () => {
      const el = document.getElementById(field);
      if (!el) { if (tries++ < 60) frame = requestAnimationFrame(land); return; }
      el.scrollIntoView({ block: "center", behavior: matchMedia(tx("(prefers-reduced-motion: reduce)")).matches ? "auto" : "smooth" });
      el.focus({ preventScroll: true });
      const box = el.closest(".setup-field") || el;
      box.setAttribute("data-landed", "");
      clear = setTimeout(() => box.removeAttribute("data-landed"), 3600);
    };
    frame = requestAnimationFrame(land);
    return () => { cancelAnimationFrame(frame); clearTimeout(clear); };
  }, [field, ready, section]);
  if (IN_LIBRARY[want]) return <Navigate replace to={IN_LIBRARY[want]} />;
  if (error && !view) return <p className="setup-error" role="alert">{error} <button type="button" className="ot-btn ot-btn-sm" onClick={() => refreshSetup()}>{tx("Retry")}</button></p>;
  if (!view || !settings) return <div className="company-area"><div className="setup-loading"><SheetSkeleton rows={6} /></div></div>;
  const Sheet = section === "more" ? MoreSettings : section === "checklist" ? ChecklistSection : SHEET_COMPONENTS[section];
  return <div className="company-area" data-section={section}><Sheet key={section} flow={flow} /></div>;
}
