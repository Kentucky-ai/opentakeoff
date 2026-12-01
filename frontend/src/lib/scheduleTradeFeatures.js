// Text features of a schedule table for the trade fallback model (lib/scheduleTradesModel.js): title words and word pairs,
// header words, the shape of the row keys (AHU-1 -> "AHU", 101 -> "NUM"), the sheet's discipline letters, and whether the
// table is untitled. Deterministic and shared by the trainer (scripts/schedule_benchmark/model) and the app, so the two can
// never disagree about a token. No network, no model calls.
import { tableTitleText } from "./scheduleBrowse.js";

const up = (s) => String(s ?? "").toUpperCase();
const words = (s) => up(s).replace(/&/g, " AND ").split(/[^A-Z0-9]+/).filter((w) => w.length >= 2 && !/^\d+$/.test(w));

/** @param {object} table a scheduleTableView table ({ title, headers, rows })
 *  @param {string} [sheetLabel] the sheet's printed number */
export function scheduleFeatures(table, sheetLabel = "") {
  const out = new Set();
  const title = tableTitleText(table);
  const tw = words(title);
  if (!tw.length) out.add("t:EMPTY");
  tw.forEach((w) => out.add(`t:${w}`));
  for (let i = 0; i + 1 < tw.length; i++) out.add(`b:${tw[i]}_${tw[i + 1]}`);
  for (const h of table?.headers || []) words(h).forEach((w) => out.add(`h:${w}`));
  for (const r of (table?.rows || []).slice(0, 12)) {
    const k = up(r?.key).trim();
    if (!k) continue;
    if (/^\d+[A-Z]?$/.test(k)) out.add("k:NUM");
    else {
      const m = k.match(/^([A-Z]{1,6})[-. ]?\d/);
      out.add(m ? `k:${m[1]}` : k.split(/\s+/).length > 4 ? "k:SENTENCE" : "k:WORD");
    }
  }
  const m = up(sheetLabel || table?.sheet_label).replace(/^\d{1,4}[-. ]?/, "").match(/^([A-Z]{1,3})(?=[-. ]?[A-Z]?\d)/);
  if (m) out.add(`s:${m[1]}`);
  return [...out];
}
