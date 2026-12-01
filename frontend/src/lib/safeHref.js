// A link target that came from outside the app (a web page a lookup read, an imported file) is only ever an https
// address. Anything else (javascript:, data:, file:, a bare path) gives "" so the link renders as plain text.
export function safeWebHref(value) {
  const text = typeof value === "string" ? value.trim() : "";
  if (!text || /[\u0000-\u001f\s]/.test(text)) return "";
  try {
    const url = new URL(text);
    return url.protocol === "https:" && url.hostname ? url.href : "";
  } catch { return ""; }
}
