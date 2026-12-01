// Who is on the set, and where (owner, 2026-11-01: "see who is working on the set and which sheet each is on").
// Pure helpers over the presence rows the server sends (backend/collab/presence.py `view`): one entry per person
// (a person with two tabs counts once; the plans win over another page), grouped by the sheet they are on, with
// the tool and trade in use. Also the follow notice wording and the follow viewport fit.
import { tx } from "../i18n/index.js";

const TOOL_WORDS = {
  select: "Selecting", area: "Measuring area", deduct: "Cutting out", linear: "Measuring runs", surface: "Measuring walls",
  count: "Counting", zone: "Drawing zones", oneclick: "One-click fill", trace: "Tracing", runpoint: "Routing runs",
  runpick: "Picking runs", calibrate: "Setting the scale", viewport: "Setting a viewport scale", check: "Checking a length",
  text: tx("Adding a note"), cloud: "Revision cloud", callout: "Callout", dimension: "Dimensioning", highlight: "Highlighting",
  stamp: "Stamping", image: "Placing an image", annotation: "Marking up",
};
export const toolWords = (tool) => TOOL_WORDS[tool] || "";

const PAGE_WORDS = { canvas: "Plans", sheets: "Sheet gallery", assistant: "Assistant", documents: "Documents", home: "Overview" };

/** One row per person: the plans first (most recent canvas session), else their most recent row. */
export function byPerson(people = []) {
  const best = new Map();
  for (const row of people) {
    if (!row?.user_id) continue;
    const prior = best.get(row.user_id);
    const onPlans = row.where?.page === "canvas";
    if (!prior || onPlans || prior.where?.page !== "canvas") best.set(row.user_id, row);
  }
  return [...best.values()];
}

/** Map sheet id → the people on that sheet of the plans (canvas, or the gallery's focused sheet when `gallery`). */
export function peopleBySheet(people = [], { gallery = false } = {}) {
  const map = new Map();
  for (const person of byPerson(people)) {
    const page = person.where?.page, sheet = person.where?.sheet_id;
    if (!sheet || !(page === "canvas" || (gallery && page === "sheets"))) continue;
    if (!map.has(sheet)) map.set(sheet, []);
    map.get(sheet).push(person);
  }
  for (const list of map.values()) list.sort((a, b) => a.name.localeCompare(b.name));
  return map;
}

/**
 * The roster grouped by sheet: [{ key, sheetId, label, mine, people: [{…row, doing}] }].
 * Your own sheet first, then sheets by name, then the gallery, then people elsewhere in the project.
 * @param people  presence rows (peers; your own rows are filtered by selfId)
 * @param opts.selfId  your account id; opts.selfSheet  the sheet you are on
 * @param opts.sheetName  (sheetId) → display name; falls back to the label the person published, then the id
 * @param opts.pageName   (page) → display name for pages outside the plans
 */
export function rosterGroups(people = [], { selfId = "", selfSheet = "", sheetName, pageName } = {}) {
  const groups = new Map();
  const add = (key, base, person) => {
    if (!groups.has(key)) groups.set(key, { key, people: [], ...base });
    groups.get(key).people.push(person);
  };
  for (const person of byPerson(people)) {
    if (person.user_id === selfId) continue;
    const page = person.where?.page, sheet = person.where?.sheet_id;
    const doing = [person.activity?.trade, toolWords(person.activity?.tool)].filter(Boolean).join(" · ");
    const row = { ...person, doing, idle: !!person.idle };
    if (page === "canvas" && sheet) {
      const label = sheetName?.(sheet) || person.where?.label || sheet;
      add(`sheet:${sheet}`, { sheetId: sheet, label, mine: sheet === selfSheet, order: 0 }, row);
    } else if (page === "sheets") {
      add("gallery", { sheetId: null, label: tx("Browsing the sheet gallery"), mine: false, order: 1 }, row);
    } else {
      const where = pageName?.(page) || PAGE_WORDS[page] || (page ? page[0].toUpperCase() + page.slice(1) : "The project");
      add("elsewhere", { sheetId: null, label: tx("Elsewhere in the project"), mine: false, order: 2 }, { ...row, doing: where });
    }
  }
  return [...groups.values()]
    .map((group) => ({ ...group, people: group.people.sort((a, b) => a.name.localeCompare(b.name)) }))
    .sort((a, b) => (b.mine - a.mine) || (a.order - b.order) || a.label.localeCompare(b.label, undefined, { numeric: true }));
}

/** The people following `selfId`, one per person, in name order. */
export function followersOf(people = [], selfId = "") {
  const seen = new Map();
  for (const row of people) if (row?.following && row.following === selfId && row.user_id !== selfId) seen.set(row.user_id, row);
  return [...seen.values()].sort((a, b) => a.name.localeCompare(b.name));
}

const firstName = (name = "") => String(name).trim().split(/\s+/)[0] || "Someone";

/** "Dana is viewing your screen" · "Dana and Sam are viewing your screen" · "Dana and 2 others are viewing your screen" */
export function followNotice(followers = []) {
  if (!followers.length) return "";
  const [first, second] = followers.map((f) => firstName(f.name));
  if (followers.length === 1) return tx("{{first}} is viewing your screen", { first });
  if (followers.length === 2) return tx("{{first}} and {{second}} are viewing your screen", { first, second });
  return tx("{{first}} and {{v1}} others are viewing your screen", { first, v1: followers.length - 1 });
}

/**
 * Fit the leader's visible rectangle into the follower's canvas (Figma's follow): the follower sees at least what
 * the leader sees, centred, whatever the two screens' sizes. `remote` is the leader's published viewport
 * ({x, y, scale, width, height}: the sheet's screen offset and zoom); `local` is {width, height}.
 */
export function fitViewport(remote, local, { minScale = 0.02, maxScale = 32 } = {}) {
  if (!remote || !local?.width || !local?.height || !(remote.scale > 0) || !(remote.width > 0) || !(remote.height > 0)) return null;
  const left = -remote.x / remote.scale, top = -remote.y / remote.scale;
  const w = remote.width / remote.scale, h = remote.height / remote.scale;
  const scale = Math.min(maxScale, Math.max(minScale, Math.min(local.width / w, local.height / h)));
  return { x: local.width / 2 - (left + w / 2) * scale, y: local.height / 2 - (top + h / 2) * scale, scale };
}

/** Ease a viewport from `a` to `b` (t in 0..1, ease-out); zoom interpolates in log space so it feels even. */
export function blendViewport(a, b, t) {
  const k = 1 - (1 - Math.min(1, Math.max(0, t))) ** 3;
  const scale = Math.exp(Math.log(a.scale) + (Math.log(b.scale) - Math.log(a.scale)) * k);
  return { x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k, scale };
}

/**
 * Should a follow continue? Pure: reads the presence rows (`everyone`, your own sessions included).
 * Returns { stop: false, confirmed } or { stop: true, reason }. The server strips a follow it no longer allows
 * from YOUR OWN row; once your row has shown the follow (`confirmed`), its absence means the server refused it.
 */
export function followCheck({ target, epoch = 0, via = null, confirmed = false, everyone = [], selfId = "", sessionId = "" }) {
  if (!target) return { stop: true, reason: "none" };
  const lead = everyone.filter((row) => row.user_id === target);
  if (!lead.length) return { stop: true, reason: "left" };
  if (lead.every((row) => row.follow_ok === false)) return { stop: true, reason: "opted_out" };
  if (Math.max(0, ...lead.map((row) => Number(row.followers_reset) || 0)) > epoch) return { stop: true, reason: "reset" };
  if (via && !lead.some((row) => row.spotlight === via)) return { stop: true, reason: "presenting_ended" };
  if (lead.every((row) => row.where?.page !== "canvas" && row.where?.page !== "sheets")) return { stop: true, reason: "left_plans" };
  const own = everyone.find((row) => row.user_id === selfId && (!sessionId || row.session_id === sessionId));
  if (own?.following === target) return { stop: false, confirmed: true };
  if (confirmed && own) return { stop: true, reason: "refused" };
  return { stop: false, confirmed };
}

const STOP_WORDS = {
  left: (n) => tx("{{n}} left the project — follow ended.", { n }),
  left_plans: (n) => tx("{{n}} left the plans — follow ended.", { n }),
  opted_out: (n) => tx("{{n}} has turned off following.", { n }),
  reset: (n) => tx("{{n}} stopped everyone following them.", { n }),
  presenting_ended: (n) => tx("{{n}} stopped presenting.", { n }),
  refused: (n) => tx("Following {{n}} isn't allowed right now.", { n }),
};
export const followStopMessage = (reason, name) => (STOP_WORDS[reason] ? STOP_WORDS[reason](firstName(name)) : "");

/** Spotlight invitations you have not answered: one per presenter, never your own, never someone you follow. */
export function spotlightInvites(people = [], { selfId = "", following = null, dismissed = new Set() } = {}) {
  const seen = new Map();
  for (const row of people)
    if (row.spotlight && row.user_id !== selfId && row.user_id !== following && row.follow_ok !== false && !dismissed.has(row.spotlight))
      seen.set(row.user_id, row);
  return [...seen.values()];
}
