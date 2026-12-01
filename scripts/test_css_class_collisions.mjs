// The Doors panel's stylesheet (components/doorsPanel.css) shares the ".ds-" prefix with the project Documents tab
// (pages/project/workspace.css). Vite bundles every stylesheet globally, so a class defined in both is one rule that
// overrides the other: doorsPanel.css's ".ds-bar { height: 3px }" squashed the Documents/Questions/Proposal/Purchasing
// tab bar (the first group heading sat on top of the tabs) and its ".ds-card" padded the sheet cards (sweep-13, sweep-04).
// Run: node scripts/test_css_class_collisions.mjs
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "frontend", "src");
const classesOf = (file) => new Set([...readFileSync(join(root, file), "utf8").replace(/\/\*[\s\S]*?\*\//g, "")
  .matchAll(/(?:^|[},\s])\.(ds-[a-z0-9_-]+)(?=[\s{,.:>[+~]|$)/gm)].map((m) => m[1]));
let failed = 0;
const doors = classesOf("components/doorsPanel.css"), workspace = classesOf("pages/project/workspace.css");
const shared = [...doors].filter((c) => workspace.has(c));
if (shared.length) { failed++; console.error(`  ✗ doorsPanel.css and workspace.css both style: ${shared.map((c) => "." + c).join(", ")}`); }
else console.log("  ✓ the Doors panel and the Documents tab share no .ds- class");
// the tab bar's own rule is the one in workspace.css: nothing sets its height
const css = readFileSync(join(root, "pages/project/workspace.css"), "utf8");
const bar = css.match(/^\.ds-bar\s*\{[^}]*\}/m)?.[0] || "";
if (/(^|[;{\s])height\s*:/.test(bar)) { failed++; console.error("  ✗ .ds-bar sets a height"); } else console.log("  ✓ the tab bar has no fixed height");
// the classes the project tabs share are each defined in ONE stylesheet anywhere in the app
const sheets = [];
(function walk(dir) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p); else if (name.endsWith(".css")) sheets.push(p);
  }
})(root);
for (const cls of ["ds-bar", "ds-views", "ds-tools", "ds-group"]) {
  const definers = sheets.filter((f) => new RegExp(`(^|[\\s,}])\\.${cls}\\s*[{,]`, "m").test(readFileSync(f, "utf8")));
  if (definers.length !== 1) { failed++; console.error(`  ✗ .${cls} is defined in ${definers.length} stylesheets: ${definers.join(", ")}`); }
  else console.log(`  ✓ .${cls} is defined once`);
}
if (failed) process.exit(1);
console.log("all passed");
