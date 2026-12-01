// What the Assistant panel remembers on this browser, per person (node-tested in scripts/test_assistant_run.mjs):
//
//   answered questions  a question card answered with an in-app choice ("Skip them", "Show them on the plan") stays
//                       answered after a reload; the conversation on the server keeps no such click
//   display labels      a prepared request (a page's "Ask the assistant" button, a card's choice) shows its short
//                       label in the person's bubble, never the long prompt it sends
//
// Browser storage is a convenience: every read and write is wrapped, and the panel works without it.
import { tx } from "../i18n/index.js";
const KEY = (who) => `otp.assistant.memory.v1:${who || "anon"}`;
const MAX = 200;

function read(store, who) {
  try {
    const v = JSON.parse(store?.getItem(KEY(who)) || "{}");
    return { answered: v.answered && typeof v.answered === "object" ? v.answered : {},
             labels: v.labels && typeof v.labels === "object" ? v.labels : {} };
  } catch { return { answered: {}, labels: {} }; }
}

function write(store, who, mem) {
  const trim = (o) => Object.fromEntries(Object.entries(o).slice(-MAX));
  try { store?.setItem(KEY(who), JSON.stringify({ answered: trim(mem.answered), labels: trim(mem.labels) })); }
  catch { /* private window or full storage: this session only */ }
}

export const browserStore = () => { try { return window.localStorage; } catch { return null; } };

// question id (+ the turn it is on) → the choice label picked
const qkey = (turnId, qid) => `${turnId || ""}|${qid}`;
export function answeredChoice(store, who, turnId, qid) {
  return read(store, who).answered[qkey(turnId, qid)] || "";
}
export function rememberAnswer(store, who, turnId, qid, label) {
  const mem = read(store, who);
  mem.answered[qkey(turnId, qid)] = String(label || "answered").slice(0, 80);
  write(store, who, mem);
}

// The short label a prepared request (lib/estimatingWorkspace.js askEstimatingAssistant, a schedule row's "Ask") shows in
// the person's bubble: its own `label`, else what its context says it is about. The prompt itself (with record ids and
// instructions for the assistant) is sent, never shown (audit #59).
const ABOUT = {
  estimate_line: (id) => tx("Explain estimate line {{id}}", { id }), estimate_review: () => tx("Review the estimate before bidding"),
  alternate: (id) => tx("Explain alternate {{id}}", { id }), source_document: (id) => tx("Ask about {{id}}", { id }),
  scope_item: () => tx("Find the requirements behind this scope item"),
};
export function preparedLabel(detail) {
  const d = detail || {};
  if (d.label) return String(d.label).slice(0, 120);
  const c = d.context || {};
  if (c.record_kind && ABOUT[c.record_kind]) return ABOUT[c.record_kind](String(c.record_id || "").slice(0, 60)).trim();
  if (c.library_request_id) return tx("Help with my library request");
  if (c.library_section) return tx("Help me set up my estimating library");
  if (c.page === "estimate") return tx("Explain the estimate");
  if (c.page) return tx("Help with the {{replaceN}} page", { replaceN: String(c.page).replace(/[-_]+/g, " ") });
  return "";
}

// turn id → the label its bubble shows
export function displayLabel(store, who, turnId) {
  return read(store, who).labels[turnId] || "";
}
export function rememberLabel(store, who, turnId, label) {
  if (!turnId || !label) return;
  const mem = read(store, who);
  mem.labels[turnId] = String(label).slice(0, 120);
  write(store, who, mem);
}
