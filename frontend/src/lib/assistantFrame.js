// Screen-share frames, pasted screenshots and the panel's limits — the pure half.
// DOM-free so the math is node-tested (scripts/test_assistant_frame.mjs); the
// canvas/video plumbing that uses it lives in components/assistant/media.js.
//
// The numbers match the server (backend/assistant.py): at most MAX_IMAGES images a
// turn, each under MAX_IMAGE_BYTES decoded. Frames are sent at a long edge of
// MAX_EDGE px — the size the model reads at full detail; anything larger is
// downscaled by the provider anyway, so sending more only costs upload time.
import { tx } from "../i18n/index.js";

export const MAX_EDGE = 1568;
export const THUMB_EDGE = 240;
export const MAX_IMAGES = 4;
export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
export const MAX_THUMB_BYTES = 48 * 1024;
export const MAX_PDF_BYTES = 10 * 1024 * 1024;
export const JPEG_QUALITY = 0.8;

// Scale (w × h) so the long edge is at most `maxEdge`, never upscaling. Integer
// pixels, at least 1×1; the aspect ratio holds to within rounding.
export function fitLongEdge(w, h, maxEdge = MAX_EDGE) {
  const W = Math.max(0, Math.floor(Number(w) || 0)), H = Math.max(0, Math.floor(Number(h) || 0));
  if (!W || !H) return { w: 0, h: 0, scale: 0 };
  const long = Math.max(W, H);
  const scale = long > maxEdge ? maxEdge / long : 1;
  return { w: Math.max(1, Math.round(W * scale)), h: Math.max(1, Math.round(H * scale)), scale };
}

// Decoded byte length of a base64 payload (no data: prefix).
export function b64Bytes(b64) {
  const s = String(b64 || "");
  if (!s) return 0;
  const pad = s.endsWith("==") ? 2 : s.endsWith("=") ? 1 : 0;
  return Math.floor((s.length * 3) / 4) - pad;
}

// "data:image/jpeg;base64,AAAA" → { mediaType, data } (null if it isn't one).
export function splitDataUrl(url) {
  const m = /^data:([\w/+.-]+);base64,(.*)$/.exec(String(url || ""));
  return m ? { mediaType: m[1], data: m[2] } : null;
}

// The JPEG qualities to try, best first, until a frame fits the byte cap. A 1568px
// screen is ~200-600 KB at 0.8, so the ladder only matters for photos.
export function qualityLadder(start = JPEG_QUALITY) {
  const out = [];
  for (let q = start; q >= 0.45 - 1e-9; q -= 0.1) out.push(Math.round(q * 100) / 100);
  return out;
}

// Can this attachment list take one more of `kind`? Returns "" or the reason.
export function attachRefusal(list, kind, bytes) {
  const imgs = list.filter((a) => a.kind === "image").length;
  const pdfs = list.filter((a) => a.kind === "pdf").length;
  if (kind === "image" && imgs >= MAX_IMAGES) return tx("Up to {{MAX_IMAGES}} images per message.", { MAX_IMAGES });
  if (kind === "pdf" && pdfs >= 1) return tx("One PDF per message.");
  if (kind === "pdf" && bytes > MAX_PDF_BYTES) return tx("That PDF is over 10 MB.");
  if (kind === "image" && bytes > MAX_IMAGE_BYTES) return tx("That image is over 5 MB even after shrinking it.");
  return "";
}

// What voice input this browser can do, decided from the capabilities on hand:
// live recognition in the browser (Chrome, Edge, Safari), recording + the
// server's speech-to-text, or nothing — and what to tell the person.
export function voiceMode({ hasRecognition, hasMediaRecorder, serverStt }) {
  if (hasRecognition) return { mode: "browser", note: "" };
  if (hasMediaRecorder && serverStt) return { mode: "server", note: "" };
  return { mode: "none", note: tx("Voice input needs Chrome, Edge or Safari on this workspace.") };
}

// Speech-recognition error codes → what the person should do about it ("" = ignore).
export function voiceErrorMessage(code) {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return tx("Microphone access is blocked. Allow the microphone for this site in your browser's address bar, then try again.");
    case "audio-capture":
      return tx("No microphone was found. Plug one in or check your sound settings.");
    case "network":
      return tx("The browser's speech service couldn't be reached. Check your connection, or type instead.");
    case "language-not-supported":
      return tx("Voice input doesn't support this browser's language setting.");
    case "no-speech":
    case "aborted":
      return "";
    default:
      return code ? tx("Voice input stopped unexpectedly. Try again.") : "";
  }
}

// Panel width: clamped to [MIN_W, the viewport's share], remembered per person.
export const MIN_W = 340;
export const DEFAULT_W = 420;
export function clampWidth(w, viewport) {
  const max = Math.max(MIN_W, Math.min(900, Math.floor((Number(viewport) || 1280) * 0.7)));
  const n = Math.round(Number(w) || DEFAULT_W);
  return Math.max(MIN_W, Math.min(max, n));
}
