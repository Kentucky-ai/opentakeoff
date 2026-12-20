// What the HVAC card (components/HvacModelPanel.jsx) reads off the server's answers, kept out of the component so the
// node suites can check it: a failed download's words (never the route's raw JSON), which downloads a finished sheet
// offers, and the Add to sheet result in plain words.
import { tx } from "../i18n/index.js";
import { formatMoney } from "./displayFormat.js";

/** A failed download's message from the response body: the route's `detail` (a string, or {message}) in words, never
 *  the JSON itself (live 2026-12-14: `{"detail":"the PDF output is not available..."}` was shown as it came). */
export function responseErrorText(status, bodyText, fallback = "") {
  const raw = String(bodyText || "").trim();
  let msg = "";
  if (raw) {
    try {
      const js = JSON.parse(raw);
      const d = js?.detail ?? js?.error ?? js?.message;
      msg = typeof d === "string" ? d : String(d?.message || d?.detail || "");
    } catch {
      // a plain-text body is already words; an HTML error page is not
      msg = /^\s*</.test(raw) ? "" : raw;
    }
  }
  msg = msg.trim();
  if (!msg) return fallback || tx("That output is not available for this sheet yet");
  return msg.charAt(0).toUpperCase() + msg.slice(1);
}

const feet = (n) => (Number.isFinite(Number(n)) ? Math.round(Number(n)).toLocaleString() : "0");
// the flex as the Flex duct condition shows it, to the hundredth (retest 2026-12-16: "39 ft flex" on the card, 33.69 LF on
// the condition; the server now sends what the condition carries, backend hvac_model_api._summary)
const lf2 = (n) => (Number.isFinite(Number(n)) ? Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 }) : "0");

/** The card's duct length: the model's rigid duct total, and its flex beside it when it found flex (live test 2026-12-15:
 *  the card read "416 ft of duct" while the estimate carried 450 LF, the 34 ft of flex being on the estimate only). */
export function ductText(status) {
  const flex = Number(status?.flex_lf) || 0;
  return flex > 0 ? tx("{{rigid}} ft rigid + {{flex}} ft flex duct", { rigid: feet(status?.duct_lf), flex: lf2(flex) })
    : tx("{{lf}} ft of duct", { lf: feet(status?.duct_lf) });
}

/** Items by the card's words ({runs, grilles, equipment, fittings, accessories}: backend hvac_model_api.kind_counts), the
 *  kinds with none left out: "12 runs · 34 grilles, registers and diffusers · 13 pieces of equipment". The card says what
 *  Add to sheet will place and the toast what it placed, in the same words (live test 2026-12-15: they never matched). */
export function kindsText(counts) {
  const c = counts || {};
  const n = (k) => Number(c[k]) || 0;
  return [
    n("runs") && (n("runs") === 1 ? tx("1 duct or pipe run") : tx("{{n}} duct and pipe runs", { n: n("runs") })),
    n("grilles") && (n("grilles") === 1 ? tx("1 grille, register or diffuser") : tx("{{n}} grilles, registers and diffusers", { n: n("grilles") })),
    n("equipment") && (n("equipment") === 1 ? tx("1 piece of equipment") : tx("{{n}} pieces of equipment", { n: n("equipment") })),
    n("fittings") && (n("fittings") === 1 ? tx("1 fitting") : tx("{{n}} fittings", { n: n("fittings") })),
    n("accessories") && (n("accessories") === 1 ? tx("1 damper, valve or riser") : tx("{{n}} dampers, valves and risers", { n: n("accessories") })),
  ].filter(Boolean).join(" · ");
}

/** The Add to sheet toast's first sentence, counted like the card ("Added 228 items to the sheet: 150 duct and pipe runs ·
 *  …"); the server's by_kind, else the bare count an older answer gives. */
export function addedText(res) {
  const n = Number(res?.proposed_count) || 0;
  const kinds = kindsText(res?.by_kind);
  const head = n === 1 ? tx("Added 1 suggested item to the sheet") : tx("Added {{n}} suggested items to the sheet", { n });
  const check = Number(res?.review_count) || 0;
  // the real totals of this add (live test 2026-12-15: the canvas's arrival notice said "52 takeoffs · 5 new conditions"
  // for an add of 228 takeoffs under 21 conditions, counting only the first batch it saw)
  const conds = Number(res?.conditions_count) || 0;
  const fresh = Number(res?.new_conditions_count) || 0;
  const under = conds ? " " + (conds === 1 ? tx("Under 1 condition ({{new}} new).", { new: fresh })
    : tx("Under {{c}} conditions ({{new}} new).", { c: conds, new: fresh })) : "";
  return `${head}${kinds ? `: ${kinds}` : ""}.${under} ` + (check
    ? tx("{{check}} are marked to check — review and Keep them.", { check })
    : tx("Review and Keep them."));
}

/** What Run again did when it changed nothing on the card (live test 2026-12-15: "Run again does nothing visible"): the
 *  same sheet at the same scale comes back at once as the run already made (the platform's dedup: not charged again). ""
 *  when the run is new (the card shows it running). */
export function rerunNote(result, priorJobId = "") {
  if (result?.state !== "done") return "";
  if (result.reused || (priorJobId && result.job_id === priorJobId)) {
    return tx("This sheet was already run at this scale: the same results are shown again, not charged again. Change the sheet's scale to run it fresh.");
  }
  return "";
}

/** What the finished run cost and what the next sheet will (live test 2026-12-15: the card never said a free sheet was used
 *  or that the next one costs $1). From the job's own charge (status.charged_usd, what the platform billed), the model's
 *  listed price (`usd`, GET ka/added-models prices.hvac) and the free sheets left (lib/takeoffPrice.freeModelSheets);
 *  never a price written here. "" for a reused run (rerunNote says it) or when nothing is known. */
export function costNote(status, usd, fm) {
  if (status?.state !== "done" || status?.reused) return "";
  const charged = status?.charged_usd;
  const price = Number(usd);
  const listed = usd !== undefined && usd !== null && usd !== "" && Number.isFinite(price) && price > 0;
  const left = fm && fm.left > 0 ? fm.left : 0;
  const next = left ? (left === 1 ? tx("1 free sheet left.") : tx("{{n}} free sheets left.", { n: left }))
    : listed ? tx("The next sheet costs {{price}}.", { price: formatMoney(price) }) : "";
  if (charged === 0) return [tx("This sheet used a free sheet."), next].filter(Boolean).join(" ");
  if (typeof charged === "number" && charged > 0) return [tx("This sheet cost {{price}}.", { price: formatMoney(charged) }), next].filter(Boolean).join(" ");
  return next;
}

/** Whether a finished sheet offers a download: the server says which (status.outputs); an older answer offers both. */
export function outputOffered(status, kind) {
  const o = status?.outputs;
  if (!o || typeof o !== "object") return true;
  return o[kind] !== false;
}

/** A "done" answer without the sheet's totals (an older start route, or a start that could not read the result yet):
 *  the card reads the status once more instead of showing "0 ft of duct, 0 grilles" until it is reopened. */
export function needsTotals(result) {
  return result?.state === "done" && result?.object_count == null;
}

/** The Add to sheet result's "not added" line: how many of the model's objects did not land and why (the server's
 *  reasons), or "" when every one landed or the rest were already on the sheet (live 2026-12-14: 2 silently missing). */
export function notAddedText(res) {
  const reasons = Object.entries(res?.not_added || {}).filter(([why, n]) => why !== "already on the sheet" && Number(n) > 0);
  const n = reasons.reduce((t, [, k]) => t + Number(k), 0);
  if (!n) return "";
  const why = reasons.sort((a, b) => b[1] - a[1]).map(([w, k]) => `${k} ${w}`).join("; ");
  return n === 1 ? tx("1 item was not added: {{why}}.", { why }) : tx("{{n}} items were not added: {{why}}.", { n, why });
}

/** Whether the runs an earlier Add to sheet held back for the sheet's unconfirmed scale can be added now: the server
 *  says so (held_ready), or the canvas already has the scale confirmed and the server has not seen the scale change
 *  (final-walk QA, M-106: 105 duct runs held, and after the scale was confirmed the button stayed "Added to sheet"). */
export function heldReady(status, scaleConfirmed) {
  const n = Number(status?.held_count) || 0;
  if (!n || status?.held_rerun) return false;
  return status?.held_ready === true || scaleConfirmed === true;
}

/** The Add to sheet button's words: "Add 105 duct runs" while held runs can be added, else Added / Add to sheet. */
export function addLabel(status, scaleConfirmed) {
  if (heldReady(status, scaleConfirmed)) {
    const n = Number(status.held_count);
    if (status.held_pipe) return n === 1 ? tx("Add 1 duct or pipe run") : tx("Add {{n}} duct and pipe runs", { n });
    return n === 1 ? tx("Add 1 duct run") : tx("Add {{n}} duct runs", { n });
  }
  return status?.added ? tx("Added to sheet") : tx("Add to sheet");
}

/** The card's line about runs still held: waiting for the scale's confirmation, or measured at a scale changed since. */
export function heldNote(status, scaleConfirmed) {
  const n = Number(status?.held_count) || 0;
  if (!n || heldReady(status, scaleConfirmed)) return "";
  if (status?.held_rerun) return tx("{{n}} runs were held for the scale, which has changed since this run. Run the sheet again to add them.", { n });
  return tx("{{n}} runs wait for this sheet's scale to be confirmed. Confirm the scale, then add them here.", { n });
}

/** What the HVAC card shows, one state at a time: "locked" (the run is refused for money or access: only the lock,
 *  with its Add a card / Add the model; no "Ready to find ductwork", no Find ductwork button beside it; bug 2026-12-15:
 *  the ready line sat above the add-a-card words), "status" (the sheet's state line, its progress and its buttons), or
 *  "checking" (the first look at the sheet). */
export function hvacCardState({ locked = null, status = null, error = "" } = {}) {
  if (locked) return "locked";
  if (status || error) return "status";
  return "checking";
}

/** Whether the HVAC chip shows on the top bar: while the card is open, while a run goes, and once the sheet has a finished
 *  run (retest 2026-12-16: after a reload the chip was gone, the card only looked at the sheet when opened). The card looks
 *  at the sheet on its own only for a company that added the HVAC model (`passive`). */
export function hvacChipShown({ open = false, active = false, done = false } = {}) {
  return !!(open || active || done);
}
export const hvacLooks = ({ open = false, autoRun = false, added = false, sheet = "" } = {}) => !!(open || autoRun || (added && sheet));

// Keep the proposed condition separate from the evidence for each of its devices.
export function hvacEvidence(hvac) {
  if (!hvac) return "";
  const lines = [];
  const row = hvac.schedule;
  if (row?.mark) {
    const basis = row.basis === "nearby_tag" ? tx("Nearby schedule mark") : tx("Possible schedule match");
    lines.push([basis, row.mark, row.sheet].filter(Boolean).join(" · "));
    const specs = Object.entries(row.specs || {}).map(([name, value]) => name + " " + value);
    if (specs.length) lines.push(specs.join(" · "));
  }
  if (hvac.legend?.description) {
    lines.push([tx("Legend"), hvac.legend.code, hvac.legend.description, hvac.legend.sheet].filter(Boolean).join(" · "));
  }
  if (hvac.review_note) lines.push(hvac.review_note);
  return lines.length ? "\n" + lines.join("\n") : "";
}
