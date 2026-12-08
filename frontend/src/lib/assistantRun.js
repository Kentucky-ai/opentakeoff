// An AI takeoff run as the launcher and the result card show it — the pure half (node-tested in
// scripts/test_assistant_run.mjs). The server side is backend/ai_takeoff_api.py (the run: plain stages, a state per
// sheet) and backend/procedures/receipt.py view() (the result: quantities per condition, open items, next steps).
//
//   runProgress(run)            → { title, stages, sheets, line, finished, tone }   ("A101 measured · A102 queued")
//   conditionRows(card, tally)  → the quantity table: the run's quantities with the canvas's live kept / suggested
//   launchScope(trade, mode, …) → the sheets a run would cover for "this sheet" / "pick" / "all", with counts
//   nextAction(a)               → what a next-step button does in the app (never a chat message)
//   questionTally(qs, ids)      → the one decision counter the chat card and the Decisions tab share
//   plainError(e)               → an error the person can act on: never a raw TypeError, always a next step
import { tx, appLocale } from "../i18n/index.js";

export const STAGE_MARK = { done: "✓", active: null, pending: "○", skipped: "–", failed: "!", waiting: "!", unknown: "?" };
export const STAGE_WORD = {
  done: "done", active: "in progress", pending: "not started", skipped: "skipped", failed: "failed",
  waiting: "waiting for you", unknown: "not confirmed",
};
// A sheet's state in one word, in the order a run moves through them.
export const SHEET_WORD = {
  queued: "queued", measuring: "measuring", measured: "measured", done: "done", "needs scale": "needs a scale",
  "not used": "not used", unknown: "not confirmed",
};
const FINISHED = new Set(["done", "failed", "stopped", "needs_scale", "still_running", "interrupted", "none_proposed",
  "needs_model_ok"]);   // waiting for the person's OK on a paid model read: the card offers "Run it: $X" (was shown as running)

export const sheetName = (s) => String(s?.label || s?.sheet_id || "").replace(/\.pdf(#|$)/i, "$1");

const plural = (n, one, many = `${one}s`) => `${Number(n).toLocaleString(appLocale())} ${tx(n === 1 ? one : many)}`;

// The run's progress, every step in plain words; a step the run never confirmed reads "not confirmed", never ✓.
export function runProgress(run) {
  if (!run) return null;
  const stages = (run.stages || []).map((s) => ({ name: s.name, label: s.label, state: s.state || "pending",
    word: STAGE_WORD[s.state] || s.state }));
  const sheets = (run.sheets || []).map((s) => {
    const state = (run.sheet_states || {})[s.sheet_id] || "queued";
    return { sheet_id: s.sheet_id, label: sheetName(s), state, word: SHEET_WORD[state] || state };
  });
  const finished = FINISHED.has(run.state);
  const active = stages.find((s) => s.state === "active");
  const tone = run.state === "done" ? "ok" : ["failed", "interrupted", "stopped"].includes(run.state) ? "bad"
    : ["needs_scale", "needs_model_ok"].includes(run.state) ? "warn" : "run";
  const title = !finished ? (active ? active.label : tx("Starting"))
    : run.state === "done" ? tx("Finished") : run.state === "needs_scale" ? tx("Waiting for a scale")
    : run.state === "needs_model_ok" ? tx("Waiting for your OK")
    : run.state === "still_running" ? tx("Still reading on the server") : run.state === "stopped" ? tx("Stopped")
    : run.state === "interrupted" ? tx("Interrupted") : tx("Didn't finish");
  return { title, stages, sheets, finished, tone, line: sheets.map((s) => `${s.label} ${s.word}`).join(" · "),
           waited_s: run.waited_s || 0 };
}

// "1,240" / "12.5": quantities as the run reports them (whole above 10, one decimal below; counts whole).
export function fmtQty(v, unit = "") {
  if (v == null || !Number.isFinite(Number(v))) return "—";
  const n = Number(v);
  const digits = unit === "EA" || Math.abs(n) >= 10 ? 0 : 1;
  return n.toLocaleString(appLocale(), { maximumFractionDigits: digits, minimumFractionDigits: 0 });
}

const tagKey = (t) => String(t || "").toUpperCase().replace(/[^A-Z0-9]/g, "");

// The quantity table: one row per condition and unit. `qty` is the run's own number (never re-derived); kept and
// suggested come from the canvas now (GET /ai-takeoff/tally), so the row follows the person's Keep / Dismiss.
export function conditionRows(card, tally = null) {
  const live = Array.isArray(tally) ? tally : null;
  const used = new Set();
  const rows = (card?.conditions || []).map((c) => {
    const k = live ? live.findIndex((t, i) => !used.has(i) && t.unit === c.unit
      && ((c.condition_id && t.condition_id === c.condition_id) || tagKey(t.tag) === tagKey(c.code))) : -1;
    if (k >= 0) used.add(k);
    const t = k >= 0 ? live[k] : null;
    return { code: c.what && c.what !== c.code ? `${c.code} (${c.what})` : c.code, unit: c.unit, qty: c.qty, order_qty: c.order_qty,
             waste_pct: c.waste_pct, items: c.items, notes: c.notes || [],
             kept: t ? t.kept : null, suggested: t ? t.suggested : null, kept_n: t ? t.kept_n : null, suggested_n: t ? t.suggested_n : null };
  });
  return rows;
}

// Which sheets a run covers. mode: "sheet" (the one on screen), "pick" (the ones ticked), "all" (every sheet the plan
// set has for the trade). A job-wide trade (doors, plumbing…) reads across the set, so it only offers "all".
export function launchScope(trade, mode, { screenSheet = "", picked = [], max = 12 } = {}) {
  const sheets = trade?.sheets || [];
  const same = (a, b) => String(a || "").replace(/#1$/, "") === String(b || "").replace(/#1$/, "");
  const here = sheets.find((s) => same(s.sheet_id, screenSheet)) || null;
  const options = trade?.job_wide ? ["all"] : ["sheet", "pick", "all"];
  let m = options.includes(mode) ? mode : (here && !trade?.job_wide ? "sheet" : "all");
  // "This sheet" while the sheet on screen is not one of the trade's: the run covers the trade's sheets instead of none
  // (it used to offer "Take off … on 0 sheets" with the button off)
  const fellBack = m === "sheet" && !here;
  if (fellBack) m = "all";
  let chosen = m === "sheet" ? (here ? [here] : []) : m === "pick" ? sheets.filter((s) => picked.some((p) => same(p, s.sheet_id))) : sheets;
  const over = Math.max(0, chosen.length - max);
  chosen = chosen.slice(0, max);
  const why = m === "pick" && !chosen.length ? tx("Tick at least one sheet.") : "";
  return { mode: m, options, here, sheets: chosen, count: chosen.length, total: sheets.length, over, why,
           ok: chosen.length > 0, fellBack };
}

// A next step the result card offers, as what the app does with it (no chat message):
//   confirm_scale  set the printed scale on the sheet, then run the same takeoff again
//   calibrate      open the sheet to set its scale
//   run_again      run the same takeoff on the same sheets
//   approve_model  run it again with the person's OK for the paid model read, capped at the price shown
//   open_decisions open the Decisions tab
//   review_suggestions  open the sheet with its suggestions to keep or dismiss
export function nextAction(a) {
  const kind = a?.action;
  if (!["confirm_scale", "calibrate", "run_again", "approve_model", "open_decisions", "review_suggestions", "open_suite"].includes(kind)) return null;
  return { kind, label: a.button || a.text || kind, sheet_id: a.sheet_id || "", scale: a.scale || "", primary: kind !== "calibrate",
    ...(kind === "open_suite" ? { suite: a.kind || "" } : {}),
    ...(kind === "approve_model" ? { estimate_usd: typeof a.estimate_usd === "number" ? a.estimate_usd : null, title: a.title || "" } : {}) };
}

// One decision counter for the chat card and the Decisions tab: both read the same question list (GET /questions).
// `ids` limits it to one run's questions; without them it is the project's.
export function questionTally(questions, ids = null) {
  const pick = Array.isArray(ids) ? new Set(ids) : null;
  const qs = (questions || []).filter((q) => !pick || pick.has(q.id));
  const open = qs.filter((q) => q.status !== "decided").length;
  return { total: qs.length, open, answered: qs.length - open,
           label: qs.length ? `${plural(open, "question")} open${qs.length - open ? " " + tx("· {{v1}} answered", { v1: qs.length - open }) : ""}` : "" };
}

// The open-items list in the card: questions first, each with where it is.
export function openItems(card) {
  const items = card?.open_items || [];
  return [...items.filter((i) => i.kind === "question"), ...items.filter((i) => i.kind !== "question")];
}

// Raw exception text never reaches the person (a "TypeError: …" or a stack line reads as a broken app).
const RAW = /(^|\s)(\w*Error|Exception|Traceback)\b|^\s*at\s+\S+\s+\(|\b(undefined|null) is not\b|Cannot read propert/;
export function plainError(error, fallback = "Something went wrong.") {
  const msg = String(error?.message || error || "").trim();
  if (!msg || RAW.test(msg)) return fallback;
  return msg.length > 220 ? `${msg.slice(0, 217)}…` : msg;
}

// Open the canvas's AI takeoff launcher, prefilled (and optionally started): the chat's starters, a result card's
// "Run again" and a floor model's "Take off rooms" all come here instead of sending a chat message. Returns the
// canvas link to navigate to when no launcher for the project is on screen (the launcher reads it on arrival).
// approve: { models_ok, max_usd } the person's OK for a paid model read (the chat card's "Run it: $X"), carried to the run
export function openLauncher({ projectId, trade = "", sheets = [], autostart = false, approve = null } = {}) {
  if (!projectId) return "";
  const ok = approve && approve.models_ok ? approve : null;
  if (typeof window !== "undefined") {
    const detail = { projectId, trade, sheets, autostart, approve: ok, handled: false };
    window.dispatchEvent(new CustomEvent("otp:ai-takeoff-open", { detail }));
    if (detail.handled) return "";
  }
  const q = new URLSearchParams({ ...(sheets[0] ? { sheet: sheets[0] } : {}), ai_takeoff: "1",
    ...(trade ? { ai_trade: trade } : {}), ...(sheets.length ? { ai_sheets: sheets.join(",") } : {}), ...(autostart ? { ai_start: "1" } : {}),
    ...(ok ? { ai_ok: "1", ...(ok.max_usd != null ? { ai_max: String(ok.max_usd) } : {}) } : {}) });
  return `/projects/${encodeURIComponent(projectId)}/canvas?${q}`;
}

// The launcher's request from a canvas link (openLauncher's fallback, or the bell's ?ai_run=), or null.
export function launcherRequest(search) {
  const q = new URLSearchParams(search || "");
  if (!q.get("ai_takeoff") && !q.get("ai_run")) return null;
  return { trade: q.get("ai_trade") || "", sheets: (q.get("ai_sheets") || "").split(",").filter(Boolean),
           autostart: q.get("ai_start") === "1", runId: q.get("ai_run") || "",
           approve: q.get("ai_ok") === "1" ? { models_ok: true, ...(Number.isFinite(parseFloat(q.get("ai_max"))) ? { max_usd: parseFloat(q.get("ai_max")) } : {}) } : null };
}

// The summary the bell / toast says when a run finishes.
export function finishNote(run) {
  const v = run?.result;
  const where = (run?.sheets || []).map(sheetName).slice(0, 3).join(", ") + ((run?.sheets || []).length > 3 ? "…" : "");
  if (!run) return "";
  if (run.state === "done") return tx("{{label}} on {{where}}: {{v1}}.", { label: run.label, where, v1: v?.summary || "finished" });
  if (run.state === "needs_scale") return tx("{{label}} on {{where}} needs a scale before it can measure.", { label: run.label, where });
  if (run.state === "still_running") return tx("{{label}} on {{where}} is still reading on the server.", { label: run.label, where });
  if (run.state === "stopped") return tx("{{label}} stopped. Anything already suggested is on the canvas.", { label: run.label });
  if (run.state === "interrupted") return tx("{{label}} was interrupted. Anything it suggested is on the canvas for review.", { label: run.label });
  return `${run.label} didn't finish. ${v?.summary || ""}`.trim();
}
