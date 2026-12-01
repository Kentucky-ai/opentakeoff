import { commentAction } from "./commentSync.js";

export function proposalGroups(rows) {
  const groups = new Map();
  for (const row of rows) {
    if (row.status !== "pending") continue;
    const id = row.group_id || row.id;
    if (!groups.has(id))
      groups.set(id, { id, representative: row.id, rows: [] });
    groups.get(id).rows.push(row);
  }
  return [...groups.values()];
}

// partial: keep or dismiss only these rows of the turn (per-row review, audit #67); the rest stay pending.
export function reviewProposal(sync, projectId, id, accept, proposalIds, partial = false) {
  const refused = sync.lastConflict?.item;
  if (refused?.ops.every((op) => op.kind === "proposal_write")) {
    for (const op of refused.ops) sync.discard(op.client_op_id);
    sync.hydrate(sync.lastSeq);
  }
  return commentAction(
    sync,
    "reviewEstimateProposal",
    partial ? [projectId, id, accept, proposalIds, true] : [projectId, id, accept, proposalIds],
    "proposal_write",
  );
}
