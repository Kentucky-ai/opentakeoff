// The composer's @ mentions and / commands, the pure half (node-tested: scripts/test_composer_tokens.mjs).
//
// "@" names a context object (a sheet, a schedule, a condition) the turn should look at: the pick stays in the text as
// "@A-201" and rides as a bounded pointer in `where.mentions`, which the server reads as an untrusted hint before it
// reads the authoritative record. "/" at the start of the message picks a reusable request; it expands to plain words
// the person can edit before sending (the routing reads words, so nothing hidden is sent).
import { tx } from "../i18n/index.js";

export const COMMANDS = [
  { name: "takeoff", title: tx("Take off this sheet"), text: tx("Take off my trade on this sheet: propose each item for my review with its source on the drawings or schedules. Don't accept anything.") },
  { name: "count", title: tx("Count a symbol"), text: tx("Count every instance of this symbol across the plan sheets using the legend, and propose them for my review:") + " " },
  { name: "check-schedule", title: tx("Check a schedule"), text: tx("Check the schedule I have selected against the plans: which marks are drawn, which are missing, and which are not in the takeoff. Cite the sheets.") },
  { name: "compare-revisions", title: tx("What changed"), text: tx("What changed between the current drawings and the previous revision that affects quantities? List each change with its sheet.") },
  { name: "scope-gaps", title: tx("Pre-bid review"), text: tx("Do a pre-bid review: read the current estimate and the source documents, and save each concern with its citation. Say what you checked and what you didn't. Don't change quantities or prices.") },
  { name: "draft-rfi", title: tx("Draft an RFI"), text: tx("Draft an RFI for my review (don't send it) about:") + " " },
  { name: "explain", title: tx("Explain this page"), text: tx("Explain the saved work on this page and its unresolved inputs. Read current project records and cite evidence.") },
];

// What the caret is in: a "/command" at the very start, or an "@mention" word. null otherwise.
export function tokenAt(text, caret = String(text || "").length) {
  const before = String(text || "").slice(0, caret);
  const slash = /^\/([\w-]*)$/.exec(before);
  if (slash) return { kind: "/", query: slash[1].toLowerCase(), start: 0, end: caret };
  const at = /(^|\s)@([\w.#-]*)$/.exec(before);
  if (at) return { kind: "@", query: at[2].toLowerCase(), start: before.length - at[2].length - 1, end: caret };
  return null;
}

const score = (hay, q) => {
  const h = String(hay || "").toLowerCase();
  if (!q) return 1;
  if (h.startsWith(q)) return 3;
  if (h.split(/[\s·\-_.#]+/).some((w) => w.startsWith(q))) return 2;
  return h.includes(q) ? 1 : 0;
};

export function commandOptions(query) {
  return COMMANDS.map((c) => ({ ...c, s: Math.max(score(c.name, query), score(c.title, query)) }))
    .filter((c) => c.s > 0).sort((a, b) => b.s - a.s).slice(0, 8).map(({ s, ...c }) => c);
}

// Options for "@": sheets ({key, sheet_no, title}), schedules ({title, sheet}), conditions ({tag}). Best first, ≤ 10.
export function mentionOptions(sources, query) {
  const out = [];
  for (const s of sources?.sheets || []) {
    const label = s.sheet_no || String(s.key || "").replace(/\.pdf(#|$)/i, "$1");
    out.push({ kind: "sheet", id: s.key, label, hint: s.title || tx("Sheet"), s: Math.max(score(label, query), score(s.title, query)) });
  }
  for (const t of sources?.schedules || []) {
    out.push({ kind: "schedule", id: `${t.sheet}|${t.title}`, label: t.title, hint: tx("Schedule · {{replaceN}}", { replaceN: String(t.sheet || "").replace(/\.pdf(#|$)/i, "$1") }), s: score(t.title, query), sheet: t.sheet });
  }
  for (const c of sources?.conditions || []) {
    if (c.tag) out.push({ kind: "condition", id: c.id || c.tag, label: c.tag, hint: tx("Condition"), s: score(c.tag, query) });
  }
  return out.filter((o) => o.s > 0 && o.label).sort((a, b) => b.s - a.s || a.label.localeCompare(b.label)).slice(0, 10).map(({ s, ...o }) => o);
}

// Replace the token under the caret with the pick. A command expands to its words; a mention stays as "@label".
export function applyPick(text, token, pick) {
  const t = String(text || "");
  if (token.kind === "/") return { text: pick.text + t.slice(token.end), caret: pick.text.length };
  const word = `@${String(pick.label).replace(/\s+/g, "-")} `;
  return { text: t.slice(0, token.start) + word + t.slice(token.end), caret: token.start + word.length };
}

// The mentions that ride with a message: the ones still named in its text, bounded.
export function mentionsFor(text, picked) {
  const t = String(text || "");
  const seen = new Set();
  return (picked || []).filter((m) => t.includes(`@${String(m.label).replace(/\s+/g, "-")}`))
    .filter((m) => !seen.has(`${m.kind}:${m.id}`) && seen.add(`${m.kind}:${m.id}`)).slice(0, 8)
    .map((m) => ({ kind: m.kind, id: String(m.id).slice(0, 240), label: String(m.label).slice(0, 120), ...(m.sheet ? { sheet_id: String(m.sheet).slice(0, 200) } : {}) }));
}
