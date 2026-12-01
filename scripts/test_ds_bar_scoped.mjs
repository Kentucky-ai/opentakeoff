// .ds-bar is the project tabs' view bar (Proposal, Decisions, Documents, Purchasing). The Doors panel once defined its own
// unscoped `.ds-bar { height: 3px }`, which collapsed the tab bars so the page's first line overlapped the tabs (sweep-10).
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = new URL("../frontend/src", import.meta.url).pathname;
const offenders = [];
const walk = (dir) => {
  for (const name of fs.readdirSync(dir)) {
    const file = path.join(dir, name);
    if (fs.statSync(file).isDirectory()) walk(file);
    else if (file.endsWith(".css")) {
      fs.readFileSync(file, "utf8").split("\n").forEach((line, i) => {
        if (/^\s*\.ds-bar\b[^{]*\{[^}]*\bheight\s*:/.test(line)) offenders.push(`${path.relative(root, file)}:${i + 1}: ${line.trim()}`);
      });
    }
  }
};
walk(root);
assert.deepEqual(offenders, [], "an unscoped .ds-bar rule sets a height:\n" + offenders.join("\n"));
console.log("ok: no unscoped .ds-bar height");
