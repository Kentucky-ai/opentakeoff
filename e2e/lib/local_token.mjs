// Preload for every e2e script: the local server now needs its token on every API call (backend/local_server.py makes one
// when OTP_LOCAL_TOKEN is not set). Run the scripts with the same token the server was started with:
//
//   OTP_LOCAL_TOKEN=<token> python backend/local_server.py --port 8765 &
//   OTP_LOCAL_TOKEN=<token> NODE_OPTIONS="--import ./e2e/lib/local_token.mjs" OTP_E2E_URL=http://127.0.0.1:8765 node e2e/<script>.mjs
//
// It adds `X-OTP-Local-Token` to every browser context/page Playwright's chromium opens and to node's fetch toward
// 127.0.0.1/localhost. With no OTP_LOCAL_TOKEN in the environment it does nothing (the server then must be a hosted-style one).
// Read at use time, so a script that starts its own server may set process.env.OTP_LOCAL_TOKEN first.
const HEADER = "X-OTP-Local-Token";
const token = () => (process.env.OTP_LOCAL_TOKEN || "").trim();

const realFetch = globalThis.fetch;
globalThis.fetch = (input, init = {}) => {
  const url = typeof input === "string" ? input : input?.url || String(input);
  if (token() && /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])[:/]/.test(url)) {
    const headers = new Headers(init.headers || (typeof input === "object" ? input.headers : undefined));
    if (!headers.has(HEADER)) headers.set(HEADER, token());
    init = { ...init, headers };
  }
  return realFetch(input, init);
};

try {
  // the same Playwright the script loads (the scripts honour OTP_PLAYWRIGHT_MODULE): a second copy would patch a chromium
  // the script never launches
  const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
  const extra = (options = {}) => token()
    ? { ...options, extraHTTPHeaders: { [HEADER]: token(), ...(options.extraHTTPHeaders || {}) } } : options;
  const launch = chromium.launch.bind(chromium);
  chromium.launch = async (...args) => {
    const browser = await launch(...args);
    const newContext = browser.newContext.bind(browser);
    const newPage = browser.newPage.bind(browser);
    browser.newContext = (options) => newContext(extra(options));
    browser.newPage = (options) => newPage(extra(options));
    return browser;
  };
  const persistent = chromium.launchPersistentContext.bind(chromium);
  chromium.launchPersistentContext = (dir, options) => persistent(dir, extra(options));
} catch { /* no playwright installed: the script that needs it fails on its own import */ }
