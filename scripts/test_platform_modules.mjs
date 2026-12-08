// lib/platformModules.js, the loader of the modules the Kentucky AI platform serves: it asks the app's server for the manifest, adds the
// script only when the answer says to (with its SRI integrity, crossorigin, from the manifest's URL), hands the module its config, and
// otherwise (not offered, not ready, blocked, a mismatched hash, too slow) answers { ok: false } without throwing.
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const M = await import(pathToFileURL(path.join(root, "frontend/src/lib/platformModules.js")).href);

const ANSWER = { load: true, ready: true, url: "https://platform.example.test/ka/app/modules/guide.0123456789abcdef.js",
  integrity: "sha384-" + "A".repeat(64), version: "1.0.0", config: { signed_in: true } };

function page({ answer = ANSWER, status = 200, behave = "register" } = {}) {
  const listeners = {};
  const added = [];
  const asked = [];
  const win = {
    addEventListener: (n, f) => { (listeners[n] ||= []).push(f); },
    removeEventListener: (n, f) => { listeners[n] = (listeners[n] || []).filter((x) => x !== f); },
    dispatchEvent: (e) => { for (const f of listeners[e.type] || []) f(e); },
  };
  const configured = [];
  const doc = {
    createElement: (tag) => ({ tag, dataset: {} }),
    head: {
      appendChild: (s) => {
        added.push(s);
        setTimeout(() => {
          if (behave === "register") {
            win.__otModules = { ...(win.__otModules || {}), guide: { configure: (c) => configured.push(c), component: () => "C" } };
            win.dispatchEvent({ type: "ot-module-ready", detail: { name: "guide" } });
            s.onload?.();
          } else if (behave === "error") s.onerror?.();
          else if (behave === "silent") s.onload?.();
          // "hang": nothing
        }, 1);
      },
    },
  };
  const fetch = async (url, init) => { asked.push({ url, init }); return { ok: status === 200, json: async () => answer }; };
  const storage = { getItem: (k) => (k === "spline_token" ? "tok-1" : null) };
  return { win, doc, fetch, storage, added, asked, configured, opts: { window: win, document: doc, fetch, storage, timeoutMs: 50 } };
}

// usable answers
assert.equal(M.usableAnswer(ANSWER), true);
for (const bad of [null, { ...ANSWER, load: false }, { ...ANSWER, ready: false }, { ...ANSWER, url: "javascript:alert(1)" },
  { ...ANSWER, integrity: "md5-x" }, { ...ANSWER, integrity: undefined }, { ...ANSWER, config: null }]) assert.equal(M.usableAnswer(bad), false);

// offered: one ask with the app's own sign-in, the script with integrity from the manifest URL, configured, returned
{
  const p = page();
  M.forgetPlatformModule();
  const r = await M.loadPlatformModule("guide", p.opts);
  assert.equal(r.ok, true);
  assert.equal(r.module.component(), "C");
  assert.deepEqual(p.configured, [{ signed_in: true }]);
  assert.equal(p.asked.length, 1);
  assert.equal(p.asked[0].url, "/api/app/modules/guide");
  assert.equal(p.asked[0].init.headers.Authorization, "Bearer tok-1");
  assert.equal(p.added.length, 1);
  const s = p.added[0];
  assert.equal(s.tag, "script");
  assert.equal(s.type, "module");
  assert.equal(s.src, ANSWER.url);
  assert.equal(s.integrity, ANSWER.integrity);
  assert.equal(s.crossOrigin, "anonymous");
  assert.equal(s.referrerPolicy, "no-referrer");
  // asked once per name: the same promise until forgotten
  const again = await M.loadPlatformModule("guide", p.opts);
  assert.equal(again.module, r.module);
  assert.equal(p.asked.length, 1);
  assert.equal(p.added.length, 1);
}

// not offered (signed out, Terms not accepted, ...): no script, the reason
for (const [answer, reason] of [[{ load: false, reason: "terms_not_accepted" }, "terms_not_accepted"], [{ load: false, reason: "signed_out" }, "signed_out"],
  [{ ...ANSWER, ready: false }, "not_ready"], [{ ...ANSWER, integrity: "sha1-zz" }, "not_ready"], [null, "unavailable"]]) {
  const p = page({ answer });
  M.forgetPlatformModule("guide");
  const r = await M.loadPlatformModule("guide", p.opts);
  assert.deepEqual(r, { ok: false, reason });
  assert.equal(p.added.length, 0);
}

// the server refuses or is down
{
  const p = page({ status: 500 });
  M.forgetPlatformModule("guide");
  assert.deepEqual(await M.loadPlatformModule("guide", p.opts), { ok: false, reason: "unavailable" });
  M.forgetPlatformModule("guide");
  const thrown = { ...page().opts, fetch: () => { throw new Error("offline"); } };
  assert.deepEqual(await M.loadPlatformModule("guide", thrown), { ok: false, reason: "unavailable" });
}

// the script fails (blocked, or its bytes did not match the integrity hash), loads without registering, or never answers
for (const [behave, reason] of [["error", "failed"], ["silent", "not_registered"], ["hang", "timeout"]]) {
  const p = page({ behave });
  M.forgetPlatformModule("guide");
  const r = await M.loadPlatformModule("guide", p.opts);
  assert.deepEqual(r, { ok: false, reason });
  assert.equal(p.added.length, 1);
}

// the page's own fetch (no injected one): called as a plain function, as a browser's fetch must be ("Illegal invocation" otherwise)
{
  const p = page();
  const realFetch = globalThis.fetch;
  globalThis.fetch = function (url, init) { if (this !== undefined && this !== globalThis) throw new TypeError("Illegal invocation"); return p.fetch(url, init); };
  try {
    M.forgetPlatformModule();
    const r = await M.loadPlatformModule("guide", { window: p.win, document: p.doc, storage: p.storage, timeoutMs: 50 });
    assert.equal(r.ok, true);
    assert.equal(p.asked.length, 1);
  } finally { globalThis.fetch = realFetch; }
}

// a name the loader does not ask for; outside a page
{
  const p = page();
  M.forgetPlatformModule();
  assert.equal(await M.askManifest("../etc", p.opts), null);
  assert.deepEqual(await M.loadPlatformModule("x", { fetch: p.fetch }), { ok: false, reason: "no_page" });
}

// load but not ready (the page predates the answer): one reload, only while the page is still empty, never twice in a window
{
  const mk = () => { const kept = {}; let reloads = 0;
    return { session: { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; } },
      window: { location: { reload: () => { reloads += 1; } } }, reloads: () => reloads }; };
  const NOT_READY = { ...ANSWER, ready: false };
  const t = 1_000_000;
  let w = mk();
  assert.equal(M.reloadForModule(NOT_READY, { ...w, born: t, now: t + 2000 }), true, "just launched: reload");
  assert.equal(w.reloads(), 1);
  assert.equal(M.reloadForModule(NOT_READY, { ...w, born: t, now: t + 3000 }), false, "never twice");
  assert.equal(w.reloads(), 1);
  w = mk();
  assert.equal(M.reloadForModule(NOT_READY, { ...w, born: t, account: 0, now: t + 60_000 }), false, "a page in use: wait for next launch");
  assert.equal(M.reloadForModule(NOT_READY, { ...w, born: t, account: t + 59_000, now: t + 60_000 }), true, "just signed in: reload");
  w = mk();
  for (const a of [ANSWER, { load: false, reason: "signed_out" }, null, { load: true }])
    assert.equal(M.reloadForModule(a, { ...w, born: t, now: t + 1 }), false);
  assert.equal(w.reloads(), 0);
  assert.equal(M.reloadForModule(NOT_READY, { born: t, now: t + 1, window: { location: {} }, session: null }), false, "no storage: no reload");
}

console.log("platform modules loader: ok");
