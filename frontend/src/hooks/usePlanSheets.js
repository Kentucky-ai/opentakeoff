import { useEffect, useState } from "react";
import { api } from "../api.js";
import { sheetsByKey } from "../lib/projectNav.js";

// The plan-set index's sheet names for one project, keyed by sheet key ("file.pdf", "file.pdf#15") → { no, title }, so
// every source in the workspace reads "A121 · Roof plan" (lib/projectNav.js sourceSheetLabel). One fetch per project
// and `sig` (pass something that changes when the set does: the index state, the uploaded files) shared by every row
// that asks; an empty map until it lands, and on a failure (the labels then fall back to "file.pdf p.15").
const cache = new Map();   // `${projectId}|${sig}` → { map, promise }
const EMPTY = new Map();

function load(projectId, sig) {
  const key = `${projectId}|${sig}`;
  let hit = cache.get(key);
  // a set still being read is asked again on the next mount after 15 s (its later sheets get their names)
  if (hit && hit.map && !hit.ready && Date.now() - hit.at > 15000) hit = null;
  if (!hit) {
    hit = { map: null, promise: null, ready: false, at: Date.now() };
    hit.promise = api.planIndex(projectId, true)
      .then((r) => { hit.map = sheetsByKey(r?.sheets || []); hit.ready = r?.state === "ready" || r?.state === "locked"; return hit.map; })
      .catch(() => { cache.delete(key); return EMPTY; });
    cache.set(key, hit);
    // keep the last few sets only
    if (cache.size > 6) cache.delete(cache.keys().next().value);
  }
  return hit;
}

export default function usePlanSheets(projectId, sig = "") {
  const [map, setMap] = useState(() => (projectId ? cache.get(`${projectId}|${sig}`)?.map || EMPTY : EMPTY));
  useEffect(() => {
    if (!projectId) { setMap(EMPTY); return undefined; }
    let live = true;
    const hit = load(projectId, sig);
    if (hit.map) setMap(hit.map);
    else hit.promise.then((m) => { if (live) setMap(m); });
    return () => { live = false; };
  }, [projectId, sig]);
  return map;
}
