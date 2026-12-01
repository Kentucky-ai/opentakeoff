// Premium's wiring of the open-source on-device text reader (OCR; OpenTakeoff #469/#471/#489), free for every account.
//
// The reader itself is the open-source code, verbatim in lib/os/ocr: the consent session (one download notice for the
// models, shown before anything downloads), the page reader (one engine read at a time, a status per sheet, Cancel),
// its browser cache of finished reads, and the worker (lib/ocr.worker.ts, ppu-paddle-ocr on onnxruntime-web, the
// PP-OCRv5 mobile models from this server's /models/ocr/, backend/os_models). The page image never leaves the browser.
//
// What Premium adds here, outside lib/os: where the reads go. The open-source app feeds a read into its in-browser search
// index; Premium's plan search is the server's free reader (backend/os_reading.py), so a finished read (or a browser
// cache hit the server has not seen) is sent to PUT canvas/ocr-text and joins search, find_text and read_sheet_text.
// What a sheet's read covers comes from the server's index entry, with the open-source rule (planIndex isScan /
// isHybrid, planSearch readPlanOf): a scan is read whole, a vector sheet only its pictures, anything else not at all.
import { api } from "../api.js";
import { createOcrSession } from "./os/ocr/session";
import { createConsentHost } from "./os/ocr/consentHost";
import { createPageCache } from "./os/ocr/pageCache";
import { createPageReader } from "./os/ocr/pageRead";
import { getOcrClient } from "./os/ocr/client";
import { ocrEnabled } from "./os/gate.js";
import { isScan, isHybrid } from "./os/planIndex.ts";

/** planSearch readPlanOf (open-source), over the server's index entry: pictures are in PDF points, read at `rs`. */
export function readPlanOf(ix, rs) {
  if (!ix) return undefined;
  if (isScan(ix)) return { kind: "scan" };
  if (isHybrid(ix)) return { kind: "pictures", rects: ix.pictures.map((r) => ({ x0: r.x0 * rs, y0: r.y0 * rs, x1: r.x1 * rs, y1: r.y1 * rs })) };
  return { kind: "none" };
}

/** planSearch readWhat: "page" for a scan, "picture" for a sheet with unread pictures, null when nothing to read. */
export function readWhat(ix) {
  const k = ix ? readPlanOf(ix, 1)?.kind : "none";
  return k === "scan" ? "page" : k === "pictures" ? "picture" : null;
}

// ── the browser's store of finished reads (the open-source app's meta store), IndexedDB with a memory fallback ──
const DB = "otp-os-ocr", STORE = "meta";
let dbP = null;
const mem = new Map();
function db() {
  if (dbP) return dbP;
  dbP = new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(STORE);
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch { resolve(null); }
  });
  return dbP;
}
async function metaGet(key) {
  const d = await db();
  if (!d) return mem.get(key);
  return new Promise((resolve) => {
    try { const r = d.transaction(STORE).objectStore(STORE).get(key); r.onsuccess = () => resolve(r.result); r.onerror = () => resolve(mem.get(key)); }
    catch { resolve(mem.get(key)); }
  });
}
async function metaPut(key, value) {
  mem.set(key, value);
  const d = await db();
  if (!d) return;
  await new Promise((resolve) => {
    try { const t = d.transaction(STORE, "readwrite"); t.objectStore(STORE).put(value, key); t.oncomplete = t.onerror = t.onabort = () => resolve(); }
    catch { resolve(); }
  });
}

// ── one reader for the app (the open-source canvas holds one for its life) ──
let shown = null;                 // the download notice's view, or null
const noticeSubs = new Set();
const consentHost = createConsentHost((v) => { shown = v; for (const fn of noticeSubs) fn(v); });
const session = createOcrSession({ requestConsent: consentHost.requestConsent });
const where = new Map();          // sheet key → { projectId, rs, what, serverHas, forced }: where a read's lines go
const sentSubs = new Set();

async function sendLines(key, lines) {
  const w = where.get(key);
  if (!w || !w.projectId) return;
  try {
    const out = await api.putOcrText(w.projectId, key, { rs: w.rs, what: w.what || "page", lines });
    for (const fn of sentSubs) fn(key, out);
  } catch (e) {
    for (const fn of sentSubs) fn(key, null, e);
  }
}

export const pageReader = createPageReader({
  session,
  cache: createPageCache({ metaGet, metaPut }),
  // a read, or a browser cache hit the server's copy lacks: to the free plan reading
  onLines: (key, lines) => { const w = where.get(key); if (w && (!w.serverHas || w.forced)) void sendLines(key, lines); },
  idle: () => getOcrClient().whenIdle(),
});

export const ocr = {
  enabled: () => ocrEnabled(),
  availability: () => session.availability(),
  notice: () => shown,
  onNotice(fn) { noticeSubs.add(fn); return () => noticeSubs.delete(fn); },
  onSent(fn) { sentSubs.add(fn); return () => sentSubs.delete(fn); },
  download: () => consentHost.download(),
  cancelNotice: () => consentHost.cancel(),
  status: (key) => pageReader.status(key),
  subscribe: (fn) => pageReader.subscribe(fn),
  cancel: (key) => pageReader.cancel(key),
  /** Read one sheet: `st` is GET canvas/ocr-text's answer; `getPage` resolves the sheet's pdf.js page. */
  read({ projectId, key, st, getPage, rs = 2, force = false }) {
    const { file, page } = parseKey(key);
    const what = readWhat(st?.index);
    where.set(key, { projectId, rs, what: what || "page", serverHas: !!st?.read, forced: force });
    const hash = st?.file_sha256 || null;
    return pageReader.read({
      key, file, page, rs, force, plan: readPlanOf(st?.index, rs),
      getPage, pdfHash: async () => hash,
    });
  },
};

function parseKey(key) {
  const i = key.lastIndexOf("#");
  const n = i > 0 ? Number(key.slice(i + 1)) : NaN;
  return Number.isInteger(n) && n > 0 ? { file: key.slice(0, i), page: n } : { file: key, page: 1 };
}
