// How the canvas's top bar asks for the project: the project's name opens the project panel
// (pages/project/ProjectPanel.jsx), which lives with the project's pages (pages/ProjectDetail.jsx, mounted beside the
// canvas by pages/ProjectWorkspace.jsx). A request made before those pages have loaded is kept, loads them, and opens
// once they are in.
import { useSyncExternalStore } from "react";

let request = null;   // { projectId, what: "panel" | "readiness", n }
let count = 0;
const listeners = new Set();
const subscribe = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };

/** Ask for the project panel ("panel") or the readiness checklist ("readiness") of a project. */
export function requestProject(projectId, what = "panel") {
  request = { projectId, what, n: ++count };
  for (const fn of listeners) fn();
}
/** The latest request for this project (the same object until the next one), or null. */
export function useProjectRequest(projectId) {
  const r = useSyncExternalStore(subscribe, () => request, () => null);
  return r && r.projectId === projectId ? r : null;
}
