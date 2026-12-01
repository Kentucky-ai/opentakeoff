// "Download everything" (frontend/src/lib/workspaceExport.js): progress never claims done early, streamed
// bytes reach the save target in order, errors surface the server's message and abort the half-written file.
import assert from "node:assert/strict";

globalThis.localStorage = { getItem: () => null };
const { downloadWorkspace, exportProgress, formatBytes, pickSaveTarget } = await import("../frontend/src/lib/workspaceExport.js");

assert.equal(exportProgress(0, 0), null);
assert.equal(exportProgress(50, 100), 50);
assert.equal(exportProgress(150, 100), 99);        // a zip a little larger than the estimate is not "done"
assert.equal(exportProgress(10, 100, true), 100);
assert.equal(formatBytes(512), "512 bytes");
assert.equal(formatBytes(1536), "1.5 KB");
assert.equal(formatBytes(250 * 1000 * 1000), "250 MB");
assert.equal(await pickSaveTarget("x.zip", {}), null);   // no picker: the Blob fallback

function response(parts, headers = {}, status = 200, body = null) {
  const encoder = new TextEncoder();
  let i = 0;
  return {
    ok: status >= 200 && status < 300, status, statusText: "",
    headers: { get: (k) => headers[k.toLowerCase()] ?? null },
    json: async () => body,
    body: { getReader: () => ({ read: async () => (i < parts.length ? { done: false, value: encoder.encode(parts[i++]) } : { done: true }) }) },
  };
}

const written = [];
let closed = false;
const target = { write: async (v) => { written.push(new TextDecoder().decode(v)); }, close: async () => { closed = true; }, abort: async () => {} };
const seen = [];
const result = await downloadWorkspace({
  target, onProgress: (p) => seen.push(p),
  fetchImpl: async (url) => { assert.equal(url, "/api/workspace/export"); return response(["PK", "body", "end"], {
    "x-otp-export-bytes": "9", "x-otp-export-files": "3", "content-disposition": 'attachment; filename="opentakeoff-workspace-20261119-000000.zip"' }); },
});
assert.deepEqual(written, ["PK", "body", "end"]);
assert.ok(closed);
assert.deepEqual(result, { name: "opentakeoff-workspace-20261119-000000.zip", bytes: 9, files: 3 });
assert.equal(seen[0].phase, "preparing");
assert.deepEqual(seen.map((p) => p.percent), [null, 22, 66, 99, 100]);

let saved = null;
await downloadWorkspace({ save: (name, blob) => { saved = { name, size: blob.size }; },
  fetchImpl: async () => response(["ab", "cd"], { "x-otp-export-bytes": "4" }) });
assert.deepEqual(saved, { name: "opentakeoff-workspace.zip", size: 4 });

let aborted = false;
await assert.rejects(downloadWorkspace({
  target: { abort: async () => { aborted = true; } },
  fetchImpl: async () => response([], {}, 403, { detail: "Only a company admin or the owner can download the whole workspace." }),
}), (e) => e.status === 403 && /company admin or the owner/.test(e.message));
assert.ok(aborted);
console.log("workspace export: progress, streaming to a file, Blob fallback and refusal handling pass.");
