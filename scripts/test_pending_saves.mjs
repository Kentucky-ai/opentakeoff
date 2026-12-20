// Live test #49: the proposal's fields saved only on blur, so the last field typed and not tabbed out of was lost when
// the panel closed. They now save as you type (debounced), at once on blur, and every waiting save goes out when the
// panel closes or the page goes away (lib/pendingSaves.js, pages/project/BidTab.jsx).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pendingSaves } from "../frontend/src/lib/pendingSaves.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

// a hand clock: timers run only when the test says so
function clock() {
  let now = 0, id = 0;
  const timers = new Map();
  return {
    setTimer: (fn, ms) => { timers.set(++id, { fn, at: now + ms }); return id; },
    clearTimer: (i) => timers.delete(i),
    advance(ms) { now += ms; for (const [i, tm] of [...timers]) if (tm.at <= now) { timers.delete(i); tm.fn(); } },
    get waiting() { return timers.size; },
  };
}

t("typing saves once, the latest text, after the pause", () => {
  const c = clock(), saved = [];
  const s = pendingSaves({ delay: 700, ...c });
  for (const v of ["E", "Ex", "Example GC"]) { s.schedule("gc", () => saved.push(v)); c.advance(300); }
  assert.deepEqual(saved, []);
  c.advance(700);
  assert.deepEqual(saved, ["Example GC"]);
  assert.equal(s.size, 0);
});

t("blur saves now, and only once", () => {
  const c = clock(), saved = [];
  const s = pendingSaves({ delay: 700, ...c });
  s.schedule("warranty_override", () => saved.push("One year"));
  s.flush("warranty_override");
  c.advance(5000);
  assert.deepEqual(saved, ["One year"]);
  assert.equal(s.flush("warranty_override"), undefined, "nothing waiting: blur without typing saves nothing");
});

t("the panel closing saves the field still being typed in (no blur)", () => {
  const c = clock(), saved = [];
  const s = pendingSaves({ delay: 700, ...c });
  s.schedule("inclusions", () => saved.push(["inclusions", "Base and transitions"]));
  s.schedule("architect", () => saved.push(["architect", "Sample Architects"]));
  s.flushAll();
  assert.deepEqual(saved.sort(), [["architect", "Sample Architects"], ["inclusions", "Base and transitions"]]);
  assert.equal(c.waiting, 0);
  c.advance(5000);
  assert.equal(saved.length, 2, "never saved twice");
});

t("a failing save does not stop the others", () => {
  const c = clock(), saved = [];
  const s = pendingSaves({ delay: 700, ...c });
  s.schedule("a", () => { throw new Error("offline"); });
  s.schedule("b", () => saved.push("b"));
  s.flushAll();
  assert.deepEqual(saved, ["b"]);
});

t("BidTab saves as you type and flushes on close and pagehide", () => {
  const bid = src("pages/project/BidTab.jsx");
  assert.match(bid, /pendingSaves\(\)/);
  assert.match(bid, /addEventListener\("pagehide", away\)/);
  assert.match(bid, /return \(\) => \{ window\.removeEventListener\("pagehide", away\); s\.flushAll\(\); \}/);
  assert.match(bid, /onChange: \(e\) => \{ const v = e\.target\.value; saves\.current\.schedule\(key/);
  assert.doesNotMatch(bid, /onBlur=\{info\(|onBlur=\{listSave\(/, "no field saves only on blur");
  for (const f of ['{...info(key)}', '{...listSave("inclusions")}', '{...listSave("exclusions")}', '{...info("warranty_override")}', '{...typed("addenda"'])
    assert.ok(bid.includes(f), f);
  // its own save must not restart the field under the cursor
  assert.match(src("pages/project/DraftField.jsx"), /if \(!focused\) shown\.current = legacyKey;/);
});

console.log(`\n${pass} pending-save tests passed`);
