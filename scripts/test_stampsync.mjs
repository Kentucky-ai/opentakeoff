import assert from "node:assert/strict";
import { createStampLibraryWriter } from "../frontend/src/lib/stampSync.js";

let release;
let unreadSaves = 0;
const unread = createStampLibraryWriter({ save: async () => { unreadSaves++; } });
await assert.rejects(unread.write({ stamps: [] }), /Reload/);
assert.equal(unreadSaves, 0); // a failed initial read cannot become a blind replacement
const gate = new Promise((resolve) => { release = resolve; });
const calls = [], saved = [];
const writer = createStampLibraryWriter({
  save: async (lib) => { calls.push(lib); if (calls.length === 1) await gate; return { ...lib, rev: lib.rev + 1 }; },
  onSaved: (source, result) => saved.push([source, result]),
});
writer.hydrate({ rev: 2 });
const first = { stamps: [{ id: "a" }], rev: 2 };
const second = { stamps: [{ id: "a" }, { id: "b" }], rev: 2 };
const one = writer.write(first), two = writer.write(second);
await Promise.resolve();
assert.equal(calls.length, 1);
assert.equal(calls[0].rev, 2);
release();
await Promise.all([one, two]);
assert.deepEqual(calls.map((c) => c.rev), [2, 3]);
assert.equal(saved.at(-1)[1].rev, 4);
assert.deepEqual(calls[1].stamps, second.stamps);
assert.equal(saved[0][0], first); // preserve identity for the optimistic-state check

let attempts = 0;
const conflict = new Error("Another editor changed the library");
const blocked = createStampLibraryWriter({ save: async (lib) => {
  attempts += 1;
  if (attempts === 1) throw conflict;
  return { ...lib, rev: lib.rev + 1 };
} });
blocked.hydrate({ rev: 1 });
await assert.rejects(blocked.write(first), (e) => e === conflict);
await assert.rejects(blocked.write(second), (e) => e === conflict);
assert.equal(attempts, 1); // no blind retry, and no subsequent snapshot overwrites the other editor
blocked.hydrate({ rev: 8 });
assert.equal((await blocked.write(second)).rev, 9);

let staleFinish;
const hydration = new Promise((resolve) => { staleFinish = resolve; });
let adopted = 0;
const changing = createStampLibraryWriter({ save: async () => { await hydration; return { rev: 2 }; }, onSaved: () => adopted++ });
changing.hydrate({ rev: 1 });
const pending = changing.write(first);
await Promise.resolve();
changing.hydrate({ rev: 3 });
staleFinish();
await pending;
assert.equal(adopted, 0); // a response from before a fresh read cannot rewind local revision state
console.log("stamp save queue: sequential revisions, snapshots, conflict blocking and fresh-read recovery passed");
