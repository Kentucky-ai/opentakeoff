// Words for the revision surfaces (revisions plan 0.7 / 1.7: copy, labels and plurals; B37, B42, B48) — pure, no DOM,
// node-testable (scripts/test_revision_ui.mjs). The server keeps its records in English ("Addendum 1", "Before ASI 001
// (auto)"); what a person reads is said here, in their language, from the record's kind and number.
import { tx } from "../i18n/index.js";
import { plural } from "./vocabulary.js";

/** The word for a record's kind, translated. */
export function kindWord(kind) {
  switch (kind) {
    case "asi": return tx("ASI");
    case "bulletin": return tx("Bulletin");
    case "sketch": return tx("Sketch");
    case "revision": return tx("Revision");
    case "other": return tx("Other");
    case "pco": return tx("PCO");
    case "ccd": return tx("CCD");
    default: return tx("Addendum");
  }
}

const AUTO = { addendum: "Addendum", asi: "ASI", bulletin: "Bulletin", sketch: "Sketch", revision: "Revision", other: "Other" };

/** A record's name as the reader says it: the label the estimator typed, or "<kind> <number>" in their language when the
 *  label is the one the server made from the kind and number ("Addendum 2" → "Adenda 2"). */
export function recordLabel(rec) {
  if (!rec) return "";
  const label = String(rec.label || "").trim();
  const number = String(rec.number || "").trim();
  const auto = `${AUTO[rec.kind] || "Addendum"} ${number}`.trim();
  if (!label || label === auto) return number ? `${kindWord(rec.kind)} ${number}` : kindWord(rec.kind);
  return label;
}

/** The short issue chip of a page in the gallery: which issue it is ("Add 1", "Rev 2", "ASI 001"), read from the
 *  record's label — never the chain count, where the bid set is 1 and Addendum 1 reads "rev 2" (B48). */
export function issueChip(node) {
  const label = String(node?.addendum_label || "").trim();
  const m = label.match(/^(Addendum|Revision|ASI|Bulletin|Sketch|Other)\s+(?:No\.?\s*)?(\S.*)$/i);
  if (m) {
    const n = m[2];
    switch (m[1].toLowerCase()) {
      case "addendum": return tx("Add {{n}}", { n });
      case "revision": return tx("Rev {{n}}", { n });
      case "bulletin": return tx("Bul {{n}}", { n });
      case "sketch": return tx("SK {{n}}", { n });
      case "asi": return `ASI ${n}`;
      default: return label;
    }
  }
  if (label) return label.length > 14 ? `${label.slice(0, 13)}…` : label;
  return node?.rev ? tx("rev {{n}}", { n: node.rev }) : "";
}

/** How a page was paired with the sheet it replaces, for a tooltip (B48: a hand pairing said "matched by sheet number"). */
export function matchByText(by, { confirmed = false } = {}) {
  const b = String(by || "");
  if (b === "manual") return tx("paired by hand");
  if (b === "agent") return tx("paired by an agent");
  if (/open-source|free/.test(b)) return confirmed ? tx("suggested by sheet number, confirmed") : tx("suggested by sheet number");
  if (b === "sheet_no" || b === "sheet_number") return tx("matched by sheet number");
  if (b === "file_revision") return tx("same file uploaded again");
  return b ? tx("paired ({{by}})", { by: b }) : tx("paired");
}

/** "1 takeoff" / "3 takeoffs", in the reader's language. */
export const takeoffs = (n) => plural(Number(n) || 0, "takeoff");

/** The record's page summary, plural-correct (B42: "1 pages", "1 supersede nothing", "1 document pages"). */
export function recordPagesText(s = {}) {
  const parts = [];
  const pages = Number(s.pages) || 0;
  parts.push(pages === 1 ? tx("1 page") : tx("{{n}} pages", { n: pages }));
  parts.push(tx("{{linked}} linked ({{confirmed}} confirmed)", { linked: s.linked || 0, confirmed: s.confirmed || 0 }));
  if (s.suggested) parts.push(tx("{{n}} suggested", { n: s.suggested }));
  if (s.ambiguous) parts.push(tx("{{n}} ambiguous", { n: s.ambiguous }));
  parts.push(tx("{{n}} new", { n: s.new || 0 }));
  if (s.unread) parts.push(tx("{{n}} not paired yet", { n: s.unread }));
  if (s.unlinked) parts.push(s.unlinked === 1 ? tx("1 supersedes nothing") : tx("{{n}} supersede nothing", { n: s.unlinked }));
  if (s.document) parts.push(s.document === 1 ? tx("1 document page") : tx("{{n}} document pages", { n: s.document }));
  return parts.join(" · ");
}

/** What a revision cloud on the new sheet holds. A misaligned pair says nothing about the inside of a cloud: never
 *  "nothing changed inside" there (the sheets do not lie on each other). */
export function hintText(h, warning = null) {
  if (!h) return "";
  if (h.kind === "delta") return tx("delta tag with no revision cloud");
  if (h.unchecked || (warning === "misaligned" && h.empty)) return tx("not checked — the sheets may be misaligned; align them first");
  if (h.empty) return tx("nothing changed inside — check it on the sheet");
  const n = (h.region_ids || []).length;
  return n === 1 ? tx("1 change inside") : tx("{{n}} changes inside", { n });
}

/** A region's label when the server sent no words: lines or pixels, plural-correct. */
export function regionCountText(r, method) {
  const n = Number(r?.segment_count) || 0;
  if (method === "raster") return n === 1 ? tx("1 changed pixel") : tx("{{n}} changed pixels", { n: n.toLocaleString() });
  return n === 1 ? tx("1 changed line") : tx("{{n}} changed lines", { n });
}

/** The server's compare notes are English sentences; the ones the overlay knows are said in the reader's language. */
export function noteText(note) {
  const s = String(note || "");
  let m;
  if ((m = s.match(/^(\d+) revision clouds? (?:\(([^)]*)\) )?shown as (?:a hint|hints), not counted as changed lines(?:; (\d+) changes? outside any cloud, listed first)?$/))) {
    const n = +m[1];
    let out = n === 1 ? tx("1 revision cloud shown as a hint, not counted as changed lines") : tx("{{n}} revision clouds shown as hints, not counted as changed lines", { n });
    if (m[2]) out += ` (${m[2]})`;
    if (m[3]) out += "; " + (+m[3] === 1 ? tx("1 change outside any cloud, listed first") : tx("{{n}} changes outside any cloud, listed first", { n: +m[3] }));
    return out;
  }
  if ((m = s.match(/^(\d+) text changes? \(retyped, moved, added or removed text\) read from the sheets' text: each is listed with its region$/))) {
    return +m[1] === 1 ? tx("1 text change (retyped, moved, added or removed text) read from the sheets' text: it is listed with its region")
      : tx("{{n}} text changes (retyped, moved, added or removed text) read from the sheets' text: each is listed with its region", { n: +m[1] });
  }
  if ((m = s.match(/^(\d+) schedule changes? read row by row/))) {
    return +m[1] === 1 ? tx("1 schedule change read row by row") : tx("{{n}} schedule changes read row by row", { n: +m[1] });
  }
  if (/^most of the sheet differs: the sheets may be misaligned/.test(s)) return tx("Most of the sheet differs: the sheets may be misaligned. Align them by two points.");
  if (/^most of this sheet was redrawn/.test(s)) return tx("Most of this sheet was redrawn: little of the earlier linework is on the new sheet, but the frame lines up.");
  if (/^the sheets' text could not be compared here/.test(s)) return tx("The sheets' text could not be compared here; only drawn changes are listed.");
  if (/^one sheet is a scan/.test(s)) return tx("One sheet is a scan: it is compared as pixels.");
  if (/^a sheet has more text than one read returns/.test(s)) return tx("A sheet has more text than one read returns; text past the cap is not compared.");
  if (/^a sheet has more linework than one read returns/.test(s)) return tx("A sheet has more linework than one read returns; linework past the cap is not compared.");
  return s;
}

/** A record label the server wrote in English ("Addendum 3", "ASI 001") in the reader's language; a label a person typed
 *  stays theirs (verify-b: the money view said "Change since Addendum 3" in every language). */
export function labelText(label) {
  return recordLabel(labelRecord(label));
}

/** A snapshot name the server wrote in English ("Before Addendum 1 (auto)", "Estimate before Addendum 1"), in the
 *  reader's language; a name a person typed is theirs and stays as it is. */
export function snapshotName(name) {
  const s = String(name || "");
  const label = (l) => recordLabel(labelRecord(l));
  let m;
  if ((m = s.match(/^Before (.+) \(auto\)$/))) return tx("Before {{label}} (auto)", { label: label(m[1]) });
  if ((m = s.match(/^After (.+) \(auto\)$/))) return tx("After {{label}} (auto)", { label: label(m[1]) });
  if ((m = s.match(/^Estimate before (.+)$/))) return tx("Estimate before {{label}}", { label: label(m[1]) });
  if ((m = s.match(/^After (.+)$/))) return tx("After {{label}}", { label: label(m[1]) });
  if (s === "No estimate when recorded") return tx("No estimate when recorded");
  return s;
}

// "Addendum 2" → {kind: "addendum", number: "2", label}: lets recordLabel translate a label the server made
export function labelRecord(l) {
  const m = String(l).match(/^(Addendum|ASI|Bulletin|Sketch|Revision|Other) (\S+)$/);
  if (!m) return { label: l };
  const kind = Object.keys(AUTO).find((k) => AUTO[k] === m[1]);
  return { kind, number: m[2], label: l };
}

/** What Delete record put back, as one sentence with each count's own plural (verify-b: "review {{v3}} cleared" glued
 *  an English "flag"/"flags" into every language). `u` is the delete's `undone` ({moved_back, markups_moved_back,
 *  suggestions_removed, kept_suggestions_left}); null when nothing was carried. */
export function removedText(label, u) {
  if (!u) return tx("Removed {{label}}.", { label });
  const takeoffs = u.moved_back === 1 ? tx("1 takeoff") : tx("{{n}} takeoffs", { n: u.moved_back || 0 });
  const markups = u.markups_moved_back === 1 ? tx("1 markup") : tx("{{n}} markups", { n: u.markups_moved_back || 0 });
  const flags = u.suggestions_removed === 1 ? tx("1 review flag cleared") : tx("{{n}} review flags cleared", { n: u.suggestions_removed || 0 });
  const kept = !u.kept_suggestions_left ? "" : "; " + (u.kept_suggestions_left === 1 ? tx("1 you kept stays on the new sheet")
    : tx("{{n}} you kept stay on the new sheet", { n: u.kept_suggestions_left }));
  return tx("Removed {{label}}. Back where they were: {{takeoffs}}, {{markups}}; {{flags}}{{kept}}.", { label, takeoffs, markups, flags, kept });
}
