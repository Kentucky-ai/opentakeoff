// Is this a hosted workspace? The ONE switch for the Team features' UI (owner 2026-12-04: "Remove teams from the
// marketplace, as we will save that function for a hosted workspace"). The server says so on GET /api/auth/config
// (hosted_workspace, backend/hosted_workspace.py: a Team workspace Kentucky AI runs). The desktop app and any copy on
// someone's own computer are not one, and the answer is "no" until the server has said otherwise, so nothing about
// Teams flashes on load.
//
// Off: no Teams section or "Share with team", no Team sheet in setup or Settings › Company, no Teams in the
// Marketplace; no Team in the sidebar or the command palette (the /dashboard rollup), no Team block in a project's Settings
// (owner 2026-12-08: "Team isn't even a thing in our app anymore"). The Teams code itself (api.team*, TeamShareButton, TeamsSection, the Team sheet) is kept for hosted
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
