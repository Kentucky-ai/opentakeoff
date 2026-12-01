// The canvas page's expensive state, kept across mounts of the page.
//
// Leaving the canvas (project page, index, settings) used to unmount it and throw away the
// downloaded PDFs, the parsed pdf.js documents, the tile workers and every rendered sheet, so
// coming back downloaded, parsed and rasterized it all again — "it re-renders every time I
// leave the screen". One project's session lives here instead: it is reused when the canvas
// comes back to the same project, replaced when another project opens, and released after
// IDLE_MS away from the canvas so a long stint elsewhere does not hold the memory.

const IDLE_MS = 10 * 60 * 1000;

let session = null;
let idleTimer = null;

function dispose(s) {
  for (const t of s.docs.values()) { try { t.destroy(); } catch { /* already gone */ } }
  s.docs.clear();
  s.bytes.clear();
  try { s.compositor?.dispose(); } catch { /* half-built pool */ }
  s.compositor = null;
}

/** The session for project `id`: { id, docs, bytes, compositor, onSheetError }, the same object
 *  for as long as that project's session lives. Opening another project's releases this one. */
export function canvasSession(id) {
  if (session && session.id !== id) { clearTimeout(idleTimer); idleTimer = null; dispose(session); session = null; }
  session ??= { id, docs: new Map(), bytes: new Map(), compositor: null, onSheetError: null };
  return session;
}

/** A mounted canvas holds its session: no idle release while it is on screen. */
export function holdCanvasSession(s) {
  if (session !== s) return;
  clearTimeout(idleTimer);
  idleTimer = null;
}

/** The canvas left: keep the session for a return, release it after IDLE_MS. */
export function releaseCanvasSession(s) {
  if (session !== s) return;
  s.onSheetError = null;
  clearTimeout(idleTimer);
  idleTimer = setTimeout(() => {
    idleTimer = null;
    if (session === s) { dispose(s); session = null; }
  }, IDLE_MS);
}
