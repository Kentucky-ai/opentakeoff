import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router";
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/app.css";
import "./styles/premiumWorkspace.css";
import "./styles/premiumApp.css";
import "./styles/canvasPanels.css";
import "./styles/feedback.css";
import "./styles/set.css";
import { initTheme } from "./lib/theme.js";
import { installModalFocus } from "./lib/modalFocus.js";
import { installTabKeys } from "./lib/tabKeys.js";
import { installFocusRescue } from "./lib/focusRescue.js";
import { installSingleKeyGuard } from "./lib/singleKeys.js";
import { initDrawStyle } from "./lib/drawStyles.js";
import { initDraftOutline } from "./lib/draftOutline.js";
import { AuthProvider, useAuth } from "./auth.jsx";
import { ProductProvider } from "./product.jsx";
import Shell from "./components/Shell.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import OwnerDashboard from "./pages/OwnerDashboard.jsx";
import ManagerDashboard from "./pages/ManagerDashboard.jsx";
import NewProject from "./pages/NewProject.jsx";
import ProjectStart from "./pages/ProjectStart.jsx";
import ProjectWorkspace from "./pages/ProjectWorkspace.jsx";
import UserGuide from "./pages/UserGuide.jsx";
import About from "./pages/About.jsx";
import Login from "./pages/Login.jsx";
import Settings from "./pages/Settings.jsx";
import SetupFlow from "./pages/Setup/SetupFlow.jsx";   // /setup/:sheet — company setup sheets (redesign v2 §2)
import Library from "./pages/Library.jsx";
import Marketplace from "./pages/Marketplace.jsx";
import { loadMarketplaceFlag, useMarketplaceOpen } from "./lib/marketplace.js";
import { loadHostedWorkspaceFlag } from "./lib/hostedWorkspace.js";
import { api } from "./api.js";
import { startSignIn } from "./lib/account.js";
import AgentApproval from "./pages/AgentApproval.jsx";
import Inbox from "./pages/Inbox.jsx";
import Bids from "./pages/Bids.jsx";
import NotFound from "./pages/NotFound.jsx";
// Closed until Dec 1 (lib/marketplace.js): an old link lands on a plain line, never an upsell.
function MarketplaceGate() {
  const open = useMarketplaceOpen();
  const intent = new URLSearchParams(window.location.search).get("intent");
  React.useEffect(() => {
    // an old "sign in" link to /marketplace?intent=signin: the native-app sign-in, top-level (never this page's pane)
    // (not a press: after a sign-out the server refuses it; ka_account.begin)
    if (!open && (intent === "signin" || intent === "create")) startSignIn(intent, "", { pressed: false }).catch(() => {});
  }, [open, intent]);
  if (open) return <Marketplace />;
  return (
    <div style={{ padding: 32, maxWidth: 560 }} data-testid="marketplace-closed">
      <h1 style={{ font: "600 20px/1.3 var(--f-display, inherit)", margin: "0 0 8px" }}>{tx("The Marketplace isn't open yet")}</h1>
      <p className="ot-help" style={{ margin: 0 }}>{tx("Takeoff, estimates, proposals and your own AI agent all work now.")}</p>
    </div>
  );
}
const SetGallery = React.lazy(() => import("./pages/SetGallery.jsx"));   // /dev/set — the set foundation gallery
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import { I18nextProvider } from "react-i18next";
import i18n from "./i18n/index.js";
import Toaster from "./components/Toaster.jsx";
import DialogHost from "./components/DialogHost.jsx";
import { tx } from "./i18n/index.js";

// Product analytics start-up (lib/analyticsBoot.js): the Kentucky AI build only, so this glob is empty in the open-source app
// (components record events through lib/track.js, a no-op there).
const ANALYTICS_BOOT = Object.values(import.meta.glob("./lib/analyticsBoot.js"))[0];   // public-build: optional

initTheme();   // index.html set data-theme pre-paint; this keeps it live
{
  const config = api.authConfig();   // one request for both flags
  config.catch(() => {});
  loadMarketplaceFlag(() => config);   // Marketplace closed until the server says open
  loadHostedWorkspaceFlag(() => config);   // Teams (seats, roles, sharing) only in a hosted workspace (lib/hostedWorkspace.js)
}
initDrawStyle();      // drawing-style preference — cross-tab sync via `storage`
initDraftOutline();   // outline-while-drawing preference — same idiom
installTabKeys();   // every [role=tablist]: one Tab stop, arrow keys between tabs
installSingleKeyGuard();   // WCAG 2.1.4: the canvas's bare-letter shortcuts can be switched off
installFocusRescue();   // focus lost to <body> because its element was removed: back to the page heading
installModalFocus();   // every aria-modal dialog: focus in on open, Tab kept inside, focus back to the opener on close
// product analytics: signed-in Kentucky AI accounts only, and only where the account's terms or the person's consent allow it
ANALYTICS_BOOT?.().then((m) => m.startAnalytics()).catch(() => {});

// A deploy replaces the hashed chunks this tab was built against, so its next lazy import 404s
// (vite:preloadError). Reload once to pick up the new build; the stamp stops a reload loop when the
// chunk is genuinely broken, and the error then reaches the page's error boundary.
window.addEventListener("vite:preloadError", (event) => {
  let last = 0;
  try { last = Number(sessionStorage.getItem("otp_preload_reload")) || 0; } catch { /* storage blocked */ }
  if (Date.now() - last < 60_000) return;
  try { sessionStorage.setItem("otp_preload_reload", String(Date.now())); } catch { /* storage blocked */ }
  event.preventDefault();
  window.location.reload();
});

// /projects → / (the Projects dashboard), keeping ?filters and #hash.
function ProjectsAlias() {
  const loc = useLocation();
  return <Navigate to={{ pathname: "/", search: loc.search, hash: loc.hash }} replace />;
}

function Gate() {
  const { loading, mustLogin, isManager, isOwner } = useAuth();
  if (loading) {
    return (
      <div style={{ height: "100vh", display: "flex", alignItems: "center", justifyContent: "center", background: "var(--paper-bright)" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 10, width: 260 }}>
          <div className="skeleton" style={{ height: 14, width: "60%" }} />
          <div className="skeleton" style={{ height: 10, width: "92%" }} />
          <div className="skeleton" style={{ height: 10, width: "78%" }} />
        </div>
      </div>
    );
  }
  // The local app answers /api/me with its signed-in user; only a password-gated server shows the sign-in page.
  if (mustLogin) return <Login />;
  return (
    <ErrorBoundary name="app" label={tx("Something went wrong")} reload><Routes>
      <Route path="/dev/set" element={<React.Suspense fallback={null}><SetGallery /></React.Suspense>} />
      <Route element={<Shell />}>
        <Route path="/" element={<Dashboard />} />
        {/* Every bid in progress and every invitation not started yet, by due date (pages/Bids.jsx). */}
        <Route path="/bids" element={<Bids />} />
        <Route path="/owner" element={(isOwner || isManager) ? <OwnerDashboard /> : <Navigate to="/" replace />} />
        <Route path="/dashboard" element={isManager ? <ManagerDashboard /> : <Navigate to="/" replace />} />
        {/* The dashboard at / is titled Projects: an old link or a typed /projects lands there, filters kept. */}
        <Route path="/projects" element={<ProjectsAlias />} />
        <Route path="/projects/new" element={<NewProject />} />
        <Route path="/projects/start" element={<ProjectStart />} />
        {/* A project is its canvas (pages/ProjectWorkspace.jsx); its other pages open over it by hash. The old project
            page's address is the same element, which replaces it with the canvas address: nothing remounts. */}
        <Route path="/projects/:id" element={<ProjectWorkspace />} />
        <Route path="/projects/:id/canvas" element={<ProjectWorkspace />} />
        <Route path="/guide" element={<UserGuide />} />
        <Route path="/about" element={<About />} />
        <Route path="/library" element={<Library />} />
        {/* Kentucky AI extensions and models (pages/Marketplace.jsx); signed out it shows prices and a sign-in button */}
        <Route path="/marketplace" element={<MarketplaceGate />} />
        <Route path="/inbox" element={<Inbox />} />
        {/* the review link an MCP-connected agent hands the person for an exact-action approval (pages/AgentApproval.jsx) */}
        <Route path="/approvals/:projectId/:approvalId" element={<AgentApproval />} />
        {/* Contacts live in the Library (Company › Contacts): old links land there. */}
        <Route path="/contacts" element={<Navigate to="/library#contacts" replace />} />
        {/* Settings moved into the Library: every old /settings address opens the same section there (pages/Settings.jsx). */}
        <Route path="/settings" element={<Settings />} />
        <Route path="/setup/:sheet?" element={<SetupFlow />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes></ErrorBoundary>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <I18nextProvider i18n={i18n}>
    <BrowserRouter>
      <ProductProvider>
        <AuthProvider>
          <Gate />
          <Toaster />
          <DialogHost />
        </AuthProvider>
      </ProductProvider>
    </BrowserRouter>
    </I18nextProvider>
  </React.StrictMode>
);
