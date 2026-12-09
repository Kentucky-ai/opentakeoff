// Acknowledging addenda on the proposal — the bidder's own act (research plan 0.2, B07). The server is the source of
// truth (backend/addenda_ack.py: GET /addenda gives each record `ack`: acknowledged | pending | not_required); this is
// the same whole-token rule for the places that only have the proposal's lines: "Addendum 1" never matches
// "Addendum 10", and "Addendum No. 1 dated 2026-11-16" names Addendum 1.

const KIND_WORD = { addendum: "Addendum", asi: "ASI", bulletin: "Bulletin", sketch: "Sketch", revision: "Revision", other: "Document" };

const esc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The names a line may use for the record: its label and "<Kind> No. N" / "#N" / "N". */
export function recordNames(rec = {}) {
  const word = KIND_WORD[rec.kind || "addendum"] || "Addendum";
  const n = String(rec.number || "").trim();
  const out = [String(rec.label || "").trim()];
  if (n) {
    out.push(`${word} ${n}`, `${word} No. ${n}`, `${word} No ${n}`, `${word} #${n}`, `${word} Nr. ${n}`);
    if (word === "Addendum") out.push(`Add. ${n}`, `Add. #${n}`, `Add ${n}`);
  }
  return [...new Set(out.filter(Boolean))];
}

function tokenRe(name) {
  const body = String(name).trim().split(/\s+/).map(esc).join("\\s*");
  return new RegExp(`(?<![A-Za-z0-9])${body}(?![A-Za-z0-9]|[.,]\\d)`, "i");
}

/** Does this acknowledged line name the record by whole token? */
export function namesRecord(line, rec) {
  const text = String(line || "").replace(/\s+/g, " ").trim();
  return !!text && recordNames(rec).some((n) => tokenRe(n).test(text));
}

/** The line the proposal prints: "Addendum No. 2 dated 2026-11-16". */
export function ackLine(rec = {}) {
  const word = KIND_WORD[rec.kind || "addendum"] || "Addendum";
  const n = String(rec.number || "").trim();
  const base = n ? `${word} No. ${n}` : String(rec.label || word);
  const date = String(rec.date || "").slice(0, 10);
  return date ? `${base} dated ${date}` : base;
}

/** acknowledged | pending | not_required — the server's answer when it gave one, else the lines read by whole token. */
export function ackState(rec, lines = []) {
  if (rec?.ack) return rec.ack;
  if ((lines || []).some((l) => namesRecord(l, rec))) return "acknowledged";
  return ["asi", "sketch"].includes(rec?.kind) ? "not_required" : "pending";
}

/** The records that still need acknowledging on the proposal. */
export function pendingAcks(records = [], lines = []) {
  return (records || []).filter((r) => r && ackState(r, lines) === "pending");
}

/** The proposal's lines without the ones naming this record (untick). Other addenda's lines stay ("Addendum 10"). */
export function withoutRecord(lines = [], rec) {
  return (lines || []).filter((l) => !namesRecord(l, rec));
}
