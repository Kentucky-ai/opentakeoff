// Plan intake from the Assistant panel — the pure half (node-tested in
// scripts/test_assistant_intake.mjs). Plan sets are 20–300 MB across several PDFs, so they never
// travel through the chat: the panel uploads them straight to the project's documents (the same
// chunked route the project page's Documents drop zone uses) and only afterwards tells the
// assistant, in one short sentence, what was added.
import { tx } from "../i18n/index.js";
import { keepAcronyms } from "./projectName.js";

const PLAN_EXT = /\.(pdf|zip)$/i;

// Where a file picked or pasted into the composer goes (live 2026-11-05: a customer's plan set dropped in the chat was
// refused at 10 MB / one PDF, or filed as a company price list). "plans": the project's Documents, through the same
// chunked upload as a panel drop (a .zip, a PDF over the chat limit, or a second PDF); "company": a company file
// (spreadsheets); "chat": a chat attachment the model reads (an image, one small PDF).
export function routeComposerFile({ name = "", type = "", size = 0 }, { pdfsAttached = 0, maxChatPdf = 10 * 1024 * 1024 } = {}) {
  if (/\.(xlsx|xlsm|xls|xlsb|ods|csv|tsv|json)$/i.test(name)) return "company";
  if (/\.zip$/i.test(name)) return "plans";
  const isPdf = type === "application/pdf" || /\.pdf$/i.test(name);
  if (isPdf && (size > maxChatPdf || pdfsAttached >= 1)) return "plans";
  return "chat";
}

// Dropped / picked files → plan files (PDF or a .zip planset: they go to the project's documents)
// and everything else (screenshots: they stay chat attachments the model looks at).
export function splitDropped(files) {
  const plans = [], others = [];
  for (const f of Array.from(files || [])) {
    if (!f || !f.name) continue;
    (PLAN_EXT.test(f.name) || f.type === "application/pdf" ? plans : others).push(f);
  }
  return { plans, others };
}

// "A-101_Floor-Plans (rev2).pdf" → "A 101 Floor Plans (rev2)": a starting name the person edits.
export function nameFromFile(fileName) {
  const base = String(fileName || "").replace(/\.[^.]+$/, "").replace(/[_\-]+/g, " ").replace(/\s+/g, " ").trim();
  return keepAcronyms(base) || tx("New project");
}

export const mb = (bytes) => Math.round(((Number(bytes) || 0) / 1048576) * 10) / 10;
export const totalBytes = (files) => Array.from(files || []).reduce((s, f) => s + (f.size || 0), 0);

// "a.pdf, b.pdf" / "a.pdf, b.pdf, c.pdf and 4 more"
export function namesList(files, max = 5) {
  const names = Array.from(files || []).map((f) => f.name);
  if (names.length <= max) return names.join(", ");
  return tx("{{slice2}} and {{v1}} more", { slice2: names.slice(0, max).join(", "), v1: names.length - max });
}

// The one sentence the assistant hears once the files are saved.
export function introMessage({ mode, name, files, documentType }) {
  const list = namesList(files);
  const noun=documentType==='specification' ? 'specifications (local indexing queued)' : documentType==='reference' ? 'reference documents' : documentType==='unknown' ? 'unclassified documents' : 'plans';
  return mode === "start" ? tx("I started {{name}} with these {{noun}}: {{list}}", { name, noun, list }) : tx("I added these {{noun}}: {{list}}", { noun, list });
}

// api.uploadDocuments progress → what the card shows.
export function progressView(p, files) {
  const n = Array.from(files || []).length;
  if (!p) return { pct: 0, label: tx("Uploading {{n}} file{{v1}}…", { n, v1: n === 1 ? "" : "s" }) };
  const where = p.fileCount > 1 ? `File ${p.fileIndex + 1} of ${p.fileCount} · ` : "";
  return { pct: p.pct || 0, label: `${where}${p.file} · ${p.pct || 0}%` };
}
