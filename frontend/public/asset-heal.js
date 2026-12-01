// Self-heal for a stale or failed app bundle (walkthrough #2, 2026-10-16): when the main script or stylesheet under
// /assets/ fails to load (a 503 while a new workspace starts, a cached failure, an old hash after a deploy), refetch it
// past the browser cache and reload the page ONCE. Guarded in sessionStorage so it can never loop. External (not
// inline) so index.html stays compatible with a strict CSP (script-src 'self'); render-blocking so it is listening
// before the module script starts loading.
(function () {
  var KEY = "otp_asset_heal_at";
  window.addEventListener("error", function (e) {
    var el = e && e.target;
    if (!el || (el.tagName !== "SCRIPT" && el.tagName !== "LINK")) return;
    var url = el.src || el.href || "";
    if (url.indexOf("/assets/") === -1) return;
    var last = 0;
    try { last = parseInt(sessionStorage.getItem(KEY) || "0", 10) || 0; } catch (err) { return; }
    if (Date.now() - last < 60000) return;            // healed a moment ago: do not loop
    try { sessionStorage.setItem(KEY, String(Date.now())); } catch (err) { return; }
    var go = function () { location.reload(); };
    try { fetch(url, { cache: "reload", credentials: "same-origin" }).then(go, go); } catch (err) { go(); }
  }, true);
})();
