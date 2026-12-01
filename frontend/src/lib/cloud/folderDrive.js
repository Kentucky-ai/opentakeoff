// A folder on this computer as a sync "drive" — the open-source app's folder sync (OpenTakeoff lib/fs: "sync this
// workspace through a shared folder"): pick a folder the team already syncs (a network share, a synced document
// library) and the project syncs through it in the same layout as the cloud drives (lib/cloud/projectSync.js). The
// folder's own sync client does the transport; no account. Chromium's File System Access API (showDirectoryPicker).
// Ids are paths from the picked folder ("" = the folder itself).
const FOLDER_MIME = "application/vnd.google-apps.folder";

export const isFolderSyncSupported = () => typeof window !== "undefined" && typeof window.showDirectoryPicker === "function";

export function createFolderDrive(rootHandle) {
  const join = (a, b) => (a ? `${a}/${b}` : b);
  async function dir(path) {
    let h = rootHandle;
    for (const part of String(path || "").split("/").filter(Boolean)) h = await h.getDirectoryHandle(part);
    return h;
  }
  async function fileHandle(path) {
    const i = path.lastIndexOf("/");
    return (await dir(i < 0 ? "" : path.slice(0, i))).getFileHandle(i < 0 ? path : path.slice(i + 1));
  }
  async function write(path, data) {
    const i = path.lastIndexOf("/");
    const h = await (await dir(i < 0 ? "" : path.slice(0, i))).getFileHandle(i < 0 ? path : path.slice(i + 1), { create: true });
    const w = await h.createWritable();
    await w.write(data); await w.close();
    return { id: path };
  }
  return {
    async listChildren(folderId) {
      const out = [];
      for await (const [name, h] of (await dir(folderId)).entries()) out.push({ id: join(folderId, name), name, mimeType: h.kind === "directory" ? FOLDER_MIME : "" });
      return out;
    },
    async findChild(folderId, name) {
      const d = await dir(folderId);
      try { await d.getDirectoryHandle(name); return { id: join(folderId, name), name, mimeType: FOLDER_MIME }; } catch { /* not a folder */ }
      try { await d.getFileHandle(name); return { id: join(folderId, name), name, mimeType: "" }; } catch { return null; }
    },
    async createFolder(parentId, name) { await (await dir(parentId)).getDirectoryHandle(name, { create: true }); return { id: join(parentId, name), name }; },
    async getFileBytes(id) { return new Uint8Array(await (await (await fileHandle(id)).getFile()).arrayBuffer()); },
    async getJson(id) { return JSON.parse(await (await (await fileHandle(id)).getFile()).text()); },
    async uploadFile({ name, parentId, bytes }) { return write(join(parentId, name), bytes); },
    async putJson({ folderId, name, data, existingId }) { return write(existingId || join(folderId, name), JSON.stringify(data, null, 2)); },
  };
}
