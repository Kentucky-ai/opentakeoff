// Light auth state: who am I, the roster, and whether a password gate is on. The local app (OTP_LOCAL=1) answers
// GET /api/me with its one signed-in user, so no sign-in page shows; a gated server still offers the password sign-in.
import { createContext, useContext, useEffect, useState } from "react";
import { api } from "./api.js";

export const AuthCtx = createContext(null);
export const useAuth = () => useContext(AuthCtx);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);     // { name, role } — name "" means anonymous
  const [roster, setRoster] = useState([]);
  const [gated, setGated] = useState(false);
  const [loading, setLoading] = useState(true);

  async function refresh() {
    // The public roster says whether this browser carries a session, so a signed-out visit does not ask /api/me (a 401).
    const r = await api.roster().catch(() => null);   /* roster is public; a failure is ignored */
    if (r) { setRoster(r.users || []); setGated(!!r.gated); }
    if (r?.session === false) setUser(null);
    else {
      try { setUser(await api.me()); }
      catch { setUser(null); }   // 401 → gated and not logged in
    }
    setLoading(false);
  }

  useEffect(() => { refresh(); }, []);

  async function login(name, password, acceptTerms = false) {
    await api.login(name, password, acceptTerms);
    await refresh();
  }
  async function logout() {
    await api.logout();
    await refresh();
  }

  // A real, identified session (vs ungated-anonymous where name is "").
  const signedIn = !!(user && user.name);
  const mustLogin = gated && !signedIn;
  const isManager = (user?.role === "precon_manager");
  const isOwner = (user?.role === "owner");

  return (
    <AuthCtx.Provider value={{ mode: "local", user, roster, gated, loading, signedIn, mustLogin, isManager, isOwner, login, logout, refresh }}>
      {children}
    </AuthCtx.Provider>
  );
}
