// Kevin Murphy's own tile-engine tests (knmurphy/opentakeoff feat/tile-patterning @db6faf4,
// web/test/*.test.ts, Apache-2.0), transpiled to JS against the ported engine in
// frontend/src/lib/tile/. They prove the port is his engine, byte for byte in behavior: every
// test of every module this app carries runs here unchanged except the three Premium edits the
// files mark ("Premium:") — grout reads lib/buildup.js, shapeMetrics is this app's own, and the
// "CT-1 seed carries a tile_setup" test is dropped because the engine here is opt-in.
//
// CI runs `node scripts/test_*.mjs`; node:test sets a non-zero exit code on any failure.
import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), "tile_kevin");
for (const f of readdirSync(dir).filter((x) => x.endsWith(".test.mjs")).sort()) await import(path.join(dir, f));
