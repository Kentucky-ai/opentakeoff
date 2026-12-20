// The app shell: the workspace sidebar (brand, the company's workspace, search, nav, the
// signed-in seat's menu) + a slim topbar. Routed pages render in the outlet.
//
// Width tiers: desktop shows the full sidebar (the seat can rail it); under 1100px it rails
// to icons by itself so a tablet keeps its width for the page; under 760px it becomes an
// overlay drawer behind a menu button. The takeoff canvas rails it too (below).
import { syncUiPrefs } from "../lib/uiPrefs.js";
import { lazy, Suspense, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { OpenTakeoffMark, OpenTakeoffWordmark } from "../brand/marks.jsx";
import { Icon } from "../brand/icons.jsx";
import Assistant from "./assistant/Assistant.jsx";
import ErrorBoundary from "./ErrorBoundary.jsx";
import { useProduct } from "../product.jsx";
import FeedbackWidget, { openFeedback } from "./FeedbackWidget.jsx";
import SupportPanel, { openSupport } from "./SupportPanel.jsx";
import AnnouncementModal from "./AnnouncementModal.jsx";
import CompanySetup, { aiStepGo, isStepRequest, loadSetupRemaining, needsSetup, STEP_NEED, SETUP_DONE_EVENT, SETUP_OPEN_EVENT, SETUP_PROGRESS_EVENT } from "./CompanySetup.jsx";
import { toast } from "../lib/toast.js";
import "../styles/intake.css";
import "../styles/platform.css";   // R4: the platform outside the canvas, in the canvas's language
import CommandPalette from "./CommandPalette.jsx";
import AccountChip from "./AccountChip.jsx";
import FirstRunAccount from "./FirstRunAccount.jsx";
import NotificationBell from "./NotificationBell.jsx";
import LanguageMenu from "./LanguageMenu.jsx";
import Login from "../pages/Login.jsx";
import { useAuth } from "../auth.jsx";
import { getShellSlot, subscribeShellSlot } from "../lib/shellSlot.js";
import { setAssistantSlot } from "../lib/assistantSlot.js";
import { api } from "../api.js";
import { memberColor } from "../lib/identityColor.js";
import { useTeamColors } from "../hooks/useTeamColors.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { useAppearance, followsSystem } from "../lib/workspaceAppearance.js";
import { useCompanyName, useCompanyLogo, companyNameChanged } from "../lib/companyName.js";
import { useAccount, signOut as accountSignOut, startSignIn } from "../lib/account.js";
import { companyRole } from "../lib/signedInAs.js";
import { companyToAdopt, isLocalStandIn, sidebarPerson } from "../lib/sidebarIdentity.js";
import { getFocusMode, onFocusModeChange } from "../lib/focusMode.js";
import { platformShortcut } from "../lib/canvasFeedback.js";
import { useMarketplaceOpen } from "../lib/marketplace.js";
import { noteAppRoute } from "../lib/portal.js";
import { useHostedWorkspace } from "../lib/hostedWorkspace.js";
import { tx } from "../i18n/index.js";
import { usePlatformComponent } from "../lib/moduleHost.js";

// The setup guide. A private build compiles it in (frontend/src/guide, through this optional glob); otherwise (the open-source app)
// the Kentucky AI platform serves it as a module once the person is signed in and has accepted its Terms (lib/platformModules.js,
// lib/moduleHost.js), and without either the app keeps its setup checklist alone. GUIDE_STATUS is its answer to "can I run?": when
// it can't (no flow, not signed in to Kentucky AI), the first-run setup dialog opens as before.
const GUIDE = Object.values(import.meta.glob("../guide/GuideHost.jsx"))[0];   // public-build: optional
const LocalGuide = GUIDE ? lazy(GUIDE) : null;
export const GUIDE_OPEN = "ot:guide-open";
export const GUIDE_STATUS = "ot:guide-status";
const openGuide = () => window.dispatchEvent(new CustomEvent(GUIDE_OPEN, { detail: { from: "menu" } }));

const ROLE_LABEL = { precon_manager: tx("Admin"), estimator: tx("Estimator"), lead: tx("Lead"), owner: tx("Owner") };

// The bundle this tab is actually running — from the module script Vite emitted.
// (import.meta.url can point at a chunk after code-splitting; the script tag can't.)
const runningBundle = () =>
  (document.querySelector('script[type="module"][src*="/assets/index-"]')?.getAttribute("src") || "").split("/").pop();

// Quiet update watcher: when the server's built bundle differs from the one this
// tab is running, surface a refresh chip. Long-lived SPA tabs otherwise keep
// running pre-deploy code indefinitely.
function useUpdateAvailable() {
  const [stale, setStale] = useState(false);
  useEffect(() => {
    const mine = runningBundle();
    if (!mine) return;
    let off = false;
    const check = () => api.health().then((h) => {
      if (!off && h.ui && h.ui !== mine) setStale(true);
    }).catch(() => {});   // transient network noise never shows the chip
    const t = setInterval(check, 5 * 60 * 1000);
    const onVis = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", onVis);
    check();
    return () => { off = true; clearInterval(t); document.removeEventListener("visibilitychange", onVis); };
  }, []);
  return stale;
}

// Viewport width tier, live: "roomy" ≥ 1280, "wide" 1100–1279, "narrow" 760–1099 (tablet), "phone" < 760. Inside a
// project the sidebar rails itself below 1280 (the project has its own stage index and title block to fit).
function useWidthTier() {
  const read = () => (window.innerWidth < 760 ? "phone" : window.innerWidth < 1100 ? "narrow" : window.innerWidth < 1280 ? "wide" : "roomy");
  const [tier, setTier] = useState(read);
  useEffect(() => {
    const on = () => setTier(read());
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return tier;
}

const initials = (s) => String(s || "").split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join("") || "?";

function NavItem({ to, onClick, icon, label, hint, active, rail, tour, badge, about }) {
  const inner = (<>
    <span style={{ position: "relative", display: "inline-flex" }}>
      <Icon name={icon} size={18} />
      {badge > 0 && rail && <span aria-hidden="true" style={{ position: "absolute", top: -3, right: -4, width: 8, height: 8, borderRadius: 4, background: "var(--c-danger)" }} />}
    </span>
    <span className="ot-nav-text">{label}</span>
    {badge > 0 && !rail && <span className="ot-badge is-danger" style={{ marginLeft: "auto" }} aria-label={`${badge} unread`}>{badge}</span>}
    {hint && <span className="ot-kbd" aria-hidden="true">{hint}</span>}
  </>);
  const common = { className: "ot-nav-item", "aria-current": active ? "page" : undefined, title: rail ? (about ? `${label}: ${about}` : label) : about, "aria-label": rail ? label : undefined, "data-tour": tour };
  return onClick
    ? <button type="button" onClick={onClick} {...common}>{inner}</button>
    : <Link to={to} {...common}>{inner}</Link>;
}

function NavGroup({ label, children }) {
  return (
    <div className="ot-nav-group" role="group" aria-label={label}>
      {label && <div className="ot-nav-label">{label}</div>}
      {children}
    </div>
  );
}

// The signed-in seat's menu: account, company, help, theme, sign out. Arrow keys move,
// Esc closes and returns focus to the button.
function UserMenu({ person, roleText, isAdmin, onClose, onSignOut, anchorRef, color }) {
  const nav = useNavigate();
  const ref = useRef(null);
  const [appearance, setAppearance] = useAppearance();
  const [, rerender] = useState(0);   // "System" can leave the resolved look unchanged — re-read followsSystem()
  const sys = followsSystem();
  useEffect(() => {
    const items = () => [...(ref.current?.querySelectorAll("[data-menu-item]") || [])];
    items()[0]?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); onClose(); anchorRef.current?.focus(); return; }
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const list = items(); const i = list.indexOf(document.activeElement);
        list[(i + (e.key === "ArrowDown" ? 1 : -1) + list.length) % list.length]?.focus();
      }
    };
    const onDown = (e) => { if (!ref.current?.contains(e.target) && !anchorRef.current?.contains(e.target)) onClose(); };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, [onClose, anchorRef]);
  const go = (to) => { onClose(); nav(to); };
  // every look the workspace has (Settings → My account offers the same three, with System to follow the computer)
  const themeOpts = [["light", "Light", "sun"], ["graphite", "Dark", "moon"], ["hud", "Deep dark", "moon"], ["system", "System", "monitor"]];
  const themeNow = sys ? "system" : appearance;
  return (
    <div ref={ref} className="ot-menu" role="menu" aria-label={tx("Account")}>
      <div className="ot-menu-head">
        <span className="ot-avatar is-lg" aria-hidden="true" style={color ? { background: color, color: "#fff" } : undefined}>{initials(person.name)}</span>
        <span style={{ minWidth: 0 }}>
          <span className="ot-user-name" style={{ display: "block" }}>{person.name}</span>
          <span className="ot-user-role">{roleText}</span>
          {person.account && <span className="ot-user-ka" data-state={person.state}><span className="ot-ka-dot" aria-hidden="true" />
            {person.state === "offline" ? tx("Kentucky AI · offline") : person.company ? tx("Kentucky AI · {{company}}", { company: person.company }) : tx("Signed in to Kentucky AI")}</span>}
        </span>
      </div>
      <div className="ot-menu-sep" />
      <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => go("/library#account")}><Icon name="user" size={17} />{tx("My settings")}</button>
      {person.account && <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => go("/library#account-ai")}><Icon name="sparkle" size={17} />{tx("Kentucky AI account")}</button>}
      {isAdmin && <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => go("/library#company")}><Icon name="building" size={17} />{tx("Company settings")}</button>}
      <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => go("/library")}><Icon name="library" size={17} />{tx("Library")}</button>
      <div className="ot-menu-sep" />
      <div className="ot-menu-label">{tx("Theme")}</div>
      <div style={{ padding: "4px 6px 6px" }}>
        <div className="ot-seg ot-theme-seg" role="radiogroup" aria-label={tx("Theme")} style={{ width: "100%", display: "grid", gridTemplateColumns: "1fr 1fr" }}>
          {themeOpts.map(([v, label, icon]) => (
            <button key={v} type="button" role="radio" aria-checked={themeNow === v} aria-pressed={themeNow === v} data-menu-item
              onClick={() => { setAppearance(v); rerender((n) => n + 1); }} style={{ justifyContent: "center", fontSize: 13 }}>
              <Icon name={icon} size={15} />{label}
            </button>
          ))}
        </div>
      </div>
      <div className="ot-menu-sep" />
      <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => go("/guide")}><Icon name="help" size={17} />{tx("Help & user guide")}<span className="ot-menu-hint">?</span></button>
      <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => go("/about")}><Icon name="info" size={17} />{tx("About OpenTakeoff")}</button>
      <div className="ot-menu-sep" />
      <button type="button" role="menuitem" data-menu-item className="ot-menu-item" onClick={() => { onClose(); onSignOut(); }}><Icon name="logout" size={17} />{tx("Sign out")}</button>
    </div>
  );
}

export default function Shell() {
  const loc = useLocation();
  const nav = useNavigate();
  const marketOpen = useMarketplaceOpen();   // Marketplace nav hidden until it opens (lib/marketplace.js)
  const [appearance] = useAppearance();
  const savedCompanyName = useCompanyName();   // the workspace's company setting (lib/companyName.js) — never a hard-coded name
  const prod = useProduct();
  const companyLogo = useCompanyLogo();
  const { user, signedIn, isManager, isOwner, logout, mode: authMode } = useAuth();
  // Team (the manager rollup at /dashboard) is a hosted workspace's only (lib/hostedWorkspace.js; owner 2026-12-08: "Team isn't even a
  // thing in our app anymore"): the desktop app shows no Team in the sidebar. The page and its route are kept for a hosted version.
  const hosted = useHostedWorkspace();
  const isAdmin = isManager;
  const platformGuide = usePlatformComponent("guide", !LocalGuide && !!signedIn);
  const GuideHost = LocalGuide || platformGuide.Component;
  const guideWait = !LocalGuide && platformGuide.status === "loading";   // the platform has not said yet whether it serves the guide   // the tenant admin seat is the precon_manager role (backend _require_tenant_admin)
  // One company, one person (lib/sidebarIdentity.js): signed in to Kentucky AI, a workspace still on a default name
  // ("Pat's Space", none yet) takes the account's company — saved once, so bids and the title bar carry it too — and the
  // person row is the account's person and company role, with the signed-in dot; the separate account card goes.
  const account = useAccount();
  // Free use needs no account (founder 2026-11-30), so the nudge to create one is a row on the Finish setup list, not a
  // wall: shown while this app is signed out of Kentucky AI and the welcome card has been answered.
  const accountSigned = account.state === "signed_in" || account.state === "offline";
  const accountStep = !!(account.loaded && account.available && !accountSigned && !account.first_run);
  const welcomeOpen = !!(account.loaded && account.available && !accountSigned && (account.required || account.first_run));
  const adopt = companyToAdopt(savedCompanyName, account);
  const adopted = useRef("");
  useEffect(() => {
    if (!adopt || !isAdmin || adopted.current === adopt) return;
    adopted.current = adopt;
    api.saveSettings({ company_name: adopt }).then(() => companyNameChanged(adopt)).catch(() => { /* a seat that may not save: shown, not stored */ });
  }, [adopt, isAdmin]);
  const companyName = adopt || savedCompanyName;
  // the saved company name wins over the sign-in's: a rename in Settings shows at once (companyNameChanged) and after reload
  const seat = sidebarPerson(user, account, companyName);
  const person = isLocalStandIn(seat.name) ? { ...seat, name: tx("Local estimator") } : seat;
  const companyLabel = companyName || prod.tenant || `${prod.name} workspace`;
  // Your own avatar wears your identity colour — the one teammates see on your cursor, tints and avatar (inside a project
  // the colour the project assigned you; elsewhere the same stable fallback), never the brand teal (FINAL2 run)
  const shellProject = /^\/projects\/([^/?#]+)/.exec(loc.pathname)?.[1];
  const myTeam = useTeamColors(shellProject && shellProject !== "new" ? decodeURIComponent(shellProject) : "", !!signedIn && !!user?.user_id);   // the project team and its colours need a stable account identity: a local seat has none, so it never asks
  const myId = user?.user_id || "";
  const myColor = myId ? memberColor(myId, myTeam) : null;

  const tier = useWidthTier();
  const [collapsed, setCollapsed] = useState(() => { try { return localStorage.getItem("ot.sidebar.rail") === "1"; } catch { return false; } });
  const [narrowOpen, setNarrowOpen] = useState(false);   // tablet: the seat expanded the auto-railed sidebar
  const [drawerOpen, setDrawerOpen] = useState(false);   // phone: overlay drawer
  const [menuOpen, setMenuOpen] = useState(false);
  const userBtnRef = useRef(null);
  const [showLogin, setShowLogin] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  // A new workspace's admin is walked through company setup first: by the setup guide where it runs, else by the
  // first-run dialog (CompanySetup.jsx). Settings → Company reopens setup through SETUP_OPEN_EVENT.
  // First run asks only for the company name and trades (CompanySetup mode "quick"); the rest is the "Finish setup"
  // checklist in the sidebar (setupRemaining) and inline prompts where each step first matters.
  const [setupOpen, setSetupOpen] = useState(false);
  const [setupMode, setSetupMode] = useState("full");
  const [setupStart, setSetupStart] = useState(null);   // a step the checklist or a prompt asked for
  const [setupDraft, setSetupDraft] = useState(null);   // fields the assistant gathered in chat
  const [setupChecked, setSetupChecked] = useState(false);
  const [setupLeft, setSetupLeft] = useState([]);       // steps still to do, for the sidebar checklist
  const [setupListOpen, setSetupListOpen] = useState(false);
  useEffect(() => {
    if (signedIn) syncUiPrefs();   // choices kept on disk (Hide the tour and sample project) back into this browser
  }, [signedIn]);
  useEffect(() => {
    if (!signedIn) return undefined;
    // the first-visit rule: the dashboard, in a browser that has not seen it (e2e seats preset spline_tour_seen)
    let seen = false;
    try { seen = !!localStorage.getItem("spline_tour_seen"); } catch { /* storage blocked */ }
    if (!isAdmin || loc.pathname !== "/" || seen) { setSetupChecked(true); return undefined; }
    let live = true;
    // only while the person is still on the dashboard: a new company's first landing moves them to a blank canvas, and the
    // guide's late answer (it waits on the Kentucky AI sign-in) must not pull them off it into setup
    const quick = () => (window.location.pathname !== "/" ? Promise.resolve().then(() => live && setSetupChecked(true))
      : api.getSettings().then((s) => { if (live && window.location.pathname === "/" && needsSetup(s)) { setSetupMode("quick"); setSetupOpen(true); } }).catch(() => {}).finally(() => live && setSetupChecked(true)));
    if (guideWait) return () => { live = false; };
    if (!GuideHost) { quick(); return () => { live = false; }; }
    // the guide runs setup; only when it says it can't does the dialog open (it answers once, also to a late listener)
    const onStatus = (e) => { if (e?.detail?.enabled === false) quick(); else if (live) setSetupChecked(true); };
    if (window.__otGuideStatus) onStatus({ detail: window.__otGuideStatus });
    window.addEventListener(GUIDE_STATUS, onStatus);
    const late = setTimeout(() => { if (!window.__otGuideStatus) quick(); }, 15000);   // the guide never loaded
    return () => { live = false; clearTimeout(late); window.removeEventListener(GUIDE_STATUS, onStatus); };
  }, [signedIn, isAdmin, guideWait, !!GuideHost]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const open = (e) => {
      if (!isAdmin) return;
      const d = e?.detail || null;
      if (isStepRequest(d)) { setSetupStart(d.step); setSetupDraft(null); } else { setSetupStart(null); setSetupDraft(d); }
      setSetupMode("full"); setSetupOpen(true);
    };
    window.addEventListener(SETUP_OPEN_EVENT, open);
    return () => window.removeEventListener(SETUP_OPEN_EVENT, open);
  }, [isAdmin]);
  useEffect(() => {
    if (!signedIn || !isAdmin) { setSetupLeft([]); return undefined; }
    let live = true;
    // the same steps the setup dialog walks (Email only where there is something to connect)
    const load = () => loadSetupRemaining().then((left) => { if (live) setSetupLeft(left); });   // the dashboard checklist's own open items
    load();
    window.addEventListener(SETUP_PROGRESS_EVENT, load);
    window.addEventListener(SETUP_DONE_EVENT, load);
    return () => { live = false; window.removeEventListener(SETUP_PROGRESS_EVENT, load); window.removeEventListener(SETUP_DONE_EVENT, load); };
    // recount on each page: a project made on New project or a rate typed in Library ticks its step (e2e P1-3)
  }, [signedIn, isAdmin, authMode, loc.pathname]);
  const updateReady = useUpdateAvailable();

  // The takeoff-canvas route has NO topbar row — the canvas is where vertical px
  // are scarce (13" laptops), and the railed sidebar already carries New project
  // and ⌘K. What only this row held (workspace look, the new-build chip) portals
  // into the canvas's own panel row through lib/shellSlot.js; with no slot up
  // (focus mode, a loading screen) the chip floats instead. Every other page
  // keeps the full chrome. The canvas page broadcasts focus via lib/focusMode.js.
  const [canvasFocus, setCanvasFocus] = useState(getFocusMode);
  useEffect(() => onFocusModeChange(setCanvasFocus), []);
  const onCanvas = /^\/projects\/[^/]+\/canvas/.test(loc.pathname);
  const hideTopbar = onCanvas;
  const shellSlot = useSyncExternalStore(subscribeShellSlot, getShellSlot);
  // On the canvas the sidebar drops to its icon rail (horizontal px are as scarce as
  // vertical ones), and focus mode hides it outright — the canvas toolbar keeps
  // "← Project" and ⌘K opens the palette, so nothing is stranded. Entering the canvas
  // rails it; leaving restores whatever the seat had (the real state is set, so the
  // toggle stays honest on the canvas).
  // On the canvas the seat can also put the navigation away altogether (Ctrl/⌘ \\, the rail's Hide button, or the
  // canvas bar's Show navigation button) — remembered per browser, separate from focus mode.
  const [canvasNavHidden, setCanvasNavHidden] = useState(() => { try { return localStorage.getItem("ot.sidebar.canvasHidden") === "1"; } catch { return false; } });
  useEffect(() => { try { localStorage.setItem("ot.sidebar.canvasHidden", canvasNavHidden ? "1" : "0"); } catch { /* private mode */ } }, [canvasNavHidden]);
  useEffect(() => {
    const onToggle = (e) => setCanvasNavHidden((v) => (typeof e.detail?.hidden === "boolean" ? e.detail.hidden : !v));
    window.addEventListener("otp:canvas-nav", onToggle);
    return () => window.removeEventListener("otp:canvas-nav", onToggle);
  }, []);
  useEffect(() => {
    if (!onCanvas) return undefined;
    const onKey = (e) => { if ((e.metaKey || e.ctrlKey) && !e.altKey && e.key === "\\") { e.preventDefault(); setCanvasNavHidden((v) => !v); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCanvas]);
  const hideSidebar = onCanvas && (canvasFocus || canvasNavHidden);
  // the canvas bar shows its Show navigation button only while the seat has put the navigation away
  useEffect(() => {
    document.body.toggleAttribute("data-canvas-nav-hidden", !!(onCanvas && canvasNavHidden && !canvasFocus));
    return () => document.body.removeAttribute("data-canvas-nav-hidden");
  }, [onCanvas, canvasNavHidden, canvasFocus]);
  const preCanvas = useRef(null);
  useEffect(() => {
    if (onCanvas) {
      if (preCanvas.current === null) { preCanvas.current = collapsed; setCollapsed(true); }
    } else if (preCanvas.current !== null) {
      setCollapsed(preCanvas.current); preCanvas.current = null;
    }
  }, [onCanvas]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (preCanvas.current !== null) return;   // the canvas's forced rail is not a preference
    try { localStorage.setItem("ot.sidebar.rail", collapsed ? "1" : "0"); } catch { /* private mode */ }
  }, [collapsed]);
  // The app page the person is on, for the Marketplace's "Return to …" (lib/portal.js noteAppRoute; the Marketplace itself is skipped)
  useEffect(() => { noteAppRoute(`${loc.pathname}${loc.search}${loc.hash}`); }, [loc.pathname, loc.search, loc.hash]);
  // Navigating closes the phone drawer, the tablet expansion and the account menu.
  useEffect(() => { setDrawerOpen(false); setNarrowOpen(false); setMenuOpen(false); }, [loc.pathname, loc.hash]);
  // A new page (not the first load, not a tab switch inside a page): put keyboard and screen-reader focus on its heading so the
  // person is not left on the link they pressed, 20 Tab stops from the content. A page that focused its own field keeps it.
  const firstPath = useRef(loc.pathname);
  useEffect(() => {
    if (firstPath.current === loc.pathname) return undefined;
    firstPath.current = loc.pathname;
    if (onCanvas) return undefined;
    let tries = 0;
    const t = setInterval(() => {
      tries += 1;
      const a = document.activeElement;
      const main = document.getElementById("ot-main");
      if (!main) { if (tries > 20) clearInterval(t); return; }
      const inMain = a && a !== document.body && main.contains(a);
      // a page that put focus on its own field (or opened a dialog) keeps it
      if (inMain && (/^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || a.closest("[data-keep-focus],[role=dialog]"))) { clearInterval(t); return; }
      if (document.querySelector('[aria-modal="true"]')) { clearInterval(t); return; }
      const h = main.querySelector("h1");   // a page that is still loading has no heading yet: wait for it (up to 2 s)
      if (!h && tries < 20) return;
      clearInterval(t);
      const target = h || main;
      if (!target.hasAttribute("tabindex")) target.setAttribute("tabindex", "-1");
      target.focus({ preventScroll: true });
    }, 100);
    return () => clearInterval(t);
  }, [loc.pathname, onCanvas]);

  const phone = tier === "phone";
  // a project page (not the canvas, which rails on its own above) gives the title block and stage index the room below 1280
  const inProject = /^\/projects\/(?!new$)[^/]+\/?$/.test(loc.pathname);
  // the Library has its own section list: below 1280 its price sections rail the sidebar like a project page (e2e4:
  // expanded at 1100 there). Its settings sections (a #hash: Company, Account) do NOT: Settings was the one nav item
  // that collapsed the sidebar (founder test 2026-11-25), and their cards have the room.
  const autoRail = tier === "narrow" || ((inProject || (loc.pathname.startsWith("/library") && !loc.hash)) && tier === "wide");
  const rail = !phone && (collapsed || (autoRail && !narrowOpen));
  const toggleRail = () => (autoRail && !collapsed ? setNarrowOpen((o) => !o) : setCollapsed((c) => !c));

  useEffect(() => {
    function onKey(e) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPaletteOpen((p) => !p); }
      // "?" opens the user guide — ignored while typing in a field.
      else if (e.key === "?" && !/^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName || "") && !e.target?.isContentEditable) { e.preventDefault(); nav("/guide"); }
      else if (e.key === "Escape") setDrawerOpen(false);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const path = loc.pathname;
  // the Inbox badge: polled each minute and refreshed when the Inbox page reads or archives a message
  const [inboxUnread, setInboxUnread] = useState(0);
  useEffect(() => {
    let live = true;
    const poll = () => api.inboxUnread().then((r) => { if (live) setInboxUnread(r.unread || 0); }).catch(() => {});
    poll();
    const stop = pollWhileVisible(poll, 60000);
    window.addEventListener("otp-inbox-changed", poll);
    return () => { live = false; stop(); window.removeEventListener("otp-inbox-changed", poll); };
  }, []);
  const onProjects = path === "/" || (path.startsWith("/projects") && path !== "/projects/new" && path !== "/projects/start");
  // the project's name leads the top bar and the browser tab, so many open tabs can be told apart
  const projectKey = shellProject && shellProject !== "new" && shellProject !== "start" ? decodeURIComponent(shellProject) : "";
  const [projectName, setProjectName] = useState({ id: "", name: "" });
  useEffect(() => {
    if (!projectKey) return undefined;
    let live = true;
    const load = () => api.getProject(projectKey).then((p) => { if (live && p?.name) setProjectName({ id: projectKey, name: p.name }); }).catch(() => {});
    load();
    window.addEventListener("otp-project-renamed", load);
    return () => { live = false; window.removeEventListener("otp-project-renamed", load); };
  }, [projectKey]);
  const currentName = projectKey && projectName.id === projectKey ? projectName.name : "";
  const routeLabel = (path.startsWith("/projects/") && path !== "/projects/new" && path !== "/projects/start" && currentName) ? currentName : path === "/" ? tx("Projects") : path === "/projects/new" || path === "/projects/start" ? tx("New project") : onCanvas ? tx("Takeoff")
    : path.startsWith("/projects/") ? tx("Project") : path === "/owner" ? tx("Company overview") : path === "/dashboard" ? tx("Team")
    : path === "/guide" ? tx("User guide") : path === "/about" ? tx("About") : path.startsWith("/library") ? tx("Library") : path.startsWith("/marketplace") ? tx("Marketplace")
    : path.startsWith("/inbox") ? tx("Inbox") : path.startsWith("/bids") ? tx("Bids") : path.startsWith("/setup") ? tx("Company setup") : "";

  useEffect(() => {
    const base = prod.tenant ? `${prod.tenant} · OpenTakeoff` : "OpenTakeoff";
    document.title = routeLabel && routeLabel !== prod.name ? `${routeLabel} · ${base}` : base;
  }, [routeLabel, prod.tenant, prod.name]);

  // the look controls — on the canvas route they portal into the canvas's panel row
  // (same nodes, same handlers); elsewhere the theme lives in the account menu
  const updateChip = updateReady && (
    <button type="button" className="ot-update-chip" onClick={() => window.location.reload()} title={tx("A newer version is live — reload to pick it up")}>
      <Icon name="sparkle" size={14} />{" "}{tx("New version — refresh")}
    </button>
  );
  const lookControls = (<>
    <LanguageMenu />
    <NotificationBell />
    {updateChip}
  </>);

  const roleText = person.account && person.kaRole ? companyRole(person.kaRole) : ROLE_LABEL[user?.role] || tx("Member");
  // New project's blank canvas (pages/ProjectStart.jsx, the .cv-state drop target) is full-bleed: it lies over the sidebar
  // and the top bar, so those are inert there, out of the Tab order and the accessibility tree (live test 2026-12-15: 20
  // hidden sidebar stops came before Browse files)
  const coveredByPage = path === "/projects/start";
  const sidebarCls = `ot-sidebar ${rail ? "is-rail" : ""} ${hideSidebar ? "is-hidden" : ""} ${phone && drawerOpen ? "is-open" : ""}`;

  return (
    <div className={`ot-shell spline-shell ${appearance !== "classic" ? "premium-workspace spline-premium" : ""}`} data-workspace-look={appearance} data-surface={onCanvas ? "canvas" : "app"}>
      <a href="#ot-main" className="ot-skip-link" onClick={(e) => { e.preventDefault(); const m = document.getElementById("ot-main"); if (m) { m.focus({ preventScroll: true }); m.scrollIntoView?.({ block: "nearest" }); } }}>{tx("Skip to main content")}</a>
      <div className={`ot-scrim ${phone && drawerOpen ? "is-open" : ""}`} onClick={() => setDrawerOpen(false)} aria-hidden="true" />
      <aside className={sidebarCls} aria-label={tx("Workspace navigation")} id="ot-sidebar" inert={coveredByPage || undefined}>
        <div className="ot-side-head">
          <Link to="/" className="ot-brand-link" aria-label={tx("OpenTakeoff — projects")}>
            {rail ? <OpenTakeoffMark tile size={34} /> : <OpenTakeoffMark size={22} />}
            {!rail && <OpenTakeoffWordmark size={21} />}
          </Link>
          {!phone && (
            <button type="button" className="ot-icon-btn" onClick={toggleRail}
              title={rail ? tx("Expand sidebar") : tx("Collapse sidebar")}
              aria-label={rail ? tx("Expand sidebar") : tx("Collapse sidebar")}
              aria-controls="ot-sidebar" aria-expanded={!rail}>
              <Icon name="sidebar" size={17} />
            </button>
          )}
          {rail && !phone && onCanvas && (
            <button type="button" className="ot-icon-btn" onClick={() => setCanvasNavHidden(true)} aria-controls="ot-sidebar"
              title={tx("Hide navigation — more drawing ({{v1}}\\)", { v1: /Mac|iPhone|iPad/.test(navigator.platform || "") ? "⌘" : "Ctrl+" })} aria-label={tx("Hide navigation")}>
              <Icon name="chevronLeft" size={17} />
            </button>
          )}
          {phone && (
            <button type="button" className="ot-icon-btn" onClick={() => setDrawerOpen(false)} aria-label={tx("Close navigation")}><Icon name="close" size={17} /></button>
          )}
        </div>

        <div className="ot-side-scroll">
          {(() => {
            // the company once: its name (or, before it has one, the ask to name it), then what the block opens — never
            // "OpenTakeoff workspace" again under a name that already says it (it was in the block twice and the bar)
            const named = !!(companyName || prod.tenant);
            const inner = (<>
              <span className="ot-monogram" aria-hidden="true">{companyLogo ? <img src={companyLogo} alt="" /> : initials(companyLabel)}</span>
              <span className="ot-workspace-text" style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: 2 }}>
                <span className="ot-workspace-name">{named ? companyLabel : isAdmin ? tx("Name your company") : companyLabel}</span>
                {isAdmin && <span className="ot-workspace-sub">{named ? tx("Company settings") : `${prod.name} workspace`}</span>}
              </span>
            </>);
            return isAdmin
              ? <Link to="/library#company" className="ot-workspace" title={rail ? companyLabel : tx("Company settings")} aria-label={tx("{{companyLabel}} — company settings", { companyLabel })}>{inner}</Link>
              : <div className="ot-workspace" title={rail ? companyLabel : undefined}>{inner}</div>;
          })()}

          <button type="button" className="ot-search" onClick={() => setPaletteOpen(true)} aria-label={tx("Search projects, sheets, lines, items and pages ({{platformShortcut}})", { platformShortcut: platformShortcut("⌘K") })} aria-keyshortcuts="Control+K Meta+K" title={rail ? tx("Search ({{platformShortcut}})", { platformShortcut: platformShortcut("⌘K") }) : undefined}>
            <Icon name="search" size={16} />
            {!rail && <><span>{tx("Search…")}</span><span className="ot-kbd" aria-hidden="true">{platformShortcut("⌘K")}</span></>}
          </button>

          <NavGroup>
            <NavItem to="/projects/start" icon="plus" label={tx("New project")} active={path === "/projects/new" || path === "/projects/start"} rail={rail} />
            <NavItem to="/bids" icon="calendar" label={tx("Bids")} about={tx("bid dates, what's sent, won and lost")} active={path.startsWith("/bids")} rail={rail} />
            <NavItem to="/" icon="folder" label={tx("Projects")} about={tx("every project's takeoff and estimate")} active={onProjects} rail={rail} />
            {marketOpen && <NavItem to="/marketplace" icon="product" tour="nav-marketplace" label={tx("Marketplace")} about={tx("Kentucky AI extensions and models")} active={path.startsWith("/marketplace")} rail={rail} />}
          </NavGroup>

          {((isAdmin && setupLeft.length > 0) || accountStep) && (() => {
            const left = (isAdmin ? setupLeft.length : 0) + (accountStep ? 1 : 0);
            return (
            <NavGroup label={rail ? undefined : tx("Finish setup")}>
              <NavItem onClick={() => setSetupListOpen((o) => !o)} icon="sparkle" rail={rail}
                label={rail ? tx("Finish setup: {{length}} left", { length: left }) : left === 1 ? tx("1 step left") : tx("{{n}} steps left", { n: left })} />
              {setupListOpen && !rail && (
                <ul className="ot-setup-list" aria-label={tx("Setup still to do")} style={{ padding: "0 var(--sp-2) var(--sp-2)" }}>
                  {accountStep && <li key="account"><button type="button" data-testid="setup-account" onClick={() => { setSetupListOpen(false); startSignIn("create").catch((e) => toast.error(e.message)); }}>
                    <Icon name="plus" size={14} />{tx("Create your free Kentucky AI account")}</button></li>}
                  {isAdmin && setupLeft.map((id) => <li key={id}><button type="button" onClick={() => { setSetupListOpen(false); if (aiStepGo(id, nav)) return; setSetupStart(id); setSetupDraft(null); setSetupMode("full"); setSetupOpen(true); }}>
                    <Icon name="plus" size={14} />{STEP_NEED[id] || id}</button></li>)}
                </ul>
              )}
            </NavGroup>
            );
          })()}

          {/* Company: the overview, the Inbox and the Library — the one home for prices, templates, the company's setup
              and every setting (Settings moved into it), so every seat has the group */}
          <NavGroup label={tx("Company")}>
            {isAdmin && hosted && <NavItem to="/dashboard" icon="team" label={tx("Team")} about={tx("who is estimating what, and AI use")} active={path === "/dashboard"} rail={rail} />}
            {(isOwner || isAdmin) && <NavItem to="/owner" icon="audit" label={tx("Company overview")} active={path === "/owner"} rail={rail} />}
            <NavItem to="/inbox" icon="inbox" label={tx("Inbox")} about={tx("bid invites, addenda and RFI replies")} active={path.startsWith("/inbox")} rail={rail} badge={inboxUnread} />
            <NavItem to="/library" icon="library" label={tx("Library")} about={tx("your prices, assemblies, conditions and templates")} active={path.startsWith("/library")} rail={rail} />
          </NavGroup>

          <NavGroup label={tx("Help")}>
            <NavItem to="/guide" icon="help" label={tx("User guide")} hint="?" active={path === "/guide"} rail={rail} />
            {GuideHost && signedIn && <NavItem onClick={openGuide} icon="sparkle" label={tx("Setup guide")} tour="guide" rail={rail} />}
            {signedIn && <NavItem onClick={() => openFeedback()} icon="feedback" label={tx("Send feedback")} rail={rail} />}
            <NavItem onClick={() => openSupport("sidebar")} icon="help" label={tx("Contact support")} rail={rail} />
          </NavGroup>
        </div>

        <div className="ot-side-foot">
          {/* signed out of Kentucky AI (or refused): the "Sign in with Kentucky AI" entry; signed in, the person row is the account */}
          {signedIn && !person.account && <AccountChip rail={rail} />}
          {signedIn ? (<>
            <button type="button" ref={userBtnRef} className="ot-user-btn" data-user-menu-button aria-haspopup="menu" aria-expanded={menuOpen}
              data-account={person.account ? person.state : undefined}
              onClick={() => setMenuOpen((o) => !o)} title={rail ? `${person.name} · ${roleText}` : person.account && person.company ? tx("Kentucky AI · {{company}}", { company: person.company }) : undefined}
              aria-label={tx("Account menu — {{name}}", { name: person.name })}>
              <span className="ot-avatar-wrap">
                <span className="ot-avatar" aria-hidden="true" style={myColor ? { background: myColor, color: "#fff" } : undefined}>{initials(person.name)}</span>
                {person.account && <span className="ot-ka-dot" data-state={person.state} aria-hidden="true" />}
              </span>
              <span className="ot-user-text">
                <span className="ot-user-name">{person.name}</span>
                <span className="ot-user-role">{roleText}{person.account && person.company && person.company !== companyName ? ` · ${person.company}` : ""}</span>
              </span>
              <span className="ot-user-chev"><Icon name="chevronUpDown" size={16} /></span>
            </button>
            {menuOpen && <UserMenu person={person} roleText={roleText} color={myColor} isAdmin={isAdmin} anchorRef={userBtnRef} onClose={() => setMenuOpen(false)}
              onSignOut={person.account ? () => accountSignOut().catch((e) => toast.error(e.message)) : logout} />}
          </>) : (
            <button type="button" className="ot-btn ot-btn-block" onClick={() => setShowLogin(true)}>{tx("Sign in")}</button>
          )}
        </div>
      </aside>

      {/* ph-mask: session replay hides the text of every page that can show customer data (project, client, price, contact); the guide and About carry none (lib/track.js) */}
      <main className={`ot-main${/^\/(guide|about)(\/|$)/.test(path) ? "" : " ph-mask"}`} id="ot-main" tabIndex={-1}>
        {/* focus mode hides the topbar, but a live deploy must still surface —
            the refresh chip floats over the canvas instead of vanishing */}
        {hideTopbar && !shellSlot && updateReady && (
          <button type="button" className="ot-update-chip is-floating" onClick={() => window.location.reload()} title={tx("A newer version is live — reload to pick it up")}>
            <Icon name="sparkle" size={14} />{" "}{tx("New version — refresh")}
          </button>
        )}
        {hideTopbar && shellSlot && createPortal(lookControls, shellSlot)}
        {!hideTopbar && (
          // The canvas's graphite bar: where you are (a bold title, the company under it), then quiet bar buttons. The
          // page's own next action lives in its title block, so the bar carries no second "New project" (audit 1.2 #5).
          <header className="ot-topbar" inert={coveredByPage || undefined}>
            <button type="button" className="ot-bar-btn ot-menu-toggle" data-icon onClick={() => setDrawerOpen(true)} aria-label={tx("Open navigation")} aria-controls="ot-sidebar" aria-expanded={drawerOpen}>
              <Icon name="menu" size={19} />
            </button>
            <div className="ot-bar-title">
              <b>{routeLabel || prod.name}</b>
              {(companyName || prod.tenant) && <span>{companyLabel}</span>}
            </div>
            <div className="ot-topbar-actions">
              {/* the Assistant's launcher renders here (components/assistant/Assistant.jsx, lib/assistantSlot.js) */}
              <span ref={setAssistantSlot} className="ot-assistant-slot" />
              {updateChip}
              <LanguageMenu />
              <NotificationBell />
              <button type="button" className="ot-bar-btn ot-show-sm" data-icon onClick={() => setPaletteOpen(true)} title={tx("Search ({{platformShortcut}})", { platformShortcut: platformShortcut("⌘K") })} aria-label={tx("Search ({{platformShortcut}})", { platformShortcut: platformShortcut("⌘K") })}><Icon name="search" size={18} /></button>
            </div>
          </header>
        )}
        <div className={`ot-content ${onCanvas ? "spline-canvas-content" : "spline-module-content"}`}>
          {/* resetKey: navigating away from a page that crashed renders the next one */}
          <ErrorBoundary resetKey={path} name="page" label={tx("This page hit an error")} reload><Outlet /></ErrorBoundary>
        </div>
      </main>
      {signedIn && <ErrorBoundary name="assistant" label={tx("The Assistant hit an error")}><Assistant /></ErrorBoundary>}
      <FeedbackWidget />
      <SupportPanel />
      {setupOpen ? <CompanySetup key={setupDraft ? JSON.stringify(setupDraft) : `${setupMode}:${setupStart || ""}`} draft={setupDraft} mode={setupMode} startAt={setupStart}
        onClose={() => { setSetupOpen(false); setSetupDraft(null); setSetupStart(null); }} /> : <AnnouncementModal />}
      {showLogin && <Login onClose={() => setShowLogin(false)} />}
      {signedIn && <FirstRunAccount />}
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onOpenGuide={GuideHost && signedIn ? openGuide : undefined} />
      {GuideHost && signedIn && !welcomeOpen && (
        <ErrorBoundary name="guide" silent><Suspense fallback={null}><GuideHost isAdmin={isAdmin} isOwner={isOwner} setupOpen={setupOpen} /></Suspense></ErrorBoundary>
      )}
    </div>
  );
}
