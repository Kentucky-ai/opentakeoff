// The Node-package preflight (scripts/check_node_packages.mjs): a checkout without a package directory's declared
// dependencies is named with the `npm ci` that fixes it, instead of a suite failing on ERR_MODULE_NOT_FOUND.
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { missingPackages } from "./check_node_packages.mjs";

const script = fileURLToPath(new URL("./check_node_packages.mjs", import.meta.url));
const root = mkdtempSync(join(tmpdir(), "otp-node-packages-"));
for (const [dir, deps] of [["frontend", { flatbush: "^4.0.0" }], ["mcp", { "pdf-lib": "1.17.1", pngjs: "^7.0.0" }]]) {
  mkdirSync(join(root, dir), { recursive: true });
  writeFileSync(join(root, dir, "package.json"), JSON.stringify({ name: dir, dependencies: deps }));
}
const install = (dir, name) => {
  mkdirSync(join(root, dir, "node_modules", name), { recursive: true });
  writeFileSync(join(root, dir, "node_modules", name, "package.json"), JSON.stringify({ name }));
};

// a fresh clone: nothing installed, both directories named with their fix
assert.deepEqual(missingPackages(root), [{ dir: "frontend", missing: ["flatbush"] }, { dir: "mcp", missing: ["pdf-lib", "pngjs"] }]);
let r = spawnSync(process.execPath, [script, root], { encoding: "utf8" });
assert.equal(r.status, 1);
assert.match(r.stderr, /frontend\/: 1 declared package\(s\) not installed \(flatbush\): run {2}\(cd frontend && npm ci\)/);
assert.match(r.stderr, /mcp\/: 2 declared package\(s\) not installed \(pdf-lib, pngjs\): run {2}\(cd mcp && npm ci\)/);

// one package still missing keeps its directory named
install("frontend", "flatbush"); install("mcp", "pdf-lib");
assert.deepEqual(missingPackages(root), [{ dir: "mcp", missing: ["pngjs"] }]);

// everything installed: exit 0
install("mcp", "pngjs");
r = spawnSync(process.execPath, [script, root], { encoding: "utf8" });
assert.equal(r.status, 0, r.stderr);
assert.match(r.stdout, /node packages: frontend, mcp installed/);

// this checkout itself
r = spawnSync(process.execPath, [script], { encoding: "utf8" });
console.log(r.status === 0 ? "this checkout: packages installed" : `this checkout: ${r.stderr.trim()}`);
console.log("check_node_packages: 4 checks passed");
