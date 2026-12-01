// "Download everything" (Settings → AI & data): the whole company workspace as one zip, streamed from
// GET /api/workspace/export (backend/workspace_export.py). Where the browser can write straight to a file
// (showSaveFilePicker) the zip never sits in memory; elsewhere it is collected into a Blob and saved.
import { authedFetch } from "../authToken.js";
import { errorMessage } from "../api.js";
import { downloadFilename, safeFilename } from "./downloadFilename.js";
import { tx } from "../i18n/index.js";

export const EXPORT_PATH = "/api/workspace/export";

// Progress of a stream whose final size is only estimated (X-OTP-Export-Bytes: the bytes going in; the
// zip is about that or smaller). Never claims 100% before the stream has ended.
export function exportProgress(received, estimate, done = false) {
  if (done) return 100;
  if (!(estimate > 0)) return null;
  return Math.max(0, Math.min(99, Math.floor((received / estimate) * 100)));
}

// Decimal units (1 GB = 10^9 bytes), as the platform states its quotas: its "50 GB included" reads "of 50 GB" here, not the
// binary "46.6 GB" (app e2e 2026-11-25).
export function formatBytes(n) {
  if (!(n >= 0)) return "";
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = n;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i += 1; }
  return i === 0 ? `${v} bytes` : `${v.toFixed(v >= 100 ? 0 : 1).replace(/\.0$/, "")} ${units[i]}`;
}

// Ask where to save BEFORE the request: the picker needs the click's user activation, and the server may take
// a while to snapshot a large workspace. Returns null where the browser has no picker (Blob fallback).
export async function pickSaveTarget(suggestedName = "opentakeoff-workspace.zip", win = globalThis.window) {
  if (!win?.showSaveFilePicker) return null;
  const handle = await win.showSaveFilePicker({
    suggestedName, types: [{ description: tx("Zip archive"), accept: { "application/zip": [".zip"] } }],
  });
  return handle.createWritable();
}

export async function downloadWorkspace({ onProgress = () => {}, signal, target = null, fetchImpl = authedFetch, save } = {}) {
  onProgress({ phase: "preparing", received: 0, estimate: 0, percent: null });
  let res;
  try {
    res = await fetchImpl(EXPORT_PATH, { signal });
  } catch (error) {
    await target?.abort?.().catch?.(() => {});
    throw error;
  }
  if (!res.ok) {
    await target?.abort?.().catch?.(() => {});
    const body = await res.json().catch(() => ({}));
    const err = new Error(errorMessage(body.detail, `${res.status} ${res.statusText || "Request failed"}`));
    err.status = res.status;
    throw err;
  }
  const estimate = Number(res.headers.get("x-otp-export-bytes")) || 0;
  const files = Number(res.headers.get("x-otp-export-files")) || 0;
  const name = downloadFilename(res.headers.get("content-disposition") || "", "opentakeoff-workspace.zip");
  const reader = res.body.getReader();
  const chunks = [];
  let received = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      received += value.byteLength;
      if (target) await target.write(value);
      else chunks.push(value);
      onProgress({ phase: "downloading", received, estimate, files, percent: exportProgress(received, estimate) });
    }
    if (target) await target.close();
  } catch (error) {
    await target?.abort?.().catch?.(() => {});
    throw error;
  }
  if (!target) (save || saveBlob)(name, new Blob(chunks, { type: "application/zip" }));
  onProgress({ phase: "done", received, estimate, files, percent: 100 });
  return { name, bytes: received, files };
}

function saveBlob(name, blob) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = safeFilename(name);
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
