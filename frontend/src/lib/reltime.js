// Relative-age + explicit-UTC-timestamp formatting for the Captures panel row.
// Both functions take their instant as an argument (relativeAge also takes
// "now") so callers are deterministic and node-testable — no internal
// Date.now(), no live tick. Total functions: an unparseable/non-string `iso`
// degrades to "" so a bad/legacy record renders no age chip rather than
// crashing the row. Port of OpenTakeoff #346 (Kevin Murphy).
import { tx } from "../i18n/index.js";

const MIN_MS = 60 * 1000;
const HOUR_MS = 60 * MIN_MS;
const DAY_MS = 24 * HOUR_MS;

function parseIsoMs(iso) {
  return typeof iso === "string" ? Date.parse(iso) : NaN;
}

// "Aug 25, 2026" — UTC, independent of the reader's local zone.
function formatUtcDate(ms) {
  return new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric", year: "numeric" }).format(new Date(ms));
}

// <45s → "just now" | <60m → "<n>m ago" | <24h → "<n>h ago" | <48h →
// "yesterday" | <7d → "<n>d ago" | else → a plain UTC date.
export function relativeAge(iso, nowMs) {
  const t = parseIsoMs(iso);
  if (!Number.isFinite(t) || !Number.isFinite(nowMs)) return "";
  const diffMs = nowMs - t;
  if (diffMs / 1000 < 45) return tx("just now");
  // each count stays inside the bucket the raw elapsed time chose (OpenTakeoff #567): 59.5 minutes is "59m ago", not
  // "60m ago"; 23.5 hours "23h ago"; 6.5 days "6d ago"
  if (diffMs < 60 * MIN_MS) return tx("{{n}}m ago", { n: Math.min(59, Math.round(diffMs / MIN_MS)) });
  if (diffMs < DAY_MS) return tx("{{n}}h ago", { n: Math.min(23, Math.round(diffMs / HOUR_MS)) });
  if (diffMs < 2 * DAY_MS) return tx("yesterday");
  if (diffMs < 7 * DAY_MS) return tx("{{n}}d ago", { n: Math.min(6, Math.round(diffMs / DAY_MS)) });
  return formatUtcDate(t);
}

// e.g. "Aug 25, 2026, 7:58 PM (UTC)" — the hover title behind the compact chip.
export function absoluteUtc(iso) {
  const t = parseIsoMs(iso);
  if (!Number.isFinite(t)) return "";
  const s = new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", hour12: true,
  }).format(new Date(t));
  return tx("{{s}} (UTC)", { s });
}
