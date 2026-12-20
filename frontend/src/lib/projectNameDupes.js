// A project name another project already has (P3: duplicate project names went through without a word). Asked before
// it is saved, as the Library asks about a duplicate item name (confirmDialog: Save anyway / Keep editing); never
// blocked: two jobs may share a name. Pure apart from what it is handed: scripts/test_project_name_dupes.mjs.
import { tx } from "../i18n/index.js";

const key = (s) => String(s ?? "").replace(/\s+/g, " ").trim().toLowerCase();

/** The projects other than `selfId` named `name` (case and spacing aside). */
export function sameNamedProjects(name, projects = [], selfId = null) {
  const k = key(name);
  if (!k) return [];
  return (projects || []).filter((p) => p && p.id !== selfId && key(p.name) === k);
}

/** The confirmDialog options: "Save anyway" (or "Create anyway" for a new project) / "Keep editing". */
export function duplicateProjectAsk(name, { create = false } = {}) {
  return {
    title: tx("Another project is named “{{name}}”", { name: String(name || "").trim() }),
    body: tx("Two projects with one name are hard to tell apart on the board and in the Assistant."),
    confirmLabel: create ? tx("Create anyway") : tx("Save anyway"),
    cancelLabel: tx("Keep editing"),
  };
}

/** true when the name may be saved: no other project has it, or the person said to save it anyway. `list(archived)`
 *  gives the projects (api.listProjects); a list that cannot be read asks nothing. */
export async function checkProjectName(name, selfId, { list, confirm, create = false }) {
  let all = [];
  try { all = [...((await list(false)) || []), ...((await list(true)) || [])]; } catch { return true; }
  if (!sameNamedProjects(name, all, selfId).length) return true;
  return !!(await confirm(duplicateProjectAsk(name, { create })));
}

/** The words said under the name field when the person chose Keep editing. */
export const keepEditingWords = () => tx("Not saved: another project has this name.");
