// Retest G3: dropping the same plan set again made a second project with the same name and no hint. lib/sameSet.js
// finds the project that already holds every dropped plan file (name and size; a zip by its members, read from its own
// directory), and the blank canvas and the Projects page offer "You already have this set in <project>: open it / make
// a copy" before anything is made.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dropEntries, findSameSet, holdsAll, zipMembers } from "../frontend/src/lib/sameSet.js";

// a stored zip, built by hand: two members and a .txt, no compression
function makeZip(members) {
  const enc = new TextEncoder();
  const locals = [], centrals = [];
  let off = 0;
  for (const [name, size] of members) {
    const n = enc.encode(name), data = new Uint8Array(size);
    const lh = new Uint8Array(30 + n.length + size), lv = new DataView(lh.buffer);
    lv.setUint32(0, 0x04034b50, true); lv.setUint32(18, size, true); lv.setUint32(22, size, true); lv.setUint16(26, n.length, true);
    lh.set(n, 30); lh.set(data, 30 + n.length);
    const ch = new Uint8Array(46 + n.length), cv = new DataView(ch.buffer);
    cv.setUint32(0, 0x02014b50, true); cv.setUint32(20, size, true); cv.setUint32(24, size, true); cv.setUint16(28, n.length, true); cv.setUint32(42, off, true);
    ch.set(n, 46);
    locals.push(lh); centrals.push(ch); off += lh.length;
  }
  const cdSize = centrals.reduce((s, c) => s + c.length, 0);
  const end = new Uint8Array(22), ev = new DataView(end.buffer);
  ev.setUint32(0, 0x06054b50, true); ev.setUint16(8, members.length, true); ev.setUint16(10, members.length, true);
  ev.setUint32(12, cdSize, true); ev.setUint32(16, off, true);
  const all = new Uint8Array(off + cdSize + 22);
  let p = 0;
  for (const part of [...locals, ...centrals, end]) { all.set(part, p); p += part.length; }
  return all;
}
const blobFile = (name, bytes) => ({ name, size: bytes.length, slice: (a, b) => ({ arrayBuffer: async () => bytes.slice(a, b).buffer }) });
const plain = (name, size) => ({ name, size });

const zip = blobFile("Real.zip", makeZip([["set/A-101.pdf", 1200], ["set/A-102.pdf", 800], ["readme.txt", 10]]));
assert.deepEqual(await zipMembers(zip), [{ name: "a-101.pdf", size: 1200 }, { name: "a-102.pdf", size: 800 }]);
assert.equal(await zipMembers(blobFile("fake.zip", new TextEncoder().encode("not a zip at all, just words"))), null);

const projects = [
  { id: "p1", name: "Other job", source_files: [{ name: "B-201.pdf", bytes: 5000 }] },
  { id: "p2", name: "Real", source_files: [{ name: "A-101.pdf", bytes: 1200 }, { name: "A-102.pdf", bytes: 800 }] },
  { id: "p3", name: "Sample", is_demo: true, source_files: [{ name: "A-101.pdf", bytes: 1200 }] },
];
assert.equal((await findSameSet([zip], projects))?.id, "p2", "the zip's members are all in Real");
assert.equal((await findSameSet([plain("A-101.pdf", 1200)], projects))?.id, "p2", "a PDF by name and size");
assert.equal(await findSameSet([plain("A-101.pdf", 1201)], projects), null, "another size is another file");
assert.equal(await findSameSet([plain("A-101.pdf", 1200), plain("A-103.pdf", 10)], projects), null, "every file must be there");
assert.equal(await findSameSet([plain("C-1.pdf", 1)], [projects[2]]), null, "the sample is never offered");
// a de-collided stored name ("A-101-2.pdf") still matches; an image stored as a PDF matches by name
assert.ok(holdsAll({ source_files: [{ name: "A-101-2.pdf", bytes: 1200 }] }, await dropEntries([plain("A-101.pdf", 1200)])));
assert.ok(holdsAll({ source_files: [{ name: "site photo.pdf", bytes: 99999 }] }, await dropEntries([plain("Site Photo.jpg", 4000)])));
assert.ok(!holdsAll({ source_files: [{ name: "A-1010.pdf", bytes: 1200 }] }, await dropEntries([plain("A-101.pdf", 1200)])));

// both places a new project starts from dropped plans ask first, and a copy goes ahead
const start = readFileSync(new URL("../frontend/src/pages/ProjectStart.jsx", import.meta.url), "utf8");
assert.match(start, /if \(!copy\) \{\s*const project = await findSameSet\(/);
assert.match(start, /onCopy=\{\(\) => onUpload\(same\.files, \{ copy: true \}\)\}/);
assert.match(start, /onOpen=\{\(\) => nav\(projectPath\(same\.project\.id\)\)\}/);
const dash = readFileSync(new URL("../frontend/src/pages/Dashboard.jsx", import.meta.url), "utf8");
assert.match(dash, /const same = await findSameSet\(sorted\.plans, all\)[^;]*;\s*if \(same\) \{ setSameSet\(/);
assert.match(dash, /onCopy=\{\(\) => \{ stashPlanFiles\(sameSet\.plans\); setSameSet\(null\); nav\("\/projects\/new"\); \}\}/);
const offer = readFileSync(new URL("../frontend/src/components/SameSetOffer.jsx", import.meta.url), "utf8");
assert.match(offer, /tx\("You already have this set in \{\{project\}\}"/);
assert.match(offer, /tx\("Open it"\)/);
assert.match(offer, /tx\("Make a copy"\)/);
assert.match(offer, /e\.key === "Escape"/);
console.log("same set offer: ok");
