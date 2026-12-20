// The Slip-sheet dialog's words (components/SlipSheetDialog.jsx), in the reader's language: how a pair was made, the
// reasons and notes the server writes in English (backend/revision_api.py plan() / apply()), and every count said with
// its own singular and plural sentence — never an English "s" glued on (verify-b, H04/H05: the dialog said "pair<s>",
// "takeoff<s>", "changed region<s>", "addendum link" and "Plan Indexer" in English in every language).
// Pure: scripts/test_slip_sheet_text.mjs.
import { tx } from "../i18n/index.js";

/** How a pair was made: the addendum record's link, the Plan Indexer, a same-name re-upload, or by hand. */
export function sourceText(source, { auto = true, confirmed = true } = {}) {
  if (!auto) return tx("by hand");
  const base = source === "addendum" ? tx("addendum link")
    : source === "plan_index" ? tx("Plan Indexer")
    : source === "file_revision" ? tx("same file uploaded again")
    : String(source || "");
  return source === "addendum" && confirmed === false ? `${base} · ${tx("unconfirmed")}` : base;
}

/** A pair row's reason (plan()), translated; anything else as the server wrote it. */
export function reasonText(reason) {
  const s = String(reason || "").trim();
  let m;
  // the addenda record's page reasons too (Documents › Addenda details; verify-c H07: they were English in es/de)
  if ((m = s.match(/^(.*?) — read by the free open-source reader: confirm the pair$/))) {
    const head = reasonText(m[1]);
    return head ? tx("{{reason}} — read on this computer: confirm the pair", { reason: head }) : tx("read on this computer: confirm the pair");
  }
  if ((m = s.match(/^marked a new sheet by (.+)$/))) return tx("marked a new sheet by {{who}}", { who: m[1] });
  if ((m = s.match(/^unlinked by (.+)$/))) return tx("unlinked by {{who}}", { who: m[1] });
  if ((m = s.match(/^linked by (.+?) — voids the earlier sheet$/))) return tx("linked by {{who}} — voids the earlier sheet", { who: m[1] });
  if ((m = s.match(/^linked by (.+)$/))) return tx("linked by {{who}}", { who: m[1] });
  if ((m = s.match(/^no prior sheet numbered (\S+)$/))) return tx("no earlier sheet numbered {{no}}", { no: m[1] });
  if (s === "marked a new sheet") return tx("marked a new sheet");
  if (s === "unlinked: it replaces no earlier sheet") return tx("unlinked: it replaces no earlier sheet");
  if (s === "no sheet number read on this computer (a scan, or no title block) — pair it by hand") return tx("no sheet number read on this computer (a scan, or no title block) — pair it by hand");
  if (s === "the Plan Indexer has not read this file — pair it by hand") return tx("the Plan Indexer has not read this file — pair it by hand");
  if (s === "no sheet number read in the title block — pair it by hand") return tx("no sheet number read in the title block — pair it by hand");
  if ((m = s.match(/^read (.+) on this computer — confirm its pair in Documents › Addenda, or pick the earlier sheet here$/))) {
    return tx("read {{no}} on this computer — confirm its pair in Documents › Addenda, or pick the earlier sheet here", { no: m[1] });
  }
  if ((m = s.match(/^no earlier sheet numbered (.+)$/))) return tx("no earlier sheet numbered {{no}}", { no: m[1] });
  if ((m = s.match(/^(\d+) earlier pages \/ (\d+) new pages carry (.+) — pick the page by hand$/))) {
    return tx("{{a}} earlier pages and {{b}} new pages carry {{no}} — pick the page by hand", { a: m[1], b: m[2], no: m[3] });
  }
  return s;
}

// the server's "no number" reasons: said only when the app has no number for the page either
const NO_NUMBER = new Set([
  "no sheet number read on this computer (a scan, or no title block) — pair it by hand",
  "the Plan Indexer has not read this file — pair it by hand",
  "no sheet number read in the title block — pair it by hand",
]);

/** A row's sheet number: the plan's, else the one the app already has for the page (sheet index, page label). */
export function rowNumber(row, numberOf) {
  return String(row?.sheet_no || numberOf?.(row?.incoming) || "").trim();
}

/** A row's reason, never "no sheet number read" for a sheet the app knows the number of (P3: a numbered sheet said so). */
export function rowReasonText(reason, no) {
  if (no && NO_NUMBER.has(String(reason || "").trim())) return tx("{{no}}: no earlier sheet was paired by this number — pick it from the list", { no });
  return reasonText(reason);
}

/** Carry is offered only with something to carry: a pair, no earlier sheet picked twice, and at least one takeoff. */
export function canCarry({ busy, checking, pairs, dupes, takeoffs }) {
  return !busy && !checking && pairs > 0 && !dupes && takeoffs > 0;
}

/** The footer: "1 pair · 3 takeoffs to carry". */
export function pairsText(pairs, takeoffs) {
  const p = pairs === 1 ? tx("1 pair") : tx("{{n}} pairs", { n: pairs });
  const t = takeoffs === 1 ? tx("1 takeoff to carry") : tx("{{n}} takeoffs to carry", { n: takeoffs });
  return `${p} · ${t}`;
}

/** The result's first line: "6 takeoffs moved onto the new sheets; 6 cross changed linework and wait in Check after revision." */
export function movedText(moved, flagged) {
  const a = moved === 1 ? tx("1 takeoff moved onto the new sheets") : tx("{{n}} takeoffs moved onto the new sheets", { n: moved });
  const b = flagged === 1 ? tx("1 crosses changed linework and waits in Check after revision")
    : tx("{{n}} cross changed linework and wait in Check after revision", { n: flagged });
  return `${a}; ${b}.`;
}

/** "2 markups moved with them; 1 on changed linework is flagged to check." */
export function markupsText(n, flaggedN) {
  const a = n === 1 ? tx("1 markup moved with them") : tx("{{n}} markups moved with them", { n });
  if (!flaggedN) return `${a}.`;
  const b = flaggedN === 1 ? tx("1 on changed linework is flagged to check") : tx("{{n}} on changed linework are flagged to check", { n: flaggedN });
  return `${a}; ${b}.`;
}

/** One run's line under its sheet: "from A2.1 · clinic_bid_set p.3 · vector compare · 1 changed region". */
export function runText(base, method, regions) {
  const how = method === "raster" ? tx("pixel compare") : method === "vector" ? tx("vector compare") : tx("{{method}} compare", { method });
  const r = regions === 1 ? tx("1 changed region") : tx("{{n}} changed regions", { n: regions });
  return `${tx("from {{base}}", { base })} · ${how} · ${r}`;
}

const SKIP = {
  "a suggestion still waiting for review": () => tx("a suggestion still waiting for review"),
  "no geometry": () => tx("no geometry"),
  "cut-out group: another shape of the group crosses changed linework": () => tx("cut-out group: another shape of the group crosses changed linework"),
};

/** "2 left where they were (a suggestion still waiting for review)". */
export function skippedText(skipped = []) {
  const n = skipped.length;
  if (!n) return "";
  const raw = skipped[0]?.reason || "";
  const reason = SKIP[raw] ? SKIP[raw]() : raw;
  return n === 1 ? tx("1 left where it was ({{reason}})", { reason }) : tx("{{n}} left where they were ({{reason}})", { n, reason });
}

// the evidence the server gives for a carried scale (revision_api._same_drawing_scale), with the earlier sheet's name
function evidenceText(ev) {
  let m;
  if ((m = ev.match(/^its linework lies on (.+)'s at the same size$/))) return tx("its linework lies on {{sheet}}'s at the same size", { sheet: m[1] });
  if ((m = ev.match(/^its ink lies on (.+)'s at the same size \((\d+)% found\)$/))) return tx("its ink lies on {{sheet}}'s at the same size ({{pct}}% found)", { sheet: m[1], pct: m[2] });
  if (ev === "you aligned it by two points and it settled on the linework at the same size") return tx("you aligned it by two points and it settled on the linework at the same size");
  return ev;
}

function whyText(why) {
  let m;
  if ((m = why.match(/^the new sheet is drawn at ([\d.]+)× the earlier one$/))) return tx("the new sheet is drawn at {{x}}× the earlier one", { x: m[1] });
  if (why === "the two sheets do not line up closely enough to be sure") return tx("the two sheets do not line up closely enough to be sure");
  if ((m = why.match(/^(.+)'s own scale was never confirmed$/))) return tx("{{sheet}}'s own scale was never confirmed", { sheet: m[1] });
  return why;
}

/** A run's scale note (apply()), translated piece by piece; an unknown note passes through as written. */
export function scaleNoteText(note) {
  const s = String(note || "");
  if (!s) return "";
  const [main, ...rest] = s.split("; ");
  let m, out = main;
  if ((m = main.match(/^scale carried from (.+?) by (.+?): (.+), so the same scale holds$/))) {
    out = tx("scale carried from {{sheet}} by {{who}}: {{why}}, so the same scale holds", { sheet: m[1], who: m[2], why: evidenceText(m[3]) });
  } else if ((m = main.match(/^scale carried from (.+?) — (.+): confirm it on the sheet$/))) {
    out = tx("scale carried from {{sheet}} — {{why}}: confirm it on the sheet", { sheet: m[1], why: whyText(m[2]) });
  } else if ((m = main.match(/^scale carried from (.+?): (.+)$/))) {
    out = tx("scale carried from {{sheet}}: {{why}}", { sheet: m[1], why: evidenceText(m[2]) });
  } else if ((m = main.match(/^(.+) is calibrated differently from (.+) — every carried shape needs a check$/))) {
    out = tx("{{a}} is calibrated differently from {{b}} — every carried shape needs a check", { a: m[1], b: m[2] });
  }
  return [out, ...rest].join("; ");
}

/** The result's closing note (apply()). */
export function resultNoteText(note) {
  const s = String(note || "");
  if (s.startsWith("Shapes that cross changed linework are suggestions")) {
    return tx("Shapes that cross changed linework are suggestions, re-fitted to the new linework where it is clear: Keep one on the new sheet to retire the original; until then the original keeps counting where it was.");
  }
  return s;
}
