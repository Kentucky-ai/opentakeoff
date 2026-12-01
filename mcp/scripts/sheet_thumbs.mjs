// Gallery thumbnails for the backend (backend/sheet_thumbs.py), drawn with the same pdf.js the browser gallery uses
// (frontend/src/components/SheetGallery.jsx): page width scaled to the requested pixels, default render options,
// WebP at 0.98. One request per stdin line, {"path", "page", "width", "out"}; one reply per stdout line,
// {"ok": true} once the image is written to "out", or {"ok": false, "error", "missing"}. The last opened documents
// stay open, so a gallery's pages read their file once.
import { createRequire } from "node:module";
import { createInterface } from "node:readline";
import { renameSync, writeFileSync } from "node:fs";
import { dirname, join, sep } from "node:path";
import { pathToFileURL } from "node:url";

const require = createRequire(new URL("../../frontend/package.json", import.meta.url));
const pdfjs = await import(pathToFileURL(require.resolve("pdfjs-dist/legacy/build/pdf.mjs")).href);
const { createCanvas } = require("@napi-rs/canvas");

// Under Node pdf.js has no way to find its standard font and CMap data: a page set in an unembedded Helvetica, Arial or
// Times (some CAD exports) drew with no text at all. Point it at the copies pdfjs-dist ships.
const PDFJS_DIR = dirname(require.resolve("pdfjs-dist/package.json"));
// (plain paths with a trailing separator: its Node loaders read them with fs, which a file: URL would fail)
const FONT_DATA = { standardFontDataUrl: join(PDFJS_DIR, "standard_fonts") + sep,
                    cMapUrl: join(PDFJS_DIR, "cmaps") + sep, cMapPacked: true };

const OPEN_DOCS = 2;
const docs = new Map();   // path -> loading promise, oldest first

function open(path) {
  let doc = docs.get(path);
  if (doc) { docs.delete(path); docs.set(path, doc); return doc; }
  const task = pdfjs.getDocument({ url: path, verbosity: 0, isEvalSupported: false, ...FONT_DATA });
  doc = task.promise;
  doc.catch(() => { if (docs.get(path) === doc) docs.delete(path); });
  docs.set(path, doc);
  while (docs.size > OPEN_DOCS) {
    const [oldest, loading] = docs.entries().next().value;
    docs.delete(oldest);
    loading.then((d) => d.destroy()).catch(() => {});
  }
  return doc;
}

async function draw({ path, page, width, out }) {
  const pdf = await open(path);
  if (!(page >= 1 && page <= pdf.numPages)) return { ok: false, missing: true, error: `page ${page} of ${pdf.numPages}` };
  const pg = await pdf.getPage(page);
  try {
    const vp1 = pg.getViewport({ scale: 1 });
    const vp = pg.getViewport({ scale: width / vp1.width });
    const canvas = createCanvas(Math.ceil(vp.width), Math.ceil(vp.height));
    await pg.render({ canvasContext: canvas.getContext("2d"), viewport: vp }).promise;
    const image = await canvas.encode("webp", 98);
    writeFileSync(`${out}.part`, image);
    renameSync(`${out}.part`, out);
    return { ok: true };
  } finally {
    pg.cleanup();
  }
}

const lines = createInterface({ input: process.stdin });
for await (const line of lines) {
  let reply;
  try {
    reply = await draw(JSON.parse(line));
    reply.rss = process.memoryUsage().rss;   // the backend ends a renderer that has grown past its limit (sheet_thumbs.py)
  } catch (error) {
    reply = { ok: false, missing: error?.name === "MissingPDFException", error: String(error?.message || error), rss: process.memoryUsage().rss };
  }
  process.stdout.write(`${JSON.stringify(reply)}\n`);
}
