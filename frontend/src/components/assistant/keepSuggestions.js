// The person's Keep from outside the canvas's own toolbar: the chat's Keep chip, a run's result card and the Estimate
// tab's Keep all. One path for all of them: the open canvas for this project keeps through its own Keep (correction
// capture, room labels, autosave, Undo on the canvas) over requestProposals; with no canvas open, the same Keep runs on
// the server (POST canvas/shape-review, the person's own call, journaled for Undo).
//
// pick(items) chooses what to keep from the pending suggestions (lib/proposalReview.js proposalItems rows) and returns
// { ids, tag, flaggedLeft }: keepChipTarget for a chip's words, keepAllTarget for Keep all. Resolves to the number kept.
import { api } from "../../api.js";
import { assistantApi } from "./assistantApi.js";
import { docSheetLabel, proposalItems, requestProposals } from "../../lib/proposalReview.js";
import { toast } from "../../lib/toast.js";
import { tx } from "../../i18n/index.js";

const flaggedNote = (t) => (t.flaggedLeft ? " " + tx("{{flaggedLeft}} flagged stay for a look.", { flaggedLeft: t.flaggedLeft }) : "");

function nothing(target) {
  if (target?.tag) toast.info(tx("Nothing suggested on {{tag}} is left to keep.", { tag: target.tag }));
  else if (target?.flaggedLeft) toast.info(tx("Only flagged suggestions are left: look at them on the canvas before keeping them."));
  else toast.info(tx("Nothing is left to keep."));
  return 0;
}

export async function keepSuggestions(projectId, pick, reason = "") {
  const live = requestProposals(projectId, "list", {});
  if (live) {
    const target = pick(live);
    if (!target.ids.length) return nothing(target);
    const r = requestProposals(projectId, "accept", { ids: target.ids });
    // held back (a read-only canvas, an agent-set scale nobody confirmed): said where the Keep was asked, as a warning
    if (!r || r.refused) { (r?.refused ? toast.warn : toast.info)(r?.refused || tx("Open the canvas to keep these suggestions."), { key: "keep" }); return 0; }
    if (!r.done) return nothing(target);
    toast.success(tx("Kept {{done}}{{v1}}.{{v2}} Undo is on the canvas.", { done: r.done, v1: target.tag ? ` on ${target.tag}` : "", v2: flaggedNote(target) }));
    return r.done;
  }
  try {
    const doc = await api.getAnnotations(projectId);
    const target = pick(proposalItems(doc?.shapes, doc?.conditions, { labelOf: docSheetLabel(doc) }));
    if (!target?.ids.length) return nothing(target);
    const r = await assistantApi.shapeReview(projectId, { op: "keep", shape_ids: target.ids, reason });
    const detail = { projectId };
    window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail }));
    window.dispatchEvent(new CustomEvent("otp:estimate-changed", { detail }));
    toast.success(tx("Kept {{changed}}{{v1}}.{{v2}}{{v3}}", { changed: r.changed, v1: target.tag ? ` on ${target.tag}` : "", v2: flaggedNote(target), v3: r.note ? ` ${r.note}` : "" }),
      { key: "keep", action: { label: tx("Undo"), onClick: () => assistantApi.undoShapeReview(projectId, r.undo_id)
        .then(() => { window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail })); toast.info(tx("Undone: back to suggestions.")); })
        .catch((e) => toast.warn(e.message)) } });
    return r.changed || 0;
  } catch (e) {
    toast.warn(tx("Could not keep them: {{message}}", { message: e.message }));
    return 0;
  }
}
