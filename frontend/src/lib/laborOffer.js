// The company's setup labor rate, offered on Library labor that waits for a rate (founder rule 2026-11-30: offered in one
// click, never applied by itself). A price book's install hours become the item's labor twin with no rate
// (backend/library_drop.with_labor_twins); the estimate line and the Library inspector offer the setup rate for it, and
// taking it gives the twin that labor class, so it prices hours x the rate (backend costbook.hour_rate) wherever it is used.
import { tx } from "../i18n/index.js";
import { formatMoney } from "./displayFormat.js";

/** Where the company's setup labor rate is set (Setup › Labor saves the blended rate the offer reads). */
export const SETUP_LABOR_HREF = "/setup/labor";

const positive = (v) => { const n = Number(v); return v != null && v !== "" && Number.isFinite(n) && n > 0 ? n : null; };

/** A Library labor item that states install hours and has no rate of its own yet: no price, no labor class, no crew. */
export function waitsForRate(item) {
  return !!item && item.category === "labor" && (item.unit_cost == null || item.unit_cost === "")
    && !item.labor_class_id && !item.crew_id && positive(item.hours_per_unit) != null;
}

/** The offer for such an item: { itemId, hours, unit, rate, classId, perUnit } with the company's setup rate
 *  (book.setup_labor_rate, from the server), rate null without one. null when the item does not wait for a rate. */
export function rateOffer(item, setup, choices = null) {
  if (!waitsForRate(item)) return null;
  const hours = positive(item.hours_per_unit), rate = positive(setup?.rate);
  const out = { itemId: item.id, hours, unit: String(item.unit || "ea"), rate, classId: rate ? setup.id || "" : "", className: rate ? setup.name || "" : "",
    perUnit: rate ? Math.round(hours * rate * 10000) / 10000 : null };
  // no setup rate, but worker rates (book.labor_rate_choices, backend readiness.worker_labor_rates): one of them to pick,
  // which gives the item that worker's labor class (a plain average is no class to give it)
  const workers = !rate ? workerRates(choices) : [];
  return workers.length ? { ...out, workers } : out;
}

/** The worker rates to choose from (readiness.worker_labor_rates): [{id, name, rate}] with a rate, or []. */
export function workerRates(choices) {
  return (Array.isArray(choices?.workers) ? choices.workers : []).filter((w) => w && w.id && positive(w.rate) != null);
}

/** The one-click offer (ReadinessPanel SetupLaborRateButton's `offer`) for a rate picked from the worker rates: the
 *  average ("blended", no labor class: each line gets this project's labor rate) or one worker's (its labor class too).
 *  Each edit is priced hours per unit x the rate picked. null when the pick is not one of them. */
export function chosenOffer(choose, pick) {
  const blended = pick === "blended";
  const worker = blended ? null : workerRates(choose).find((w) => w.id === pick);
  const rate = positive(blended ? choose?.blended?.rate : worker?.rate);
  if (rate == null) return null;
  const edits = (Array.isArray(choose?.edits) ? choose.edits : []).filter((e) => e && positive(e.hours_per_unit) != null)
    .map((e) => ({ ...e, rate: Math.round(Number(e.hours_per_unit) * rate * 10000) / 10000 }));
  return { kind: "use_setup_labor_rate", from: "workers", rate, labor_class_id: worker ? worker.id : "", labor_class: worker ? worker.name : "", edits };
}

/** The estimate line's offer: an unpriced labor line priced from such an item (its cost item, or its material's twin). */
export function lineRateOffer(row, book) {
  if (!row || row.unit_price != null || row.addon) return null;
  if (!(row.role === "labor" || row.cost_category === "labor") || !row.cost_item_ref) return null;
  const item = (book?.items || []).find((i) => i.id === row.cost_item_ref);
  return rateOffer(item, book?.setup_labor_rate, book?.labor_rate_choices);
}

/** The labor twin's own offer on an estimate line (lineRateOffer), unless the company has no setup rate but worker rates
 *  to choose from: then the readiness's choice of their average or one of them (lineSetupOffer `choose`) is the line's
 *  offer, a twin's line included (the Library twin alone can take only a worker's labor class). */
export function lineTwinOffer(row, book, labor) {
  const twin = lineRateOffer(row, book);
  return twin && (twin.rate || !lineSetupOffer(row, labor)?.choose) ? twin : null;
}

/** The offer on any other labor line that states hours and has no rate (final walk 2026-12-15: a project's labor line with
 *  hours from a production rate or a labor item found by name showed nothing; only a price book's labor twin offered the
 *  rate). From the estimate's readiness (backend readiness.labor_offer): `labor.hours` [{line, hours_per_unit, unit}],
 *  and `labor.offer` the one-click setup rate with each line's edit. → { hours, unit, rate, edit } (rate and edit null
 *  without a setup rate), or null when the line is not one of them. Never applies anything. */
export function lineSetupOffer(row, labor) {
  if (!row || !labor) return null;
  const own = (Array.isArray(labor.hours) ? labor.hours : []).find((h) => h && h.line === row.id);
  const edit = (Array.isArray(labor.offer?.edits) ? labor.offer.edits : []).find((e) => e && e.line === row.id) || null;
  const hours = positive(own?.hours_per_unit ?? edit?.hours_per_unit);
  if (hours == null) return null;
  const rate = edit ? positive(labor.offer.rate) : null;
  const out = { hours, unit: String(own?.unit || edit?.unit || row.unit || "ea"), rate, edit: rate ? edit : null };
  // no setup rate, several worker rates (readiness `choose`): their average or one of them, for this line only
  const mine = !rate && Array.isArray(labor.choose?.edits) && labor.choose.edits.some((e) => e && e.line === row.id);
  return mine && positive(labor.choose.blended?.rate) != null
    ? { ...out, choose: { ...labor.choose, edits: labor.choose.edits.filter((e) => e && e.line === row.id) } } : out;
}

/** The row the Library saves to give the item the labor class (the summary's derived fields are not stored). */
export function withLaborClass(item, classId) {
  const { hour_rate: _h, trade_label: _t, rate_from_hours: _r, ...rest } = item || {};   // eslint-disable-line no-unused-vars
  return { ...rest, labor_class_id: classId || "" };
}

/** What the offer says: "Labor 1.5 h/EA", "Use the company rate $60.00/h", or that there is no company rate yet. */
export function offerWords(offer, currency = "USD") {
  if (!offer) return null;
  const hours = offer.hours.toLocaleString("en-US", { maximumFractionDigits: 4 });
  const b = offer.choose?.blended;
  const workers = offer.choose ? workerRates(offer.choose) : offer.workers || [];
  return {
    what: tx("Labor {{hours}} h/{{unit}}", { hours, unit: offer.unit.toUpperCase() }),
    use: offer.rate ? tx("Use the company rate {{rate}}/h", { rate: formatMoney(offer.rate, currency) }) : null,
    // no company rate, but worker rates: never "No company labor rate yet" beside them (QA 2026-12-15)
    none: offer.rate || b || workers.length ? null : tx("No company labor rate yet"),
    set: tx("Set your labor rate"),
    average: b ? tx("Worker average {{rate}}/h", { rate: formatMoney(b.rate, currency) }) : null,
    how: b ? tx("The plain average of your {{n}} worker rates ({{low}} to {{high}}/h). Offered, never applied by itself.",
      { n: b.n, low: formatMoney(b.low, currency), high: formatMoney(b.high, currency) }) : null,
    pick: workers.length ? (b ? tx("or a worker's rate…") : tx("Use a worker's rate…")) : null,
    worker: (w) => tx("{{name}} {{rate}}/h", { name: w.name, rate: formatMoney(w.rate, currency) }),
  };
}
