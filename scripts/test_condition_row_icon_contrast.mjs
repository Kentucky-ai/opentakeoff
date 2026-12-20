// The condition rows' hide / pin / delete icons were drawn in --ink-faint, the hairline colour: about 1.5:1 on the rail
// (live test 2026-12-15). They take --text-faint, the faint TEXT token, which reads at 3:1 or better against the rail in
// every look; hover and keyboard focus raise them to full ink, and a pressed (hidden / pinned) icon stays cobalt.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (p) => readFileSync(new URL(`../frontend/src/styles/${p}`, import.meta.url), "utf8");
const canvas = read("canvas.css"), tokens = read("tokens.css"), premium = read("premiumWorkspace.css");

const rule = /\.cv-cond-col \.cv-cond-row \.cv-row-icon \{ display: inline-flex !important; width: 14px; height: 20px; color: var\(--([a-z-]+)\); \}/;
const m = canvas.match(rule);
assert.ok(m, "the rail's row icon rule");
assert.equal(m[1], "text-faint", "the faint text token, not the hairline one");
const hover = canvas.indexOf(".cv-cond-col .cv-cond-row .cv-row-icon:is(:hover, :focus-visible) { color: var(--ink); }");
const pressed = canvas.indexOf('.cv-cond-col .cv-cond-row .cv-row-icon:is([aria-pressed="true"], [data-on]) { color: var(--cobalt); }');
assert.ok(hover > 0 && pressed > hover, "hover / focus raise it; a pressed icon stays cobalt (same specificity, later wins)");

// WCAG contrast of each look's --text-faint against the backgrounds the rail sits on
const hex = (h) => { h = h.replace("#", ""); return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)); };
const lum = (rgb) => { const [r, g, b] = rgb.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const ratio = (a, b) => { const [x, y] = [lum(hex(a)), lum(hex(b))].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const token = (css, name) => css.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1];
const looks = {
  light: premium.match(/\[data-workspace-look=light\][^{]*\{([^}]*)\}/)[1],
  graphite: premium.match(/\[data-workspace-look=graphite\][^{]*\{([^}]*)\}/)[1],
};
for (const [look, css] of Object.entries(looks)) {
  const fg = token(css, "text-faint");
  for (const bg of ["paper-bright", "paper-cream", "paper-shadow"].map((n) => token(css, n))) {
    const r = ratio(fg, bg);
    assert.ok(r >= 3, `${look}: --text-faint ${fg} on ${bg} is ${r.toFixed(2)}:1`);
  }
  // the old colour was below 3:1, which is what the testers saw
  assert.ok(ratio(token(css, "ink-faint"), token(css, "paper-bright")) < 3, `${look}: --ink-faint is hairline-only`);
}
assert.ok(ratio(token(tokens, "text-faint"), "#ffffff") >= 3, "the classic look's --text-faint on white");
console.log("condition row icons: --text-faint, 3:1 or better in every look");
