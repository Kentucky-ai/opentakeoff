// Which addenda a sub's quote says it includes, from its own words (regex only, free; research plan 3.6).
// Twin of backend/addenda_included.py — the same vectors are tested on both sides (scripts/test_addenda_included.mjs,
// backend/tests/test_addenda_money.py).
const WORD = String.raw`(?:addend(?:um|a|ums)\b|add\.|add(?=\s*(?:#|no\.?\s*\d)))`;
const NUM = String.raw`#?\s*(?:no\.?\s*)?(\d{1,3})`;
const JOIN = String.raw`(?:\s*(?:,|&|and|y|und|et)\s*|\s+)`;
const RANGE = String.raw`\s*(?:-|–|—|to|thru|through|hasta|bis|à|a)\s*`;
const HEAD = new RegExp(String.raw`\b${WORD}\s*(?:nos?\.?\s*)?${NUM}`, "gi");
const NONE = /\bno\s+addend(?:um|a)\b|\baddend(?:um|a)\s*:\s*none\b|\bnone\s+issued\b/i;

/** { numbers: [int], none, found } — found false: the quote says nothing about addenda. */
export function parseAddendaIncluded(text) {
  const s = String(text || "");
  const nums = new Set();
  let found = false;
  for (const m of s.matchAll(HEAD)) {
    found = true;
    nums.add(Number(m[1]));
    let pos = m.index + m[0].length;
    for (;;) {
      const rest = s.slice(pos);
      const rng = new RegExp(String.raw`^${RANGE}#?\s*(?:no\.?\s*)?(\d{1,3})\b`, "i").exec(rest);
      if (rng) {
        const before = s.slice(m.index, pos).match(/\d{1,3}/g) || [];
        const lo = Number(before[before.length - 1] || 0), hi = Number(rng[1]);
        if (lo > 0 && lo <= hi && hi <= lo + 50) for (let n = lo; n <= hi; n++) nums.add(n);
        pos += rng[0].length;
        continue;
      }
      const nxt = new RegExp(String.raw`^${JOIN}(?:${WORD}\s*)?#?\s*(?:no\.?\s*)?(\d{1,3})\b(?!\s*(?:%|sf|lf|ea|days?|\$))`, "i").exec(rest);
      if (nxt) { nums.add(Number(nxt[1])); pos += nxt[0].length; continue; }
      break;
    }
  }
  const numbers = [...nums].filter((n) => n > 0).sort((a, b) => a - b);
  const none = NONE.test(s) && !numbers.length;
  return { numbers, none, found: found || none };
}

/** Against the project's recorded addendum numbers: { included, recorded, missing, stated }. */
export function addendaLag(text, recorded = []) {
  const got = parseAddendaIncluded(text);
  const rec = [...new Set((recorded || []).map((n) => String(n).trim()).filter((n) => /^\d+$/.test(n)).map(Number))].sort((a, b) => a - b);
  return { included: got.numbers, recorded: rec, missing: rec.filter((n) => !got.numbers.includes(n)), stated: got.found };
}

/** The project's recorded addendum numbers (kind addendum, numeric). */
export function recordedAddendumNumbers(records = []) {
  return [...new Set((records || []).filter((a) => (a?.kind || "addendum") === "addendum" && /^\d+$/.test(String(a?.number || "")))
    .map((a) => Number(a.number)))].sort((a, b) => a - b);
}
