// Is this a hosted workspace? The one switch for the Team features' UI: Team features are offered in hosted
// workspaces; the app on someone's own computer is a single-user workspace. The server says so on GET /api/auth/config
// (hosted_workspace, backend/hosted_workspace.py: a Team workspace Kentucky AI runs). The desktop app and any copy on
// someone's own computer are not one, and the answer is "no" until the server has said otherwise, so nothing about
// Teams flashes on load.
//
// Off: no Teams section or "Share with team", no Team sheet in setup or Settings › Company, no Teams in the
// Marketplace. The Teams code itself (api.team*, TeamShareButton, TeamsSection, the Team sheet) is kept for hosted
// workspaces. The setup sheets read the same answer from the setup view (view.hosted_workspace, lib/setupModel.js).
import { useEffect, useState } from "react";

let hosted = false;
let asked = null;
const subs = new Set();

export function setHostedWorkspace(v) {
  hosted = v === true;
  subs.forEach((f) => f(hosted));
}

export const hostedWorkspaceNow = () => hosted;

export function loadHostedWorkspaceFlag(fetchConfig) {
  if (!asked) asked = Promise.resolve().then(fetchConfig).then((c) => setHostedWorkspace(c?.hosted_workspace)).catch(() => {});
  return asked;
}

export function useHostedWorkspace() {
  const [v, setV] = useState(hosted);
  useEffect(() => { subs.add(setV); setV(hosted); return () => { subs.delete(setV); }; }, []);
  return v;
}
