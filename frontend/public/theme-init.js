// Set the workspace look + theme before first paint (no flash of the wrong theme on the
// sign-in page or the shell). The stored look wins; with none stored the app follows the
// OS (light → "light", dark → "graphite"). A stored "classic" (retired) falls back the same
// way. lib/workspaceAppearance.js keeps <html> in sync after load.
//
// This lives as a same-origin file rather than an inline <script> ON PURPOSE:
// it keeps index.html compatible with a strict Content-Security-Policy
// (`script-src 'self'` — no 'unsafe-inline', no per-file hash to keep in sync).
// It must stay a render-blocking classic script in <head> (no async/defer) so
// it runs before the first paint. Vite copies public/ into backend/static/,
// and the backend's SPA catch-all serves it at /theme-init.js.
(function () {
  var dark = matchMedia("(prefers-color-scheme: dark)").matches;
  var look = null;
  try { look = localStorage.getItem("spline.workspace-look.v1"); } catch (e) {}
  if (["graphite", "light", "hud"].indexOf(look) < 0) look = dark ? "graphite" : "light";
  var t = look === "light" ? "light" : "dark";
  var root = document.documentElement;
  root.setAttribute("data-workspace-look", look);
  root.setAttribute("data-theme", t);
  var meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", t === "dark" ? "#0c0e0f" : "#f2f4f3");
})();
