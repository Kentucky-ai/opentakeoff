// Persistent sheet-thumbnail store (IndexedDB) — the disk layer under
// lib/thumbCache.js's in-memory maps. Port of OpenTakeoff #335's persisted
// gallery thumbnails, adapted to this app's sha-addressed sources.
//
// A thumbnail is pure render output of one PDF page, so it is keyed by the
// FILE's sha256 + page (+ a version stamp): content-addressed, which makes
// invalidation automatic — a re-uploaded revision has a new sha and simply
// misses. The record carries the raster width so a thumb saved on a 1×
// screen re-rasters on a 2× screen instead of upscaling soft, plus the
// title-block label and detected scale found during the raster, so a warm
// gallery never has to open the PDF at all.
//
// Everything is best-effort: private windows, storage pressure, or a blocked
// IndexedDB must degrade to exactly the memory-only behavior this file
// replaces — every call swallows failure and answers null/undefined.

const DB_NAME = "spline-thumbs";
const STORE = "thumbs";
export const THUMB_VERSION = 2;      // bump to orphan every stored thumb
const CAP = 800;                     // ~20-80KB each → tens of MB ceiling

export const thumbKey = (sha, page) => (sha ? `t${THUMB_VERSION}:${sha}:${page}` : "");

let dbPromise = null;
function db() {
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const store = req.result.createObjectStore(STORE);
        store.createIndex("ts", "ts");
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch { resolve(null); }
  });
  return dbPromise;
}

const tx = (d, mode) => d.transaction(STORE, mode).objectStore(STORE);
const done = (req) => new Promise((resolve) => {
  req.onsuccess = () => resolve(req.result);
  req.onerror = () => resolve(undefined);
});

/** rec: {blob, w, label, det, ts} or null. */
export async function getThumb(key) {
  if (!key) return null;
  try {
    const d = await db();
    if (!d) return null;
    const rec = await done(tx(d, "readonly").get(key));
    return rec && rec.blob instanceof Blob ? rec : null;
  } catch { return null; }
}

export async function putThumb(key, rec) {
  if (!key || !rec || !rec.blob) return;
  try {
    const d = await db();
    if (!d) return;
    await done(tx(d, "readwrite").put({ ...rec, ts: Date.now() }, key));
    // opportunistic LRU sweep — oldest-written first, only past the cap
    const store = tx(d, "readwrite");
    const n = await done(store.count());
    if (n > CAP) {
      let toDrop = n - CAP;
      const cur = store.index("ts").openCursor();
      cur.onsuccess = () => {
        const c = cur.result;
        if (c && toDrop-- > 0) { c.delete(); c.continue(); }
      };
    }
  } catch { /* storage pressure / private window — memory cache carries it */ }
}
