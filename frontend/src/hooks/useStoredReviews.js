// The model reviews still waiting on this sheet, from what the server keeps for the project (lib/storedReviews.js), so
// Run models keeps "Review doors (N left)" / "Review walls (N left)" across a page reload. Read again on another sheet,
// and whenever `refresh` changes (the canvas passes the open suite and its panel: a review closed or switched away from
// is read back with its latest answers).
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { loadStoredReviews } from "../lib/storedReviews.js";

export function useStoredReviews({ projectId, sheet, kinds, refresh = "" }) {
  const [state, setState] = useState({ key: "", counts: {} });
  const kindsKey = (kinds || []).join(",");
  const cacheRef = useRef({ project: null, refresh: null, cache: {} });
  useEffect(() => {
    const key = `${projectId}|${sheet}`;
    if (!projectId || !sheet || !kindsKey) { setState({ key, counts: {} }); return undefined; }
    const c = cacheRef.current;
    if (c.project !== projectId || c.refresh !== refresh) cacheRef.current = { project: projectId, refresh, cache: {} };
    let live = true;
    loadStoredReviews({ api, projectId, sheet, kinds: kindsKey.split(","), cache: cacheRef.current.cache })
      .then((counts) => { if (live) setState({ key, counts }); });
    return () => { live = false; };
  }, [projectId, sheet, kindsKey, refresh]);
  // a count read for another sheet is not this sheet's
  return state.key === `${projectId}|${sheet}` ? state.counts : {};
}
