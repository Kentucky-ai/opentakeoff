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

// Every client-facing output. Internal files (quantities-only takeoff data, the marked set, CAD, purchase orders) are
// not client bids and open no readiness panel.
export const CLIENT_DOCUMENTS = Object.freeze({
  proposal: "Proposal",
  bid_sheet: "Bid sheet",
  estimate: "Estimate spreadsheet",
  bid_summary: "Bid summary",
  accounting: "Accounting export",
  send: "Send to the GC",
});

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
export function decide(gate, { document = "proposal", isAdmin = false, loading = false, error = "" } = {}) {
  const label = CLIENT_DOCUMENTS[document] || tx("Document");
  const verb = document === "send" ? "Send" : "Download";
  if (loading && !gate) return { state: "loading", clientAllowed: false, internalOnly: false, canOverride: false, primaryLabel: "Checking…", headline: tx("Checking the bid…") };
  if (error && !gate) {
    // The check could not run. The server still enforces it on the proposal download and on Send, so a download is
    // offered as an Internal draft only — never a client document nobody checked.
    return { state: "error", clientAllowed: false, internalOnly: true, canOverride: false,
      primaryLabel: document === "send" ? "Send" : `${verb} internal draft`, headline: tx("The readiness check did not load.") };
  }
  const { blockers, warnings } = counts(gate);
  if (blockers) {
    return { state: "block", clientAllowed: false, internalOnly: document !== "send", canOverride: document === "send" && !!isAdmin,
      primaryLabel: document === "send" ? "Send anyway…" : `${verb} internal draft`,
      headline: document === "send" ? `${plural(blockers, "open item")} block${blockers === 1 ? "s" : ""} sending this bid to the GC`
        : tx("{{plural}} keep{{v1}} the {{label2}} from going to a client", { plural: plural(blockers, "open item"), v1: blockers === 1 ? "s" : "", label2: label.toLowerCase() }) };
  }
  return { state: warnings ? "warn" : "ready", clientAllowed: true, internalOnly: false, canOverride: false,
    primaryLabel: document === "send" ? "Send" : `${verb} ${label.toLowerCase()}`,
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

/** The short sentence for a toast after a download. */
export function downloadedMessage(document, { internal = false, name = "" } = {}) {
  const label = CLIENT_DOCUMENTS[document] || tx("File");
  return internal ? tx("Internal draft downloaded{{v1}}: not for the client.", { v1: name ? ` (${name})` : "" }) : tx("{{label}} downloaded{{v1}}.", { label, v1: name ? ` (${name})` : "" });
}
