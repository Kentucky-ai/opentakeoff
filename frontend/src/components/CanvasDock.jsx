// The canvas dock (layout 2026-10-30): the page's three working panels as one bar floating at the bottom of the
// drawing — Takeoff (the conditions column), Schedules (read by the Plan Indexer; locked without it), and the Assistant —
// plus Compare on a sheet that re-issues an earlier one (the revision overlay, docs/design/REVISION_OVERLAY.md). It replaces the right-edge launchers; each
// button drives the panel's existing state or event, so nothing about the panels themselves changes.
import { useEffect, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import useDragTop from "../hooks/useDragTop.js";
import { ScanStar } from "../brand/marks.jsx";
import { tx } from "../i18n/index.js";

const FOLD_KEY = "otp.canvas.dock-folded";

// The assistant panel lives in the app shell; the dock reads whether it is open from the page.
function useAssistantOpen() {
  const [open, setOpen] = useState(() => typeof document !== "undefined" && !!document.querySelector(".as-panel"));
  useEffect(() => {
    if (typeof MutationObserver === "undefined") return undefined;
    const check = () => setOpen(!!document.querySelector(".as-panel"));
    const mo = new MutationObserver(check);
    mo.observe(document.body, { childList: true, subtree: true });
    check();
    return () => mo.disconnect();
  }, []);
  return open;
}

export default function CanvasDock({ takeoffOpen, onTakeoff, conditionCount = 0, schedules = true, schedulesOpen, onSchedules, schedulesAvailable = true, assistant = true,
  compare = false, compareOpen = false, onCompare }) {
  const assistantOpen = useAssistantOpen();
  const dockDrag = useDragTop("otp.canvas.side-tabs-top");   // the side tabs move along the edge (OpenTakeoff #647)
  // the bar folds to a small tab on the edge, out of the drawing's way when zoomed in (kept per browser, like the place)
  const [folded, setFolded] = useState(() => { try { return localStorage.getItem(FOLD_KEY) === "1"; } catch { return false; } });
  const fold = (v) => { setFolded(v); try { if (v) localStorage.setItem(FOLD_KEY, "1"); else localStorage.removeItem(FOLD_KEY); } catch { /* this visit only */ } };
  const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "");
  const toggleAssistant = () => window.dispatchEvent(new Event(assistantOpen ? "spline:ask-close" : "spline:ask-open"));
  // with the Assistant open, Conditions / Schedules bring that panel forward: close the Assistant and show the panel,
  // never toggle it shut behind the Assistant (live walkthrough 2026-12-03: "wouldnt let me mess with the conditions")
  const bringForward = (open, toggle) => () => {
    if (assistantOpen) { window.dispatchEvent(new Event("spline:ask-close")); if (open) return; }
    toggle?.();
  };
  if (folded) return (
    <div className="cv-dock" data-folded="" role="toolbar" aria-label={tx("Panels")} {...dockDrag.props}>
      <button type="button" className="cv-dock-btn cv-dock-fold" data-testid="cv-dock-unfold" onClick={() => fold(false)}
        aria-expanded={false} title={tx("Show the panel bar (Conditions, Schedules, Assistant)")} aria-label={tx("Show the panel bar")}>
        <Icon name="chevronLeft" size={14} />
      </button>
    </div>
  );
  return (
    <div className="cv-dock" role="toolbar" aria-label={tx("Panels")} {...dockDrag.props}
      title={tx("Panels — drag up or down to move them; double-click to put them back")}>
      <button type="button" className="cv-dock-btn" data-guide="dock-conditions" aria-pressed={!!takeoffOpen && !assistantOpen} onClick={bringForward(takeoffOpen, onTakeoff)}
        title={tx("Conditions — what you're taking off, its quantities and pricing")}>
        <Icon name="list" size={15} /><span>{tx("Conditions")}</span>{conditionCount > 0 && <span className="cv-dock-n">{conditionCount}</span>}
      </button>
      {schedules && <button type="button" className="cv-dock-btn" data-guide="dock-schedules" aria-pressed={!!schedulesOpen && !assistantOpen} onClick={bringForward(schedulesOpen, onSchedules)} disabled={!schedulesAvailable}
        title={schedulesAvailable ? tx("Schedules — every schedule read off the drawings, and what a drawing model found") : tx("Open a sheet to see its schedules")}>
        <Icon name="takeoff" size={15} /><span>{tx("Schedules")}</span>
      </button>}
      {/* without the Plan Indexer there is no Schedules tab and no upsell in its place: the add-on is a setting picked in
          the Marketplace or when setting up a bid, never a prompt on the canvas (owner 2026-11-21) */}
      {compare && <button type="button" className="cv-dock-btn" data-guide="revision-compare" aria-pressed={!!compareOpen} onClick={onCompare}
        title={tx("Compare — this sheet against the issue it replaces: removed linework red, added cobalt, and the takeoffs the change crosses")}>
        <Icon name="revisions" size={15} /><span>{tx("Compare")}</span>
      </button>}
      {assistant && <button type="button" className="cv-dock-btn" data-tour="assistant" aria-pressed={assistantOpen} onClick={toggleAssistant}
        title={tx("Assistant — ask about the drawings, specs and estimate, or have it run a takeoff")}>
        <ScanStar size={15} /><span>{tx("Assistant")}</span><kbd className="cv-kbd">{mac ? "⌘J" : tx("Ctrl J")}</kbd>
      </button>}
      <button type="button" className="cv-dock-btn cv-dock-fold" data-testid="cv-dock-fold" onClick={() => fold(true)}
        aria-expanded title={tx("Hide the panel bar — a small tab stays on the edge to bring it back")} aria-label={tx("Hide the panel bar")}>
        <Icon name="chevronRight" size={14} />
      </button>
    </div>
  );
}
