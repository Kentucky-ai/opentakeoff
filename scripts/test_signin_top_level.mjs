// node scripts/test_signin_top_level.mjs — Kentucky AI sign-in opens TOP-LEVEL with the native-app flow, never in the
// in-app portal pane (launch blocker 2026-11-21: the platform answered Django 403 "CSRF verification failed" in the pane,
// its SameSite=Lax csrftoken not sent cross-site; with sign-in required at launch nobody could get in).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { startThenOpen } from "../frontend/src/lib/signInStart.js";

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
let n = 0;
const ok = (c, m) => { assert.ok(c, m); n++; };

// startSignIn (now the account card's fallback when the platform has no in-app sign-in yet): the server's authorize URL (PKCE + loopback), opened with openExternal; no openPortal
const account = src("lib/account.js");
const body = account.slice(account.indexOf("export async function startSignIn"), account.indexOf("export async function signOut"));
ok(/startThenOpen\(/.test(body) && /api\.accountStart\(/.test(body) && /openExternal/.test(body), "startSignIn uses accountStart + openExternal");
ok(!/openPortal\(/.test(body), "startSignIn never opens the portal pane");
// openExternal: the system browser in the desktop shell, a new top-level tab otherwise
ok(/window\.open\(url, "_blank"/.test(account) && /opener\?\.openUrl/.test(account), "openExternal is top-level");
// every intent=signin path opens the in-app account card (owner decision: sign-in in the app; lib/account.js openSignIn),
// never a pane page; the browser sign-in above stays top-level as the card's fallback
const openBody = account.slice(account.indexOf("export function openSignIn"), account.indexOf("export async function signOut"));
ok(/otp:open-sign-in/.test(openBody) && !/openPortal\(/.test(openBody), "openSignIn opens the account card, never the pane");
const portal = src("lib/portal.js");
ok(/intent === "signin" \|\| intent === "create"[\s\S]{0,400}openSignIn/.test(portal), "openPortal(…, signin) opens the in-app card");
ok(!/startThenOpen\([^)]*show\(/.test(src("pages/Marketplace.jsx")), "the Marketplace pane never shows the authorize page");
ok(/openSignIn\(intent\)/.test(src("main.jsx")), "an old /marketplace?intent=signin link opens the in-app card");

// startThenOpen opens only a real authorize URL, top-level
const opened = [];
await startThenOpen(async () => ({ authorize_url: "https://app.kentucky-ai.com/o/authorize/?client_id=opentakeoff&code_challenge=x" }),
  async (u) => opened.push(u), "signin");
assert.deepEqual(opened, ["https://app.kentucky-ai.com/o/authorize/?client_id=opentakeoff&code_challenge=x"]); n++;
await assert.rejects(startThenOpen(async () => ({ authorize_url: "/marketplace?intent=signin" }), async (u) => opened.push(u)));
assert.equal(opened.length, 1); n++;
console.log(`test_signin_top_level: ${n} assertions passed`);
