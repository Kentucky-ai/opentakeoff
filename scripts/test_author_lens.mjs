import assert from "node:assert/strict";
import { lensDims, lensPeople } from "../frontend/src/lib/authorLens.js";

const shapes = [{ id: "a" }, { id: "b" }, { id: "c" }, { id: "d" }, { id: "old" }];
const authors = new Map([["a", "dana"], ["b", "dana"], ["c", "sam"], ["d", "agent"]]);
const people = [{ id: "dana", name: "Dana Estimator", kind: "user", color: "#3b6ab0" }, { id: "sam", name: "Sam Lee", kind: "user", color: "#c2477e" },
  { id: "agent", name: "AI drafts", kind: "agent" }, { id: "ghost", name: "Nobody", kind: "user" }];

const list = lensPeople(shapes, authors, people);
assert.deepEqual(list.map((p) => [p.id, p.count]), [["dana", 2], ["agent", 1], ["sam", 1], ["imported", 1]], "most work first; unattributed last; nobody with none");
assert.equal(list.at(-1).name, "Earlier work", "old data keeps working, honestly labelled");
assert.equal(list[0].color, "#3b6ab0");
assert.deepEqual(lensPeople([{ id: "x" }], new Map([["x", "lee"]]), []), [{ id: "lee", name: "Teammate", kind: "user", count: 1 }]);
assert.deepEqual(lensPeople([], authors, people), []);

assert.equal(lensDims(null, authors, "a"), false, "lens off: nothing dimmed");
assert.equal(lensDims({ who: null }, authors, "c"), false, "outline everyone: nothing dimmed");
assert.equal(lensDims({ who: "dana" }, authors, "a"), false);
assert.equal(lensDims({ who: "dana" }, authors, "c"), true, "someone else's work dims");
assert.equal(lensDims({ who: "imported" }, authors, "old"), false);
assert.equal(lensDims({ who: "agent" }, authors, "old"), true);
console.log("Author lens: per-author counts, unattributed bucket, filter dimming passed");
