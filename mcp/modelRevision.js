// Estimate revisions for agent writes (backend: pipeline.check_model_revision / field conflicts).
//
// A write is sent with the revision THIS session last READ — never one fetched just before
// writing, which would wave through any change a person made after the agent looked. The
// revision advances only across saves the agent's own writes produced (the backend names
// them in X-Model-Revs), so a person's change in between still conflicts.
const writes = new Set([
  "/edit", "/scope-measure", "/container-rounding", "/attic-stock", "/estimating-rules",
  "/general", "/alternates", "/travel-distance", "/corrections", "/rfi", "/questions",
  "/estimate", "/rfq", "/site-walk", "/export", "/scope/merge", "/canvas/commit",
  "/estimate-template/apply", "/conditions/doc-buildup", "/canvas/rebuild-from-documents",
]);
// The reads an agent bases an estimate change on; each answers with the `rev` it read.
const reads = new Set(["/model-records", "/model", "/cross-reference", "/alternates", "/questions", "/scope/duplicates", "/priced-estimate"]);
export const READ_TOOLS = ["read_project_records", "get_project_model", "list_rfis", "list_alternates", "list_decisions", "estimate_summary", "scope_duplicates"];

const split = (path) => path.match(/^(\/api\/projects\/[^/?]+)(\/[^?]*)?(?:\?.*)?$/);

export function estimateProjectPath(method, path) {
  if (!["POST", "PATCH", "DELETE"].includes(method)) return null;
  const match = split(path);
  if (!match || !match[2]) return null;
  return writes.has(match[2]) || /^\/(rfi|questions|apply-template)\/[^/]+$/.test(match[2]) ? match[1] : null;
}

export function estimateReadPath(method, path) {
  const match = split(path);
  if (!match || !match[2]) return null;
  if (method === "GET" && reads.has(match[2])) return match[1];
  if (method === "POST" && match[2] === "/priced-estimate") return match[1];
  return null;
}

export class NotReadError extends Error {}

export function revisionBook() {
  const seen = new Map();   // "/api/projects/<id>" -> the revision this session last read
  return {
    // a read's response: remember the revision it reflects
    read(projectPath, data) {
      if (Number.isInteger(data?.rev) && data.rev >= 0) seen.set(projectPath, data.rev);
    },
    // the revision a write must carry; refuses (nothing sent) when the estimate was never read
    base(projectPath) {
      if (!seen.has(projectPath)) {
        throw new NotReadError("Not sent: this changes the estimate, and estimate changes are checked against the "
          + `revision you last read. Read the estimate first (${READ_TOOLS.join(", ")}), then call this tool again.`);
      }
      return seen.get(projectPath);
    },
    // a successful write: advance across the revisions it saved itself (X-Model-Revs), never past anyone else's
    wrote(projectPath, header) {
      if (!seen.has(projectPath)) return;
      const projectId = decodeURIComponent(projectPath.split("/")[3]);
      const own = new Set();
      for (const item of String(header || "").split(",")) {
        const at = item.lastIndexOf(":");
        const rev = Number(item.slice(at + 1));
        if (at > 0 && item.slice(0, at) === projectId && Number.isInteger(rev)) own.add(rev);
      }
      let rev = seen.get(projectPath);
      while (own.has(rev + 1)) rev++;
      seen.set(projectPath, rev);
    },
    get(projectPath) { return seen.get(projectPath); },
  };
}

export function conflictMessage(detail) {
  const seen = detail?.base_rev, now = detail?.current_rev;
  if (detail?.error === "field_conflict") {
    return `The estimate changed since you read it (you read revision ${seen}; it is now ${now}) and someone changed a `
      + "value you are writing. Nothing was written. Re-read the estimate, show the person both values and who changed "
      + "it, and do not retry automatically: retry only with the value they choose.";
  }
  return `The estimate changed since you read it (you read revision ${seen}; it is now ${now}). Nothing was written. `
    + "Re-read the estimate and tell the person what changed; do not retry automatically: retry only if the request "
    + "still holds on the current estimate.";
}
