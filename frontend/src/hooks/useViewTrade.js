// The trade shown on THIS person's canvas (lib/projectPackages.js viewCapabilities): local view state, remembered per
// person and project in this browser when they pick one themselves. It never writes the project's work packages.
import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "../auth.jsx";
import { viewCapabilities, viewTradeKey } from "../lib/projectPackages.js";

const read = (key) => { try { return localStorage.getItem(key) || ""; } catch { return ""; } };

export function useViewTrade(projectId, projectCapabilities) {
  const { user } = useAuth() || {};
  const key = viewTradeKey(projectId, user?.user_id || "");
  const [pick, setPickState] = useState(() => read(key));
  useEffect(() => { setPickState(read(key)); }, [key]);
  /** Show `packageId` on this canvas; `remember` keeps it for this person's next visit (their own pick). */
  const setPick = useCallback((packageId, { remember = false } = {}) => {
    setPickState(packageId || "");
    if (remember) {
      try { if (packageId) localStorage.setItem(key, packageId); else localStorage.removeItem(key); } catch { /* this view only */ }
    }
  }, [key]);
  const capabilities = useMemo(() => viewCapabilities(projectCapabilities, pick), [projectCapabilities, pick]);
  return { capabilities, pick, setPick };
}
