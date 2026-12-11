// The package's version is recorded in four places (package.json, server.json twice, the lockfile's root) and in
// CHANGELOG.md. A sync on 2026-12-08 rolled all of them back from 1.0.2 to 1.0.0 together, so they still agreed with
// each other while publish-mcp.yml would refuse the next tag ("older than npm's 1.0.2"). The release tags are the one
// record a file sync cannot roll back: the version must not be older than the newest mcp-v* tag, and that release
// must have its CHANGELOG section. Those two checks need the tags (a local clone has them; CI fetches them for the
// mcp job) and are skipped, saying why, when there are none.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";

const here = (p) => new URL(`../../${p}`, import.meta.url);
const json = (p) => JSON.parse(readFileSync(here(p), "utf8"));

const pkg = json("package.json");
const server = json("server.json");
const lock = json("package-lock.json");
const changelog = readFileSync(here("CHANGELOG.md"), "utf8");

const SEMVER = /^(\d+)\.(\d+)\.(\d+)$/;
const parts = (v) => {
  const m = SEMVER.exec(v);
  assert.ok(m, `${v} is not a plain X.Y.Z version`);
  return m.slice(1).map(Number);
};
const compare = (a, b) => {
  const [x, y] = [parts(a), parts(b)];
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] - y[i];
  return 0;
};

function releaseTags() {
  try {
    const out = execFileSync("git", ["tag", "--list", "mcp-v*"], { cwd: new URL("../../", import.meta.url), encoding: "utf8" });
    return out.split("\n").map((t) => t.trim().replace(/^mcp-v/, "")).filter((v) => SEMVER.test(v));
  } catch {
    return [];
  }
}
const tags = releaseTags();
const newest = tags.sort(compare).at(-1);
const noTags = tags.length ? false : "no mcp-v* tags in this checkout (a shallow clone without tags)";

test("package.json, server.json and the lockfile carry one version", () => {
  assert.equal(server.version, pkg.version, "server.json version");
  assert.equal(server.packages?.[0]?.version, pkg.version, "server.json packages[0].version");
  assert.equal(lock.version, pkg.version, "package-lock.json version");
  assert.equal(lock.packages?.[""]?.version, pkg.version, 'package-lock.json packages[""].version');
});

test("the version is not older than the newest released tag", { skip: noTags }, () => {
  assert.ok(compare(pkg.version, newest) >= 0,
    `package.json is ${pkg.version} but mcp-v${newest} is already released: publish-mcp.yml refuses a tag older than npm's`);
});

test("the newest released version has its CHANGELOG section", { skip: noTags }, () => {
  const heading = new RegExp(`^## ${newest.replaceAll(".", "\\.")}(\\s|$)`, "m");
  assert.match(changelog, heading, `CHANGELOG.md has no "## ${newest}" section for the released mcp-v${newest}`);
});

test("the version comparison orders releases numerically", () => {
  assert.ok(compare("1.0.2", "1.0.0") > 0);
  assert.ok(compare("0.9.116", "0.9.99") > 0);
  assert.ok(compare("1.0.0", "0.9.116") > 0);
  assert.equal(compare("1.0.2", "1.0.2"), 0);
});
