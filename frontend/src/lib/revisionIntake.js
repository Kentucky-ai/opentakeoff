// Revision-aware upload (revisions plan 1.2, audit B25/B26): an upload whose pages re-use sheet numbers the project
// already has is a revision or an addendum, not new sheets. The server reads the numbers free (GET revision-check, the
// open-source reader) and holds such a file out of the plan set (staged) until the person records it or adds it as new
// sheets. Pure helpers, no DOM (scripts/test_revision_intake.mjs).
import { tx } from "../i18n/index.js";

export const REVISION_DETECTED = "ot:revision-detected";   // the Foreman "Addendum in" mission listens (GuideHost.jsx)
export const PREFILL_EVENT = "ot:addendum-prefill";        // Documents › Addenda fills its Record form from this
const PREFILL_KEY = (projectId) => `ot:addendum-prefill:${projectId}`;
const FORM_KEY = (projectId) => `ot:addendum-form:${projectId}`;

/** A file re-issues sheets when at least this share of its pages re-use live sheet numbers: one stray match (a detail
 * number, a cover sheet's index) in a new set never holds the whole file out of the plan set. */
export const REISSUE_SHARE = 0.5;
/** Upload types that are never drawings re-issued: no revision check, nothing staged. */
export const NOT_DRAWINGS = new Set(["specification", "reference"]);

/** The files of a revision check that re-issue sheets, and the numbers they re-use (each once, in sheet order). */
export function reissued(check) {
  const files = (check?.files || []).filter((f) => f.reused > 0 && f.reused / Math.max(1, f.pages || 0) >= REISSUE_SHARE);
  const nums = [];
  for (const f of files) for (const n of f.numbers || []) if (n && !nums.includes(n)) nums.push(n);
  return { files, numbers: nums, reused: files.reduce((s, f) => s + f.reused, 0), pages: files.reduce((s, f) => s + f.pages, 0) };
}

/** "7 of 7 sheets re-use numbers already in this project (A0.1, A1.1, A2.1 …)" */
export function reissueSentence(check, max = 6) {
  const r = reissued(check);
  if (!r.files.length) return "";
  const list = r.numbers.slice(0, max).join(", ") + (r.numbers.length > max ? " …" : "");
  return r.pages === 1
    ? tx("Its sheet re-uses a number already in this project ({{list}}).", { list })
    : tx("{{reused}} of {{pages}} sheets re-use numbers already in this project ({{list}}).", { reused: r.reused, pages: r.pages, list });
}

/** What a file's name says it is: {kind, number} ("addendum_02.pdf" → addendum 2, "Rev 3 set.pdf" → revision 3). */
export function guessFromName(name) {
  const s = String(name || "").replace(/\.pdf$/i, "");
  const tries = [
    ["asi", /(?<![a-z])asi[\s_-]*(?:no\.?|#)?[\s_-]*0*(\d{1,3})/i],
    ["bulletin", /(?<![a-z])bulletin[\s_-]*(?:no\.?|#)?[\s_-]*0*(\d{1,3})/i],
    ["revision", /(?<![a-z])rev(?:ision)?[\s_.-]*(?:no\.?|#)?[\s_-]*0*(\d{1,3})(?!\d)/i],
    ["addendum", /(?<![a-z])add(?:endum|enda|m)?[\s_.-]*(?:no\.?|#)?[\s_-]*0*(\d{1,3})(?!\d)/i],
  ];
  for (const [kind, re] of tries) { const m = s.match(re); if (m) return { kind, number: String(Number(m[1])) }; }
  return { kind: /(?<![a-z])rev/i.test(s) ? "revision" : "addendum", number: "" };
}

/** The Record form's prefill for these files: kind and number from the first name that says, today's received date. */
export function prefillFor(files, today = new Date()) {
  const names = (files || []).map((f) => (typeof f === "string" ? f : f.name));
  const hit = names.map(guessFromName).find((g) => g.number) || guessFromName(names[0]);
  const iso = new Date(today.getTime() - today.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  return { kind: hit.kind, number: hit.number, received: iso, files: names };
}

/** The files Documents › Addenda offers under "Files this addendum delivered": not the project's base set, not a file
 * a record owns, not one the person added as new sheets; files waiting to be recorded (staged) first (B25, plan 0.9). */
export function offeredFiles(files) {
  const list = (files || []).filter((f) => !f.addendum_id && !f.base && f.revision_choice !== "sheets");
  return [...list.filter((f) => f.staged), ...list.filter((f) => !f.staged)];
}

/** Why Record is disabled, in words (B25: it used to be greyed with no reason). "" when it can be pressed. */
export function recordBlocker(form, { busy = false } = {}) {
  if (busy) return tx("Wait for the current step to finish.");
  const has = (form?.files || []).length > 0 || String(form?.description || "").trim() || (form?.items || []).length > 0;
  return has ? "" : tx("Tick the files this addendum delivered, or write what it says — a record with no drawings is fine.");
}

/** "Before Addendum 2" / "Before ASI 1": the snapshot the record banks, from the form as it is filled (B42). */
export function beforeLabel(form, kindLabel, next = "") {
  if (form?.label) return form.label;
  return `${kindLabel || tx("Addendum")} ${form?.number || next}`.trim();
}

function store() { try { return window.localStorage; } catch { return null; } }
function session() { try { return window.sessionStorage; } catch { return null; } }

/** The Record form as the person left it (ticks included), kept across a reload in this browser. */
export function loadForm(projectId) {
  try { const v = JSON.parse(store()?.getItem(FORM_KEY(projectId)) || "null"); return v && typeof v === "object" ? v : null; } catch { return null; }
}
export function saveForm(projectId, form) {
  try { if (form) store()?.setItem(FORM_KEY(projectId), JSON.stringify(form)); else store()?.removeItem(FORM_KEY(projectId)); } catch { /* private window: this view only */ }
}

/** Hand the Record form a prefill (the revision dialog's "Record as addendum"), now and on its next mount. */
export function sendPrefill(projectId, prefill) {
  try { session()?.setItem(PREFILL_KEY(projectId), JSON.stringify(prefill)); } catch { /* the event still carries it */ }
  try { window.dispatchEvent(new CustomEvent(PREFILL_EVENT, { detail: { projectId, ...prefill } })); } catch { /* no window */ }
}
export function takePrefill(projectId) {
  try { const v = session()?.getItem(PREFILL_KEY(projectId)); session()?.removeItem(PREFILL_KEY(projectId)); return v ? JSON.parse(v) : null; } catch { return null; }
}

/** Tell the guide (and anything listening) that an upload re-issued sheets: detail {projectId, files, numbers}. */
export function announceRevision(projectId, check) {
  const r = reissued(check);
  if (!r.files.length) return false;
  try { window.dispatchEvent(new CustomEvent(REVISION_DETECTED, { detail: { projectId, files: r.files.map((f) => f.name), numbers: r.numbers } })); } catch { return false; }
  return true;
}
