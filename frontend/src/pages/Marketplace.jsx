// Marketplace: the Kentucky AI portal itself, inside the app. There is no marketplace UI here; this route is a pane
// (lib/portal.js): a child webview in the desktop app (desktop/src-tauri/src/portal.rs), an iframe in a browser. The
// sidebar stays; a slim bar gives Back, Reload and "Open in browser". One sign-in serves the app and the portal: signed
// out, the pane runs the app's own OAuth page (the loopback callback signs the app in as the portal logs in); signed
// in, it opens already signed in through a one-time portal login link. After anything changes in the pane the app asks
// Kentucky AI again, so a feature that was just added unlocks without a restart.
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { openExternal, refreshAccount, refreshNow, SIGNED_IN, useAccount } from "../lib/account.js";
import { startSignIn } from "../lib/account.js";
import { FINISH_IN_BROWSER, appRouteBefore, browserUrl, commandUrl, openBody, paneEvent, paneHistory, paneSignIn, paneState, paneUrl, portalNext, rectParams, returnTarget, themeOf, validProof, withQuery } from "../lib/portal.js";
import StackShelf from "../components/market/StackShelf.jsx";
import { SupportLink } from "../components/SupportPanel.jsx";
import "../styles/account.css";
import { tx, appLanguage } from "../i18n/index.js";
import { track } from "../lib/track.js";
import { cardFormLeft } from "../lib/billing.js";

// Tell the desktop shell what to do with the pane. The page has no IPC: a navigation the shell cancels is the message.
function send(op, params) {
  const a = document.createElement("a");
  a.href = commandUrl(op, params);
  a.rel = "noreferrer";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

const modalOpen = () => !!document.querySelector('[aria-modal="true"], .ot-modal-backdrop, .ka-firstrun-backdrop');

// The desktop pane outlives this page: leaving the Marketplace only hides the shell's child webview (portal.rs Hide), with
// the portal page, its scroll and its sign-in intact. Coming back shows it again where the person left it, instead of
// minting a new one-time sign-in link and loading the portal from the top on every visit (it flashed and re-signed in each
// time the tab was clicked). The pane is navigated again only for a different page asked for (next), a change of
// sign-in, Reload, or an error. Module state: one app window, one pane.
// `history`: the portal pages the pane has shown since it was last navigated (lib/portal.js paneHistory), so Back steps
// back inside the portal only; `back`: a Back was sent and the next load is that step.
const PANE = { info: null, url: "", next: null, signedIn: null, loaded: false, history: [], back: false };
const notePaneLoad = (url) => { PANE.history = paneHistory(PANE.history, { url, back: PANE.back }); PANE.back = false; };
// The pane can finish loading after the person has left the tab: note it here, not only while the page is mounted, or
// the next visit navigates (and flashes) the pane again.
if (typeof window !== "undefined" && !window.__otpPaneLoaded) {
  window.__otpPaneLoaded = true;
  window.addEventListener("otp:portal", (ev) => { if (paneEvent(ev.detail).loaded) { PANE.loaded = true; notePaneLoad(String(ev.detail?.url || "")); } });
}
// Ask Kentucky AI for what was added at most every few seconds: each portal page (every tab click there) reports a load,
// and refreshing the app on each one re-rendered it under the pane.
let lastRefresh = 0;
const refreshSoon = () => { const now = Date.now(); if (now - lastRefresh < 4_000) return; lastRefresh = now; refreshNow(); };

let leftTimer = 0;   // the card form's "left" check, pending until the page is really gone (see below)

export default function Marketplace() {
  const account = useAccount();
  const loc = useLocation();
  const navigate = useNavigate();
  // "Return to …": the app page the person came from (noted by the Shell before this page opened), never the portal's history
  const [from] = useState(() => returnTarget(appRouteBefore()));
  const params = new URLSearchParams(loc.search);
  const intent = params.get("intent") === "create" ? "create" : params.get("intent") === "signin" ? "signin" : "";
  const next = portalNext({ next: params.get("next"), want: params.get("want") });
  const [info, setInfo] = useState(PANE.info);   // the last answer at once; refreshed below
  useEffect(() => { track("marketplace_viewed"); }, []);   // analytics (lib/track.js): the page was viewed
  // leaving the pane with the card form open and no card saved is what "abandoned" means (lib/cardFlow.js), not a timer
  // deferred a tick: StrictMode's mount, unmount, mount (and a remount of the page) is not leaving it
  useEffect(() => {
    clearTimeout(leftTimer);
    return () => { clearTimeout(leftTimer); leftTimer = setTimeout(() => { leftTimer = 0; cardFormLeft(); }, 0); };
  }, []);
  const [error, setError] = useState("");
  const [url, setUrl] = useState("");
  const reuseRef = useRef(false);   // this visit re-shows the pane as it is (no navigation)
  // the app's proof that it minted the one-time sign-in link in `url` (the server's `proof`): the shell hands it to the
  // platform, which then skips its "Continue as ...?" step in the pane only (portal.rs valid_proof)
  const proofRef = useRef("");
  const [authorize, setAuthorize] = useState(false);
  const [external, setExternal] = useState(false);
  const [depth, setDepth] = useState(() => PANE.history.length);   // pages in the pane's own history (Back needs 2)
  const [reloadKey, setReloadKey] = useState(0);
  const paneRef = useRef(null);
  const frameRef = useRef(null);
  const signedIn = SIGNED_IN(account);

  const probe = useCallback((fresh = false) => {
    setError("");
    return api.portalInfo(fresh).then((i) => { PANE.info = i; setInfo(i); }, (e) => { PANE.info = null; setInfo(null); setError(e?.message || tx("Kentucky AI can't be reached.")); });
  }, []);
  useEffect(() => { probe(true); }, [probe]);   // a fresh look each time the portal is opened

  // The address for the pane: the app's OAuth page when signing in, a one-time signed-in link when signed in, else the
  // portal's own page. Asked again when the page asked for, or the sign-in state, changes.
  const [, setRetryIntent] = useState("");
  const [askOwner, setAskOwner] = useState("");
  const open = useCallback((force = false) => {
    if (!account.loaded || !info?.reachable) return undefined;
    let alive = true;
    // signed in: the signed-in page; signed out by the person: the portal's own page, no sign-in started (lib/portal.js)
    const wantIntent = paneSignIn({ signedIn, state: account.state, intent, signedOutByUser: account.signed_out_by_user });
    // back on the tab with the pane already showing this page for this sign-in: show it as it is
    if (!force && !wantIntent && PANE.loaded && PANE.url && PANE.next === next && PANE.signedIn === signedIn && info?.desktop) {
      reuseRef.current = true;
      // the shell keeps the pane's own page; this address is used only if the pane is gone (a fresh pane then opens
      // the portal's plain page, signed in by the cookies the earlier sign-in left in the pane), never the used-up link
      setUrl(info?.origin ? paneUrl(info.origin, next, { theme: themeOf(document), lang: appLanguage() }) : PANE.url);
      return undefined;
    }
    reuseRef.current = false;
    const show = (r, authorizeUrl, proof = "") => { if (alive) { proofRef.current = validProof(proof) ? proof : ""; PANE.url = authorizeUrl ? "" : r; PANE.next = next; PANE.signedIn = signedIn; PANE.loaded = false; PANE.history = []; PANE.back = false; setUrl(r); setAuthorize(authorizeUrl); setDepth(0); setRetryIntent(""); if (force) setReloadKey((k) => k + 1); } };
    const fail = (e) => { if (alive) { setError(e?.message || tx("Kentucky AI can't be reached.")); setRetryIntent(e?.retryIntent || ""); } };
    if (wantIntent) {
      // the app's own OAuth page in the pane: signing in there signs the app in too (the loopback callback)
      // the callback page's "Open OpenTakeoff here" link returns to this pane page, at the portal page that was asked for
      // sign-in opens TOP-LEVEL (system browser / new tab), never in this pane: the platform's CSRF check refuses its
      // sign-in form in an embedded frame (launch blocker 2026-11-21). The pane waits for the account to change.
      startSignIn(wantIntent, next, { pressed: false }).catch(fail);
    } else {
      // the portal in app mode (lib/portal.js openBody: ?app=opentakeoff, the app's theme and language), kept for the session
      const look = { theme: themeOf(document), lang: appLanguage() };
      api.portalOpen(openBody(next, look)).then((r) => { setAskOwner(""); show(r.url, false, r.proof); }, (e) => {
        // "Ask <owner> to add this.": the platform's own words, and the page itself (the platform shows what it shows)
        if (e?.status === 403 && info?.origin) { setAskOwner(e.message || ""); show(paneUrl(info.origin, next, look), false); } else fail(e);
      });
    }
    return () => { alive = false; };
  }, [account.loaded, account.state, account.signed_out_by_user, signedIn, info?.reachable, info?.origin, info?.desktop, intent, next]);
  useEffect(() => open(), [open]);

  const state = paneState({ info, error, url, desktop: !!info?.desktop });

  // What the pane tells the page: a link went to the system browser, the app's OAuth came back, a page loaded.
  const onPane = useCallback((raw) => {
    const e = paneEvent(raw);
    if (e.external) setExternal(true);
    if (e.signedIn) { refreshAccount(true).finally(() => { refreshNow(); }); }   // the account state then reopens the pane signed in
    // the desktop shell's loads are noted by the listener above (also while this page is away); a browser frame's here
    if (e.loaded) { PANE.loaded = true; if (!info?.desktop) notePaneLoad(""); setDepth(PANE.history.length); refreshSoon(); }
  }, [next, open, info?.desktop]);
  useEffect(() => {
    const fromShell = (ev) => onPane(ev.detail);
    window.addEventListener("otp:portal", fromShell);
    return () => { window.removeEventListener("otp:portal", fromShell); };
  }, [onPane]);
  // Signing in inside the pane: the callback page runs no script (the app's CSP), so ask the app every couple of seconds
  // whether it is signed in yet; the pane then reopens signed in.
  useEffect(() => {
    if (!authorize || signedIn) return undefined;
    const id = setInterval(() => { refreshAccount(true); }, 2_000);
    return () => clearInterval(id);
  }, [authorize, signedIn]);
  // Anything added or changed in the portal (an Add button there changes nothing the pane can report): ask Kentucky AI
  // again every 3 s while the pane is open and the window is visible, so an extension, model or LLM added there is ready
  // in the app within seconds, with no restart.
  useEffect(() => {
    if (state.kind !== "pane") return undefined;
    const id = setInterval(() => { if (document.visibilityState === "visible") refreshSoon(); }, 5_000);
    return () => clearInterval(id);
  }, [state.kind]);

  // Desktop: keep the shell's child webview exactly over the pane's box; hide it under a modal and when leaving.
  useEffect(() => {
    if (state.kind !== "pane" || state.mode !== "webview" || !url) return undefined;
    const el = paneRef.current;
    let raf = 0;
    let hidden = false;
    let placed = false;
    let last = "";   // the box last sent: the same box again is not sent (each move re-laid out the pane)
    const place = (load) => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        if (!el) return;
        if (modalOpen()) { if (!hidden) { hidden = true; last = ""; send("hide"); } return; }
        const box = rectParams(el.getBoundingClientRect(), window);
        const key = [box.x, box.y, box.w, box.h, box.vw, box.vh].map((n) => Math.round(n ?? -1)).join(",");
        if (placed && load !== true && !hidden && key === last) return;
        hidden = false;
        last = key;
        // "show" creates the pane and navigates it (only when asked: `load`); every later update is just its box. The
        // link's proof goes with that one navigation only (the link works once).
        if (load === true || !placed) {
          placed = true;
          const proof = proofRef.current;
          proofRef.current = "";
          send("show", { url, ...box, load: load === true, proof: proof || null });
        } else send("bounds", box);
      });
    };
    place(!reuseRef.current);   // a re-shown pane keeps its page: only its box is set
    reuseRef.current = false;
    const again = () => place(false);
    const ro = new ResizeObserver(again);
    ro.observe(el);
    window.addEventListener("resize", again);
    const mo = new MutationObserver(again);
    mo.observe(document.body, { childList: true, subtree: false });
    const poll = setInterval(again, 1000);   // a layout change nothing above reports (sidebar collapse, zoom)
    return () => { cancelAnimationFrame(raf); ro.disconnect(); mo.disconnect(); clearInterval(poll); window.removeEventListener("resize", again); send("hide"); };
  }, [state.kind, state.mode, url, reloadKey]);

  // Back inside the portal only, and only when the pane has a page to go back to (never out of the frame into the app)
  const canBack = state.kind === "pane" && depth > 1;
  const back = () => {
    if (!canBack) return;
    PANE.back = true;
    if (state.mode === "webview") send("back"); else window.history.back();
  };
  const returnLabel = { canvas: tx("Return to the canvas"), project: tx("Return to the project"), projects: tx("Return to Projects"),
    settings: tx("Return to Settings"), library: tx("Return to the library") }[from.kind] || tx("Return to where you were");
  const reload = () => (state.mode === "webview" ? send("reload") : open(true));
  // "Open in browser": the normal portal, not the pane's app mode (the desktop shell does the same: portal.rs browser_url)
  const external_ = () => (state.mode === "webview" ? send("external") : openExternal(info?.origin ? browserUrl(info.origin, next) : withQuery(url, { app: "off" })));
  const retry = () => { PANE.loaded = false; PANE.url = ""; setError(""); setInfo(null); setUrl(""); probe(true); };   // retryIntent (a sign-in that was unavailable) is asked again by open()
  const done = () => { setExternal(false); refreshAccount(true); refreshNow(); reload(); };

  return (
    <div className="ot-page mk-pane" data-testid="marketplace" data-state={state.kind}>
      <h1 className="ot-sr">{tx("Marketplace")}</h1>
      <div className="mk-bar" role="toolbar" aria-label={tx("Kentucky AI portal")}>
        <button type="button" className="ot-btn ot-btn-sm" onClick={() => navigate(from.path)} data-testid="mk-return"
          title={tx("Leave the Marketplace and go back to the page you opened it from")}><Icon name="chevronLeft" size={13} />{" "}{returnLabel}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={back} disabled={!canBack} data-testid="mk-back"
          title={tx("The previous page inside the Kentucky AI portal")}>{tx("Back")}</button>
        <button type="button" className="ot-btn ot-btn-sm" onClick={reload} disabled={state.kind !== "pane"} data-testid="mk-reload">{tx("Reload")}</button>
        <span className="mk-bar-title">Kentucky AI{authorize ? " " + tx("· sign in") : ""}</span>
        <button type="button" className="ot-btn ot-btn-sm" onClick={external_} disabled={state.kind !== "pane"} data-testid="mk-external">{tx("Open in browser")}{" "}<Icon name="external" size={13} /></button>
      </div>
      {askOwner && <div className="mk-note" role="status" data-testid="mk-ask-owner"><span>{askOwner}</span></div>}
      {external && (
        <div className="mk-note" role="status" data-testid="mk-external-note">
          <span>{FINISH_IN_BROWSER}</span>
          <span><button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={done} data-testid="mk-done">{tx("Done")}</button>{" "}
            <button type="button" className="ot-btn ot-btn-sm" onClick={done}>{tx("Refresh")}</button></span>
        </div>
      )}
      <StackShelf />   {/* above the pane, never inside it: the pane keeps its page; its box follows this band by the observers below */}
      <div className="mk-body" ref={paneRef} data-testid="mk-pane">
        {state.kind === "loading" && <p className="mk-center" role="status">{tx("Opening Kentucky AI…")}</p>}
        {state.kind === "unavailable" && <p className="mk-center" data-testid="mk-unavailable">{tx("This copy of OpenTakeoff can't sign in to Kentucky AI, so there is no portal here. Everything else works.")}</p>}
        {state.kind === "unreachable" && (
          <div className="mk-center" data-testid="mk-unreachable">
            <p><b>{state.message}</b></p>
            <button type="button" className="ot-btn ot-btn-primary" onClick={retry} data-testid="mk-retry">{tx("Retry")}</button>
            <SupportLink lead={tx("Problem with billing or the app itself?")} />
          </div>
        )}
        {state.kind === "frame-blocked" && (
          <div className="mk-center" data-testid="mk-frame-blocked">
            <p>{tx("This browser can't show the Kentucky AI portal inside OpenTakeoff.")}</p>
            <button type="button" className="ot-btn ot-btn-primary" onClick={() => openExternal(url ? withQuery(url, { app: "off" }) : browserUrl(info?.origin, next))} data-testid="mk-open-portal">{tx("Open the portal")}</button>
          </div>
        )}
        {state.kind === "pane" && state.mode === "iframe" && (
          <iframe ref={frameRef} key={`${url}|${reloadKey}`} className="mk-frame" src={url} title={tx("Kentucky AI portal")} data-testid="mk-frame" allow="payment"
            sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-top-navigation-by-user-activation"
            onLoad={() => onPane({ state: "loaded" })} />
        )}
      </div>
    </div>
  );
}
