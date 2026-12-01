// The canvas Symbol tool's sweep off the main thread (canvasSweep.ts): a dense sheet's sweep can take seconds of pure
// geometry and must never freeze the page. One request in, one answer out; the canvas drops answers it no longer wants.
// The request names its engine (default: symbolsweep.js's matcher; "v2": OpenTakeoff's).
import { computeSweep } from "./canvasSweep.ts";

self.onmessage = (ev: MessageEvent) => {
  const m = ev.data;
  let out;
  try { out = computeSweep(m); }
  catch (e) { out = { ok: false, refusal: String((e as Error)?.message || e), crashed: true }; }
  (self as unknown as Worker).postMessage({ req: m.req, out });
};
