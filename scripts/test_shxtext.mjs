// Node tests for lib/shxText.js — the labels AutoCAD drew as linework (SHX
// fonts), read back from their hidden "AutoCAD SHX Text" comments. Driven on
// a real PDF through pdf.js (scripts/fixtures/shx-plan.pdf: four SHX labels —
// one across, one on end, one paragraph, and a plain title in the page's own
// text) so the annotation shape is pdf.js's, not a guess.
// Run: node scripts/test_shxtext.mjs   — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import * as pdfjs from "../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs";
import { shxTextItems, pageText, ownText, SHX_COMMENT_TITLE } from "../frontend/src/lib/shxText.js";
import { extractSheetNumber, extractTextMarks } from "../frontend/src/lib/sheets.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

const ann = (str, rect, title = SHX_COMMENT_TITLE) => ({ subtype: "Square", titleObj: { str: title }, contentsObj: { str }, rect });

console.log("which comments become text");
{
  const items = shxTextItems([
    ann("AHU-1", [100, 338, 160, 350]),
    ann("24x12 SA", [300, 220, 312, 300]),
    ann("EXHAUST FAN & LOUVRE(E) TYP OF 2", [400, 172, 470, 200]),
    ann("NOTE", [10, 10, 40, 20], "Reviewer"),
    ann("", [0, 0, 10, 10]),
  ]);
  ok(items.length === 2, "one-line labels in, the paragraph / other comments / empty ones out", JSON.stringify(items.map((i) => i.str)));
  const across = items.find((i) => i.str === "AHU-1"), turned = items.find((i) => i.str === "24x12 SA");
  ok(across.transform.join() === "12,0,0,12,100,338" && across.width === 60, "a label across: baseline from the box's lower left");
  ok(turned.transform.join() === "0,12,-12,0,312,220" && turned.width === 80, "a label on end: read bottom to top along the box");
  ok(items.every((i) => i.shx === true), "each is marked as read from an SHX comment");
  const dup = shxTextItems([ann("AHU-1", [100, 338, 160, 350])], [{ str: "ahu-1", transform: [10, 0, 0, 10, 101, 339] }]);
  ok(dup.length === 0, "a label the page's own text carries at that place counts once");
}

console.log("a real page through pdf.js");
{
  const doc = await pdfjs.getDocument({ data: new Uint8Array(readFileSync(new URL("./fixtures/shx-plan.pdf", import.meta.url))), verbosity: 0 }).promise;
  const page = await doc.getPage(1);
  const own = await page.getTextContent();
  const tc = await pageText(page);
  const strs = tc.items.map((i) => i.str);
  ok(strs.includes("AHU-1") && strs.includes("24x12 SA") && strs.includes("RTU-2"), "pageText carries the SHX labels", JSON.stringify(strs));
  ok(!strs.some((s) => /EXHAUST/.test(s)), "…not the paragraph");
  ok(tc.items.length === own.items.length + 3, "…on top of every item the page's own text has");
  ok(ownText(tc).items.length === own.items.length && ownText(own) === own, "ownText gives the page's own text back");
  const vp = page.getViewport({ scale: 2 });
  const marks = extractTextMarks(tc, vp);
  // text marks are boxes (the net engine's label-box classifier): one must sit
  // over the AHU-1 comment's box, 100..160 pt across at 2 px/pt
  const m = marks.find((x) => Math.abs(x.x - 200) < 6 && Math.abs(x.w - 120) < 10);
  ok(!!m, "the canvas's text marks see an SHX label", JSON.stringify(marks));
  ok(extractSheetNumber(ownText(tc), vp)?.label !== "AHU-1" && extractSheetNumber(ownText(tc), vp)?.label !== "RTU-2",
    "the sheet number is read from the page's own text, never an SHX unit label");
  const broken = { getTextContent: () => page.getTextContent(), getAnnotations: () => Promise.reject(new Error("bad annots")) };
  ok((await pageText(broken)).items.length === own.items.length, "an unreadable annotation layer reads as the page's own text");
}

console.log(failed ? `\n${failed} FAILED` : "\nall shxtext tests passed");
process.exit(failed ? 1 : 0);
