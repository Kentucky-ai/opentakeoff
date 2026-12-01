// The app's translation layer (i18next, MIT). Keys are the English text itself ("natural keys"): English needs no lookup
// and is the fallback, so a string missing from a language shows in English rather than as a key. Other languages are
// flat JSON files in ../locales/<code>.json ({"English text": "translation"}) — adding a language is adding a file
// (i18n/load.js finds them). This module is plain JS so lib/ code and the Node test suites can import it.
//
//   tx("Save")                              → "Guardar"
//   tx("{{count_}} sheets", { count_: 3 })  → interpolation with {{name}}; React escapes, so i18next does not
//   <Tx k="Use <0>Share</0> on its plans" c={[<b />]} />   → i18n/Tx.jsx, for copy with markup or values inside
//
// MCP tool names and schemas and API payloads never go through here: they stay English and stable.
import i18next from "i18next";

export const FALLBACK_LANGUAGE = "en";
/** localStorage key holding the language this browser last used (the account's choice, cached). */
export const LANGUAGE_STORAGE_KEY = "ot-language";

const i18n = i18next.createInstance();
i18n.init({
  lng: FALLBACK_LANGUAGE,
  fallbackLng: FALLBACK_LANGUAGE,
  resources: { [FALLBACK_LANGUAGE]: { translation: {} } },
  keySeparator: false,          // keys are sentences: "." and ":" are text, not paths
  nsSeparator: false,
  initAsync: false,             // synchronous: module-level copy reads the active language at import time
  returnNull: false,
  returnEmptyString: false,     // an empty translation falls back to English
  interpolation: { escapeValue: false },   // React (and textContent) escape; i18next must not double-escape
  showSupportNotice: false,
});

export default i18n;

// A page that carries its catalogue inline (<script id="ka-i18n" type="application/json">{"lng", "resources"}</script>: the Kentucky AI
// platform's Playground island, which reuses these components) starts in that language before any module reads its copy.
try {
  const el = typeof document !== "undefined" ? document.getElementById("ka-i18n") : null;
  const inlined = el ? JSON.parse(el.textContent || "{}") : null;
  if (inlined?.lng && inlined.lng !== FALLBACK_LANGUAGE) {
    i18n.addResourceBundle(inlined.lng, "translation", inlined.resources || {}, true, true);
    i18n.changeLanguage(inlined.lng);
  }
} catch { /* no catalogue: English */ }

/** Translate `key` (the English text) into the current language. */
export function tx(key, values) {
  return values ? i18n.t(key, values) : i18n.t(key);
}

/** The active language code ("en", "es", "fr", …). */
export function appLanguage() {
  return i18n.language || FALLBACK_LANGUAGE;
}

/** The BCP 47 locale for Intl formatting: the active language. English keeps "en-US" (the app's US formats). */
export function appLocale() {
  const lang = appLanguage();
  return lang === "en" ? "en-US" : lang;
}

export const isEnglish = () => appLanguage().split("-")[0] === "en";

/** The best of `available` for an ordered list of wanted languages ("es-MX" matches "es"); `fallback` when none does. */
export function pickLanguage(wanted, available, fallback = FALLBACK_LANGUAGE) {
  const have = new Set(available);
  for (const raw of wanted || []) {
    if (!raw || typeof raw !== "string") continue;
    const code = raw.trim().replace("_", "-").toLowerCase();
    if (have.has(code)) return code;
    const base = code.split("-")[0];
    if (have.has(base)) return base;
  }
  return fallback;
}

/** A language's own name ("Español", "Français"), for the picker. */
export function languageName(code) {
  try {
    const name = new Intl.DisplayNames([code], { type: "language" }).of(code);
    return name ? name.charAt(0).toLocaleUpperCase(code) + name.slice(1) : code;
  } catch { return code; }
}

// ── locale formatting (Intl): numbers, dates, currency follow the language; measurement units never change ──────────
export const formatNumber = (n, opts) => new Intl.NumberFormat(appLocale(), opts).format(n);
export const formatPercent = (fraction, opts) => new Intl.NumberFormat(appLocale(), { style: "percent", maximumFractionDigits: 1, ...opts }).format(fraction);
export const formatCurrency = (n, currency = "USD", opts) => new Intl.NumberFormat(appLocale(), { style: "currency", currency, ...opts }).format(n);
export const formatDate = (d, opts = { year: "numeric", month: "short", day: "numeric" }) => new Intl.DateTimeFormat(appLocale(), opts).format(d instanceof Date ? d : new Date(d));
export const formatDateTime = (d, opts = { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) => formatDate(d, opts);
export function formatRelative(value, unit) {
  return new Intl.RelativeTimeFormat(appLocale(), { numeric: "auto" }).format(value, unit);
}
