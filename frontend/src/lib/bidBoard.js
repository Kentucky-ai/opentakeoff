// The Bids board's cards (pages/Bids.jsx), as a pure function the node test shares (scripts/test_bid_board.mjs).
// One card per project: a project still being bid (or submitted and waiting on a result), plus invitations to bid the
// Inbox read that no one has started. Invitations for the same project name from several GCs are one card, and an
// invitation for a project that already exists joins that project's card. Two projects that share a name are still two
// cards (two jobs, often two estimators). Sorted by bid date, soonest first; no date last.
//
// `decided: true` also keeps won and lost projects on the board (stages "won" / "lost"), so the board can track
// results and a win rate; without it the board is the open pipeline only, as before.
import { isSample } from "./projectNext.js";

const WORKING = ["intake", "generating", "parsed", "in_review", "exported", "error"];

/** The pipeline's stages, in the order a bid moves through them. */
export const STAGES = Object.freeze(["invite", "working", "submitted", "won", "lost"]);
export const OPEN_STAGES = Object.freeze(["invite", "working", "submitted"]);

export const normName = (s) => String(s || "").toLowerCase().replace(/&/g, " and ").replace(/[^a-z0-9]+/g, " ").replace(/\b(the|project|bid|invitation|to|itb|rfp)\b/g, " ").replace(/\s+/g, " ").trim();

function parseDate(s) {
  if (!s) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s).trim());
  const d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(s);
  return isNaN(d.getTime()) ? null : d;
}
const iso = (d) => (d ? `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}` : "");

/** The stage a project's status puts it in, or null when it is not on the board. */
export function stageOf(status, { decided = false } = {}) {
  const s = status || "intake";
  if (WORKING.includes(s)) return "working";
  if (s === "submitted") return "submitted";
  if (decided && (s === "won" || s === "lost")) return s;
  return null;
}

export function bidBoard({ projects = [], messages = [], today = new Date(), decided = false } = {}) {
  const day0 = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const cards = new Map();
  const byName = new Map();   // normalised name → the first card with it (an invitation joins it)
  const card = (key, seed) => { if (!cards.has(key)) cards.set(key, { key, gcs: [], inviteIds: [], due: null, dueTime: "", ...seed }); return cards.get(key); };
  const addGc = (c, gc) => { const g = String(gc || "").trim(); if (g && !c.gcs.some((x) => x.toLowerCase() === g.toLowerCase())) c.gcs.push(g); };
  const addDue = (c, date, time) => { const d = parseDate(date); if (d && (!c.due || d < c.due)) { c.due = d; c.dueTime = time || ""; } };

  for (const p of projects) {
    if (p.archived) continue;
    const stage = stageOf(p.status, { decided });
    if (!stage) continue;   // won and lost are done bidding (unless the board tracks results)
    const name = normName(p.name);
    const c = card(`p:${p.id}`, { name: p.name, projectId: p.id, status: p.status || "intake", stage, fromEmail: p.from_inbox || null,
      summary: p.estimate_summary || null, award: p.award || null, owner: p.owner || p.bid?.claimed_by || "", sample: isSample(p) });
    if (name && !byName.has(name)) byName.set(name, c);
    addGc(c, p.gc);
    addDue(c, p.bid_due_date || p.bid?.bid_due_date, p.bid_due_time);
  }
  for (const m of messages) {
    const t = m.triage || {};
    if (t.category !== "bid_invite" || m.action_done || m.archived) continue;
    const e = t.extract || {};
    const name = e.project_name || m.subject || "Invitation to bid";
    const norm = normName(name);
    let c = norm ? byName.get(norm) : null;
    if (!c) {
      c = card(`i:${norm || m.id}`, { name, projectId: null, status: "invite", stage: "invite", summary: null, award: null, owner: "" });
      if (norm) byName.set(norm, c);
    }
    addGc(c, e.gc_company);
    addDue(c, e.bid_due_date, e.bid_due_time);
    if (!c.projectId) c.inviteIds.push(m.id);
  }
  return [...cards.values()]
    .map((c) => ({ ...c, daysLeft: c.due ? Math.round((c.due - day0) / 86400000) : null, due: iso(c.due) }))
    // the fictional sample last, whatever its date (it is never one of the company's bids)
    .sort((a, b) => (!!a.sample - !!b.sample) || (a.due && b.due ? a.due.localeCompare(b.due) : a.due ? -1 : b.due ? 1 : a.name.localeCompare(b.name)));
}

/** A card's dollar value for the pipeline: an award's total once won, else the priced bid total — never a total that
 *  still carries $1 placeholder prices (estimateSummary "placeholder") or an estimate with no lines. */
export function cardValue(c) {
  if (c.stage === "won" && Number.isFinite(Number(c.award?.total)) && c.award?.total !== null) return Number(c.award.total);
  const s = c.summary;
  if (!s || s.state === "placeholder" || s.state === "empty" || s.bid_total == null) return null;
  const v = Number(s.bid_total);
  return Number.isFinite(v) ? v : null;
}

/**
 * The board's title-block numbers.
 * → { counts: {invite, working, submitted, won, lost}, open, dueThisWeek, overdue, pipeline, pipelineUnpriced,
 *     winRate (0..1 or null), decided, currency }
 * "Due this week" counts open bids due today through 7 days out; "overdue" open bids (not yet sent) past their date.
 */
export function boardTotals(cards) {
  const counts = Object.fromEntries(STAGES.map((s) => [s, 0]));
  let dueThisWeek = 0, overdue = 0, pipeline = 0, pipelineUnpriced = 0, currency = "";
  for (const c of cards) {
    if (c.sample) continue;   // the sample project counts in no figure (e2e round 3, P0-1)
    counts[c.stage] = (counts[c.stage] || 0) + 1;
    const open = OPEN_STAGES.includes(c.stage);
    if (open && c.daysLeft != null && c.daysLeft >= 0 && c.daysLeft <= 7) dueThisWeek++;
    if ((c.stage === "invite" || c.stage === "working") && c.daysLeft != null && c.daysLeft < 0) overdue++;
    if (open) {
      const v = cardValue(c);
      if (v == null) pipelineUnpriced++;
      else { pipeline += v; currency = currency || c.summary?.currency || ""; }
    }
  }
  const decided = counts.won + counts.lost;
  return {
    counts, open: counts.invite + counts.working + counts.submitted, dueThisWeek, overdue,
    pipeline, pipelineUnpriced, decided, winRate: decided ? counts.won / decided : null, currency: currency || "USD",
  };
}
