// The Kentucky AI Terms box (frontend/src/components/TermsAgreement.jsx, backend ka_terms.py): one required checkbox,
// "I agree to the Terms of Service and Privacy Policy", both names linked to the hosted pages the server names; the
// account card keeps Create account and Sign in disabled until it is ticked.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const cache = path.join(root, "frontend/node_modules/.cache");   // inside frontend/ so react and react-dom resolve
fs.mkdirSync(cache, { recursive: true });
const dir = fs.mkdtempSync(path.join(cache, "terms-box-"));
const entry = path.join(dir, "entry.jsx");
fs.writeFileSync(entry, `import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import { TermsCheckbox } from ${JSON.stringify(path.join(root, "frontend/src/components/TermsCheckbox.jsx"))};
export const box = (props) => renderToStaticMarkup(createElement(TermsCheckbox, { onChange() {}, ...props }));
`);
execFileSync(path.join(root, "frontend/node_modules/.bin/rolldown"), [entry, "-f", "esm", "-o", path.join(dir, "out.mjs")],
  { cwd: path.join(root, "frontend"), stdio: "pipe" });
// lib/account.js listens for focus and visibility at import: a browser that never fires them
const events = { addEventListener() {}, removeEventListener() {}, dispatchEvent() {} };
globalThis.window ??= { ...events, location: { origin: "http://127.0.0.1", href: "http://127.0.0.1/" } };
globalThis.document ??= { ...events, visibilityState: "visible" };
const { box } = await import(pathToFileURL(path.join(dir, "out.mjs")).href);

const terms = { terms_url: "https://kentucky-ai.com/terms", privacy_url: "https://kentucky-ai.com/privacy",
  terms_version: "2026-12-v1", privacy_version: "2026-12-v1", needs_acceptance: true };
const html = box({ terms, checked: false });
assert.match(html, /type="checkbox"/);
assert.match(html, /required=""/, "the box is required");
assert.doesNotMatch(html, /checked=""/, "never ticked for the person");
assert.match(html, /I agree to the <a [^>]*href="https:\/\/kentucky-ai.com\/terms"[^>]*>Terms of Service<\/a> and <a [^>]*href="https:\/\/kentucky-ai.com\/privacy"[^>]*>Privacy Policy<\/a>/);
assert.match(box({ terms: { ...terms, terms_url: "https://example.test/t" }, checked: true }), /href="https:\/\/example.test\/t"/,
  "the addresses are the server's (config)");
assert.match(box({ terms, checked: true }), /checked=""/);
assert.equal(box({ terms: null, checked: false }), "");
// what agreeing means for the workspace, said under the box in plain words
assert.match(html, /data-testid="terms-sync-training"[^>]*>Your workspace syncs to your account\. Unless you turn it off in Settings, your synced workspace, including projects, plans, takeoffs and corrections, is also used to train and improve Kentucky AI models\.</);

// the account card: both buttons are disabled until the box is ticked, and the acceptance is recorded before sign-in
const card = fs.readFileSync(path.join(root, "frontend/src/components/FirstRunAccount.jsx"), "utf8");
assert.match(card, /const blocked = needsTerms && !agreed;/);
assert.match(card, /data-testid="first-run-create" disabled=\{blocked\}/);
assert.match(card, /data-testid="first-run-signin" disabled=\{blocked\}/);
assert.match(card, /if \(needsTerms\) \{ await acceptTerms\(a\.terms\); await refreshAccount\(\); \}\s*await startSignIn/);

fs.rmSync(dir, { recursive: true, force: true });
console.log("terms box: required, unticked, both documents linked to the configured pages; sign-in waits for it");
process.exit(0);   // react-dom/server leaves a handle open
