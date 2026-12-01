// Sheet-thumbnail cache that outlives a TakeoffCanvas mount.
//
// The cache used to be a `useRef(new Map())` INSIDE TakeoffCanvas. It survived closing the
// gallery but died the moment the estimator left the canvas — so "back to the project, then
// back to the plans" re-rasterized the entire set through pdf.js, one sheet at a time, every
// single time. On a large set that can be 96 pages (19 plan sheets + a 77-page specs book).
// Living at module scope, the same visit costs nothing the second time.
//
// Keyed by project AND by the source shas: a re-uploaded revision changes the sha signature,
// which mints a fresh map rather than showing yesterday's paper. Capacity is bounded in
// PROJECTS (a Map per project, insertion-ordered = least-recently-created first) because a
// thumbnail is ~20-60KB of data URL and an estimator moves between a handful of jobs.
const MAX_PROJECTS = 4;

const byKey = new Map();   // `${projectId}::${shaSig}` -> Map(sheetKey -> thumbnail URL)

// SheetGallery stores blob: object URLs; a map that leaves the cache must release them, or every
// superseded revision and evicted project keeps its JPEG blobs alive for the life of the tab.
function drop(key) {
  const m = byKey.get(key);
  byKey.delete(key);
  for (const url of m?.values() || []) {
    if (typeof url === "string" && url.startsWith("blob:")) { try { URL.revokeObjectURL(url); } catch { /* already gone */ } }
  }
}

export function thumbCacheFor(projectId, shaSig = "") {
  // No signature means we do not yet know WHICH revision of the paper a thumbnail would belong
  // to, so this registers nothing and evicts nothing — it hands back a throwaway map.
  //
  // It used to fall through to the eviction path below, and that made the cache useless for the
  // one case it exists for: mounting the canvas calls this before the sheet list has loaded, the
  // `${id}::` key never matched, and "supersede this project's older maps" then DELETED the map
  // holding every thumbnail from the previous visit. Measured: 0 of 19 thumbnails present 2.2s
  // into a warm return, i.e. exactly the cold-cache behaviour it was meant to remove.
  if (!shaSig) return new Map();
  const key = `${projectId}::${shaSig}`;
  let m = byKey.get(key);
  if (m) {
    // re-insert so eviction order tracks USE, not creation
    byKey.delete(key);
    byKey.set(key, m);
    return m;
  }
  // a new sha signature supersedes this project's older maps — drop them rather than
  // holding thumbnails of paper that has been revised away
  for (const k of [...byKey.keys()]) {
    if (k.startsWith(`${projectId}::`)) drop(k);
  }
  m = new Map();
  byKey.set(key, m);
  while (byKey.size > MAX_PROJECTS) drop(byKey.keys().next().value);
  return m;
}

// Signature of the source set — any file added, removed or re-uploaded changes it.
export function sheetShaSig(sheets = []) {
  return sheets.map((s) => `${s.name}:${s.sha256 || ""}`).sort().join("|");
}

export function _resetThumbCaches() { byKey.clear(); }   // tests
