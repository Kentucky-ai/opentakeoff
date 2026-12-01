#!/usr/bin/env node
// The open-source OpenTakeoff app's on-device OCR, run on this computer (backend/price_documents.py, offline reading).
//
// The open-source app reads a text-less page with PaddleOCR PP-OCRv5 (mobile detection + English recognition, Apache-2.0
// models from PaddlePaddle's Hugging Face repositories, pinned by sha256) through ppu-paddle-ocr (MIT) on ONNX Runtime
// (MIT). This CLI runs that code: frontend/src/lib/os/ocr holds the open-source web/src/lib/ocr files verbatim
// (Kentucky-ai/opentakeoff @ 2950ae40, AGPL-3.0). A page is read as the open-source app reads it (regionRead.ts
// readRegionText: 216 DPI tiles, seams patched, rasterizeRegion rendering with pdf.js); the one piece not copied is the
// browser worker shell (src/ocr.worker.ts + workerCore.ts's message loop), replaced below by its Node equivalent the
// open-source repository uses for its own measurements (scripts/measure-ocr-code-fixtures.mjs: ppu's Node service, its
// own canvas platform). The recognize step mirrors workerCore.ts recognize(): detection on the tile as rendered,
// recognition on a copy with colored ink grayed (ink.ts), ppu's padding taken off each box (raster.ts).
//
//   node os_ocr_cli.mjs   stdin {path, pages:[n], models:{det, rec, dict}}
//                         stdout {pages:[{page, width_pt, height_pt, words:[{text, bbox:[x0,y0,x1,y1] (pt, top-left), conf}]}]}
import { register } from "node:module";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

// stdout is the reply: pdf.js and ONNX Runtime print through console.log
console.log = console.warn = console.info = (...args) => process.stderr.write(args.join(" ") + "\n");

const here = path.dirname(fileURLToPath(import.meta.url));
const OS = path.resolve(here, "../../frontend/src/lib/os");
register(pathToFileURL(path.join(here, "os_read_hooks.mjs")).href, import.meta.url);
const lib = (name) => import(pathToFileURL(path.join(OS, name)).href);

const requireOs = createRequire(path.join(OS, "sheets.ts"));
const PDFJS_ROOT = path.dirname(requireOs.resolve("pdfjs-dist/package.json"));
const pdfjs = await import(pathToFileURL(path.join(PDFJS_ROOT, "legacy", "build", "pdf.mjs")).href);
const { createCanvas } = requireOs("@napi-rs/canvas");
const { PaddleOcrService } = await import(pathToFileURL(requireOs.resolve("ppu-paddle-ocr")).href);

let input = "";
for await (const chunk of process.stdin) { input += chunk; if (input.length > 1024 * 1024) throw new Error("input limit"); }
const job = JSON.parse(input || "{}");

// rasterize.ts rasterizeRegion draws on document.createElement("canvas"): in Node, pdf.js's own canvas package
globalThis.document ??= { createElement: (tag) => { if (tag !== "canvas") throw new Error(`no ${tag} in Node`); return createCanvas(1, 1); } };

const { RENDER_SCALE } = await lib("takeoffConstants.ts");
const { readRegionText } = await lib("ocr/regionRead.ts");
const { OCR_ENGINE_OPTIONS } = await lib("ocr/engineOptions.ts");
const { splitRecognizer } = await lib("ocr/splitRecognize.ts");
const { inkToGray } = await lib("ocr/ink.ts");
const { cropBoxToWord, OCR_DETECTION_PADDING, unpadCropBox } = await lib("ocr/raster.ts");
const { cleanOcrText } = await lib("ocr/wordClean.ts");

const buf = async (p) => { const b = await readFile(p); return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength); };
const service = new PaddleOcrService({
  model: { detection: await buf(job.models.det), recognition: await buf(job.models.rec), charactersDictionary: await buf(job.models.dict) },
  ...OCR_ENGINE_OPTIONS,
});
await service.initialize();
const platform = service.recognitor.platform;
const split = splitRecognizer(service, (source, box) => {
  const crop = platform.createCanvas(Math.max(1, Math.ceil(box.width * 2)), Math.max(1, Math.ceil(box.height)));
  crop.getContext("2d").drawImage(source, box.x, box.y, box.width, box.height, 0, 0, crop.width, crop.height);
  return crop;
});

// the bytes of a raster on ppu's own canvas platform (two native canvas installs never share an object)
function makeCanvas(rgba, width, height) {
  const canvas = platform.createCanvas(width, height);
  const ctx = canvas.getContext("2d");
  const img = ctx.createImageData(width, height);
  img.data.set(rgba);
  ctx.putImageData(img, 0, 0);
  return canvas;
}

// workerCore.ts recognize(), in process
const client = {
  async recognize(msg) {
    const canvas = makeCanvas(msg.rgba, msg.width, msg.height);
    const recognitionCanvas = inkToGray(msg.rgba) ? makeCanvas(msg.rgba, msg.width, msg.height) : canvas;
    const res = await split.recognize(canvas, { flatten: false, noCache: true, recognitionCanvas });
    const words = [];
    for (const line of res?.lines ?? []) {
      for (const cell of line ?? []) {
        const str = (cell.text ?? "").trim();
        if (!str || !cell.box) continue;
        const { x, y, width, height } = cell.box;
        const ink = unpadCropBox({ x0: x, y0: y, x1: x + width, y1: y + height }, msg, OCR_DETECTION_PADDING);
        words.push(cropBoxToWord(str, ink, msg.geometry, cell.confidence));
      }
    }
    return words;
  },
};

const data = new Uint8Array(await readFile(job.path));
const doc = await pdfjs.getDocument({
  data, verbosity: 0, isEvalSupported: false, cMapPacked: true,
  standardFontDataUrl: path.join(PDFJS_ROOT, "standard_fonts") + path.sep, cMapUrl: path.join(PDFJS_ROOT, "cmaps") + path.sep,
}).promise;
const out = [];
try {
  for (const n of job.pages || []) {
    if (!(n >= 1 && n <= doc.numPages)) continue;
    const page = await doc.getPage(n);
    const vp = page.getViewport({ scale: RENDER_SCALE });
    const read = await readRegionText(page, RENDER_SCALE, { x0: 0, y0: 0, x1: vp.width, y1: vp.height }, { client });
    const words = [];
    for (const l of read.lines) {
      const text = cleanOcrText(l.str).trim();   // pageRead.ts: a read's lines, cleaned of the ruling
      if (!text) continue;
      const s = RENDER_SCALE;
      words.push({ text, bbox: [+(l.x / s).toFixed(2), +((l.y - l.h) / s).toFixed(2), +((l.x + l.w) / s).toFixed(2), +(l.y / s).toFixed(2)],
                   conf: +(l.confidence ?? 1).toFixed(3) });
    }
    out.push({ page: n, width_pt: +(vp.width / RENDER_SCALE).toFixed(2), height_pt: +(vp.height / RENDER_SCALE).toFixed(2), words, ms: Math.round(read.ms) });
    page.cleanup();
  }
} finally {
  await doc.destroy();
  await service.destroy();
}
process.stdout.write(JSON.stringify({ reader: "opentakeoff-os-ocr@2950ae40 ppocrv5-mobile-en-1", pages: out }));
