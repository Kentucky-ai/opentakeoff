// Where a Library price came from and how old it is (docs/library-import/design.md §2). Pure: no React, no fetches.
// An item carries source { kind, label, vendor, ref, as_of, valid_until }; the age of its price is source.as_of (the
// document's date), else price_updated_at (when the number changed in the Library). Old = older than the company's limit
// (default 180 days) or past the quote's "valid through" date. An old price still prices the estimate.
import { appLocale, tx } from "../i18n/index.js";
import { sourceLabelText } from "./storedWords.js";

export const STALE_DAYS = 180;
const DAY = 86400000;

/** A "YYYY-MM-DD" (or full ISO) date as a UTC midnight timestamp, or NaN. */
function dayStamp(value) {
  if (typeof value === "number") value = new Date(value);
  if (value instanceof Date) return Date.UTC(value.getUTCFullYear(), value.getUTCMonth(), value.getUTCDate());
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ""));
  return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) : NaN;
}

/** "Nov 9" in the app's language; the year is added when it is not the current one ("Nov 9, 2025"). */
export function shortDay(value, today = new Date()) {
  const t = dayStamp(value);
  if (!Number.isFinite(t)) return "";
  const year = new Date(t).getUTCFullYear() !== new Date(dayStamp(today)).getUTCFullYear();
  try {
    return new Date(t).toLocaleDateString(appLocale(), { month: "short", day: "numeric", ...(year ? { year: "numeric" } : {}), timeZone: "UTC" });
  } catch { return String(value).slice(0, 10); }
}

/** { asOf, label, old, why } for an item (or a similar-items answer): asOf "YYYY-MM-DD" or "", label "Northfork Lumber quote, Nov 9"
 *  (the source label and the date), or "Set Mar 3" from price_updated_at when the item has no source, or "Not dated". */
export function priceAge(item, today = new Date(), staleDays = STALE_DAYS) {
  const source = item?.source && typeof item.source === "object" ? item.source : {};
  const asOf = String(source.as_of || "").slice(0, 10) || String(item?.price_updated_at || "").slice(0, 10);
  const day = shortDay(asOf, today);
  const name = sourceLabelText(source.label);   // the stored English shapes ("Typed on an estimate") in the app's language
  const label = name ? (day ? `${name}, ${day}` : name) : day ? tx("Set {{date}}", { date: day }) : tx("Not dated");
  const now = dayStamp(today);
  const age = dayStamp(asOf), until = dayStamp(source.valid_until);
  const past = Number.isFinite(until) && Number.isFinite(now) && until < now;
  const stale = Number.isFinite(age) && Number.isFinite(now) && now - age > staleDays * DAY;
  return { asOf: Number.isFinite(age) ? asOf : "", label, old: past || stale, why: past ? "expired" : stale ? "stale" : "" };
}
