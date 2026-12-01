// The bell's words for the low-noise kinds (backend collab/notifications.py) and the preference rows. Pure, so
// scripts/test_notification_rules.mjs pins it.
import { tx } from "../i18n/index.js";

export const KINDS = [
  { kind: "mention", label: tx("Mentions"), detail: tx("Someone @-mentions you in a comment") },
  { kind: "assignment", label: tx("Assignments"), detail: tx("You are put on a project's team or given its bid") },
  { kind: "review_request", label: tx("Review requests"), detail: tx("The assistant's estimate changes wait for you") },
  { kind: "conflict", label: tx("Your numbers changed"), detail: tx("Someone else changes a quantity or price you set") },
  { kind: "bid_status", label: tx("Bid status"), detail: tx("A bid you work on is sent, won or lost") },
];

export const SNOOZES = [
  { minutes: 60, label: tx("For an hour") },
  { minutes: 240, label: tx("For 4 hours") },
  { minutes: 60 * 24, label: tx("Until tomorrow") },
];

/** The sentence a bell row reads. Every server kind but a mention carries its own title. */
export function noticeTitle(item) {
  const ref = item?.ref || {};
  if (item?.kind === "mention") return tx("{{v1}} mentioned you on {{v2}}.", { v1: ref.author_name || "Someone", v2: ref.anchor_label || tx("a project") });
  const title = String(ref.title || "").trim();
  if (!title) return tx("Activity on a project.");
  return /[.!?]$/.test(title) ? title : `${title}.`;
}

/** prefs = {prefs: {kind: {on, email}}} → rows in the KINDS order, unknown kinds ignored. */
export function prefRows(prefs) {
  const p = prefs?.prefs || {};
  return KINDS.map((k) => ({ ...k, on: p[k.kind]?.on !== false, email: p[k.kind]?.on !== false && p[k.kind]?.email !== false }));
}
