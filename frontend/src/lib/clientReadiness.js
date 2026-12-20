// Client readiness (UI rewrite 2026-10-30, audit #5, #6, #7, #38, #75): how every surface reads the server's ONE gate
// for client documents — GET /api/projects/{id}/client-readiness, built by backend/bid_gate.py. The rules live on the
// server (the proposal download and Send enforce them there too); this module only interprets the answer the same way
// everywhere: the readiness panel, the Outputs area, the Send step, and anything another workstream adds.
//
//   const gate = await api.clientReadiness(projectId);
//   const d = decide(gate, { document: "proposal" });   // { state, clientAllowed, primaryLabel, headline, ... }
//   fixHref(gate.blockers[0], projectId)                  // "#estimate", "/projects/p/canvas", "/library"
//
// A gate item: { key, severity: "block" | "warn", label, detail, fix: { tab?, anchor?, route?, label }, items?, count? }.
// Pure (no React, no fetch) so scripts/test_client_readiness.mjs pins it.
import { plural } from "./vocabulary.js";
import { tx } from "../i18n/index.js";

// Every document the readiness panel can name. The names are English here and said through tx() where shown (docLabel).
// i18n: translate values
const DOCUMENT_NAMES = {
  proposal: "Proposal",
  bid_sheet: "Bid sheet",
  estimate: "Estimate spreadsheet",
  bid_summary: "Bid summary",
  accounting: "Accounting export",
  send: "Send to the GC",
};
// The client-facing outputs: what the readiness panel is opened for. The estimate spreadsheet, bid sheet, bid summary,
// budget and takeoff data are files for the estimator's team and download directly (W11 exports: the gate asked for the
// client contact, terms and proposal header before each of them), as do the marked set, CAD and purchase orders.
export const CLIENT_DOCUMENTS = Object.freeze({ proposal: DOCUMENT_NAMES.proposal, send: DOCUMENT_NAMES.send });

export const isClientDocument = (key) => Object.prototype.hasOwnProperty.call(CLIENT_DOCUMENTS, key);

export const INTERNAL_PREFIX = "INTERNAL DRAFT - ";

/** The file name an Internal draft carries, so it can never be attached by mistake as the client copy. */
export function internalDraftName(name) {
  const n = String(name || "document");
  return n.startsWith(INTERNAL_PREFIX) ? n : INTERNAL_PREFIX + n;
}

/** Where an item is fixed: a hash for a project tab (the page follows the hash), or a route outside the tab bar. */
export function fixHref(item, projectId) {
  const fix = item?.fix || {};
  const pid = encodeURIComponent(projectId || "");
  if (fix.route === "canvas") return `/projects/${pid}/canvas`;
  if (fix.route === "library") return projectId ? `/library?project=${pid}` : "/library";
  if (fix.anchor === "estimate-review") return "#estimate-review";
  return `#${fix.tab || "estimate"}`;
}

/** True when the link stays on the project page (a tab switch), false when it leaves it. */
export const fixStaysOnPage = (item) => !item?.fix?.route;

export function counts(gate) {
  return { blockers: (gate?.blockers || []).length, warnings: (gate?.warnings || []).length };
}

/**
 * What a surface should offer for `document` given the gate (or its loading / error state).
 *   state: "loading" | "error" | "ready" | "warn" | "block"
 *   clientAllowed: the client document can be produced now
 *   internalOnly: blockers are open — an export yields the watermarked Internal draft
 *   canOverride: Send only, a company admin may send anyway with a typed reason
 *   primaryLabel / headline: the words, the same on every surface
 */
/** A client document's name in the person's language ("Proposal", "Bid sheet" …). */
export const docLabel = (document) => (Object.prototype.hasOwnProperty.call(DOCUMENT_NAMES, document) ? tx(DOCUMENT_NAMES[document]) : tx("Document"));

export function decide(gate, { document = "proposal", isAdmin = false, loading = false, error = "" } = {}) {
  // the words every surface shows, in the person's language (the Send tab's gate read English: retest I4)
  const label = docLabel(document);
  const internal = tx("Download internal draft");
  if (loading && !gate) return { state: "loading", clientAllowed: false, internalOnly: false, canOverride: false, primaryLabel: tx("Checking…"), headline: tx("Checking the bid…") };
  if (error && !gate) {
    // The check could not run. The server still enforces it on the proposal download and on Send, so a download is
    // offered as an Internal draft only — never a client document nobody checked.
    return { state: "error", clientAllowed: false, internalOnly: true, canOverride: false,
      primaryLabel: document === "send" ? tx("Send") : internal, headline: tx("The readiness check did not load.") };
  }
  const { blockers, warnings } = counts(gate);
  if (blockers) {
    return { state: "block", clientAllowed: false, internalOnly: document !== "send", canOverride: document === "send" && !!isAdmin,
      primaryLabel: document === "send" ? tx("Send anyway…") : internal,
      headline: document === "send" ? (blockers === 1 ? tx("1 open item blocks sending this bid to the GC") : tx("{{n}} open items block sending this bid to the GC", { n: blockers }))
        : tx("{{plural}} keep{{v1}} the {{label2}} from going to a client", { plural: plural(blockers, "open item"), v1: blockers === 1 ? "s" : "", label2: label.toLowerCase() }) };
  }
  return { state: warnings ? "warn" : "ready", clientAllowed: true, internalOnly: false, canOverride: false,
    primaryLabel: document === "send" ? tx("Send") : tx("Download {{label}}", { label: label.toLowerCase() }),
    headline: warnings ? tx("Ready for the client · {{plural}} to check first", { plural: plural(warnings, "thing") }) : tx("Ready for the client") };
}

/** An admin's typed reason is long enough to log (the server enforces the same minimum). */
export function overrideReasonOk(reason, min = 12) {
  return String(reason || "").trim().replace(/\s+/g, " ").length >= min;
}

/** The empty proposal header fields as rows: what prints blank, and what the plans state (a preview, not a write). */
export function headerGapRows(gate) {
  return (gate?.header_gaps || []).map((g) => ({
    field: g.field, label: g.label, printsFromPlans: !!g.prints_from_plans,
    preview: g.from_plans?.value ? { value: g.from_plans.value, shown: humanDate(g.from_plans.value), sheet: g.from_plans.sheet || "", confident: !!g.from_plans.strong } : null,
  }));
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/**
 * A date as people read it everywhere else in the app ("May 16, 2025"), from what a title block prints (05/16/2025,
 * 5-16-25) or an ISO date; anything that is not a whole, real date comes back unchanged.
 */
export function humanDate(value) {
  const text = String(value ?? "").trim();
  let y, m, d;
  let hit = text.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/);
  if (hit) [, y, m, d] = hit.map(Number);
  else if ((hit = text.match(/^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2}|\d{4})$/))) {
    [, m, d, y] = hit.map(Number);
    if (y < 100) y += 2000;
  } else return text;
  const at = new Date(y, m - 1, d);
  if (at.getFullYear() !== y || at.getMonth() !== m - 1 || at.getDate() !== d) return text;
  return `${MONTHS[m - 1]} ${d}, ${y}`;
}

/** Whether "Fill from plans" would write anything (only confident, labeled reads are written; typed values win). */
export const canFillFromPlans = (gate) => headerGapRows(gate).some((r) => r.preview?.confident);

// the fields "Fill from plans" writes (backend/title_block.py FIELDS), in words
const PLAN_FIELDS = [["address", "jobsite address"], ["architect", "architect"], ["building_owner", "building owner"], ["plan_date", "date of the plans"]];
/**
 * The toast after "Fill from plans", judged against what the fields hold NOW (`out.current`, the server's answer), never
 * assumed (live test #62: "Nothing to fill: every field the plans state is already here" with every field empty — the
 * plans had stated nothing). → { tone, text }
 */
export function fillFromPlansMessage(out) {
  const n = out?.filled?.length || 0;
  if (n) return { tone: "positive", text: tx("Filled {{n}} field{{v1}} from the plans.", { n, v1: n === 1 ? "" : "s" }) };
  if (Object.keys(out?.candidates || {}).length) return { tone: "info", text: tx("The plans state more, but not under a clear label: use “Use what the plans say” beside a field to take it.") };
  const blank = PLAN_FIELDS.filter(([f]) => !String(out?.current?.[f] ?? "").trim()).map(([, w]) => w);
  if (!blank.length) return { tone: "info", text: tx("Nothing to fill: every field the plans state is already here.") };
  const list = blank.length === 1 ? blank[0] : `${blank.slice(0, -1).join(", ")} and ${blank.at(-1)}`;
  return { tone: "info", text: tx("The plans don't state the {{list}} under a label we can read: type {{them}} in.", { list, them: blank.length === 1 ? "it" : "them" }) };
}

/**
 * When the proposal expires (live test #63: the default, today + 30 days, read Jan 13 on a bid due Jan 15). Blank: the
 * bid due date (or today, when that is later) plus the company's validity days, as backend/proposal_export.py
 * proposal_expiration prints it. → { date (YYYY-MM-DD), typed, beforeDue }: beforeDue when a typed date falls before
 * the bid is due.
 */
export function proposalExpiry(project = {}, settings = {}, today = new Date()) {
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const day = (s) => { const m = String(s || "").match(/^(\d{4})-(\d{2})-(\d{2})/); return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null; };
  const typed = String(project?.bid_expiration_date || "").trim();
  const due = day(project?.bid_due_date);
  // past: the typed date is before today, the offer would already have lapsed (W10 g: accepted with no word)
  const now0 = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  if (typed) return { date: typed, typed: true, beforeDue: !!(due && day(typed) && day(typed) < due), past: !!(day(typed) && day(typed) < now0) };
  const days = Math.round(Number(settings?.proposal_valid_days) || 30);
  const now = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const from = due && due > now ? due : now;
  return { date: iso(new Date(from.getFullYear(), from.getMonth(), from.getDate() + days)), typed: false, beforeDue: false };
}

/** The short sentence for a toast after a download. */
export function downloadedMessage(document, { internal = false, name = "" } = {}) {
  const label = Object.prototype.hasOwnProperty.call(DOCUMENT_NAMES, document) ? docLabel(document) : tx("File");
  return internal ? tx("Internal draft downloaded{{v1}}: not for the client.", { v1: name ? ` (${name})` : "" }) : tx("{{label}} downloaded{{v1}}.", { label, v1: name ? ` (${name})` : "" });
}
