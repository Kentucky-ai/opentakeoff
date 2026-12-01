// Symbol Sweep, engine v2 — OpenTakeoff's current matcher (symbolsweep.ts),
// reached through symbolsweep.js with `engine: "v2"`. Opt-in only: the default
// engine in symbolsweep.js is this app's long-standing matcher.
//
// v2 adds bounded stretch/shear refinement (opts.affine), counter-examples
// (opts.negatives), the stroke-luminance gate (lum), text-layer masking
// (opts.textBoxes) and the nested rigid baseline. This wrapper keeps this
// app's variant guard ON by default (a richer variant is a question, never a
// silent match — variantGuard: false gives OpenTakeoff's contained-seed
// behaviour). It never imports symbolsweep.js (that module imports this one).
import {
  fingerprintSymbol as engineFingerprint, matchSymbol as engineMatch, sweepSymbols as engineSweep,
} from "./symbolsweep.ts";

export {
  assertDistinctiveSymbolSeed, affineOptionsFromWire, AFFINE_WIRE_DEFAULT, buildNegative,
} from "./symbolsweep.ts";

/** A v2 fingerprint names its engine, so matchSymbol / sweepAcrossSheets in
 * symbolsweep.js route it back here without a further option. */
export function fingerprintSymbol(segs, seedRect, lum, opts) {
  const { engine: _e, ...rest } = opts || {};
  const fp = engineFingerprint(segs, seedRect, lum, rest);
  fp.engine = "v2";
  return fp;
}

export function matchSymbol(fp, segs, opts = {}) {
  const { engine: _e, ...rest } = opts;
  return engineMatch(fp, segs, { variantGuard: true, ...rest });
}

export function sweepSymbols(segs, seedRect, opts = {}) {
  const { engine: _e, ...rest } = opts;
  return engineSweep(segs, seedRect, { variantGuard: true, ...rest });
}
