// /setup/:sheet — company setup as a set of setup sheets (redesign v2 §2, "the cover sheet"). Left: the sheet index of
// G-001…G-010 with ○ ◐ ● △ marks, every sheet one click away (never a blocking stepper). Centre: one decision. Right: a
// live preview of what it sets up. The page sits on the drafting grid inside the app shell.
//
// Every sheet saves to the server when it is saved, and the server remembers the sheet the admin is on
// (company_setup.record), so leaving and coming back — another page, a reload, another day — resumes there; typed but
// unsaved values are kept per sheet too (setupStore drafts). Each sheet is its own URL, so the browser's Back works.
// Replaces the old first-run dialog (components/CompanySetup.jsx, now a shim that opens this page).
import { useEffect, useMemo, useRef } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router";
import { useAuth } from "../../auth.jsx";
import { hiddenSheets, isSheet, nextSheet, prevSheet, setupProgress, setupRedirect, sheetIndexItems, sheetShown, SHEETS } from "../../lib/setupModel.js";
import { toast } from "../../lib/toast.js";
import { markSheet, useSetup } from "./setupStore.js";
import { SHEET_COMPONENTS } from "./sheets.js";
import { SheetSkeleton } from "./parts.jsx";
import "./setup.css";
import { tx } from "../../i18n/index.js";

export default function SetupFlow() {
  const { sheet } = useParams();
  const nav = useNavigate();
  const loc = useLocation();
  const { isManager } = useAuth() || {};
  const { view, settings, error } = useSetup(!!isManager);
  const current = isSheet(sheet) ? sheet : null;
  // a sheet this workspace does not offer (the Team sheet outside a hosted workspace): on to the next one
  const offered = !current || !view || sheetShown(current, view);
  const visited = useRef("");
  const resumed = useRef(false);   // a bare /setup's resume is followed once, when the view first arrives — never a later jump
  useEffect(() => {   // the server remembers the sheet the admin is on, so a later visit resumes here
    if (!current || !offered || !isManager || visited.current === current) return;
    visited.current = current;
    markSheet(current, "visit").catch(() => {});
  }, [current, offered, isManager]);
  const firstFocus = useRef(true);
  const lastShown = useRef(null);
  useEffect(() => {   // a new sheet starts at the top, its title announced (not on the first load: the name field has focus)
    window.scrollTo?.({ top: 0 });
    document.querySelector(".ot-content")?.scrollTo?.({ top: 0 });
    if (firstFocus.current || !lastShown.current) { firstFocus.current = false; lastShown.current = current; return; }
    lastShown.current = current;
    const h = document.querySelector(".setup-page .set-sheet-title");
    if (h) { h.setAttribute("tabindex", "-1"); h.focus({ preventScroll: true }); }
  }, [current]);

  // on a laptop or a phone the index is a sideways strip: keep the current sheet in view (once the sheet has drawn —
  // a first load shows the skeleton before the strip exists)
  const drawn = !!(view && settings);
  useEffect(() => {
    if (!drawn) return;
    requestAnimationFrame(() => {
      const strip = document.querySelector(".setup-page .set-sheet-index");
      const cur = strip?.querySelector('[aria-current="page"]');
      if (strip && cur && strip.scrollWidth > strip.clientWidth) strip.scrollLeft = cur.offsetLeft - strip.offsetLeft - (strip.clientWidth - cur.offsetWidth) / 2;
    });
  }, [current, drawn]);

  const flow = useMemo(() => {
    const go = (id) => { if (id) nav(`/setup/${id}`); else nav("/"); };
    const skips = hiddenSheets(view);
    return {
      mode: "setup", view, settings, indexLabel: tx("Setup sheets"),
      steps: sheetIndexItems(view),
      select: (id) => go(id), go, prev: (id) => prevSheet(id, skips),
      async done(id, { to } = {}) {
        try { await markSheet(id, "saved"); } catch (e) { toast(e.message, { tone: "danger" }); return; }
        go(to || nextSheet(id, skips));
      },
      async skip(id) {
        try { await markSheet(id, "skipped"); } catch { /* skipping never blocks */ }
        toast(tx("{{label}} skipped. It stays on your Setup list.", { label: SHEETS.find((s) => s.id === id)?.label }), { tone: "info", key: "setup-skip" });
        go(nextSheet(id, skips));
      },
    };
  }, [view, settings, nav]);

  if (!isManager) return (
    <div className="setup-page set-grid"><div className="setup-denied">
      <h1 className="set-sheet-title">{tx("Company setup")}</h1>
      <p className="setup-p">{tx("Your company admin sets up the company: its trades, prices, markups and proposal. You can start bidding with what they have set.")}</p>
      <Link className="ot-btn ot-btn-primary" to="/">{tx("Go to projects")}</Link>
    </div></div>
  );
  // a bare /setup: straight to a real sheet, then on to the one to resume once the server's view is in (#78)
  const redirect = setupRedirect({ sheet, view, resumeAsked: !!loc.state?.setupResume && !resumed.current });
  if (view) resumed.current = true;
  if (redirect) return <Navigate replace to={redirect} state={!view && !current ? { setupResume: true } : undefined} />;
  if (!offered) return <Navigate replace to={`/setup/${nextSheet(current, hiddenSheets(view)) || "first_bid"}`} />;
  const Sheet = current ? SHEET_COMPONENTS[current] : null;
  // the ONE setup count (company_setup.view progress): the same number as the sidebar, the dashboard checklist,
  // Library › Setup and Settings › Company (e2e P1-3). It counts steps, not sheets, and says which sheets share one.
  const progress = view?.progress || { done: 0, total: 0 };
  const said = setupProgress(view);
  return (
    <div className="setup-page set-grid" data-sheet={current || ""}>
      <div className="setup-top">
        <span className="setup-top-progress" aria-live="polite">{said ? <>{tx("Setup ·")}{" "}{said.text}<span className="setup-top-note"> · {said.note}</span></> : ""}</span>
        {/* the drafting-line progress: a rule that draws in as steps are done */}
        <span className="setup-top-rule" aria-hidden="true" style={{ "--setup-done": progress.total ? progress.done / progress.total : 0 }} />
        <Link className="ot-btn ot-btn-sm ot-btn-ghost setup-top-exit" to="/" title={tx("Everything you saved is kept; the dashboard's Setup list brings you back")}>{tx("Finish later")}</Link>
      </div>
      {error && !view ? <div className="setup-denied"><p className="setup-error" role="alert">{error}</p>
        <button type="button" className="ot-btn" onClick={() => window.location.reload()}>{tx("Try again")}</button></div>
        : !view || !settings || !Sheet ? <div className="setup-loading"><h1 className="set-sheet-title">{tx("Company setup")}</h1><SheetSkeleton rows={6} /></div>
        : <Sheet key={current} flow={flow} />}
    </div>
  );
}
