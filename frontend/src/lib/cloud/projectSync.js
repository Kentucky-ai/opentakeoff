// Google Drive / Microsoft 365 project sync — the open-source app's cloud project (OpenTakeoff lib/cloudStore.js,
// lib/sync) for a Premium project. The project's cloud folder holds the open-source layout, so a project synced here
// opens in the open-source app and the other way round:
//
//   <project folder>/<plan>.pdf                     every plan PDF, loose
//   <project folder>/.opentakeoff/annotations.json  the takeoff (takeoff_canvas.v1)
//
// One sync is: read the takeoff here and in the folder, three-way merge them against the last synced copy (the
// open-source merge.js: additions on both sides survive, a deletion beats an untouched record, an edit beats a
// deletion, a both-sides edit keeps the newer and stores the other on it), write the merged takeoff to whichever side
// lacks it, upload the plans the folder lacks and download the ones this project lacks.
//
// Pure of the browser: the cloud drive (lib/cloud/drive.js or graphDrive.js — the same contract) and the project's
// own reads and writes are injected, so the Node suite runs it against an in-memory drive.
import { mergeAnnotations, samePayload } from "./merge.js";

export const SIDECAR_NAME = ".opentakeoff";
export const ANN_NAME = "annotations.json";
const FOLDER_MIMES = new Set(["application/vnd.google-apps.folder", "folder"]);
const isFolder = (c) => !!c && (FOLDER_MIMES.has(c.mimeType) || c.folder === true || c.isFolder === true);
const isPdf = (c) => !!c && !isFolder(c) && /\.pdf$/i.test(c.name || "");

// the canvas document's own bookkeeping never travels: the cloud copy is the takeoff
const LOCAL_ONLY = new Set(["rev", "base_rev", "updated_at", "saved_at", "saved_by", "etag"]);
export function cloudDoc(doc) {
  const out = {};
  for (const [k, v] of Object.entries(doc || {})) if (!LOCAL_ONLY.has(k)) out[k] = v;
  return out;
}

/** A Drive folder link or id ("https://drive.google.com/drive/folders/<id>?…", "<id>") → the id, else "". */
export function folderIdFromLink(text) {
  const s = String(text || "").trim();
  const m = /\/folders\/([\w-]{10,})/.exec(s) || /[?&]id=([\w-]{10,})/.exec(s);
  if (m) return m[1];
  return /^[\w-]{10,}$/.test(s) ? s : "";
}

/** The project's folder under `rootId`: found by name, else made. */
export async function ensureProjectFolder(drive, rootId, name) {
  const clean = String(name || "Project").replace(/[\\/:*?"<>|]+/g, " ").trim().slice(0, 120) || "Project";
  const hit = await drive.findChild(rootId, clean);
  if (hit && isFolder(hit)) return { id: hit.id, name: clean };
  const made = await drive.createFolder(rootId, clean);
  return { id: made.id, name: clean };
}

async function sidecar(drive, folderId, create) {
  const hit = await drive.findChild(folderId, SIDECAR_NAME);
  if (hit && isFolder(hit)) return hit.id;
  if (!create) return null;
  return (await drive.createFolder(folderId, SIDECAR_NAME)).id;
}

/**
 * One sync of a project with its cloud folder.
 * @param {object} o
 * @param {object} o.drive            the cloud drive (findChild, createFolder, listChildren, getJson, putJson, getFileBytes, uploadFile)
 * @param {string} o.folderId         the project's cloud folder
 * @param {() => Promise<{doc: object, rev: number}>} o.getLocal     this project's takeoff and its rev
 * @param {(doc: object, rev: number) => Promise<void>} o.putLocal    write a merged takeoff here (base rev = rev)
 * @param {() => Promise<string[]>} o.localPlans                   this project's plan file names
 * @param {(name: string) => Promise<Uint8Array>} o.localPlanBytes   a plan's bytes here
 * @param {(files: {name: string, bytes: Uint8Array}[]) => Promise<void>} o.addLocalPlans   store downloaded plans here
 * @param {object|null} o.base        the takeoff as last synced (null: first sync — a union)
 * @param {(doc: object) => void} o.saveBase
 */
export async function syncProject({ drive, folderId, getLocal, putLocal, localPlans, localPlanBytes, addLocalPlans, base = null, saveBase = () => {} }) {
  const out = { pushed: false, pulled: false, conflicts: [], review_sheets: [], uploaded: [], downloaded: [] };
  // plans first: a takeoff that names a sheet should never land before its paper
  const children = await drive.listChildren(folderId);
  const remotePdfs = new Map(children.filter(isPdf).map((c) => [c.name, c]));
  const mine = new Set(await localPlans());
  for (const name of mine) {
    if (remotePdfs.has(name)) continue;
    await drive.uploadFile({ name, parentId: folderId, mimeType: "application/pdf", bytes: await localPlanBytes(name) });
    out.uploaded.push(name);
  }
  const incoming = [];
  for (const [name, c] of remotePdfs) if (!mine.has(name)) incoming.push({ name, bytes: await drive.getFileBytes(c.id) });
  if (incoming.length) { await addLocalPlans(incoming); out.downloaded = incoming.map((f) => f.name); }

  // the takeoff
  const sc = await sidecar(drive, folderId, true);
  const annFile = await drive.findChild(sc, ANN_NAME);
  const remote = annFile ? cloudDoc(await drive.getJson(annFile.id)) : null;
  const { doc, rev } = await getLocal();
  const local = cloudDoc(doc);
  let merged = local;
  if (remote) {
    const m = mergeAnnotations(base ? cloudDoc(base) : null, local, remote);
    merged = m.merged;
    out.conflicts = m.conflicts; out.review_sheets = m.review_sheets;
    if (!samePayload(merged, local)) { await putLocal(merged, rev); out.pulled = true; }
  }
  if (!remote || !samePayload(merged, remote)) {
    await drive.putJson({ folderId: sc, name: ANN_NAME, data: merged, existingId: annFile?.id || null });
    out.pushed = true;
  }
  saveBase(merged);
  return out;
}

/** One line for the person: what a sync did. */
export function syncSummary(r) {
  if (!r) return "";
  const parts = [];
  if (r.uploaded.length) parts.push(`${r.uploaded.length} plan${r.uploaded.length === 1 ? "" : "s"} up`);
  if (r.downloaded.length) parts.push(`${r.downloaded.length} plan${r.downloaded.length === 1 ? "" : "s"} down`);
  if (r.pulled) parts.push("takeoff changes brought in");
  if (r.pushed) parts.push("takeoff saved to the folder");
  if (r.conflicts.length) parts.push(`${r.conflicts.length} item${r.conflicts.length === 1 ? "" : "s"} edited on both sides (the newer kept, the other stored on it)`);
  if (r.review_sheets.length) parts.push(`check ${r.review_sheets.length} sheet${r.review_sheets.length === 1 ? "" : "s"}`);
  return parts.length ? `Synced: ${parts.join(" · ")}.` : "In sync — nothing changed.";
}

// the last synced takeoff and the project's link, per browser (a convenience, like the open-source sync meta)
const linkKey = (projectId) => `otp.cloudsync.link:${projectId}`;
const baseKey = (projectId, link) => `otp.cloudsync.base:${projectId}:${link?.provider}:${link?.folderId}`;
export function loadLink(projectId, storage = globalThis.localStorage) {
  try { return JSON.parse(storage.getItem(linkKey(projectId)) || "null"); } catch { return null; }
}
export function saveLink(projectId, link, storage = globalThis.localStorage) {
  try { if (link) storage.setItem(linkKey(projectId), JSON.stringify(link)); else storage.removeItem(linkKey(projectId)); } catch { /* private mode */ }
}
export function loadBase(projectId, link, storage = globalThis.localStorage) {
  try { return JSON.parse(storage.getItem(baseKey(projectId, link)) || "null"); } catch { return null; }
}
export function saveBase(projectId, link, doc, storage = globalThis.localStorage) {
  try { storage.setItem(baseKey(projectId, link), JSON.stringify(doc)); } catch { /* quota: the next sync is a union, nothing lost */ }
}
