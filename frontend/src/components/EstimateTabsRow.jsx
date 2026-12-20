// The row above the Estimate's two cards (owner, 2026-12-10, option F1; 2026-12-11: "They click estimate then you see tabs
// on the right that have the rest of the project details"): the trades on the left filter the lines, the project's other
// pages on the right slide out from the right over the Estimate, under this row (ProjectDetail's .pcw-drawer); the pressed
// tab is the open page, and pressing it again slides the drawer away. The canvas does not get this row; a page asked for
// from the canvas opens on the Estimate.
import { ViewTabs } from "./set-states/index.jsx";
import { StatusMark } from "./set/index.js";
import { useParams } from "react-router";
import { tx } from "../i18n/index.js";
import { tradeLabelText } from "../lib/tradeWords.js";
import { requestProject } from "../lib/projectSummary.js";
import { Icon } from "../brand/icons.jsx";
import { CLOSE_SHEET } from "../lib/projectNav.js";

// the pages that sit on the row (owner 2026-12-13: Questions and Scope already live on the canvas; Documents, Purchasing,
// Activity and Settings live in the project menu), then "More", which opens that menu (the project's name in the top bar)
export const ROW_PAGES = ["proposal"];

export default function EstimateTabsRow({ trades = [], tradeId = "", onTrade = null, pages = [], openSheet = "", onGo }) {
  const shown = ROW_PAGES.map((key) => pages.find((p) => p.id === key)).filter(Boolean);
  const { id } = useParams();
  const tradeTabs = onTrade && trades.length > 1;
  if (!tradeTabs && !shown.length) return null;
  return (
    <div className="es2-tabs" data-guide-dock="row" data-testid="estimate-tabs-row">
      {tradeTabs && <ViewTabs label={tx("Trade")} value={tradeId || "all"} onChange={(v) => onTrade(v === "all" ? "" : v)}
        views={[{ id: "all", label: tx("All trades"), count: trades.length }, ...trades.map((t) => ({ id: t.id, label: tradeLabelText(t.label) }))]} />}
      {shown.length > 0 && onGo && <div className="ps-views es2-tabs-pages" role="group" aria-label={tx("Project")} data-guide="project-pages">
        {shown.map((p) => (
          <button key={p.id} type="button" className="ps-view" aria-pressed={openSheet === p.id} data-page={p.id}
            title={p.detail || undefined} onClick={() => onGo(openSheet === p.id ? CLOSE_SHEET : p.id)}>
            {p.tone === "needs" && <StatusMark status="needs" decorative size="sm" />}
            <span>{p.label}</span>
            {p.count ? <span className="ps-view-n">{p.count}</span> : null}
          </button>
        ))}
        {id && <button type="button" className="ps-view" data-page="more" aria-haspopup="dialog" data-testid="estimate-tabs-more"
          onClick={() => requestProject(id, "panel")}>
          <span>{tx("More")}</span><Icon name="chevronDown" size={11} />
        </button>}
      </div>}
    </div>
  );
}
