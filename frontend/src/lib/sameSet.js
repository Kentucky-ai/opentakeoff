// "You already have this set" (retest G3): dropping the same plan set again made a second project of the same name, with
// no hint. Before a new project is made from dropped plans, they are matched against the projects already here: a PDF
// (or image, DXF) by its name and byte size against each project's stored files (source_files: name, bytes), a planset
// .zip by its members' names and sizes, read from the zip's own directory at its end (nothing is unpacked). Every plan
// file must match one project for it to be offered; then the person opens that project or makes a copy anyway.
// Pure apart from reading a zip's tail.

const sizeOf = (f) => Number(f?.size ?? f?.bytes ?? -1);
const base = (n) => String(n || "").split(/[\\/]/).pop().toLowerCase();
// the server de-collides a repeated name ("A-101-2.pdf") and keeps a plain name; it stores images and DXF as PDFs
const stem = (n) => base(n).replace(/\.(pdf|png|jpe?g|dxf|dwg)$/i, "");
const esc = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

async function readTail(file, n) {
  const size = sizeOf(file);
  const from = Math.max(0, size - n);
  const buf = await file.slice(from, size).arrayBuffer();
  return new Uint8Array(buf);
}

/** A zip's plan members as [{name, size}] from its central directory, or null when it can't be read that way. */
export async function zipMembers(file, read = readTail) {
  let b;
  try { b = await read(file, 65557); } catch { return null; }
  if (!b || b.length < 22) return null;
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let eocd = -1;
  for (let i = b.length - 22; i >= 0; i--) { if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; } }
  if (eocd < 0) return null;
  const count = dv.getUint16(eocd + 10, true), cdSize = dv.getUint32(eocd + 12, true), cdOff = dv.getUint32(eocd + 16, true);
  if (cdOff === 0xffffffff || count === 0xffff) return null;   // zip64: not read here
  // the directory sits just before the end record; read it from the tail we already have when it is in there
  const start = eocd - cdSize;
  if (start < 0) return null;
  const out = [];
  let p = start;
  for (let k = 0; k < count && p + 46 <= eocd; k++) {
    if (dv.getUint32(p, true) !== 0x02014b50) return null;
    const usize = dv.getUint32(p + 24, true), nlen = dv.getUint16(p + 28, true), xlen = dv.getUint16(p + 30, true), clen = dv.getUint16(p + 32, true);
    const name = new TextDecoder().decode(b.subarray(p + 46, p + 46 + nlen));
    p += 46 + nlen + xlen + clen;
    if (name.endsWith("/") || name.includes("__MACOSX") || !/\.(pdf|png|jpe?g|dxf|dwg)$/i.test(name)) continue;
    out.push({ name: base(name), size: usize });
  }
  return out;
}

/** The plan files a drop stands for, as [{name, size}]: a zip by its members. null when a zip can't be read. */
export async function dropEntries(files, read = readTail) {
  const out = [];
  for (const f of Array.from(files || [])) {
    if (!f?.name) continue;
    if (/\.zip$/i.test(f.name)) {
      const m = await zipMembers(f, read);
      if (!m) return null;
      out.push(...m);
    } else out.push({ name: base(f.name), size: sizeOf(f) });
  }
  return out;
}

/** Whether one project holds every one of these files (same name, same size). PDFs only compare by size when the file
 *  was stored as itself (a PDF), since images and drawings are converted. */
export function holdsAll(project, entries) {
  const stored = (project?.source_files || []).filter((s) => s && typeof s === "object");
  if (!entries?.length || !stored.length) return false;
  return entries.every((e) => stored.some((s) => {
    const sn = base(s.name);
    const sameName = sn === e.name || new RegExp(`^${esc(stem(e.name))}(-\\d+)?\\.pdf$`).test(sn);
    if (!sameName) return false;
    return !/\.pdf$/i.test(e.name) || Number(s.bytes) === e.size;
  }));
}

/** The project that already has this set, or null. `projects`: the list the Projects page shows (api.listProjects). */
export async function findSameSet(files, projects, read = readTail) {
  const list = (projects || []).filter((p) => p && p.id && !p.is_demo);
  if (!list.length) return null;
  const entries = await dropEntries(files, read);
  if (!entries?.length) return null;
  return list.find((p) => holdsAll(p, entries)) || null;
}
