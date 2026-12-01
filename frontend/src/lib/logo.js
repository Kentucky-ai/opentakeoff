// The company logo as a small inline data: URL (Settings → Company and the company setup walk-through).
// Shrink a raster logo to ≤256px on its long side (PNG) so it stays a small inline setting;
// an SVG is kept as-is. Resolves a data: URL, or throws with a message a person can act on.
export async function logoDataUrl(file) {
  const asDataUrl = (blob) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => rej(new Error("Couldn't read that file.")); r.readAsDataURL(blob); });
  if (!/^image\/(png|jpeg|webp|svg\+xml)$/.test(file.type)) throw new Error("Use a PNG, JPG, WebP or SVG image.");
  if (file.type === "image/svg+xml") {
    if (file.size > 250_000) throw new Error("That SVG is too large — keep it under 250 KB.");
    const raw = await asDataUrl(file);
    return raw.replace(/^data:image\/svg\+xml(;charset=[^;,]+)?;base64,/, "data:image/svg+xml;base64,");
  }
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = () => rej(new Error("That image couldn't be opened.")); i.src = url; });
    const k = Math.min(1, 256 / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(img.naturalWidth * k)); c.height = Math.max(1, Math.round(img.naturalHeight * k));
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    const out = c.toDataURL("image/png");
    if (out.length > 400_000) throw new Error("That logo is too detailed to store — try a simpler or smaller image.");
    return out;
  } finally { URL.revokeObjectURL(url); }
}
