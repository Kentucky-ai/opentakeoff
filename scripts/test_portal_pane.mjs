// The Kentucky AI portal pane (frontend/src/lib/portal.js, pages/Marketplace.jsx): which portal page a link opens, the
// commands the page sends the desktop shell, and the pane's states (loading, unreachable with Retry, frame-blocked,
// the pane itself), plus what the Marketplace route must NOT contain any more (its own marketplace UI).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { APP_MODE, COMMAND_PATH, FINISH_IN_BROWSER, UNREACHABLE, browserUrl, commandUrl, openBody, paneEvent, paneSignIn, paneHistory, paneState, paneUrl, portalHref, returnTarget, noteAppRoute, appRouteBefore, portalNext, rectParams, themeOf, validNext, validProof, withQuery } from "../frontend/src/lib/portal.js";

let failed = 0;
function test(name, fn) {
  try { fn(); console.log("ok", name); } catch (e) { failed++; console.log("FAIL", name, "\n ", e?.stack || e); }
}

test("only pages of the portal are opened", () => {
  for (const good of ["/ka", "/ka/", "/ka/models/", "/ka/extensions/plan-indexer/", "/ka/billing/?x=1"]) assert.ok(validNext(good), good);
  for (const bad of ["", null, undefined, "/", "/marketplace", "ka/", "//evil.test/ka/", "/ka//evil.test", "/ka/\\evil", "https://evil.test/ka/", "javascript:alert(1)", "/kaboom", "/ka/\u0000"]) assert.ok(!validNext(bad), String(bad));
});

test("a link's wish becomes a portal page", () => {
  assert.equal(portalNext({}), "/ka/");
  assert.equal(portalNext({ next: "/ka/billing/" }), "/ka/billing/");
  assert.equal(portalNext({ next: "https://evil.test/", want: "teams" }), "/ka/extensions/teams/", "a bad next falls to want");
  assert.equal(portalNext({ want: "models" }), "/ka/models/");
  assert.equal(portalNext({ want: "plan-indexer" }), "/ka/extensions/plan-indexer/");
  // the platform has no page of their own for these: its Extensions list, never a 404 (platform e2e 2026-11-24)
  assert.equal(portalNext({ want: "cloud-backup" }), "/ka/#extensions");
  assert.equal(portalNext({ want: "mail-ingestion" }), "/ka/#extensions");
  assert.equal(portalNext({ want: "../../etc" }), "/ka/");
  assert.equal(portalNext({ want: "x".repeat(60) }), "/ka/");
});

test("the app route for a portal page, for signing in, and for creating an account", () => {
  assert.equal(portalHref(), "/marketplace");
  assert.equal(portalHref("/ka/billing/"), "/marketplace?next=%2Fka%2Fbilling%2F");
  assert.equal(portalHref(undefined, "signin"), "/marketplace?intent=signin");
  assert.equal(portalHref("/ka/billing/", "create"), "/marketplace?intent=create&next=%2Fka%2Fbilling%2F", "signing in from a portal page returns to it");
  assert.equal(portalHref("https://evil.test/"), "/marketplace", "an outside address is dropped");
});

test("the shell commands are URLs on the page's own origin with the box in them", () => {
  assert.equal(COMMAND_PATH, "/__otp_desktop/portal");
  assert.equal(commandUrl("hide"), "/__otp_desktop/portal?op=hide");
  assert.equal(commandUrl("show", { url: "https://p.test/ka/", ...rectParams({ left: 240, top: 96.456, width: 900, height: 600 }), load: true }),
    "/__otp_desktop/portal?op=show&url=https%3A%2F%2Fp.test%2Fka%2F&x=240&y=96.46&w=900&h=600&load=1");
  assert.equal(commandUrl("show", { url: "https://p.test/", load: false }), "/__otp_desktop/portal?op=show&url=https%3A%2F%2Fp.test%2F", "false is left out");
});

test("the box goes with the page's viewport, so the shell can place the pane below the bar on macOS", () => {
  // macOS: WebKit insets the page under the 28 pt title bar; the page's viewport (1440 x 844) is shorter than its webview
  // (1440 x 872) and the shell adds the difference to y (portal.rs in_view). The page sends what it measures, as is.
  const view = { innerWidth: 1440, innerHeight: 844 };
  const pane = { left: 252, top: 97, width: 1188, height: 747 };
  assert.deepEqual(rectParams(pane, view), { x: 252, y: 97, w: 1188, h: 747, vw: 1440, vh: 844 });
  assert.equal(commandUrl("bounds", rectParams(pane, view)), "/__otp_desktop/portal?op=bounds&x=252&y=97&w=1188&h=747&vw=1440&vh=844");
  // the sidebar collapsed (a rail), and the window resized: a new box and a new viewport
  assert.deepEqual(rectParams({ left: 64, top: 97, width: 1136, height: 603 }, { innerWidth: 1200, innerHeight: 700 }), { x: 64, y: 97, w: 1136, h: 603, vw: 1200, vh: 700 });
  // no window (tests, an odd host): the box alone, as before
  assert.deepEqual(rectParams(pane), { x: 252, y: 97, w: 1188, h: 747 });
  assert.deepEqual(rectParams(pane, { innerWidth: 0, innerHeight: 0 }), { x: 252, y: 97, w: 1188, h: 747 });
});

test("the pane sends the app's sign-in proof with the one navigation that opens the link", () => {
  const proof = "Zm9vYmFyYmF6cXV4LXF1dXgtY29ycmVjdC1ob3JzZQ";
  assert.ok(validProof(proof));
  for (const bad of ["", null, undefined, 42, "short", "x".repeat(129), "has spaces in it and is long enough to pass", "a;Path=/;HttpOnly&op=hide+padding+padding"]) assert.ok(!validProof(bad), String(bad));
  assert.equal(commandUrl("show", { url: "https://p.test/user/app-sign-in/t/", x: 0, y: 0, w: 1, h: 1, load: true, proof }),
    `/__otp_desktop/portal?op=show&url=https%3A%2F%2Fp.test%2Fuser%2Fapp-sign-in%2Ft%2F&x=0&y=0&w=1&h=1&load=1&proof=${proof}`);
  assert.equal(commandUrl("show", { url: "https://p.test/ka/", load: true, proof: null }), "/__otp_desktop/portal?op=show&url=https%3A%2F%2Fp.test%2Fka%2F&load=1", "no proof, no parameter");
  // the page: the server's proof is kept with the link it came with, sent once with the navigation, then forgotten;
  // every box goes with the window's viewport
  const page = readFileSync(new URL("../frontend/src/pages/Marketplace.jsx", import.meta.url), "utf8");
  assert.match(page, /show\(r\.url, false, r\.proof\)/);
  assert.match(page, /proofRef\.current = "";\s*send\("show", \{ url, \.\.\.box, load: load === true, proof: proof \|\| null \}\)/);
  assert.match(page, /rectParams\(el\.getBoundingClientRect\(\), window\)/);
  // the shell hands it over as a cookie on the platform's sign-in-link path before the pane navigates
  const shell = readFileSync(new URL("../desktop/src-tauri/src/shell.rs", import.meta.url), "utf8");
  assert.match(shell, /set_proof_cookie\(app, proof\)/);
  assert.match(shell, /\.path\(portal::SIGN_IN_LINK_PATH\)\s*\.http_only\(true\)/);
});

test("the theme goes to the portal from the app's own setting", () => {
  const doc = (theme, dark) => ({ documentElement: { getAttribute: () => theme }, defaultView: { matchMedia: () => ({ matches: dark }) } });
  assert.equal(themeOf(doc("dark", false)), "dark");
  assert.equal(themeOf(doc("light", true)), "light");
  assert.equal(themeOf(doc(null, true)), "dark");
  assert.equal(themeOf(doc("sepia", false)), "light");
});

test("pane states", () => {
  const reachable = { available: true, reachable: true, frameable: true };
  assert.deepEqual(paneState({ info: null, error: "", url: "", desktop: false }), { kind: "loading" });
  assert.deepEqual(paneState({ info: reachable, url: "", desktop: false }), { kind: "loading" }, "reachable but no address yet");
  assert.deepEqual(paneState({ info: reachable, url: "https://p.test/ka/", desktop: true }), { kind: "pane", mode: "webview" });
  assert.deepEqual(paneState({ info: reachable, url: "https://p.test/ka/", desktop: false }), { kind: "pane", mode: "iframe" });
  // offline or the platform down: a clear message, never a blank page
  assert.deepEqual(paneState({ info: { ...reachable, reachable: false }, url: "", desktop: true }), { kind: "unreachable", message: UNREACHABLE });
  assert.match(UNREACHABLE, /can't be reached.*free still works/i);
  assert.deepEqual(paneState({ info: null, error: "boom" }), { kind: "unreachable", message: "boom" });
  // a browser the platform refuses to be framed in: the button; the desktop webview is never framed
  assert.deepEqual(paneState({ info: { ...reachable, frameable: false }, url: "https://p.test/", desktop: false }), { kind: "frame-blocked" });
  assert.equal(paneState({ info: { ...reachable, frameable: false }, url: "https://p.test/", desktop: true }).kind, "pane");
  assert.deepEqual(paneState({ info: { available: false }, url: "" }), { kind: "unavailable" });
});

test("events from the pane", () => {
  assert.deepEqual(paneEvent({ state: "external", url: "https://checkout.stripe.test/x" }), { external: true });
  assert.deepEqual(paneEvent({ state: "signed-in-return" }), { signedIn: true });
  assert.deepEqual(paneEvent({ state: "loaded", url: "https://p.test/ka/" }), { loaded: true });
  assert.deepEqual(paneEvent({ otp: "something else" }), {});
  assert.deepEqual(paneEvent(null), {});
  assert.match(FINISH_IN_BROWSER, /Finish in your browser, then come back/);
});

test("the Marketplace route is the portal, not a marketplace of its own", () => {
  const page = readFileSync(new URL("../frontend/src/pages/Marketplace.jsx", import.meta.url), "utf8");
  for (const own of ["mk-grid", "mk-tile", "api.marketplace", "My stack", "PlatformButton", "Configure"]) assert.ok(!page.includes(own), `no ${own} on the page`);
  for (const bar of ["Back", "Reload", "Open in browser", "mk-retry", "mk-done", "mk-open-portal"]) assert.ok(page.includes(bar), bar);
  const account = readFileSync(new URL("../frontend/src/lib/account.js", import.meta.url), "utf8");
  assert.ok(!/openExternal\(url\)/.test(account.slice(account.indexOf("export async function openPlatform"), account.indexOf("let lastFocus"))), "Add/Manage/Billing no longer leave the app");
});

test("the pane opens the portal in app mode, with the app's theme and language; Open in browser opens the normal portal", () => {
  assert.equal(APP_MODE, "opentakeoff");
  // what the page asks the app's server for: every pane address carries the flag (the server adds it to the signed-in link too)
  assert.deepEqual(openBody("/ka/", { theme: "dark", lang: "fr" }), { next: "/ka/", app: "opentakeoff", shelf: "off", theme: "dark", lang: "fr" });
  assert.deepEqual(openBody("/ka/billing/", { theme: "sepia", lang: "" }), { next: "/ka/billing/", app: "opentakeoff", shelf: "off" });
  // the portal's own page (no signed-in link): the flag, theme and language in the query, the #tab last
  assert.equal(paneUrl("https://p.test", "/ka/", { theme: "light", lang: "es" }), "https://p.test/ka/?app=opentakeoff&shelf=off&theme=light&lang=es");
  assert.equal(paneUrl("https://p.test", "/ka/#extensions"), "https://p.test/ka/?app=opentakeoff&shelf=off#extensions");
  assert.equal(paneUrl("https://p.test", "https://evil.test/"), "https://p.test/ka/?app=opentakeoff&shelf=off");
  // Open in browser: ?app=off, which leaves app mode in that browser
  assert.equal(browserUrl("https://p.test", "/ka/team/"), "https://p.test/ka/team/?app=off");
  assert.equal(browserUrl("https://p.test", "/ka/#extensions"), "https://p.test/ka/?app=off#extensions");
  assert.equal(withQuery("https://p.test/user/app-sign-in/t/?app=opentakeoff&theme=dark", { app: "off" }), "https://p.test/user/app-sign-in/t/?app=off&theme=dark");
  assert.equal(withQuery("/ka/?x=1", { y: "", z: "2" }), "/ka/?x=1&z=2");
  // the page uses them on every address it opens: the signed-in link, the portal's own page, the browser
  const page = readFileSync(new URL("../frontend/src/pages/Marketplace.jsx", import.meta.url), "utf8");
  assert.ok(page.includes("api.portalOpen(openBody(next, look))"), "the signed-in link asks for app mode");
  assert.ok(page.includes("paneUrl(info.origin, next, look)"), "the portal's own page in app mode");
  assert.ok(page.includes("browserUrl(info.origin, next)") && page.includes('withQuery(url, { app: "off" })'), "Open in browser is the normal portal");
  assert.ok(!/api\.portalOpen\(\{/.test(page), "no pane address without the flag");
  const shell = readFileSync(new URL("../desktop/src-tauri/src/shell.rs", import.meta.url), "utf8");
  assert.ok(shell.includes("portal::browser_url(&u)"), "the desktop shell opens the normal portal too");
});

test("Back steps inside the portal only; Return goes to the app page the Marketplace was opened from", () => {
  let h = paneHistory([], { url: "https://p.test/ka/" });
  assert.deepEqual(h, ["https://p.test/ka/"]);
  assert.deepEqual(paneHistory(h, { url: "https://p.test/ka/" }), h, "a reload is not a page");
  h = paneHistory(h, { url: "https://p.test/ka/models/" });
  assert.equal(h.length, 2);
  assert.deepEqual(paneHistory(h, { url: "https://p.test/ka/", back: true }), ["https://p.test/ka/"], "a load after Back pops");
  assert.deepEqual(paneHistory(["x"], { back: true }), ["x"], "never below the first page");
  assert.equal(paneHistory(paneHistory([], {}), {}).length, 2, "a browser frame's loads (no address) each count");
  assert.deepEqual(returnTarget("/projects/p1/canvas?sheet=a.pdf%232&ai_takeoff=1"), { path: "/projects/p1/canvas", kind: "canvas" });
  assert.deepEqual(returnTarget("/projects/p1"), { path: "/projects/p1", kind: "project" });
  assert.deepEqual(returnTarget("/settings#contacts"), { path: "/settings#contacts", kind: "settings" });
  for (const bad of ["", null, "https://evil.test/", "//evil.test/x", "/marketplace?next=/ka/", "/\\evil"]) assert.deepEqual(returnTarget(bad), { path: "/", kind: "projects" }, String(bad));
  noteAppRoute("/projects/p2/canvas");
  noteAppRoute("/marketplace");
  assert.equal(appRouteBefore(), "/projects/p2/canvas", "the Marketplace itself is never the page to return to");
  const page = readFileSync(new URL("../frontend/src/pages/Marketplace.jsx", import.meta.url), "utf8");
  assert.ok(page.includes('data-testid="mk-return"') && page.includes("disabled={!canBack}"), "Return and an in-portal Back that is off with nowhere to go");
  assert.ok(!/history\.back\(\)\)/.test(page.split("const back = ")[1]?.split("\n")[0] || ""), "no bare history.back() on Back");
});

test("the Marketplace starts a sign-in by itself only until the person signs out", () => {
  // a fresh install, signed out: the page opens the sign-in (the first sign-in, as before)
  assert.equal(paneSignIn({ signedIn: false, state: "signed_out", intent: "" }), "signin");
  assert.equal(paneSignIn({ signedIn: false, state: "signed_out", intent: "create" }), "create");
  assert.equal(paneSignIn({ signedIn: true, state: "signed_in", intent: "signin" }), "", "signed in: the signed-in page");
  assert.equal(paneSignIn({ signedIn: false, state: "not_allowed", intent: "" }), "");
  // signed out from the account menu: opening /marketplace (even an old ?intent=signin link) signs nobody back in
  // (bug: within ~8 s /api/account read signed_in again, as whoever the browser was signed in as on the platform)
  for (const intent of ["", "signin", "create"]) assert.equal(paneSignIn({ signedIn: false, state: "signed_out", intent, signedOutByUser: true }), "", intent);
  const page = readFileSync(new URL("../frontend/src/pages/Marketplace.jsx", import.meta.url), "utf8");
  assert.ok(page.includes("paneSignIn({"), "the page asks paneSignIn whether to start a sign-in");
  assert.ok(/startSignIn\(wantIntent, next, \{ pressed: false \}\)/.test(page), "the page's own start is not a press: the server refuses it after a sign-out");
});

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("portal pane: all passed");
