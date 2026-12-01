import assert from "node:assert/strict";
import { teamPill } from "../frontend/src/lib/teamStatus.js";

assert.deepEqual(teamPill("live", 0).live, true);
assert.equal(teamPill("live", 3).label, "", "a live link shows no suffix, even while edits are in flight");
assert.match(teamPill("teams_required", 2).label, /Teams is off.*2 edits waiting/);
assert.match(teamPill("seats_full", 1).label, /no seat.*1 edit waiting/);
assert.match(teamPill("seats_full", 1).title, /seat was removed/);
assert.match(teamPill("offline", 0).label, /connecting/);
assert.doesNotMatch(teamPill("offline", 0).label, /waiting/);
assert.match(teamPill("something_new").label, /something new/, "an unknown status is shown, not hidden");
assert.match(teamPill(undefined).label, /connecting/);
console.log("team status pill checks passed");

const ro = teamPill("teams_required", 2, { state: "read_only", deletes_at: "2026-12-20T00:00:00+00:00", text: "Teams was cancelled — read-only until 2026-12-20. Download what you need" });
assert.equal(ro.readOnly, true);
assert.equal(ro.label, " · read-only (2 edits kept here)");
assert.match(ro.title, /read-only until 2026-12-20/);
assert.equal(teamPill("live", 0, { state: "active", text: "1.0 of 25.0 GB used" }).live, true, "over or under quota never changes a live link");
console.log("team storage pill checks passed");

// Local e2e 2026-11-25: with the app in French, Settings showed "Stockage infonuagique : Teams was cancelled — read-only until
// 2026-12-25. Download what you need" (the backend's English sentence). The storage line and the pill's words follow the language.
{
  const { readFileSync } = await import("node:fs");
  const { default: i18n } = await import("../frontend/src/i18n/index.js");
  const { storageText } = await import("../frontend/src/lib/teamStatus.js");
  const fr = JSON.parse(readFileSync(new URL("../frontend/src/locales/fr.json", import.meta.url), "utf8"));
  assert.equal(storageText({ state: "read_only", deletes_at: "2026-12-20T00:00:00Z", text: "x" }),
    "Teams was cancelled — read-only until 2026-12-20. Download what you need");
  assert.equal(storageText({ state: "active", used_bytes: 1e9, quota_bytes: 25e9 }), "1.0 of 25.0 GB used");
  assert.equal(storageText(null), "");
  i18n.addResourceBundle("fr", "translation", fr, true, true);
  await i18n.changeLanguage("fr");
  const ro = storageText({ state: "read_only", deletes_at: "2026-12-20T00:00:00Z" });
  assert.ok(ro.includes("2026-12-20") && !/Teams was cancelled|Download what you need/.test(ro), ro);
  assert.ok(!/GB used/.test(storageText({ state: "active", used_bytes: 1e9, quota_bytes: 25e9 })));
  const p = teamPill("teams_required", 2);
  assert.ok(!/Teams is off|edits waiting/.test(p.label) && !/Teams is not active/.test(p.title), JSON.stringify(p));
  assert.ok(!/kept here/.test(teamPill("teams_required", 2, { state: "read_only", deletes_at: "2026-12-20" }).label));
  await i18n.changeLanguage("en");
  console.log("team status in French checks passed");
}
