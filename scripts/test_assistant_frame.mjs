// Node tests for lib/assistantFrame.js — screen-share frame downscale math, the
// attachment limits, the voice capability decision and the panel width clamp.
// Run: node scripts/test_assistant_frame.mjs   — exits non-zero on any failure.
import {
  fitLongEdge, b64Bytes, splitDataUrl, qualityLadder, attachRefusal, voiceMode, voiceErrorMessage,
  clampWidth, MAX_EDGE, MAX_IMAGES, MAX_IMAGE_BYTES, MIN_W,
} from "../frontend/src/lib/assistantFrame.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};
const J = (x) => JSON.stringify(x);

console.log("downscale");
{
  const a = fitLongEdge(3840, 2160);
  ok(a.w === 1568 && a.h === 882, "4K landscape → 1568 long edge", J(a));
  const b = fitLongEdge(2160, 3840);
  ok(b.h === 1568 && b.w === 882, "portrait keeps the long edge on height", J(b));
  const c = fitLongEdge(1280, 720);
  ok(c.w === 1280 && c.h === 720 && c.scale === 1, "never upscales", J(c));
  const d = fitLongEdge(5120, 1440);
  ok(d.w === MAX_EDGE && Math.abs(d.w / d.h - 5120 / 1440) < 0.01, "ultrawide aspect holds", J(d));
  const e = fitLongEdge(100000, 1);
  ok(e.h === 1, "a sliver never rounds to zero", J(e));
  ok(J(fitLongEdge(0, 720)) === J({ w: 0, h: 0, scale: 0 }), "no video yet → 0×0 (caller skips)");
  const t = fitLongEdge(1568, 882, 240);
  ok(t.w === 240 && t.h === 135, "thumbnail edge", J(t));
  for (const [w, h] of [[1920, 1080], [2560, 1600], [3456, 2234], [1024, 4096]]) {
    const r = fitLongEdge(w, h);
    ok(Math.max(r.w, r.h) <= MAX_EDGE, `${w}×${h} fits`);
  }
}

console.log("bytes + data urls");
{
  ok(b64Bytes("") === 0 && b64Bytes("QUJD") === 3 && b64Bytes("QUI=") === 2 && b64Bytes("QQ==") === 1, "base64 decoded length");
  ok(J(splitDataUrl("data:image/jpeg;base64,QUJD")) === J({ mediaType: "image/jpeg", data: "QUJD" }), "split a data URL");
  ok(splitDataUrl("javascript:alert(1)") === null, "not a data URL → null");
  const q = qualityLadder();
  ok(q[0] === 0.8 && q[q.length - 1] >= 0.45 && q.every((x, i) => i === 0 || x < q[i - 1]), "quality ladder descends from 0.8", J(q));
}

console.log("attachment limits (match backend/assistant.py)");
{
  const four = Array.from({ length: MAX_IMAGES }, () => ({ kind: "image" }));
  ok(attachRefusal(four, "image", 10).includes("Up to 4"), "a fifth image is refused");
  ok(attachRefusal(four.slice(1), "image", 10) === "", "a fourth image is fine");
  ok(attachRefusal([], "image", MAX_IMAGE_BYTES + 1).includes("5 MB"), "an oversized image is refused");
  ok(attachRefusal([{ kind: "pdf" }], "pdf", 10).includes("One PDF"), "a second PDF is refused");
}

console.log("voice capability");
{
  ok(voiceMode({ hasRecognition: true, hasMediaRecorder: true, serverStt: false }).mode === "browser", "browser recognition first");
  ok(voiceMode({ hasRecognition: false, hasMediaRecorder: true, serverStt: true }).mode === "server", "server speech-to-text fallback");
  const none = voiceMode({ hasRecognition: false, hasMediaRecorder: true, serverStt: false });
  ok(none.mode === "none" && /Chrome, Edge or Safari/.test(none.note), "no path → says which browsers work");
  ok(/blocked/i.test(voiceErrorMessage("not-allowed")), "permission denied is explained");
  ok(voiceErrorMessage("no-speech") === "" && voiceErrorMessage("aborted") === "", "silence / our own abort are not errors");
}

console.log("panel width");
{
  ok(clampWidth(100, 1440) === MIN_W, "never narrower than the minimum");
  ok(clampWidth(5000, 1440) === 900, "never wider than 900");
  ok(clampWidth(800, 1000) === 700, "never more than 70% of the viewport");
  ok(clampWidth(undefined, 1440) === 420, "default width");
}

if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall assistant frame tests passed");
