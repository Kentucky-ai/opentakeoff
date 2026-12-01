// FileResponse uses RFC 5987 for filenames containing spaces or Unicode.
export function downloadFilename(disposition, fallback = 'download') {
  const header = String(disposition || '');
  const extended = header.match(/(?:^|;)\s*filename\*\s*=\s*(?:"([^"]*)"|([^;]*))/i);
  let name = '';
  if (extended) {
    const value = (extended[1] ?? extended[2]).trim().match(/^utf-8'[^']*'(.*)$/i);
    if (value) { try { name = decodeURIComponent(value[1]); } catch { /* use plain filename */ } }
  }
  if (!name) {
    const plain = header.match(/(?:^|;)\s*filename\s*=\s*(?:"([^"]*)"|([^;]*))/i);
    name = plain ? (plain[1] ?? plain[2]).trim() : fallback;
  }
  return String(name || fallback).replace(/[\u0000-\u001f\u007f]/g, '').split(/[\\/]/).pop() || fallback;
}

// A name every browser and file system keeps (flooring trade check 2026-11-21: "A-101 · Floor plan.dxf" downloaded as
// "download" in headless Chromium, which drops a non-ASCII download name; "/" and ":" are path or drive characters on
// one system or another). Accents fold to their letter, separators become "-", quotes and the rest of the unsafe set go,
// the extension is kept, and the result is plain ASCII.
export function safeFilename(name, fallback = "download") {
  let s = String(name ?? "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
  s = s.replace(/\s*[·•–—\\/:|]\s*/g, " - ").replace(/["'`\u2018\u2019\u201c\u201d]/g, "")
    .replace(/[<>*?\u0000-\u001f\u007f]/g, "").replace(/[^\x20-\x7e]/g, "_");
  // a separator stays one spaced dash; a hyphen inside a word ("A-101") is left as it is
  if (/^\s*\.[^.]*$/.test(s)) return fallback;      // an extension alone (".xlsx") is no name
  s = s.replace(/\s+/g, " ").replace(/ - (?:- )+/g, " - ").replace(/^[\s.-]+|[\s.-]+$/g, "").replace(/_{2,}/g, "_");
  if (!s) return fallback;
  return s.length > 180 ? s.slice(0, 180 - (/(\.[A-Za-z0-9]{1,8})$/.exec(s)?.[1].length || 0)) + (/(\.[A-Za-z0-9]{1,8})$/.exec(s)?.[1] || "") : s;
}
