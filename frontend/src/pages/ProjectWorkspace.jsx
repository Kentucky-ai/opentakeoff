// A project is its canvas (owner, 2026-12-09: "when you click a project it should just take you to the canvas"). This is
// the one page of a project. It has two tabs, in the canvas's top bar: Canvas and Estimate. The canvas is always
// mounted; the Estimate lies over it, under the top bar, so flipping never reloads either. Everything else the project
// holds (pages/ProjectDetail.jsx: Documents, Proposal, Questions, Purchasing, Settings, Scope, Activity) opens on the
// Estimate, from its tabs; never over the canvas. The hash names what is open:
//   /projects/<id>/canvas             the canvas
//   /projects/<id>/canvas#estimate    the estimate
//   /projects/<id>/canvas#documents   Documents, on the Estimate
// The old project page's addresses (/projects/<id>, /projects/<id>#bid-send, …) are served by this same component and
// replaced with the address above (lib/projectNav.js projectAddress), so nothing reloads on the way.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import TakeoffCanvas from "./TakeoffCanvas.jsx";
import ProjectDetail from "./ProjectDetail.jsx";
import NotFound from "./NotFound.jsx";
import { api } from "../api.js";
import { panelFromHash, projectAddress, sheetOrigin } from "../lib/projectNav.js";
import { useProjectRequest } from "../lib/projectSummary.js";

// how long the canvas has the page to itself before the project's pages load behind it (their figures feed the project
// menu, and the first flip to Estimate is then already drawn)
const WARM_MS = 2500;

export default function ProjectWorkspace() {
  const { id } = useParams();
  const loc = useLocation();
  const nav = useNavigate();
  const stage = panelFromHash(loc.hash)?.stage || "";
  // the tab underneath: the canvas, or the estimate. A sheet (any other page) keeps the tab it was opened over.
  // A project's other pages (Documents, Questions, Purchasing, Proposal, Activity, Scope, Settings) are the Estimate
  // screen's tabs (owner 2026-12-11: "They click estimate then you see tabs on the right that have the rest of the
  // project details"): whichever way a page is asked for, it opens on the Estimate, never over the canvas.
  const base = stage ? "estimate" : "canvas";
  const sheet = stage && stage !== "estimate" ? stage : "";
  const open = base === "estimate" || !!sheet;   // something of the project covers the canvas
  const asked = useProjectRequest(id);            // the top bar asked for the project panel or the checklist
  // where an open page closes to: the canvas when it was asked for from the canvas (lib/projectNav.js sheetOrigin)
  const trail = useRef(null);
  if (!trail.current || trail.current.id !== id || trail.current.base !== base || trail.current.sheet !== sheet) {
    const prev = trail.current && trail.current.id === id ? trail.current : null;
    trail.current = { id, base, sheet, origin: sheetOrigin(prev?.origin || "", prev, { base, sheet }) };
  }
  const closeTo = trail.current.origin;
  const onCanvasRoute = /\/canvas\/?$/.test(loc.pathname);

  // an address of the old project page: same component, new address (no reload, Back skips it)
  useEffect(() => {
    if (!onCanvasRoute) nav(projectAddress(id, { search: loc.search, hash: loc.hash }), { replace: true });
  }, [onCanvasRoute, id, loc.search, loc.hash, nav]);

  // The canvas reads its ?sheet / ?review / ?focus address once, as it opens. A link that lands on the canvas with such
  // an address while the canvas is already up (Show on canvas, a readiness fix, a source sheet) opens it afresh, as
  // arriving from the project page always did; flipping back from a page (no address) keeps it exactly as it was left.
  const [canvasKey, setCanvasKey] = useState(0);
  const seen = useRef({ id, key: loc.key });
  useEffect(() => {
    if (seen.current.id !== id) { seen.current = { id, key: loc.key }; return; }
    if (seen.current.key === loc.key) return;
    seen.current.key = loc.key;
    if (onCanvasRoute && !open && loc.search) setCanvasKey((k) => k + 1);
  }, [id, loc.key, loc.search, onCanvasRoute, open]);

  // the project's pages mount on first use, or shortly after the canvas when nothing asked for them
  const [warm, setWarm] = useState({ id, on: open });
  const pagesOn = warm.id === id && warm.on;
  useEffect(() => {
    if (warm.id === id && warm.on) return undefined;
    if (open || asked) { setWarm({ id, on: true }); return undefined; }
    if (warm.id !== id) setWarm({ id, on: false });
    const t = setTimeout(() => setWarm({ id, on: true }), WARM_MS);
    return () => clearTimeout(t);
  }, [id, open, asked, warm]);

  // the canvas's single-key shortcuts stand down while a page covers it (TakeoffCanvas reads this)
  useEffect(() => {
    document.body.toggleAttribute("data-project-covers", open);
    return () => document.body.removeAttribute("data-project-covers");
  }, [open]);

  // the pages sit under the canvas's top bar, whatever its height (compact bar, a lock notice above it)
  const rootRef = useRef(null);
  const [top, setTop] = useState(0);
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return undefined;
    let bar = null;
    const ro = new ResizeObserver(() => measure());
    const measure = () => {
      const now = root.querySelector("[data-topbar]");
      if (now !== bar) { if (bar) ro.unobserve(bar); bar = now; if (bar) ro.observe(bar); }
      setTop(bar ? Math.max(0, Math.round(bar.getBoundingClientRect().bottom - root.getBoundingClientRect().top)) : 0);
    };
    ro.observe(root);
    measure();
    const mo = new MutationObserver(measure);   // the bar remounts with the canvas, and leaves in focus mode
    mo.observe(root, { childList: true, subtree: false });
    const cv = root.querySelector(".cv-root");
    if (cv) mo.observe(cv, { childList: true });
    return () => { ro.disconnect(); mo.disconnect(); };
  }, [canvasKey, id, open]);

  // A project that does not exist is the app's 404 page, as any other address with nothing behind it: the canvas shell
  // read "project not found · Try again" with a live Add condition (live test 82). Only a 404 says so; a failed
  // request of any other kind leaves the canvas to say what it can.
  const [missing, setMissing] = useState("");
  useEffect(() => {
    let live = true;
    api.getProject(id).then(() => { if (live) setMissing(""); }).catch((e) => { if (live && e?.status === 404) setMissing(id); });
    return () => { live = false; };
  }, [id]);
  if (missing && missing === id) return <NotFound what="project" />;

  return (
    <div ref={rootRef} className="pcw" data-base={base} data-sheet={sheet || undefined}>
      <TakeoffCanvas key={`${id}:${canvasKey}`} projectBase={base} projectSheet={sheet} />
      {pagesOn && <ProjectDetail key={id} base={base} sheet={sheet} closeTo={closeTo} top={top} request={asked} />}
    </div>
  );
}
