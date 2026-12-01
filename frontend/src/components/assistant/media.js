// Pixels → attachments: a screen-share frame or a pasted / dropped image becomes
// a JPEG the server accepts (long edge ≤ MAX_EDGE, under MAX_IMAGE_BYTES) plus a
// small thumbnail — the only part a saved conversation keeps. The math is in
// lib/assistantFrame.js (node-tested); this file is the canvas plumbing.
import { fitLongEdge, qualityLadder, splitDataUrl, b64Bytes, MAX_EDGE, THUMB_EDGE, MAX_IMAGE_BYTES, MAX_THUMB_BYTES } from "../../lib/assistantFrame.js";

function draw(source, sw, sh, maxEdge) {
  const { w, h } = fitLongEdge(sw, sh, maxEdge);
  if (!w || !h) return null;
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const g = c.getContext("2d");
  g.fillStyle = "#ffffff";          // transparent PNGs flatten onto white, not black
  g.fillRect(0, 0, w, h);
  g.imageSmoothingQuality = "high";
  g.drawImage(source, 0, 0, w, h);
  return c;
}

function encode(canvas, cap) {
  for (const q of qualityLadder()) {
    const url = canvas.toDataURL("image/jpeg", q);
    const parts = splitDataUrl(url);
    if (parts && b64Bytes(parts.data) <= cap) return parts;
  }
  return null;
}

function thumbOf(source, sw, sh) {
  const c = draw(source, sw, sh, THUMB_EDGE);
  if (!c) return "";
  for (const q of [0.6, 0.45]) {
    const url = c.toDataURL("image/jpeg", q);
    if (b64Bytes(splitDataUrl(url)?.data) <= MAX_THUMB_BYTES) return url;
  }
  return "";
}

// { kind, media_type, data (base64), name, thumb } or null when there is no
// picture yet (a share whose first frame hasn't arrived).
export function attachmentFrom(source, sw, sh, name) {
  const c = draw(source, sw, sh, MAX_EDGE);
  if (!c) return null;
  const enc = encode(c, MAX_IMAGE_BYTES);
  if (!enc) return null;
  return { kind: "image", media_type: "image/jpeg", data: enc.data, name, thumb: thumbOf(source, sw, sh) };
}

export function captureVideoFrame(video, name = "screen.jpg") {
  if (!video || video.readyState < 2) return null;
  return attachmentFrom(video, video.videoWidth, video.videoHeight, name);
}

export async function imageFileToAttachment(file) {
  const bmp = await createImageBitmap(file);
  try {
    return attachmentFrom(bmp, bmp.width, bmp.height, file.name || "image.jpg");
  } finally {
    bmp.close?.();
  }
}

export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1] || "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}
