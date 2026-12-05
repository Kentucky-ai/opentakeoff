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
assert.match(html, /data-testid="terms-sync-training"[^>]*>Your workspace syncs to your account\. Unless you turn it off in Settings, your synced workspace, including projects, plans, takeoffs, corrections and Assistant conversations, is also used to train and improve Kentucky AI models\.</);

// the account card: in-app sign-up / sign-in (email and password); the submit button is disabled until the Terms box is
// ticked and the fields are valid, and the acceptance is recorded before anything is sent
const card = fs.readFileSync(path.join(root, "frontend/src/components/FirstRunAccount.jsx"), "utf8");
assert.match(card, /: \(needsTerms && !agreed\) \|\| !emailOk \|\| !passwordOk \|\| busy \|\| \(otpStep && !otp\.trim\(\)\);/);
// the emailed 6-digit code confirms the address before any account exists (platform contract), with Resend code
assert.match(card, /const blocked = codeStep \? \(!emailOk \|\| busy \|\| code\.replace\(\/\\s\/g, ""\)\.length < 6\)/);
assert.match(card, /r\?\.verification_required/);
assert.match(card, /code === "email_not_verified"/);
assert.match(card, /data-testid="first-run-resend"/);
assert.match(card, /errCode === "browser_sign_in_required"/, "a passkey account is offered the browser");
assert.match(card, /data-testid="first-run-create" disabled=\{blocked\}/);
assert.match(card, /data-testid="first-run-signin" disabled=\{blocked\}/);
assert.match(card, /if \(needsTerms\) \{ await acceptTerms\(a\.terms\); \}\s*if \(mode === "create"\) \{\s*const r = await api\.accountSignup/);
assert.match(card, /type="password"/);
assert.match(card, /setPassword\(""\)/, "the password is cleared after a sign-in");
assert.doesNotMatch(card, /localStorage|sessionStorage/, "the password is never stored in the browser");
assert.match(card, /data-testid="first-run-forgot"/, "Forgot password? opens the reset page");
assert.match(card, /code === "otp_required"/, "the authenticator code is asked in the app");

// the blocking account screen (owner rule: an account and the Terms before anything else). When sign-in is required (the
// desktop app) there is no way past it: no "Continue without an account", Escape does nothing, a deep link to a task page
// does not open around it, and it stays until the account is signed in.
assert.match(card, /const open = a\.loaded && a\.available && !signed && \(required \|\| !!asked \|\| \(a\.first_run && !TASK_PAGE\.test\(pathname\)\)\);/);
// every "Sign in" in the app opens this card (lib/account.js openSignIn), not the browser
for (const f of ["components/AccountChip.jsx", "components/Shell.jsx", "components/PaidFeatureLocked.jsx", "components/AccountAiTab.jsx", "main.jsx", "pages/Marketplace.jsx", "lib/portal.js"]) {
  const src = fs.readFileSync(path.join(root, "frontend/src", f), "utf8");
  assert.ok(!/\bstartSignIn\(/.test(src), `${f} opens the browser sign-in`);
  assert.ok(/\bopenSignIn\(/.test(src), `${f} opens the in-app card`);
}
assert.match(card, /\{!required && <button[^>]*data-testid="first-run-skip"/, "the skip button exists only when sign-in is not required");
assert.match(card, /if \(e\.key === "Escape"\) \{[\s\S]{0,200}?if \(!required\)/, "Escape does anything only when sign-in is not required");
// a signed-in account that has not accepted the current Terms: the Terms prompt, with no Escape and Continue disabled until ticked
const prompt = fs.readFileSync(path.join(root, "frontend/src/components/TermsAgreement.jsx"), "utf8");
assert.match(prompt, /const open = a\.loaded && a\.available && signed && !!a\.terms\?\.needs_acceptance;/);
assert.match(prompt, /disabled=\{!agreed \|\| busy\}/);
assert.doesNotMatch(prompt, /e\.key === "Escape"/, "no way to dismiss the Terms prompt");
// an upload refused for the Terms or for no account brings the box or the account card back
const auth = fs.readFileSync(path.join(root, "frontend/src/authToken.js"), "utf8");
for (const code of ["terms_required", "terms_not_accepted", "sign_in_required"]) assert.ok(auth.includes(`"${code}"`), code);
assert.match(auth, /res\.status === 409 \|\| res\.status === 403/, "the platform's 403 terms_not_accepted and the app's 409 both bring the box");

fs.rmSync(dir, { recursive: true, force: true });
console.log("terms box: required, unticked, both documents linked to the configured pages; sign-in waits for it");
process.exit(0);   // react-dom/server leaves a handle open
