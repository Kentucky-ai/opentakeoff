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
// English builds plurals by gluing a fragment into the sentence: "{{n}} row{{v1}}" with v1 "" or "s", " is" / "s are".
// Other languages carry the number in their own sentence (the {{vN}} values are optional to a translation), so outside
// English those fragments are blanked: a translation that kept {{v1}} never shows a stray English "s" or "are".
const EN_GRAMMAR = new Set(["s", "es", "ies", "y", "S", " each", " is", "s are", " has", "s have", " was", "s were", " needs", "s need",
  "is", "are", "has", "have", "was", "were", "needs", "need", "waits", "wait", "stays", "stay", "it", "them", "its", "their", "it is", "they are", " isn't", "s aren't"]);
export const isGrammarFragment = (v) => typeof v === "string" && EN_GRAMMAR.has(v);
function localValues(values) {
  if (!values || isEnglish()) return values;
  let out = values;
  for (const k of Object.keys(values)) {
    if (/^v\d+$/.test(k) && isGrammarFragment(values[k])) { if (out === values) out = { ...values }; out[k] = ""; }
  }
  return out;
}
export { localValues };

export function tx(key, values) {
  return values ? i18n.t(key, localValues(values)) : i18n.t(key);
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

/** Each language's own name, for the picker. Adding a language: its file in ../locales and one line here. */
export const LANGUAGE_NAMES = {
  en: "English",
  es: "Español",
  fr: "Français",
  "pt-BR": "Português (Brasil)",
  de: "Deutsch",
  it: "Italiano",
  pl: "Polski",
  ru: "Русский",
  hi: "हिन्दी",
  vi: "Tiếng Việt",
  "zh-Hans": "简体中文",
  ja: "日本語",
  ko: "한국어",
  nl: "Nederlands",
  ms: "Bahasa Melayu",
  ta: "தமிழ்",
};

const norm = (raw) => String(raw).trim().replace(/_/g, "-").toLowerCase();

/** `code` spelled as one of `available` ("pt-br" → "pt-BR", "ZH-hans" → "zh-Hans"), or null. */
export function canonicalLanguage(code, available) {
  if (!code || typeof code !== "string") return null;
  const want = norm(code);
  return (available || []).find((c) => c.toLowerCase() === want) || null;
}

/** The best of `available` for an ordered list of wanted languages; `fallback` when none matches. A wanted language
 *  matches the same code ("pt-br" = "pt-BR"), then its base language ("es-MX" → "es"), then a variant of that base
 *  ("pt" and "pt-PT" → "pt-BR"; "zh", "zh-CN" and "zh-TW" → "zh-Hans", as Django picks for the platform). */
export function pickLanguage(wanted, available, fallback = FALLBACK_LANGUAGE) {
  const have = available || [];
  for (const raw of wanted || []) {
    if (!raw || typeof raw !== "string") continue;
    const exact = canonicalLanguage(raw, have);
    if (exact) return exact;
    const base = norm(raw).split("-")[0];
    const variant = have.find((c) => c.toLowerCase() === base) || have.find((c) => c.toLowerCase().split("-")[0] === base);
    if (variant) return variant;
  }
  return fallback;
}

/** A language's own name ("Español", "简体中文"), for the picker. */
export function languageName(code) {
  if (LANGUAGE_NAMES[code]) return LANGUAGE_NAMES[code];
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
