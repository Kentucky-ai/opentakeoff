// A project's (or a bid card's) next action and the words for its total, for the lists outside the project (Projects,
// Bids). Pure — scripts/test_project_next.mjs pins it. The lists end every row with this action as a visible link or
// button (owner legibility rules: "Price 5 lines", "Send proposal", "Record result" — never a lone ⋯), and say an empty
// value in words ("No total yet") instead of a dash. Links target the project's stage hashes (lib/projectNav.js).
import { formatMoney } from "./displayFormat.js";
import { tx } from "../i18n/index.js";
import { plural } from "./vocabulary.js";

/** The fictional sample project (backend modules/demo_tour.py marks it `is_demo`; its id is "demo-tour"): listed last,
 *  quietly labelled "Sample", and never counted in a figure — pipeline, open bids, next due, active jobs, win rate. */
export const SAMPLE_ID = "demo-tour";
export const isSample = (p) => !!(p && (p.is_demo || p.sample || (p.projectId ?? p.id) === SAMPLE_ID));

const n = (v) => (Number.isFinite(Number(v)) ? Math.max(0, Math.round(Number(v))) : 0);
// "1 line" / "5 lines" in the app's language, with Polish and Russian forms (lib/vocabulary.js plural; it read "Wyceń 1 line")
const lines = (k) => plural(k, "line");

/**
 * @param {{id?:string, projectId?:string, status?:string, estimate_summary?:object, summary?:object}} p  a project or a bid card
 * @param {string} [stage]  the bid board stage (invite / working / submitted / won / lost), when known
 * @returns {{ kind: string, label: string, href?: string, why: string, tone?: "needs"|"accent"|"" }}
 */
export function nextAction(p, stage) {
  const id = p.projectId ?? p.id;
  const base = id ? `/projects/${id}` : "";
  const s = p.summary ?? p.estimate_summary ?? null;
  const status = p.status || "intake";
  if (stage === "invite" || (!id && status === "invite")) return { kind: "start", label: tx("Start project"), why: tx("An invitation nobody has started yet"), tone: "accent" };
  if (stage === "won" || status === "won") return { kind: "open", label: tx("Open job"), href: base, why: tx("Won — the bid is frozen as awarded"), tone: "" };
  if (stage === "lost" || status === "lost") return { kind: "open", label: tx("Open"), href: base, why: tx("Lost"), tone: "" };
  if (stage === "submitted" || status === "submitted") return { kind: "result", label: tx("Record result"), href: `${base}#bid`, why: tx("Sent — waiting on the GC's answer"), tone: "accent" };
  if (status === "generating") return { kind: "wait", label: tx("Reading plans…"), href: `${base}#docs`, why: tx("The plans are being read"), tone: "" };
  if (status === "error") return { kind: "fix", label: tx("Fix the reading"), href: `${base}#docs`, why: tx("Plan reading needs attention"), tone: "needs" };
  if (!s || s.state === "empty" || !n(s.lines)) return { kind: "takeoff", label: tx("Start the takeoff"), href: `${base}/canvas`, why: tx("No estimate lines yet"), tone: "accent" };
  if (s.state === "placeholder") {
    const k = n(s.placeholder_lines) || n(s.unpriced_lines);
    return { kind: "price", label: tx("Price {{lines}}", { lines: lines(k) }), href: `${base}#estimate`, why: tx("{{lines}} still carry placeholder prices", { lines: lines(k) }), tone: "needs" };
  }
  if (s.state === "incomplete") {
    const k = n(s.unpriced_lines);
    return { kind: "price", label: tx("Price {{lines}}", { lines: lines(k) }), href: `${base}#estimate`, why: tx("{{lines}} have no price yet", { lines: lines(k) }), tone: "needs" };
  }
  if (n(s.unreviewed_lines)) {
    const k = n(s.unreviewed_lines);
    return { kind: "review", label: tx("Review {{lines}}", { lines: lines(k) }), href: `${base}#estimate`, why: tx("{{lines}} priced but not reviewed", { lines: lines(k) }), tone: "needs" };
  }
  if (status === "exported") return { kind: "send", label: tx("Send proposal"), href: `${base}#bid`, why: tx("Exported — not marked sent yet"), tone: "accent" };
  return { kind: "send", label: tx("Send proposal"), href: `${base}#bid`, why: tx("Priced and reviewed"), tone: "accent" };
}

/**
 * The total a list shows, in words when there is none: { text, money (bool), title }.
 * A total still carrying $1 placeholder prices is never shown as a bid.
 */
export function totalWords(summary, award) {
  if (award && Number.isFinite(Number(award.total)) && award.total !== null) return { text: formatMoney(Number(award.total), summary?.currency || "USD"), money: true, title: tx("Awarded total") };
  if (!summary) return { text: tx("Not priced yet"), money: false, title: "" };
  if (summary.state === "empty" || !n(summary.lines)) return { text: tx("No lines yet"), money: false, title: "" };
  if (summary.state === "placeholder") return { text: tx("No total yet"), money: false, title: tx("Draft {{money}} — not a bid while placeholder prices remain", { money: formatMoney(summary.bid_total, summary.currency || "USD") }) };
  if (summary.bid_total == null) return { text: tx("No total yet"), money: false, title: "" };
  const money = formatMoney(summary.bid_total, summary.currency || "USD");
  return summary.state === "incomplete" ? { text: money, money: true, title: tx("Partial: some lines have no price yet") } : { text: money, money: true, title: summary.frozen ? tx("As sent") : tx("As last priced") };
}

/** A short, stable tag that tells same-named projects apart (the tail of the project's id). */
export function projectTag(id) {
  const t = String(id || "").replace(/[^a-z0-9]/gi, "");
  return t.length > 6 ? t.slice(-6) : t;
}

/** Trade names of a project's packages, for a row's sub-line ("Flooring, Drywall"). */
export function tradeNames(p) {
  const names = (p?.work_packages || []).map((w) => w?.label || w?.trade).filter(Boolean);
  return [...new Set(names)];
}

// The five stages of a bid, as the project's own sheet index numbers them (00 Overview … 04 Proposal).
export const STAGE_STRIP = Object.freeze([
  ["overview", tx("Overview")], ["docs", tx("Documents")], ["takeoff", tx("Takeoff")], ["estimate", tx("Estimate")], ["proposal", tx("Proposal")],
]);
const SENT = ["submitted", "won", "lost"];

/**
 * Where a project stands in Overview → Documents → Takeoff → Estimate → Proposal, as sheet-index marks
 * (none ○ · progress ◐ · done ● · needs △). → { marks: [{id, label, status}], current: the stage to work on, in words }.
 * Read only from what the project list already carries (status, source files, the estimate summary).
 */
export function stageStrip(p) {
  const status = p?.status || "intake";
  const s = p?.estimate_summary || p?.summary || null;
  const files = (p?.source_files || []).length;
  const lines = n(s?.lines);
  const priced = s?.state === "priced";
  const unreviewed = n(s?.unreviewed_lines);
  const sent = SENT.includes(status);
  const overview = p?.name && (p?.bid_due_date || p?.bid?.bid_due_date) && p?.gc ? "done" : "progress";
  const docs = !files ? (sent ? "done" : "none") : status === "generating" ? "progress" : status === "error" ? "needs" : "done";
  const takeoff = sent ? "done" : !lines ? (files ? "progress" : "none") : priced ? "done" : "progress";
  const estimate = sent ? "done" : !lines ? "none"
    : s?.state === "placeholder" || s?.state === "incomplete" || unreviewed ? "needs" : priced ? "done" : "progress";
  const proposal = sent ? "done" : status === "exported" || (priced && !unreviewed) ? "progress" : "none";
  const marks = STAGE_STRIP.map(([id, label], i) => ({ id, label, status: [overview, docs, takeoff, estimate, proposal][i] }));
  const open = marks.find((m) => m.status === "needs") || marks.find((m) => m.status !== "done");
  return { marks, current: stageWordOf(status, open) };
}

// i18n: translate values
const STAGE_WORD = { overview: "Setting up", docs: "Documents", takeoff: "Takeoff", estimate: "Estimate", proposal: "Proposal" };
function stageWordOf(status, open) {
  if (status === "submitted") return tx("Sent");
  if (status === "won") return tx("Won");
  if (status === "lost") return tx("Lost");
  if (status === "generating") return tx("Reading plans");
  if (status === "error") return tx("Needs attention");
  // a project still in its first stage with its working status at New reads "New", the word its Settings and title block
  // show (lib/projectStatus.js; retest G13: the list said "Setting up" while Settings said "New")
  if (open?.id === "overview" && status === "intake") return tx("New");
  return open ? tx(STAGE_WORD[open.id]) : tx("Ready to send");
}

/**
 * The ONE word for where a job stands (fix round H1, e2e round 3: the same job read "Estimate" on Projects, "Bidding ·
 * in review" on Bids and "In review" on the dashboards). Every list outside the project uses this: Setting up,
 * Documents, Takeoff, Estimate, Proposal, Ready to send, Sent, Won, Lost (and Reading plans / Needs attention).
 */
export const stageWord = (p) => stageStrip(p).current;

/**
 * Bid numbers for projects that share a name: 1, 2, … in created order, so same-named jobs read apart in the
 * estimator's words ("Bid 2"). Projects with a unique name get none. → Map(id → number)
 */
export function bidNumbers(projects) {
  const key = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");
  const groups = new Map();
  for (const p of projects || []) { const k = key(p.name); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(p); }
  const out = new Map();
  for (const list of groups.values()) {
    if (list.length < 2) continue;
    [...list].sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || "")) || String(a.id).localeCompare(String(b.id)))
      .forEach((p, i) => out.set(p.id, i + 1));
  }
  return out;
}
