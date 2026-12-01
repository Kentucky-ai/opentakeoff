// The page-size line a document shows before indexing (frontend/src/lib/pageSizes.js).
import assert from "node:assert/strict";
import { pageSizesLabel } from "../frontend/src/lib/pageSizes.js";

assert.equal(pageSizesLabel([{ w_in: 36, h_in: 24, pages: 4 }, { w_in: 8.5, h_in: 11, pages: 6 }]),
  "10 pages: 4 at 36 × 24 in, 6 at 8.5 × 11 in");
assert.equal(pageSizesLabel([{ w_in: 8.5, h_in: 11, pages: 1 }]), "1 page: 8.5 × 11 in");
assert.equal(pageSizesLabel(undefined), "");
assert.equal(pageSizesLabel([{ w_in: 0, h_in: 11, pages: 2 }]), "");
console.log("page sizes label: ok");
