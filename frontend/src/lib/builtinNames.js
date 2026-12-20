// Names the server gives in English and the app says in the person's language (retest I4): the built-in templates
// (backend/company_library.py builtin_template, the standard bid sheet) and the snapshots it banks on its own
// (backend/main.py "Before first save to estimate — 2026-12-16", "As submitted — …"). A name someone typed is theirs and
// is never translated. Pure apart from tx: scripts/test_i18n_retest_names.mjs.
import { tx } from "../i18n/index.js";

// i18n: translate values
const TEMPLATE_NAMES = {
  estimate: "Standard estimate", proposal: "Standard proposal", rfi: "Standard RFI", assembly: "Blank assembly",
  letterhead: "Letterhead proposal", bidsheet: "OpenTakeoff standard bid sheet",
};
const BUILTIN = new Set(Object.values(TEMPLATE_NAMES));

/** A template's (or bid sheet's) name as shown: a built-in's in the person's language, any other as it was saved. */
export function templateName(t) {
  const name = String(t?.name ?? "");
  return t?.builtin && BUILTIN.has(name) ? tx(name) : name;
}

// What a built-in template's description says beyond "Included with OpenTakeoff. … Duplicate it to make your own."
// (backend/company_library.py builtin_template): the letterhead proposal's sections, in the person's language.
// i18n: translate values
const BLURBS = {
  letterhead: "Letterhead, Base Bid, Alternates, Scope by finish tag (product and rooms), Inclusions, Exclusions and Clarifications.",
};
const BLURB_SET = new Set(Object.values(BLURBS));

/** A built-in template's own words (its description without the "Included with OpenTakeoff" frame), in the person's
 *  language; "" for one that has none. A template someone wrote keeps the description they gave it. */
export function templateBlurb(t) {
  const raw = String(t?.description ?? "");
  if (!t?.builtin) return raw;
  const core = raw.replace(/^Included with OpenTakeoff\.\s*/, "").replace(/\s*Duplicate it to make your own\.?$/, "");
  return BLURB_SET.has(core) ? tx(core) : core;
}

// i18n: translate values
const BANKED = {
  before_first_estimate_save: "Before first save to estimate", before_locked_estimate_save: "Before save to estimate (submitted bid)",
  before_estimate_restore: "Before estimate restore", as_submitted: "As submitted", recipe_retirement: "Before recipe retirement",
};
const BANKED_RE = new RegExp(`^(${Object.values(BANKED).map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})( — .*)?$`);

/** A snapshot's name as shown: one the server banked on its own ("Before first save to estimate — 2026-12-16") in the
 *  person's language, the date kept as it is (the list says it as a day); a name someone typed as it is. */
export function bankedName(name) {
  const s = String(name ?? "");
  const m = s.match(BANKED_RE);
  return m ? tx(m[1]) + (m[2] || "") : s;
}
