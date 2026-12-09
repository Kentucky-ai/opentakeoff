// An addendum's items and progress in the record card (revisions plan 1.6). Pure, no DOM (scripts/test_revision_intake.mjs).
// The item shape is backend/addendum_items.py's: {id, kind, sheets[], spec_sections[], text, priced, impacts_takeoff, source, verb}.
import { tx } from "../i18n/index.js";

export const ITEM_KINDS = () => [["drawing", tx("Drawing")], ["spec_section", tx("Spec section")], ["bid_form", tx("Bid form")],
  ["qa", tx("Question and answer")], ["date_change", tx("Date change")], ["general", tx("General")]];

const STEP_LABEL = () => ({ received: tx("Received"), read: tx("Read"), priced: tx("Priced"), subs_notified: tx("Subs notified"), acknowledged: tx("Acknowledged") });
export const progressLabel = (step) => STEP_LABEL()[step] || step;

export function blankItem(n = 0) {
  return { id: `p${Date.now().toString(36)}${n}`, kind: "general", sheets: [], spec_sections: [], text: "", priced: false, impacts_takeoff: false, source: "person" };
}

/** "A2.1, A-111 ; 08 80 00" → ["A2.1", "A-111", "08 80 00"] (commas or semicolons; spaces inside a section are kept). */
export function parseList(v) {
  return String(v || "").split(/[,;]+/).map((s) => s.trim()).filter(Boolean);
}

/** A free suggestion (addendum_items.split_items) as an item the person can edit; it stays marked "suggested". */
export function itemFromSuggestion(s) {
  return { id: s.id || blankItem().id, kind: s.kind || "general", sheets: [...(s.sheets || [])], spec_sections: [...(s.spec_sections || [])],
    text: String(s.text || ""), priced: false, impacts_takeoff: !!s.impacts_takeoff || (s.kind === "drawing" && (s.sheets || []).length > 0), source: "regex",
    ...(s.verb ? { verb: s.verb } : {}), ...(s.page ? { page: s.page } : {}) };
}

const key = (i) => JSON.stringify([i.kind, i.text, i.sheets || [], i.spec_sections || [], !!i.priced, !!i.impacts_takeoff]);
export function sameItems(a, b) {
  if ((a || []).length !== (b || []).length) return false;
  return (a || []).every((x, i) => key(x) === key(b[i]));
}

/** "2 of 5 done · next: Priced" for a record's progress list. */
export function progressSummary(steps) {
  const list = steps || [];
  const done = list.filter((s) => s.done).length;
  const next = list.find((s) => !s.done);
  return next ? tx("{{done}} of {{total}} done · next: {{next}}", { done, total: list.length, next: progressLabel(next.step) }) : tx("All done");
}
