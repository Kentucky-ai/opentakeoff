// Stage the published npm package in dist/: the new server only (index.js, app/, README), with a manifest that lists
// only its own runtime dependencies. mcp/package.json also carries the backend's engine dependencies (pdf readers,
// caches) that the Docker image installs for mcp/scripts/*; an `npx opentakeoff-mcp` install must not download them.
//   npm run build && npm publish dist          (the MCP Registry entry is server.json)
//   node scripts/build-package.mjs --out <dir> --with-deps
//       the copy the desktop app ships in its bundle (its auto-update carries the server): dependencies installed,
//       so `node <dir>/index.js` runs with no network; the shell sets OTP_MCP_BUNDLE_DIR=<dir> for Settings.
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync, chmodSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const argv = process.argv.slice(2);
const outAt = argv.indexOf("--out");
const out = outAt >= 0 ? resolve(argv[outAt + 1]) : resolve(here, "dist");
const withDeps = argv.includes("--with-deps");
const pkg = JSON.parse(readFileSync(resolve(here, "package.json"), "utf8"));
export const RUNTIME_DEPS = ["@modelcontextprotocol/sdk", "pdf-lib"];

const server = JSON.parse(readFileSync(resolve(here, "server.json"), "utf8"));
if (server.version !== pkg.version || server.packages.some((p) => p.version !== pkg.version)) {
  console.error(`server.json version (${server.version}) must equal package.json (${pkg.version})`);
  process.exit(1);
}
if (server.name !== pkg.mcpName) { console.error("server.json name must equal package.json mcpName"); process.exit(1); }

rmSync(out, { recursive: true, force: true });
mkdirSync(out, { recursive: true });
cpSync(resolve(here, "index.js"), resolve(out, "index.js"));
cpSync(resolve(here, "app"), resolve(out, "app"), { recursive: true });
cpSync(resolve(here, "README.md"), resolve(out, "README.md"));
cpSync(resolve(here, "MIGRATION.md"), resolve(out, "MIGRATION.md"));   // 0.9 -> 1.0 tool names
if (process.platform !== "win32") chmodSync(resolve(out, "index.js"), 0o755);
const deps = Object.fromEntries(RUNTIME_DEPS.map((d) => {
  if (!pkg.dependencies[d]) throw new Error(`${d} is not a dependency of mcp/package.json`);
  return [d, pkg.dependencies[d]];
}));
const { scripts, dependencies, ...rest } = pkg;
writeFileSync(resolve(out, "package.json"), JSON.stringify({ ...rest, dependencies: deps,
  scripts: { prepublishOnly: "node -e \"process.exit(0)\"" } }, null, 2) + "\n");
if (withDeps) {
  const r = spawnSync("npm", ["install", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], { cwd: out, stdio: "inherit",
    shell: process.platform === "win32" });
  if (r.status !== 0) { console.error("npm install in the bundle failed"); process.exit(r.status ?? 1); }
}
console.log(`staged ${pkg.name}@${pkg.version} in ${out} (dependencies: ${RUNTIME_DEPS.join(", ")}${withDeps ? ", installed" : ""})`);
