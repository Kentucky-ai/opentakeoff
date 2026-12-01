// Identity colour per teammate (owner, 2026-11-01: "assign colors to what they upload or whatever").
// The server ASSIGNS each project member a colour from this curated palette and stores it on the member record
// (backend/collab/identity_colors.py; this file mirrors it exactly — scripts/test_identity_color.mjs pins parity).
// The same colour is used for the avatar, cursor, roster, follow frame, uploads, activity, comments and the author
// lens. It is never a condition/trade colour, and on the canvas it is only ever an outline, never a fill.
// Colour is never the only channel: a name or initials always rides with it.

export const PALETTE = ["#3b6ab0", "#c2477e", "#2e7d32", "#826035", "#765ed4", "#cb422a",
  "#26736f", "#ba269d", "#7f751a", "#a74e44", "#8a5a9e", "#0f6f8f"];
export const AGENT_COLOR = "#626b7c";
export const UNATTRIBUTED_COLOR = "#6b6f78";
const DARK_CANVAS = "#14171c";

const channel = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
export function luminance(hex) {
  const [r, g, b] = rgb(hex).map(channel);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
function lab(hex) {
  const [r, g, b] = rgb(hex).map(channel);
  const x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, y = 0.2126 * r + 0.7152 * g + 0.0722 * b,
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
  const f = (t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  return [116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))];
}
export function distance(a, b) {
  const p = lab(a), q = lab(b);
  return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
}
export const readable = (hex) => contrast(hex, "#ffffff") >= 4.6 && contrast(hex, DARK_CANVAS) >= 3.1;

// Python's colorsys.hls_to_rgb, step for step.
function hlsToRgb(h, l, s) {
  if (s === 0) return [l, l, l];
  const m2 = l <= 0.5 ? l * (1 + s) : l + s - l * s, m1 = 2 * l - m2;
  const v = (hue) => {
    hue = ((hue % 1) + 1) % 1;
    if (hue < 1 / 6) return m1 + (m2 - m1) * hue * 6;
    if (hue < 0.5) return m2;
    if (hue < 2 / 3) return m1 + (m2 - m1) * (2 / 3 - hue) * 6;
    return m1;
  };
  return [v(h + 1 / 3), v(h), v(h - 1 / 3)];
}
const hex = (parts) => "#" + parts.map((v) => Math.floor(v * 255 + 0.5).toString(16).padStart(2, "0")).join("");

export function generated(index) {
  const hue = ((index * 137.508) % 360) / 360;
  for (let step = 62; step > 27; step--)
    for (const s of [0.5, 0.62]) {
      const color = hex(hlsToRgb(hue, step / 100, s));
      if (readable(color)) return color;
    }
  return null;
}

/** The first curated colour not in use, else the first generated one clear of every colour in use. */
export function assignColor(used = []) {
  const taken = new Set(used.filter(Boolean).map((c) => c.toLowerCase()));
  for (const color of PALETTE) if (!taken.has(color)) return color;
  for (const spread of [8, 0])
    for (let i = 0; i < 720; i++) {
      const color = generated(i);
      if (color && !taken.has(color) && [...taken].every((other) => distance(color, other) >= spread)) return color;
    }
  throw new Error("no identity colour left");
}

/** For someone with no member record (files mode, a company admin looking in): stable, same palette. */
export function fallbackColor(id = "") {
  let value = 0;
  for (const char of String(id)) value = (value * 31 + char.codePointAt(0)) >>> 0;
  return PALETTE[value % PALETTE.length];
}

/** The colour to show for a person: the one the server stamped/stored, else the stable fallback. */
export function colorOf(person, members) {
  if (!person) return UNATTRIBUTED_COLOR;
  if (person.actor_kind === "agent" || person.kind === "agent") return AGENT_COLOR;
  const stored = person.color || members?.get?.(person.user_id || person.id)?.color;
  return /^#[0-9a-f]{6}$/i.test(stored || "") ? stored : fallbackColor(person.user_id || person.id || person.name || "");
}

/** A person's colour from their id alone (catch-up rows, canvas tints, the inspector's "Measured by"): the colour the
 * project assigned them (`members`, hooks/useTeamColors.js), else the same stable fallback their avatar would use —
 * one source, so a dot, a tint and an avatar never disagree (three-user run 2026-11-01). */
export function memberColor(userId, members) {
  return userId ? colorOf({ user_id: String(userId) }, members) : UNATTRIBUTED_COLOR;
}

export function initials(name = "") {
  return String(name).trim().split(/\s+/).filter(Boolean).map((part) => part[0]).slice(0, 2).join("").toUpperCase() || "?";
}
