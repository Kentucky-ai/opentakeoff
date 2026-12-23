// Take a file out of a project (owner decision 2026-11-21): confirm, naming the takeoffs drawn on it; Undo puts it back.
// Used by the Documents page and the plan set (Sheets), where people look for it (user report 2026-12-23).
import { api } from "../api.js";
import { confirmDialog } from "./dialogs.js";
import { toast } from "./toast.js";
import { plural } from "./vocabulary.js";
import { tx } from "../i18n/index.js";

export async function removeFile(projectId, name, onChanged) {
  let takeoffs = 0;
  try { takeoffs = (await api.documentRemoval(projectId, name)).takeoffs || 0; } catch (e) { toast(tx("Could not remove {{name}}: {{message}}", { name, message: e.message }), { tone: "warn" }); return false; }
  const ok = await confirmDialog({ title: tx("Remove {{name}}?", { name }), tone: "danger", confirmLabel: tx("Remove"),
    body: takeoffs ? tx("{{plural}} drawn on its sheets will not show while it is out (they are kept, not deleted). Undo puts the file back.", { plural: plural(takeoffs, "takeoff") })
      : tx("Nothing is drawn on it. Undo puts the file back.") });
  if (!ok) return false;
  try {
    const r = await api.removeDocument(projectId, name);
    onChanged?.();
    toast(tx("Removed {{name}}{{v1}}.", { name, v1: r.takeoffs ? " " + tx("({{plural}} kept)", { plural: plural(r.takeoffs, "takeoff") }) : "" }), { tone: "info", key: `remove-${name}`, ms: 15000,
      action: { label: tx("Undo"), onClick: () => api.restoreDocument(projectId, r.token).then(() => { onChanged?.(); toast(tx("{{name}} is back.", { name }), { tone: "positive" }); })
        .catch((e) => toast(tx("Could not put {{name}} back: {{message}}", { name, message: e.message }), { tone: "warn" })) } });
    return true;
  } catch (e) { toast(tx("Could not remove {{name}}: {{message}}", { name, message: e.message }), { tone: "warn" }); return false; }
}
