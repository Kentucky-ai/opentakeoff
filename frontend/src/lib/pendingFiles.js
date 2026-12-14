// Hand-off for plan files dropped somewhere other than the New project form (the projects
// page's drop zone): the dropper stashes them, New project takes them once on mount. In
// memory only — File objects never touch storage, and a reload simply drops them.
let pending = [];
let pendingSpecs = [];   // a spec book handed over with them (the setup guide sorts plans from specs), for the spec box
export const PLAN_FILE = /\.(pdf|zip|dxf|png|jpg|jpeg)$/i;   // a DXF drawing is drawn into a vector PDF on upload
export function stashPlanFiles(files, specs = []) {
  pending = Array.from(files || []).filter((f) => PLAN_FILE.test(f.name));
  pendingSpecs = Array.from(specs || []).filter((f) => /\.(pdf|zip)$/i.test(f.name));
  return pending.length + pendingSpecs.length;
}
export function takePlanFiles() { const out = pending; pending = []; return out; }
export function takeSpecFiles() { const out = pendingSpecs; pendingSpecs = []; return out; }
export const heldFiles = () => pending.length + pendingSpecs.length;   // the setup guide: "your N files are waiting"
let pendingName = "";   // the setup guide's practice set names its project ("Suite 100 Practice")
export function stashProjectName(n) { pendingName = String(n || ""); }
export function takeProjectName() { const out = pendingName; pendingName = ""; return out; }
let pendingSource = "";   // analytics: where the held files came from ("practice_set" for the setup guide's practice set)
export function stashProjectSource(v) { pendingSource = String(v || ""); }
export function takeProjectSource() { const out = pendingSource; pendingSource = ""; return out; }
