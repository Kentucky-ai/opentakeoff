// First run, signed in to Kentucky AI (founder test 2026-11-25). The browser journey is e2e/first-run-ux.mjs; this checks the
// rules and the wiring without a server:
//   - one company, one person (lib/sidebarIdentity.js): a default company name takes the account's company, one the person
//     set never does; the person row is the account's name and role while signed in, the local seat while signed out;
//   - the empty Projects page leads with New project and hands chosen or dropped plan files to that form (never a project
//     made from the files alone);
//   - the sidebar: its nav scrolls under a pinned footer, the footer renders the account card only while signed out, and
//     no route (Settings included) changes the open/collapsed state by itself.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { accountInside, companyToAdopt, isDefaultCompanyName, shownCompany, sidebarPerson } from "../frontend/src/lib/sidebarIdentity.js";

const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

// ── default company names
for (const n of ["", "  ", null, undefined, "Pat's Space", "Pat’s Space", "pat's space", "Olive's Workspace", "Pat's Company", "Name your company",
  "OpenTakeoff workspace", "My company", "Jean-Luc's Team", "Ana María's Organization"]) {
  assert.ok(isDefaultCompanyName(n), `default: ${JSON.stringify(n)}`);
}
for (const n of ["Acme Builders", "Harbor Tile & Stone", "Space Coast Flooring", "Pat's Flooring", "Spaces Inc", "Pat Space Co", "Joe's Drywall Company LLC"]) {
  assert.ok(!isDefaultCompanyName(n), `set on purpose: ${JSON.stringify(n)}`);
}

// ── adopting the account's company
const signedIn = { state: "signed_in", profile: { name: "Pat Example", email: "pat@example.test", company: "Acme Builders", role: "owner" } };
assert.equal(companyToAdopt("Pat's Space", signedIn), "Acme Builders");
assert.equal(companyToAdopt("", signedIn), "Acme Builders");
assert.equal(companyToAdopt("Harbor Tile & Stone", signedIn), "", "a name the person set is kept");
assert.equal(companyToAdopt("Acme Builders", signedIn), "", "already the account's company");
assert.equal(companyToAdopt(null, signedIn), "", "the setting has not answered yet");
assert.equal(companyToAdopt("Pat's Space", { ...signedIn, state: "offline" }), "", "only on a live sign-in");
assert.equal(companyToAdopt("Pat's Space", { state: "signed_out", profile: null }), "");
assert.equal(companyToAdopt("Pat's Space", { state: "signed_in", profile: { name: "Pat", company: "" } }), "", "no company on the account");

// ── the one person row
const local = { name: "Local estimator", role: "precon_manager" };
assert.deepEqual(sidebarPerson(local, { state: "signed_out", profile: null }),
  { name: "Local estimator", role: "precon_manager", kaRole: "", company: "", account: false, state: "" }, "signed out: the local seat");
const me = sidebarPerson(local, signedIn);
assert.equal(me.name, "Pat Example"); assert.equal(me.kaRole, "owner"); assert.equal(me.company, "Acme Builders"); assert.equal(me.account, true);
assert.equal(me.role, "precon_manager", "the app's own permissions are untouched (display only)");
assert.equal(sidebarPerson(local, { ...signedIn, state: "offline" }).name, "Pat Example", "offline keeps the last known account");
assert.equal(sidebarPerson({ name: "Dana Ruiz", role: "precon_manager" }, signedIn).name, "Dana Ruiz", "a seat named on purpose keeps its name");
assert.equal(sidebarPerson(local, { state: "signed_in", profile: { email: "pat@example.test" } }).name, "pat@example.test");
assert.ok(!accountInside({ state: "not_allowed", profile: null }));
// live e2e: renamed in Settings, the footer kept the sign-in's company. The saved name wins; a default name does not.
assert.equal(sidebarPerson(local, signedIn, "Harbor Tile & Stone").company, "Harbor Tile & Stone", "the saved company name wins");
assert.equal(sidebarPerson(local, signedIn, "Pat's Space").company, "Acme Builders", "a default workspace name does not");
assert.equal(sidebarPerson(local, signedIn, "").company, "Acme Builders");
assert.equal(shownCompany("Harbor Tile & Stone", signedIn), "Harbor Tile & Stone");

// ── the empty Projects page
const dash = src("pages/Dashboard.jsx");
const first = dash.slice(dash.indexOf("function FirstProject("), dash.indexOf("export default function Dashboard()"));
assert.match(first, /action=\{<Link to="\/projects\/(?:new|start)" className="ot-btn ot-btn-primary"[^>]*>[^]*?tx\("New project"\)/, "the primary action is New project");
assert.doesNotMatch(first, /Start without plans/, "New project covers a project without plans");
assert.doesNotMatch(first, /Import from OpenTakeoff|Choose plan files|secondary=/, "founder 2026-11-25: New project + is the only action on the empty page");
assert.match(first, /onDrop=\{[^}]*onFiles\(e\.dataTransfer\.files\)/, "a drop hands the files on");
const startWith = dash.slice(dash.indexOf("async function startWith("), dash.indexOf("const hasFiles"));
assert.match(startWith, /stashPlanFiles\((?:files|sorted\.plans)\)[^]*nav\("\/projects\/new"\)/, "files go to the New project form");
assert.doesNotMatch(startWith, /createProject|uploadSource|createProjectUpload/, "no project is made from the files alone");
const np = src("pages/NewProject.jsx");
assert.match(np, /const pending = takePlanFiles\(\)[^;]*;[\s\S]{0,200}?if \(pending\.length\) addFiles\(pending\);/, "New project puts them in its Plans box");
assert.match(np, /files\.length \? tx\("Create project and upload"\) : tx\("Create project"\)/, "New project makes a project with no plans");

// ── the sidebar
const shell = src("components/Shell.jsx");
assert.match(shell, /\{signedIn && !person\.account && <AccountChip rail=\{rail\} \/>\}/, "the account card shows only while signed out");
assert.match(shell, /initials\(person\.name\)/);
assert.match(shell, /companyToAdopt\(savedCompanyName, account\)/);
assert.match(shell, /sidebarPerson\(user, account, companyName\)/, "the sidebar person row names the saved company");
const chip = src("components/AccountChip.jsx");
assert.match(chip, /shownCompany\(savedCompany, a\)/, "the account chip names the saved company");
const autoRail = shell.match(/const autoRail = ([^;]+);/)[1];
assert.doesNotMatch(autoRail, /settings/, "Settings does not rail the sidebar");
// the collapse state changes only through the toggle and the canvas's own (restored) rail, never from a nav item
const setters = [...shell.matchAll(/setCollapsed\(/g)].length;
assert.equal(setters, 3, "setCollapsed: only the toggle, the canvas rail and its restore");
assert.doesNotMatch(shell.slice(shell.indexOf("function NavItem("), shell.indexOf("function NavGroup(")), /setCollapsed|setNarrowOpen/);
const ui = src("styles/ui.css");
const rule = (sel) => ui.match(new RegExp(sel.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\s*\\{([^}]*)\\}"))?.[1] || "";
assert.match(rule(".ot-sidebar"), /display: flex; flex-direction: column; min-height: 0/);
assert.match(rule(".ot-side-scroll"), /flex: 1 1 0; min-height: 0; overflow-y: auto/, "the nav scrolls");
assert.match(rule(".ot-side-foot"), /flex-shrink: 0/, "the person row is pinned");
// the collapsed rail's Expand toggle sits in the sidebar header, where Collapse was (public #771), not at the bottom
const head = shell.slice(shell.indexOf('<div className="ot-side-head">'), shell.indexOf('<div className="ot-side-scroll">'));
assert.match(head, /\{!phone && \(\s*<button[^>]*onClick=\{toggleRail\}[\s\S]{0,200}rail \? tx\("Expand sidebar"\) : tx\("Collapse sidebar"\)/,
  "one header toggle: Expand when railed, Collapse when open");
assert.match(head, /aria-expanded=\{!rail\}/);
assert.equal([...shell.matchAll(/onClick=\{toggleRail\}/g)].length, 1, "no second Expand button at the bottom of the rail");
assert.match(rule(".ot-sidebar.is-rail .ot-side-head"), /flex-direction: column; height: auto/, "the railed header stacks the mark and the toggle");
assert.match(rule(".ot-side-scroll > *"), /flex-shrink: 0/, "nav groups never squash into each other");
console.log("first-run UX: default company names adopted, set ones kept; one person row; New project from the empty state; the sidebar scrolls and keeps its state");
