// The plan-reading words read in the app's language (live test 2026-12-15: with the app in Spanish the "Drawings read"
// toast stayed English). lib/planIndexNotify.js completionNotice and lib/planIndexStatus.js built plain English sentences;
// every one now goes through tx() with its counts as {{placeholders}}, and every language has them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import i18n from "../frontend/src/i18n/index.js";
import { documentsFigure, planIndexStatus, progressWords, unreadGroups } from "../frontend/src/lib/planIndexStatus.js";
import { completionNotice } from "../frontend/src/lib/planIndexNotify.js";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const locales = ["de", "es", "fr", "hi", "it", "ja", "ko", "ms", "nl", "pl", "pt-BR", "ru", "ta", "vi", "zh-Hans"];
const use = async (code) => {
  if (code !== "en") i18n.addResourceBundle(code, "translation", JSON.parse(read(`locales/${code}.json`)), true, true);
  await i18n.changeLanguage(code);
};

const ready = { state: "ready", files: [{ name: "set.pdf", sha256: "aa" }], pages_total: 12, pages_read: 12, graph: { tables: 3 } };
const none = { ...ready, graph: { tables: 0 } };
const scanned = { ...ready, scanned_pages: ["set.pdf#2"] };
const reading = { state: "indexing", files: [{ name: "set.pdf" }], pages_total: 40, pages_read: 12, progress: { stage: "pages" }, files_queued: 2 };
const states = [ready, none, scanned, reading, { ...ready, state: "stopped" }, { ...ready, state: "reconnecting" }, { ...ready, state: "unavailable" },
  { ...ready, state: "error" }, { ...reading, progress: { stage: "tables", done: 4, total: 9 } }, { ...reading, progress: { stage: "legends" } },
  { ...reading, progress: { stage: "record" } }, { ...reading, progress: { stage: "indexer" } }, { ...reading, pages_read: 40 },
  { ...ready, files: [{ name: "set.pdf", reading_degraded: true }], graph_degraded: true, unread_pages: [{ sheet_id: "set.pdf#3", failures: [{ engine: "ink" }, { engine: "vectorgrid" }] }] }];
const notices = [
  () => completionNotice(planIndexStatus(ready), { projectName: "maple clinic", wasBusy: true }),
  () => completionNotice(planIndexStatus(none), { projectName: "maple clinic", wasBusy: true }),
  () => completionNotice(planIndexStatus(scanned), { projectName: "maple clinic", wasBusy: true }),
  () => completionNotice(planIndexStatus(none), { wasBusy: true }),
];

// English, as before (the words did not change)
await use("en");
assert.equal(notices[1]().text, "Maple clinic: drawings read · no schedules found.");
assert.equal(notices[3]().text, "Drawings read · no schedules found.");
assert.equal(notices[0]().text, "Maple clinic: drawings ready · 12 pages read · 3 schedules.");
assert.equal(notices[2]().text, "Maple clinic: drawings read, but some pages could not be read. Re-read them from the Docs tab.");
assert.equal(planIndexStatus(none).title, "Drawings read · no schedules found");
assert.equal(planIndexStatus(reading).message, "12 of 40 pages read. 2 files still queued.");
assert.equal(planIndexStatus(scanned).message, "1 scanned page has no searchable text. Re-read them, or open them on the canvas and measure by hand.");
assert.equal(planIndexStatus(states.at(-1)).note, "Hand-drawn marks and tables could not be read on p.3. Their text is complete. A file was read in the basic mode; its text is complete. Schedules and rooms were built from the text alone; tables may be thinner.");
assert.equal(documentsFigure({ ...reading, pages_total_known: true }), "40 pages · 12 read");
const english = new Map(states.map((s) => [s, planIndexStatus(s)]));
const englishNotices = notices.map((n) => n().text);

// Spanish: the toast the tester saw, word for word
await use("es");
assert.equal(notices[1]().text, "Maple clinic: planos leídos · no se encontraron cuadros.");
assert.equal(notices[3]().text, "Planos leídos · no se encontraron cuadros.");
assert.equal(notices[0]().text, "Maple clinic: planos listos · Páginas leídas: 12 · cuadros: 3.");
assert.equal(planIndexStatus(none).title, "Planos leídos · no se encontraron cuadros");
assert.equal(planIndexStatus(reading).message, "12 de 40 páginas leídas. 2 archivos todavía en cola.");
assert.equal(documentsFigure({ ...reading, pages_total_known: true }), "Páginas: 40 · 12 leídas");
// German
await use("de");
assert.equal(notices[3]().text, "Zeichnungen gelesen · keine Listen gefunden.");
assert.equal(planIndexStatus(ready).title, "Ihre Pläne sind bereit");

// every language: no title, message, note, toast or busy line is left in English
for (const code of locales) {
  await use(code);
  for (const s of states) {
    const st = planIndexStatus(s), en = english.get(s);
    assert.notEqual(st.title, en.title, `${code}: ${en.title}`);
    assert.notEqual(st.message, en.message, `${code}: ${en.message}`);
    if (en.note) assert.notEqual(st.note, en.note, `${code}: ${en.note}`);
  }
  notices.forEach((n, i) => assert.notEqual(n().text, englishNotices[i], `${code}: ${englishNotices[i]}`));
  assert.doesNotMatch(progressWords(planIndexStatus({ ...reading, progress: { stage: "tables", done: 4, total: 9 } })), /sheets checked/, code);
  assert.doesNotMatch(progressWords(planIndexStatus({ ...reading, pages_read: 40 })), /finishing/, code);
  const groups = unreadGroups({ files: [{ name: "bad.pdf", error: "boom" }] });
  assert.doesNotMatch(groups[0].why, /could not be opened/, code);
}
await use("en");

// the sources: no sentence of their own outside tx()
const status = read("lib/planIndexStatus.js"), notify = read("lib/planIndexNotify.js");
assert.doesNotMatch(status, /(title|message) = "[A-Z]/, "a title or message as a bare English literal");
assert.doesNotMatch(status, /message = `/, "a message built from an English template");
assert.doesNotMatch(notify, /cap\(`/, "the toast built from an English template");
console.log("plan index words: translated in every language");
// the bell, where the canvas files the same notice: its "Today" is said in the app's language too
assert.match(read("components/NotificationBell.jsx"), /\? tx\("Today"\) :/);
