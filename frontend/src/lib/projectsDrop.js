// Files dropped on the Projects page, or chosen with Add plans, sorted before anything is made or uploaded (retest G2):
// a drop of only a .txt, a CSV or a fake zip silently opened the blank new-project page; plans with a CSV and a .txt
// lost the CSV and the .txt without a word; Add plans stored a .txt or a price CSV as an "attachment". Plans go on, price
// lists go to the Library's price drop (lib/priceDropOffer.js sendToPriceDrop), and the rest is named and left out.
// Pure apart from reading the first bytes of a .zip (a file named .zip that is no zip is refused here, by its header).
import { tx } from "../i18n/index.js";
import { PLAN_FILE, PRICE_LIST_FILE } from "./projectStart.js";

const ZIP_HEAD = [0x50, 0x4b];   // "PK": every zip (local file header, or the empty archive's end record) starts so

async function head(file, n = 4) {
  try {
    const buf = await file.slice(0, n).arrayBuffer();
    return new Uint8Array(buf);
  } catch { return null; }
}

/** Whether a file named .zip really is one (its first bytes). Unreadable: assumed so (the server checks again). */
export async function looksLikeZip(file, read = head) {
  const b = await read(file, 4);
  if (!b) return true;
  return b.length >= 2 && b[0] === ZIP_HEAD[0] && b[1] === ZIP_HEAD[1];
}

/**
 * Sort a drop: { otk, plans, prices, others, badZips }. otk: a job archive (.otk), plans: plan files, prices: price
 * lists, others: neither (by name), badZips: files named .zip that are not zips.
 */
export async function sortProjectsDrop(files, { read = head } = {}) {
  const out = { otk: null, plans: [], prices: [], others: [], badZips: [] };
  for (const f of Array.from(files || [])) {
    if (!f || !f.name) continue;
    if (/\.otk$/i.test(f.name)) { out.otk = out.otk || f; continue; }
    if (PRICE_LIST_FILE.test(f.name)) { out.prices.push(f); continue; }
    if (!PLAN_FILE.test(f.name)) { out.others.push(f); continue; }
    if (/\.zip$/i.test(f.name) && !(await looksLikeZip(f, read))) { out.badZips.push(f); continue; }
    out.plans.push(f);
  }
  return out;
}

const names = (l) => l.map((f) => f.name).join(", ");

/** What to say about the files that were not taken as plans ("" when every file was a plan). */
export function dropNotice({ plans = [], prices = [], others = [], badZips = [] } = {}) {
  const parts = [];
  if (badZips.length) parts.push(tx("{{names}}: not a readable zip.", { names: names(badZips) }));
  if (others.length) parts.push(tx("{{names}}: not a plan file.", { names: names(others) }));
  if (prices.length) parts.push(tx("{{names}}: a price list, so it goes to the Library's price drop.", { names: names(prices) }));
  if (!parts.length) return "";
  if (!plans.length && (badZips.length || others.length)) parts.push(tx("Plans need to be PDF files or a planset .zip."));
  else if (plans.length) parts.unshift(tx("Left out of the plans:"));
  return parts.join(" ");
}
