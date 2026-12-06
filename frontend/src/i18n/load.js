// Which language the app shows, and loading it (browser only: uses Vite's import.meta.glob).
//
// One shared setting with the Kentucky AI platform: the choice lives on the Kentucky AI account (GET /api/account →
// profile.language, saved with POST /api/account/language, which the local server passes to the platform) and is cached
// in localStorage so the next start shows it before the account answers. Order: the account's choice (cached) → this
// browser's languages → English. Every language is a file in ../locales; nothing here lists them.
import i18n, { FALLBACK_LANGUAGE, LANGUAGE_STORAGE_KEY, canonicalLanguage, pickLanguage } from "./index.js";

const LOCALE_FILES = import.meta.glob("../locales/*.json", { import: "default" });
const codeOf = (file) => file.match(/([\w-]+)\.json$/)[1];
const loaders = Object.fromEntries(Object.entries(LOCALE_FILES).map(([file, load]) => [codeOf(file), load]));

/** Every language the app ships, English first. */
export const LANGUAGES = [FALLBACK_LANGUAGE, ...Object.keys(loaders).filter((c) => c !== FALLBACK_LANGUAGE).sort()];

const read = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
const write = (k, v) => { try { if (v) localStorage.setItem(k, v); else localStorage.removeItem(k); } catch { /* storage blocked */ } };

/** The saved choice (this account's, cached here), or null when none was ever made. */
export function savedLanguage() {
  return canonicalLanguage(read(LANGUAGE_STORAGE_KEY), LANGUAGES);
}

/** What to show now: ?lang= (a link from the platform), the saved choice, the browser's languages, English. */
export function detectLanguage() {
  let fromUrl = null;
  try { fromUrl = new URLSearchParams(window.location.search).get("lang"); } catch { /* no window */ }
  const nav = typeof navigator !== "undefined" ? (navigator.languages?.length ? navigator.languages : [navigator.language]) : [];
  return pickLanguage([fromUrl, savedLanguage(), ...nav], LANGUAGES);
}

/** Load a language's file and make it active. English needs no file (its keys are the text). */
export async function loadLanguage(code) {
  const lang = canonicalLanguage(code, LANGUAGES) || FALLBACK_LANGUAGE;
  if (lang !== FALLBACK_LANGUAGE && !i18n.hasResourceBundle(lang, "translation")) {
    try {
      const table = await loaders[lang]();
      i18n.addResourceBundle(lang, "translation", table, true, true);
    } catch {
      return loadLanguage(FALLBACK_LANGUAGE);   // a missing chunk (offline after a deploy): English still works
    }
  }
  await i18n.changeLanguage(lang);
  try { document.documentElement.lang = lang; } catch { /* no document */ }
  return lang;
}

const RELOAD_STAMP = "ot-language-reload";

/** Switch the app to `code`. Copy computed when a module loaded (menus, column names) is only right after a fresh
 *  start, so the page reloads into the new language. `save(code)` stores it on the account (best effort). */
export async function chooseLanguage(code, save) {
  if (code) code = canonicalLanguage(code, LANGUAGES);
  if (code === null) return;
  write(LANGUAGE_STORAGE_KEY, code || null);   // "" = follow this browser's language again
  if (save) { try { await save(code || ""); } catch { /* signed out or offline: kept here */ } }
  const next = code || detectLanguage();
  if (next !== i18n.language) window.location.reload();
}

/** The account answered with its language: cache it, and reload once into it if this page shows another one. */
export function adoptAccountLanguage(code) {
  code = canonicalLanguage(code, LANGUAGES);   // the platform spells them in lower case ("pt-br")
  if (!code) return false;
  const before = read(LANGUAGE_STORAGE_KEY);
  write(LANGUAGE_STORAGE_KEY, code);
  if (code === i18n.language) return false;
  let last = 0;
  try { last = Number(sessionStorage.getItem(RELOAD_STAMP)) || 0; } catch { /* storage blocked */ }
  if (Date.now() - last < 30_000 && before === code) return false;   // never a reload loop
  try { sessionStorage.setItem(RELOAD_STAMP, String(Date.now())); } catch { /* storage blocked */ }
  window.location.reload();
  return true;
}
