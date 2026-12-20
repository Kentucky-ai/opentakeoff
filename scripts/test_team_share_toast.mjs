// "Share with team" tells teammates where Join is: the Settings tab that shows the Teams section (app e2e 2026-11-25: the
// toast said "Settings › AI & data", and that tab has no Teams section; Join is on "Account & AI").
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const settings = readFileSync(new URL("../frontend/src/pages/Settings.jsx", import.meta.url), "utf8");
const button = readFileSync(new URL("../frontend/src/components/TeamShareButton.jsx", import.meta.url), "utf8");
const tabs = Object.fromEntries([...settings.matchAll(/\["([a-z-]+)", (?:tx\()?"([^"]+)"\)?, "[a-z]+"\]/g)].map((m) => [m[1], m[2]]));
const line = settings.split("\n").find((l) => l.includes("<TeamsSection />"));
const tab = line.match(/tab === "([a-z-]+)" \? <[A-Za-z]+ [^>]*teams=\{<TeamsSection \/>\}/)?.[1];
assert.ok(tab && tabs[tab], `the tab that renders <TeamsSection /> (${tab}) has a label`);
const said = button.match(/export const SHARED = "([^"]+)"/)?.[1];
assert.ok(said, "the share toast's text is SHARED");
assert.ok(said.includes(`Settings › ${tabs[tab]}`), `the toast names "${tabs[tab]}": ${said}`);
for (const [id, label] of Object.entries(tabs)) if (id !== tab) assert.ok(!said.includes(`› ${label}`), `not "${label}"`);
console.log("ok the share toast names the tab with Join:", tabs[tab]);
