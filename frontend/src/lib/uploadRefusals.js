// What a plans upload stored and what it refused, in plain words (live test 80). api.uploadDocuments answers with the
// files the server stored (`added`) and the ones it named and did not store (`skipped`: each {name, reason, code}). A text
// file renamed .pdf or a 0-byte file (code unreadable_pdf) reads "This file isn't a readable PDF"; the same PDF dropped
// again (code duplicate) reads "Already in this project". The first-plans rename takes its name only from a file that was
// accepted: a refused "Fake.pdf" never names the project.
import { tx } from "../i18n/index.js";

const PLAN_NAME = /\.(pdf|zip|dxf)$/i;

/** The kind of refusal one skipped row is: "unreadable" | "duplicate" | "other". Older answers carry no code. */
export function refusalKind(row) {
  const code = String(row?.code || "");
  if (code === "duplicate" || /already in this project/i.test(String(row?.reason || ""))) return "duplicate";
  if (code === "unreadable_pdf" || code === "unreadable" || row?.unreadable) return "unreadable";
  return "other";
}

/** One skipped row in the person's words. */
export function refusalWords(row) {
  const kind = refusalKind(row);
  // the same content under another name: the document that already holds it, by name (W12a)
  if (kind === "duplicate") return row?.same_as ? tx("Same file as {{name}}, already in this project", { name: String(row.same_as) }) : tx("Already in this project");
  if (kind === "unreadable") return tx("This file isn't a readable PDF");
  return String(row?.reason || tx("it was not stored"));
}

/**
 * Sort an upload's answer into the files that went in and the words for the ones that did not.
 * @param {{added?: number, skipped?: Array<{name?: string, reason?: string, code?: string, unreadable?: boolean}>}} result
 * @param {Array<{name: string}>} files  the files the person dropped, in order
 * @returns {{stored: boolean, accepted: Array<{name: string}>, refused: Array<{name: string, kind: string, words: string}>, message: string}}
 */
export function uploadOutcome(result, files = []) {
  const skipped = Array.isArray(result?.skipped) ? result.skipped : [];
  const refused = skipped.map((row) => ({ name: String(row?.name || ""), kind: refusalKind(row), words: refusalWords(row) }));
  const refusedNames = new Set(refused.map((r) => r.name));
  const stored = Number(result?.added) > 0;
  // a zip's own row ("set.zip: 2 other files") refuses some of what it held, not the zip
  const accepted = stored ? files.filter((f) => !refusedNames.has(f?.name)) : [];
  let message = "";
  if (refused.length === 1 && files.length <= 1) message = `${refused[0].words}.`;
  else if (refused.length) message = refused.slice(0, 3).map((r) => `${r.name}: ${r.words}`).join(". ") + (refused.length > 3 ? ` ${tx("(and {{n}} more)", { n: refused.length - 3 })}` : "") + ".";
  return { stored, accepted, refused, message };
}

/** The file a first-plans upload names the project after: the first accepted plan file, else the first accepted file. */
export function namingFile(outcome) {
  const a = outcome?.accepted || [];
  return a.find((f) => PLAN_NAME.test(f?.name || "")) || a[0] || null;
}
