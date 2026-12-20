// Display formatting only. Prices keep their entered currency and units; no conversion of money. Numbers, dates and
// currency follow the app's language (i18n appLocale: "en-US" in English, so English output is unchanged).
import { appLocale, isEnglish } from '../i18n/index.js';
const symbols = { USD: '$', CAD: 'CA$', AUD: 'A$', NZD: 'NZ$', EUR: '€', GBP: '£', JPY: '¥' };
/** The minus a negative amount prints with: the accounting/standard form "−$41.50" (U+2212), never "$-41.50". */
export const MINUS = '\u2212';
// Intl puts its own sign (an ASCII hyphen, sometimes after the symbol); format the magnitude and lead with the minus.
const signed = (amount, format) => (amount < 0 ? MINUS : '') + format(Math.abs(amount));
/** "2026-10-31" or a timestamp → "Oct 31, 2026" (the one human date format); "" when it is not a date. */
export function formatDay(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ''));
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString(appLocale(), { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }) : '';
}

/** A unit price with the decimals it carries (2 to 4): $1.85, $0.125, $2.6957 — so qty × unit as printed is the amount. */
export function formatUnitMoney(value, currency = 'USD', places = 2, most = 4) {
  if (value == null || value === '' || !Number.isFinite(Number(value))) return '—';
  const digits = Math.max(2, Math.min(most, places));
  const code = /^[A-Za-z]{3}$/.test(currency || '') ? currency.toUpperCase() : 'USD';
  const amount = Number(value);
  const opts = { minimumFractionDigits: digits, maximumFractionDigits: digits };
  if (code === 'USD' && isEnglish()) return signed(amount, (a) => `$${a.toLocaleString('en-US', opts)}`);
  try { const f = new Intl.NumberFormat(appLocale(), { style: 'currency', currency: code, ...opts }); return signed(amount, (a) => f.format(a)); }
  catch { return signed(amount, (a) => `${symbols[code] || code + ' '}${a.toLocaleString(appLocale(), opts)}`); }
}

/** A stored price with the decimals it was saved with (2 to 6): 3.85 → "$3.85" (de "3,85 $"), 0.125 → "$0.125",
 *  0.00125 → "$0.00125" — every decimal the estimate prices it at (W9: the Library read $0.01 for 0.005). */
export function formatPrice(value, currency = 'USD') {
  const n = Number(value);
  let places = 2;
  while (places < 6 && Number.isFinite(n) && Math.abs(Math.round(n * 10 ** places) / 10 ** places - n) > 1e-12) places++;
  return formatUnitMoney(value, currency, places, 6);
}

export function formatMoney(value, currency = 'USD', maxDigits = 2) {
  if (value == null || value === '' || !Number.isFinite(Number(value))) return '—';
  const code = /^[A-Za-z]{3}$/.test(currency || '') ? currency.toUpperCase() : 'USD';
  const amount = Number(value);
  const opts = { minimumFractionDigits: 2, maximumFractionDigits: Math.max(2, maxDigits) };
  if (code === 'USD' && isEnglish()) return signed(amount, (a) => `$${a.toLocaleString(undefined, opts)}`);
  try { const f = new Intl.NumberFormat(appLocale(), { style: 'currency', currency: code, ...opts }); return signed(amount, (a) => f.format(a)); }
  catch { return signed(amount, (a) => `${symbols[code] || code + ' '}${a.toLocaleString(appLocale(), opts)}`); }
}

/** A rate as people read it: at most 2 decimals, no trailing zeros ("16.67", "20", "6.5"). A markup typed in setup is
 *  saved as the exact margin it equals (16.666667 for 20 %), which a table must not print in full. */
export function formatRate(value) {
  const n = Number(value);
  if (value == null || value === '' || !Number.isFinite(n)) return '';
  return String(Math.round(n * 100) / 100);
}

/** A file's size in a list: an empty file says so (a 0-byte upload read "1 KB" — trade check 2026-11-21). */
export function fileSizeLabel(bytes) {
  const b = Number(bytes) || 0;
  if (b <= 0) return '0 KB';
  if (b < 1024) return '< 1 KB';
  if (b >= 1024 * 1024) return `${(b / 1024 / 1024).toFixed(b < 10 * 1024 * 1024 ? 1 : 0)} MB`;
  return `${Math.round(b / 1024)} KB`;
}
