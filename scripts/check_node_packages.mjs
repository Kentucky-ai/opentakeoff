// Preflight for the Node suites and the backend's JavaScript engines: every package directory's declared dependencies
// must be installed. A fresh clone or `git worktree add` has none, and the suites then fail with a bare
// ERR_MODULE_NOT_FOUND (pdf-lib, pngjs, flatbush) that reads like a broken import (sweeps 02 and 03, 2026-11-20).
//   node scripts/check_node_packages.mjs [root]   -> exit 0, or exit 1 naming each `npm ci` to run
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const PACKAGE_DIRS = ["frontend", "mcp"];

/** [{dir, missing: [package names]}] for every package directory whose declared dependencies are not installed. */
export function missingPackages(root) {
  const out = [];
  for (const dir of PACKAGE_DIRS) {
    const manifest = join(root, dir, "package.json");
    if (!existsSync(manifest)) continue;
    const pkg = JSON.parse(readFileSync(manifest, "utf8"));
    const names = Object.keys({ ...(pkg.dependencies || {}), ...(pkg.devDependencies || {}) });
    const missing = names.filter((name) => !existsSync(join(root, dir, "node_modules", name, "package.json")));
    if (missing.length) out.push({ dir, missing });
  }
  return out;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = resolve(process.argv[2] || join(fileURLToPath(new URL(".", import.meta.url)), ".."));
  const gaps = missingPackages(root);
  for (const { dir, missing } of gaps) {
    console.error(`${dir}/: ${missing.length} declared package(s) not installed (${missing.slice(0, 5).join(", ")}` +
      `${missing.length > 5 ? ", …" : ""}): run  (cd ${dir} && npm ci)`);
  }
  if (gaps.length) process.exit(1);
  console.log(`node packages: ${PACKAGE_DIRS.join(", ")} installed`);
}
