// UX sweep 20: words a first-time contractor should not meet. Screens must not mention removed things (a pasted API
// key, a company's own key, an operator who runs "the server") and must use one spelling of "Color".
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";

const root = path.join(path.dirname(new URL(import.meta.url).pathname), "..", "frontend", "src");
const files = [];
(function walk(d) { for (const e of fs.readdirSync(d, { withFileTypes: true })) { const p = path.join(d, e.name); e.isDirectory() ? walk(p) : /\.jsx$/.test(e.name) && files.push(p); } })(root);
const banned = [/can.t send email: download/, /unavailable on this server/, /whoever runs (the|your) server/, /This server can.t sign in/, /No maps key on the server/, /couldn.t reach the server/,/no API key to paste/i, /company's own key/i, /server's operator/i, /its operator adds/i, />\s*Colour\s*</, /`Colour /];
const bad = [];
for (const f of files) {
  const lines = fs.readFileSync(f, "utf8").split("\n");
  lines.forEach((l, i) => { if (/^\s*(\/\/|\*|\{\/\*)/.test(l)) return; for (const re of banned) if (re.test(l)) bad.push(`${path.relative(root, f)}:${i + 1} ${re}`); });
}
assert.deepEqual(bad, [], "screens mention removed things or inconsistent wording:\n" + bad.join("\n"));
console.log("ux copy ok");

// layout guards from the same sweep: phone-width rules that keep controls on screen
const canvasCss = fs.readFileSync(path.join(root, "styles", "canvas.css"), "utf8");
assert.match(canvasCss, /\.cv-dock \{ max-width: calc\(100% - 16px\); overflow-x: auto/, "the canvas dock must fit a phone");
assert.match(canvasCss, /\[data-next-step\]\) \.ot-toaster/, "toasts must rise above the next-step card");
assert.match(fs.readFileSync(path.join(root, "styles", "set.css"), "utf8"), /\.team-table \{ min-width: 0 !important/, "setup Team list stacks on a phone");
console.log("ux layout ok");
assert.match(fs.readFileSync(path.join(root, "components", "Shell.jsx"), "utf8"), /clearToast\("tour-offer"\)/, "starting the tour clears its own offer toast");
assert.match(fs.readFileSync(path.join(root, "components", "Shell.jsx"), "utf8"), /`\$\{routeLabel\} · \$\{base\}`/, "the browser tab names the page");
