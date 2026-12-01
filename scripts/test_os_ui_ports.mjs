// The open-source app's features ported into Premium's UI (docs/UI_PARITY.md): the pure parts — the cloud project sync
// (lib/cloud/projectSync.js against an in-memory drive), the sheet tree's drag order and tree rules, the Report tab's CSV
// and Labor view columns, and the draggable controls' clamp.
import test from "node:test";
import assert from "node:assert/strict";
import { syncProject, folderIdFromLink, ensureProjectFolder, syncSummary, cloudDoc, SIDECAR_NAME, ANN_NAME } from "../frontend/src/lib/cloud/projectSync.js";
import { dragOrder } from "../frontend/src/lib/sheetTreeOrder.js";
import { buildTree, filterTree } from "../frontend/src/lib/os/sheetTree.ts";
import { reportCsv } from "../frontend/src/lib/osreport/reportExport.js";
import { CSV_PROFILE, visibleCols } from "../frontend/src/lib/osreport/reportColumns.js";
import { conditionTotals } from "../frontend/src/lib/totals.js";
import { clampTop } from "../frontend/src/hooks/useDragTop.js";

const FOLDER = "application/vnd.google-apps.folder";
function memDrive() {
  const items = new Map(); let n = 0;
  const add = (o) => { const id = `id${++n}`; items.set(id, { id, ...o }); return items.get(id); };
  return {
    items,
    async listChildren(folderId) { return [...items.values()].filter((i) => i.parent === folderId).map(({ id, name, mimeType }) => ({ id, name, mimeType })); },
    async findChild(folderId, name) { const i = [...items.values()].find((x) => x.parent === folderId && x.name === name); return i ? { id: i.id, name: i.name, mimeType: i.mimeType } : null; },
    async createFolder(parent, name) { return add({ parent, name, mimeType: FOLDER }); },
    async uploadFile({ name, parentId, mimeType, bytes }) { return add({ parent: parentId, name, mimeType, bytes }); },
    async getFileBytes(id) { return items.get(id).bytes; },
    async getJson(id) { return JSON.parse(items.get(id).text); },
    async putJson({ folderId, name, data, existingId }) { if (existingId) { items.get(existingId).text = JSON.stringify(data); return { id: existingId }; } return add({ parent: folderId, name, mimeType: "application/json", text: JSON.stringify(data) }); },
  };
}
const shape = (id, extra = {}) => ({ id, sheet_id: "a.pdf", condition_id: "c1", measure_role: "floor_area", verts_norm: [[0, 0], [1, 0], [1, 1]], ...extra });
function project(doc, plans) {
  const st = { doc: { rev: 3, ...doc }, plans: new Map(plans), puts: [] };
  return {
    st,
    hooks: {
      getLocal: async () => ({ doc: st.doc, rev: st.doc.rev }),
      putLocal: async (d, rev) => { assert.equal(rev, st.doc.rev, "a merged takeoff is written on the rev it was merged from"); st.puts.push(d); st.doc = { ...d, rev: rev + 1 }; },
      localPlans: async () => [...st.plans.keys()],
      localPlanBytes: async (name) => st.plans.get(name),
      addLocalPlans: async (files) => { for (const f of files) st.plans.set(f.name, f.bytes); },
    },
  };
}

test("first sync writes the open-source layout: loose PDFs and .opentakeoff/annotations.json, without local bookkeeping", async () => {
  const drive = memDrive();
  const root = await drive.createFolder("root", "OpenTakeoff");
  const f = await ensureProjectFolder(drive, root.id, "Clinic: level 2");
  assert.equal(f.name, "Clinic  level 2");
  assert.equal((await ensureProjectFolder(drive, root.id, "Clinic: level 2")).id, f.id, "found again, not made twice");
  const p = project({ conditions: [{ id: "c1", finish_tag: "CPT-1" }], shapes: [shape("s1")] }, [["a.pdf", new Uint8Array([1, 2])]]);
  let base = null;
  const r = await syncProject({ drive, folderId: f.id, ...p.hooks, base, saveBase: (d) => { base = d; } });
  assert.deepEqual(r.uploaded, ["a.pdf"]); assert.equal(r.pushed, true); assert.equal(r.pulled, false);
  const sc = await drive.findChild(f.id, SIDECAR_NAME);
  const ann = await drive.getJson((await drive.findChild(sc.id, ANN_NAME)).id);
  assert.equal(ann.rev, undefined, "the server rev never travels");
  assert.deepEqual(ann.shapes.map((s) => s.id), ["s1"]);
  assert.deepEqual(base, ann);
  assert.match(syncSummary(r), /1 plan up · takeoff saved to the folder/);
});

test("a second computer's edits merge in both directions; plans come down; nothing is lost", async () => {
  const drive = memDrive();
  const folder = await drive.createFolder("root", "Job");
  const a = project({ conditions: [{ id: "c1" }], shapes: [shape("s1")] }, [["a.pdf", new Uint8Array([1])]]);
  let baseA = null;
  await syncProject({ drive, folderId: folder.id, ...a.hooks, base: baseA, saveBase: (d) => { baseA = d; } });
  // computer B: an empty project linked to the same folder
  const b = project({ conditions: [], shapes: [] }, []);
  let baseB = null;
  const rb = await syncProject({ drive, folderId: folder.id, ...b.hooks, base: baseB, saveBase: (d) => { baseB = d; } });
  assert.deepEqual(rb.downloaded, ["a.pdf"]); assert.equal(rb.pulled, true);
  assert.deepEqual(b.st.doc.shapes.map((s) => s.id), ["s1"]);
  // both edit: A adds s2, B adds s3 and deletes s1
  a.st.doc = { ...a.st.doc, shapes: [...a.st.doc.shapes, shape("s2")] };
  b.st.doc = { ...b.st.doc, shapes: [shape("s3")] };
  await syncProject({ drive, folderId: folder.id, ...b.hooks, base: baseB, saveBase: (d) => { baseB = d; } });
  const ra = await syncProject({ drive, folderId: folder.id, ...a.hooks, base: baseA, saveBase: (d) => { baseA = d; } });
  assert.equal(ra.pulled, true);
  assert.deepEqual(a.st.doc.shapes.map((s) => s.id).sort(), ["s2", "s3"], "B's deletion of an untouched s1 holds; both additions survive");
  const again = await syncProject({ drive, folderId: folder.id, ...a.hooks, base: baseA, saveBase: (d) => { baseA = d; } });
  assert.equal(syncSummary(again), "In sync — nothing changed.");
});

test("folder links and the cloud copy", () => {
  assert.equal(folderIdFromLink("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp?usp=sharing"), "1AbCdEfGhIjKlMnOp");
  assert.equal(folderIdFromLink("1AbCdEfGhIjKlMnOp"), "1AbCdEfGhIjKlMnOp");
  assert.equal(folderIdFromLink("OpenTakeoff/Job"), "");
  assert.deepEqual(cloudDoc({ rev: 4, base_rev: 3, shapes: [] }), { shapes: [] });
});

test("sheet tree: a dragged page lands where it is dropped; PDFs are folders of their numbered pages", () => {
  assert.deepEqual(dragOrder(4, 3, 1), [3, 1, 2, 4]);
  assert.deepEqual(dragOrder(4, 1, 4), [2, 3, 4, 1]);
  assert.equal(dragOrder(4, 2, 2), null); assert.equal(dragOrder(1, 1, 1), null); assert.equal(dragOrder(3, 4, 1), null);
  const items = [{ key: "a.pdf#1", label: "a", file: "a.pdf", count: 2 }, { key: "a.pdf#2", label: "a · 2", file: "a.pdf", count: 0 }, { key: "b.pdf#1", label: "b", file: "b.pdf", count: 1 }];
  const tree = buildTree({ items, countKnown: () => true, numberOf: (f, p) => (f === "a.pdf" ? `A-10${p}` : null) });
  assert.equal(tree[0].kind, "folder"); assert.equal(tree[0].shapes, 2);
  assert.deepEqual(tree[0].children.map((c) => c.number), ["A-101", "A-102"]);
  assert.equal(tree[1].kind, "single");
  assert.deepEqual(filterTree(tree, "a-102").nodes[0].children.map((c) => c.key), ["a.pdf#2"]);
});

test("report: the open-source CSV columns, Labor view and a TOTAL row over Premium's totals", () => {
  const conditions = [{ id: "c1", finish_tag: "CPT-1", buildup: [{ role: "finish", waste_pct: 0.1 }] }];
  const shapes = [{ id: "s1", sheet_id: "a", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 100, perimeter_lf: 40 } }];
  const rows = conditionTotals(conditions, shapes);
  const all = reportCsv(rows, visibleCols(CSV_PROFILE, {}), null, { projectName: "Job" }).split("\n");
  assert.equal(all[0], "Project: Job");
  assert.match(all[1], /^Finish,Shapes,Multiplier,Waste %,Floor SF/);
  assert.match(all[2], /^CPT-1,1,1,10,100,/);
  assert.match(all[3], /^TOTAL,/);
  const labor = visibleCols(CSV_PROFILE, { waste_pct: false, total_sf_net: false, sy_net: false, total_sf: true });
  const head = reportCsv(rows, labor, null).split("\n")[0];
  assert.ok(head.includes("Total SF") && !head.includes("Waste %") && !head.includes("SF w/Waste") && !head.includes("SY w/Waste"), head);
});

test("draggable controls stay inside the window", () => {
  assert.equal(clampTop(-50, 100, 800), 48);
  assert.equal(clampTop(5000, 100, 800), 684);
  assert.equal(clampTop(300, 100, 800), 300);
});

// a File System Access directory in memory: enough of the API for lib/cloud/folderDrive.js
function memDir(name = "root") {
  const kids = new Map();
  const h = {
    kind: "directory", name,
    async getDirectoryHandle(n, { create = false } = {}) { const k = kids.get(n); if (k?.kind === "directory") return k; if (k || !create) throw new Error("NotFound"); const d = memDir(n); kids.set(n, d); return d; },
    async getFileHandle(n, { create = false } = {}) {
      const k = kids.get(n); if (k?.kind === "file") return k; if (k || !create) throw new Error("NotFound");
      let data = new Uint8Array();
      const f = { kind: "file", name: n, async getFile() { return { arrayBuffer: async () => data.buffer.slice(0), text: async () => new TextDecoder().decode(data) }; },
        async createWritable() { const parts = []; return { write: async (x) => { parts.push(typeof x === "string" ? new TextEncoder().encode(x) : x); }, close: async () => { data = new Uint8Array(Buffer.concat(parts.map((p) => Buffer.from(p)))); } }; } };
      kids.set(n, f); return f;
    },
    async *entries() { yield* kids.entries(); },
  };
  return h;
}

test("a shared folder syncs like a cloud drive (the open-source folder sync)", async () => {
  const { createFolderDrive } = await import("../frontend/src/lib/cloud/folderDrive.js");
  const drive = createFolderDrive(memDir());
  const f = await ensureProjectFolder(drive, "", "Job");
  const p = project({ conditions: [], shapes: [shape("s1")] }, [["a.pdf", new Uint8Array([7, 8])]]);
  const r = await syncProject({ drive, folderId: f.id, ...p.hooks });
  assert.deepEqual(r.uploaded, ["a.pdf"]);
  assert.deepEqual([...(await drive.getFileBytes("Job/a.pdf"))], [7, 8]);
  assert.deepEqual((await drive.getJson("Job/.opentakeoff/annotations.json")).shapes.map((s) => s.id), ["s1"]);
});

test("an imported .svg becomes a stamp that places as a vector symbol (the open-source svgImport)", async () => {
  const { svgToStamp } = await import("../frontend/src/lib/os/svgImport.js");
  const { instantiateStamp, sanitizeStampLibrary } = await import("../frontend/src/lib/stamps.js");
  const prim = (tag, attrs, transforms = []) => ({ tag, attrs, transforms });
  const s = svgToStamp({ name: "North arrow", primitives: [prim("polygon", { points: "5,0 10,10 5,7 0,10", fill: "#0d9488" }), prim("circle", { cx: "5", cy: "5", r: "5", stroke: "#b03a26" })] });
  assert.equal(s.name, "North arrow");
  assert.ok(s.elements.length >= 1 && s.elements.every((e) => e.type === "svg" && /^M/.test(e.path)));
  const lib = sanitizeStampLibrary({ stamps: [{ id: "st1", name: s.name, elements: s.elements }], sets: [] });
  assert.equal(lib.stamps[0].elements.length, s.elements.length);          // the library keeps vector elements
  const placed = instantiateStamp(lib.stamps[0], [0.4, 0.6]);
  assert.ok(placed.length === s.elements.length && placed.every((m) => m.type === "svg" && m.at[0] === 0.4 && m.at[1] === 0.6));
  assert.equal(svgToStamp({ primitives: [] }), null);
});

test("Reset my settings to defaults clears only the person's own setup (the open-source Reset profile, scoped)", async () => {
  const mem = new Map();
  globalThis.localStorage = { getItem: (k) => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => mem.set(k, String(v)), removeItem: (k) => mem.delete(k) };
  const { saveTemplate, loadTemplates } = await import("../frontend/src/lib/osreport/reportTemplates.js");
  const { saveColPrefs, loadColPrefs, saveGroupBy, loadGroupBy } = await import("../frontend/src/lib/osreport/reportColumns.js");
  const { saveActiveThemeFile, activeThemeFileRaw } = await import("../frontend/src/lib/osreport/reportTheme.js");
  const { resetMyDefaults, RESET_SCOPE } = await import("../frontend/src/lib/myDefaultsReset.js");
  saveTemplate("Labor view", { waste_pct: false }, "sheet");
  saveColPrefs({ waste_pct: false }); saveGroupBy("label"); saveActiveThemeFile({ name: "Dark" });
  mem.set("ot.company.library", "kept");                       // anything else in the browser is not the reset's
  const asked = [];
  const r = await resetMyDefaults({ saveMyPrefs: async (b) => { asked.push(b); return {}; } });
  assert.deepEqual(r, { waste: true });
  assert.deepEqual(asked, [{ default_waste_pct: null }]);
  assert.deepEqual(loadTemplates(), []);
  assert.deepEqual(loadColPrefs(), {});
  assert.equal(loadGroupBy(), "");
  assert.equal(activeThemeFileRaw(), null);
  assert.equal(mem.get("ot.company.library"), "kept");
  assert.equal(RESET_SCOPE.length, 2);
  const r2 = await resetMyDefaults({ saveMyPrefs: async () => { throw new Error("agent seat"); } });
  assert.deepEqual(r2, { waste: false });                      // the browser part still cleared, said honestly
});
