import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PDFDocument } from "pdf-lib";
import { safeWrite, isOwnExport, UnsafeWrite } from "../../app/safewrite.js";
import { tempHome } from "./helpers.mjs";

const setup = () => {
  const home = tempHome();
  const dir = join(home, "job");
  mkdirSync(dir, { recursive: true });
  return { env: { OPENTAKEOFF_HOME: home }, dir };
};

test("a new path is written and remembered as ours", async () => {
  const { env, dir } = setup();
  const p = join(dir, "bid.xlsx");
  const r = await safeWrite(p, Buffer.from("first"), { env });
  assert.equal(r.bytes, 5);
  assert.equal(readFileSync(p, "utf8"), "first");
  assert.equal(await isOwnExport(p, env), true);
});

test("re-saving over our own export overwrites silently", async () => {
  const { env, dir } = setup();
  const p = join(dir, "bid.xlsx");
  await safeWrite(p, Buffer.from("first"), { env });
  await safeWrite(p, Buffer.from("second"), { env });
  assert.equal(readFileSync(p, "utf8"), "second");
});

test("a file this server did not write is refused, and untouched", async () => {
  const { env, dir } = setup();
  const p = join(dir, "estimate.xlsx");
  writeFileSync(p, "the estimator's own workbook");
  await assert.rejects(safeWrite(p, Buffer.from("export"), { env }), (e) => e instanceof UnsafeWrite && /overwrite: true/.test(e.message));
  assert.equal(readFileSync(p, "utf8"), "the estimator's own workbook");
});

test("our own export edited by a person afterwards is no longer ours", async () => {
  const { env, dir } = setup();
  const p = join(dir, "bid.csv");
  await safeWrite(p, Buffer.from("a,b\n"), { env });
  writeFileSync(p, "a,b\nperson's edit\n");
  await assert.rejects(safeWrite(p, Buffer.from("again"), { env }), UnsafeWrite);
});

test("overwrite: true replaces deliberately; a directory is never a file", async () => {
  const { env, dir } = setup();
  const p = join(dir, "other.pdf");
  writeFileSync(p, "unrelated");
  await safeWrite(p, Buffer.from("replaced"), { env, overwrite: true });
  assert.equal(readFileSync(p, "utf8"), "replaced");
  await assert.rejects(safeWrite(dir, Buffer.from("x"), { env }), /is a directory/);
});

test("the open-source server's stamps are recognised as ours", async () => {
  const { env, dir } = setup();
  const dxf = join(dir, "a.dxf");
  writeFileSync(dxf, "999\nOpenTakeoff DXF export — fictional\n0\nEOF\n");
  assert.equal(await isOwnExport(dxf, env), true);
  const js = join(dir, "a.json");
  writeFileSync(js, '{"schema":"opentakeoff.takeoff_canvas.v1"}');
  assert.equal(await isOwnExport(js, env), true);
  const doc = await PDFDocument.create();
  doc.addPage();
  doc.setProducer("OpenTakeoff");
  const pdf = join(dir, "marked.pdf");
  writeFileSync(pdf, await doc.save());
  assert.equal(await isOwnExport(pdf, env), true);
  const other = await PDFDocument.create();
  other.addPage();
  other.setProducer("Somebody else");
  writeFileSync(pdf, await other.save());
  assert.equal(await isOwnExport(pdf, env), false);
});
