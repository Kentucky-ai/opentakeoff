// Sheet claims and sheet locks (backend collab/claims.py) — the pure half: who holds which sheet,
// what the badge on a tab / switcher row / gallery card / Documents card says, whether the canvas is
// read-only here, and the one-time warning a teammate gets when they start measuring on a claimed
// sheet. No React, no DOM (scripts/test_sheet_locks.mjs).
import { tx } from "../i18n/index.js";

export const EMPTY_SHEET_STATE = Object.freeze({ enabled: false, locks: [], claims: [], me: "", can_manage: false, ttl_seconds: 180, heartbeat_seconds: 45 });

// A single-page file is "plan.pdf" or "plan.pdf#1" — one sheet either way (the server folds them the same).
export const sheetKey = (id) => { const s = String(id ?? "").trim(); return s.endsWith("#1") ? s.slice(0, -2) : s; };

export function lockFor(state, key) {
  const k = sheetKey(key);
  return (state?.locks || []).find((lock) => sheetKey(lock.sheet_id) === k) || null;
}

export function claimsFor(state, key) {
  const k = sheetKey(key);
  return (state?.claims || []).filter((claim) => sheetKey(claim.sheet_id) === k);
}

export const lockedByOther = (state, key, me = state?.me) => {
  const lock = lockFor(state, key);
  return !!lock && lock.holder_id !== me;
};

export const myLocks = (state, me = state?.me) => (state?.locks || []).filter((lock) => lock.holder_id === me);

export function firstName(name) {
  const text = String(name || "").trim();
  return text.split(/\s+/)[0] || "A teammate";
}

export function initials(name) {
  const parts = String(name || "").trim().split(/\s+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

// "12 min", "1 h 05 min", "just now" — how long the holder has had it.
export function heldFor(seconds) {
  const s = Math.max(0, Math.floor(Number(seconds) || 0));
  if (s < 60) return tx("just now");
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

// Seconds since the lock was taken, as of `nowMs`, from the server's own answer (held_seconds at fetch time).
export function heldSeconds(lock, nowMs = Date.now(), fetchedAtMs = nowMs) {
  if (!lock) return 0;
  return Math.max(0, (Number(lock.held_seconds) || 0) + Math.max(0, (nowMs - fetchedAtMs) / 1000));
}

export function lockLine(lock, me, seconds = lock?.held_seconds) {
  if (!lock) return "";
  if (lock.holder_id === me) return tx("You have this sheet locked");
  const held = heldFor(seconds);
  return tx("Locked by {{firstName}} · {{v1}}", { firstName: firstName(lock.holder_name), v1: held === "just now" ? tx("just now") : held });
}

// The claim's own words: "tester — Drywall", "tester" (whole sheet).
export const claimLabel = (claim) => `${firstName(claim.holder_name)}${claim.package_label ? ` — ${claim.package_label}` : ""}`;

// One badge per sheet for the compact places (tab, switcher row, gallery card, Documents card). A lock outranks claims.
export function sheetBadge(state, key, me = state?.me) {
  if (!state?.enabled) return null;
  const lock = lockFor(state, key);
  if (lock) {
    const mine = lock.holder_id === me;
    return { kind: "lock", tone: mine ? "mine" : "other", text: mine ? tx("Locked · you") : tx("Locked · {{firstName}}", { firstName: firstName(lock.holder_name) }),
      initials: initials(lock.holder_name), title: mine ? tx("You have this sheet locked — only you can change its takeoff") : tx("{{holder_name}} has this sheet locked — it is read-only for you", { holder_name: lock.holder_name }) };
  }
  const claims = claimsFor(state, key);
  if (!claims.length) return null;
  const mine = claims.some((claim) => claim.holder_id === me);
  const others = claims.filter((claim) => claim.holder_id !== me);
  const lead = others[0] || claims[0];
  const more = claims.length > 1 ? ` +${claims.length - 1}` : "";
  return { kind: "claim", tone: mine && !others.length ? "mine" : "other", text: `${mine && !others.length ? "You" : firstName(lead.holder_name)}${lead.package_label ? ` · ${lead.package_label}` : ""}${more}`,
    initials: initials(lead.holder_name),
    title: claims.map((claim) => tx("{{v1}} taking off {{v2}}", { v1: claim.holder_id === me ? tx("You are") : `${claim.holder_name} is`, v2: claim.package_label || tx("this sheet") })).join("\n") };
}

// The warning a teammate gets once when they start measuring on a sheet someone else claimed.
// `packageId` (the active condition's trade) narrows it: a claim for another trade still shows, worded softly.
export function claimWarning(state, key, me = state?.me, packageId = "", warned = new Set()) {
  if (!state?.enabled) return null;
  const k = sheetKey(key);
  const others = claimsFor(state, k).filter((claim) => claim.holder_id !== me);
  if (!others.length) return null;
  const same = others.filter((claim) => !claim.package_id || !packageId || claim.package_id === packageId);
  const pick = same[0] || others[0];
  const token = `${k}|${pick.id}`;
  if (warned.has(token)) return null;
  warned.add(token);
  const scope = pick.package_label || "this sheet";
  return same.length
    ? tx("{{firstName}} is taking off {{scope}} here. Your work still saves — check with them so nothing is counted twice.", { firstName: firstName(pick.holder_name), scope })
    : tx("{{firstName}} has claimed {{scope}} on this sheet. Your trade is different, so carry on.", { firstName: firstName(pick.holder_name), scope });
}

// The sheets an edit touches that someone else holds: shapes added, removed, moved onto or off a locked sheet,
// or changed while on one. `isLocked(key)` answers for one sheet.
export function lockedSheetsTouched(before = [], after = [], isLocked = () => false) {
  const old = new Map((before || []).map((shape) => [shape.id, shape]));
  const next = new Map((after || []).map((shape) => [shape.id, shape]));
  const hit = new Set();
  for (const [id, shape] of next) {
    const prev = old.get(id);
    if (prev === shape) continue;
    if (!prev || JSON.stringify(prev) !== JSON.stringify(shape)) {
      if (isLocked(shape.sheet_id)) hit.add(sheetKey(shape.sheet_id));
      if (prev && isLocked(prev.sheet_id)) hit.add(sheetKey(prev.sheet_id));
    }
  }
  for (const [id, shape] of old) if (!next.has(id) && isLocked(shape.sheet_id)) hit.add(sheetKey(shape.sheet_id));
  return [...hit];
}

// A per-sheet map (scales, calibrations, sheet levels) edited from `before` to `after`: the locked sheets whose entry
// was added, removed or changed. The server refuses those writes (423 on the sheet), so the canvas refuses them first.
export function lockedKeysChanged(before = {}, after = {}, isLocked = () => false) {
  const hit = new Set();
  for (const key of new Set([...Object.keys(before || {}), ...Object.keys(after || {})])) {
    const prev = before?.[key], next = after?.[key];
    if (prev === next || JSON.stringify(prev) === JSON.stringify(next)) continue;
    if (isLocked(key)) hit.add(sheetKey(key));
  }
  return [...hit];
}

// A derived whole-array recompute (a rescale's or a heal's `computed`) with every shape on a sheet someone else holds
// left exactly as it was: that sheet is its holder's to re-figure, and their write arrives on the live channel.
export function freeOfLocks(before = [], after = [], isLocked = () => false) {
  const old = new Map((before || []).map((shape) => [shape.id, shape]));
  return (after || []).map((shape) => (old.has(shape.id) && isLocked(old.get(shape.id).sheet_id) ? old.get(shape.id) : shape));
}

// Conditions whose change would reach a locked sheet (the server refuses those: a condition change re-figures every
// shape it has there). Returns the locked sheets touched by changing `changedIds`.
export function conditionLockedSheets(changedIds, shapes = [], isLocked = () => false) {
  const ids = new Set(changedIds || []);
  const hit = new Set();
  for (const shape of shapes || []) if (ids.has(shape.condition_id) && isLocked(shape.sheet_id)) hit.add(sheetKey(shape.sheet_id));
  return [...hit];
}

export function changedConditionIds(before = [], after = []) {
  const old = new Map((before || []).map((c) => [c.id, c]));
  const out = [];
  for (const c of after || []) { const prev = old.get(c.id); if (prev && prev !== c && JSON.stringify(prev) !== JSON.stringify(c)) out.push(c.id); }
  for (const c of before || []) if (!(after || []).some((x) => x.id === c.id)) out.push(c.id);
  return out;
}

// The message a refused edit shows (client side, before the server would 423 it): the first of `keys` a teammate holds.
export function lockedMessage(state, keys, sheetName = (k) => k) {
  const key = (keys || []).find((k) => lockedByOther(state, k));
  const lock = key != null ? lockFor(state, key) : null;
  if (!lock) return "";
  return tx("{{sheetName}} is locked by {{holder_name}} — it's read-only for you. Request access to work on it.", { sheetName: sheetName(sheetKey(lock.sheet_id)), holder_name: lock.holder_name });
}

// A lock refusal on screen (`shown` = { text, keys }) describes the lock at the moment it was raised. When the locks
// change it must follow them (FINAL2 B10: "locked by Dana" stayed up after Dana handed over and tester took the sheet):
// null = still true; { text: "" } = released, or now yours — dismiss it; { text } = a new holder — say who.
export function lockToastUpdate(shown, state, sheetName = (k) => k) {
  if (!shown || !shown.text) return null;
  const next = lockedMessage(state, shown.keys || [], sheetName);
  return next === shown.text ? null : { text: next };
}

// A server state packet (live 'sheet_locks', or a fetch) as the hook keeps it: timestamped so countdowns run locally.
export function adoptState(previous, next, nowMs = Date.now()) {
  if (!next || typeof next !== "object") return previous;
  return { ...EMPTY_SHEET_STATE, ...previous, ...next, locks: Array.isArray(next.locks) ? next.locks : [], claims: Array.isArray(next.claims) ? next.claims : [], fetchedAt: nowMs };
}

// The heartbeat runs only while this person holds a lock here; the interval is the server's own.
export const heartbeatDelayMs = (state) => Math.max(10, Number(state?.heartbeat_seconds) || 45) * 1000;
export const needsHeartbeat = (state, me = state?.me) => !!state?.enabled && myLocks(state, me).length > 0;

// Trades a person can claim on a sheet: every real work package (not the catch-all General), theirs first, minus ones
// they already claimed here.
export const claimable = (packages, activeId, myClaims) => (packages || [])
  .filter((p) => p?.id && p.trade !== "general" && !myClaims.some((c) => c.package_id === p.id))
  .sort((a, b) => (b.id === activeId) - (a.id === activeId));

