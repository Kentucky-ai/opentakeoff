// The letterhead note names what would print blank; the article must follow the word ("an address", not "a address").
import assert from "node:assert/strict";
import { withArticle } from "../frontend/src/lib/vocabulary.js";

assert.equal(withArticle("address"), "an address");
assert.equal(withArticle("logo"), "a logo");
assert.equal(withArticle("phone"), "a phone");
assert.equal(["logo", "address", "phone"].map(withArticle).join(", "), "a logo, an address, a phone");
console.log("ok  withArticle\n1 passed");
