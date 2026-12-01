#!/usr/bin/env node
// check_doc_links.mjs — fail CI on a broken documentation reference.
// Ported from OpenTakeoff (Kentucky-ai/opentakeoff #197), trimmed to what
// this repo needs: offline, deterministic, zero dependencies. No closed-issue
// tier — this repo's docs rarely link issues and the repo is private.
//
// Scope: the LIVING docs — README.md, CLAUDE.md, docs/*.md, mcp/README.md —
// minus dated records (CLOSEOUT_*, BASELINE_*, AUDIT_*): those are
// point-in-time history, and a file legitimately deleted later shouldn't
// demand edits to the record of a day that already happened. Everything in
// scope must have every relative path resolve and every #anchor match a
// heading slug (GitHub's rules) in the target file.

import { readFileSync, readdirSync, existsSync } from "node:fs";
import { join, dirname, resolve, relative } from "node:path";

const root = resolve(dirname(new URL(import.meta.url).pathname), "..");
const DATED = /^(CLOSEOUT|BASELINE|AUDIT)_/;

const files = [
  "README.md",
  "CLAUDE.md",
  ...readdirSync(join(root, "docs"))
    .filter((f) => f.endsWith(".md") && !DATED.test(f))
    .map((f) => join("docs", f)),
  "mcp/README.md",
].filter((f) => existsSync(join(root, f)));

// GitHub's slug rules: lowercase, drop everything that isn't a letter, number,
// space, hyphen, or underscore (so `.` `&` and the em-dash vanish), then
// spaces → `-`. Duplicate headings get -1, -2, …
function slugify(heading) {
  const text = heading
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[`*]/g, "")
    .trim();
  return text.toLowerCase().replace(/[^\p{L}\p{N} _-]/gu, "").replace(/ /g, "-");
}

// Fence-aware on both sides: a fenced example of a broken link must not fail
// the build; a fenced `# comment` is not an anchor target.
function scan(relPath) {
  const lines = readFileSync(join(root, relPath), "utf8").split("\n");
  const anchors = new Set();
  const links = [];
  const counts = new Map();
  let fenced = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^\s*(```|~~~)/.test(line)) { fenced = !fenced; continue; }
    if (fenced) continue;
    const h = line.match(/^#{1,6}\s+(.*)$/);
    if (h) {
      const base = slugify(h[1]);
      const n = counts.get(base) ?? 0;
      counts.set(base, n + 1);
      anchors.add(n === 0 ? base : `${base}-${n}`);
    }
    for (const a of line.matchAll(/<a\s[^>]*(?:name|id)="([^"]+)"/g)) anchors.add(a[1]);
    for (const m of line.matchAll(/\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+"[^"]*")?\s*\)/g)) {
      links.push({ line: i + 1, target: m[1].replace(/^<|>$/g, "") });
    }
    const d = line.match(/^\s*\[[^\]^]+\]:\s*(\S+)/);
    if (d) links.push({ line: i + 1, target: d[1] });
  }
  return { anchors, links };
}

const scanned = new Map(files.map((f) => [f, scan(f)]));
const failures = [];

for (const [file, { links }] of scanned) {
  for (const { line, target } of links) {
    if (/^(https?:|mailto:|data:)/i.test(target)) continue;
    const [rawPath, fragment] = target.split("#");
    const path = decodeURIComponent(rawPath);
    let targetFile = file;
    if (path) {
      const abs = resolve(join(root, dirname(file)), path);
      targetFile = relative(root, abs);
      if (!existsSync(abs)) {
        failures.push(`${file}:${line}: broken path "${target}" — ${targetFile} does not exist`);
        continue;
      }
    }
    if (fragment !== undefined) {
      if (!targetFile.endsWith(".md")) continue;
      if (!scanned.has(targetFile)) scanned.set(targetFile, scan(targetFile));
      if (!scanned.get(targetFile).anchors.has(fragment.toLowerCase())) {
        failures.push(`${file}:${line}: dead anchor "${target}" — no heading in ${targetFile} slugs to #${fragment.toLowerCase()}`);
      }
    }
  }
}

if (failures.length) {
  for (const f of failures) console.error(`::error::${f}`);
  console.error(`\n${failures.length} broken doc link(s) across ${files.length} files.`);
  process.exit(1);
}
console.log(`doc links OK — ${files.length} files, every relative path and anchor resolves.`);
