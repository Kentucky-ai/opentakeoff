// OpenTakeoff brand marks — the same "OT-01" identity as kentucky-ai.com: the orange
// scanline OT mark (a plan-view silhouette cut by horizontal scan rows), the Inter Tight
// wordmark, and Space Mono designation tags. Colours come from tokens (--mark follows the
// theme: safety orange on dark, a deeper orange on paper) except the favicon tile, which
// keeps fixed colours so it reads the same on any chrome.
import { useId } from "react";

const WORD_FONT = 'var(--f-body)';

// The mark's six facets, in its own 1300x600 drawing space (shared with public/favicon.svg).
const FACETS = [
  "M338 112 540 28V130L338 192Z", "M540 28 748 110V192L540 130Z",
  "M108 345 528 185V540H330V355L108 398Z", "M552 185 978 340V392L758 350V540H552Z",
  "M38 455 292 420V545H38Z", "M790 418 1165 470V545H790Z",
];

export function OpenTakeoffWordmark({ size = 96, color = "var(--ink)" }) {
  return (
    <span
      aria-label="OpenTakeoff"
      style={{
        fontFamily: WORD_FONT, fontWeight: 600, fontSize: size * 0.82, lineHeight: 1,
        letterSpacing: "-0.01em", color, display: "inline-block", whiteSpace: "nowrap",
      }}
    >
      OpenTakeoff
    </span>
  );
}

// `size` is the mark's height; it is ~2.16x as wide. `tile` sets it on the square favicon
// tile instead (collapsed rail, app icons).
export function OpenTakeoffMark({ size = 28, tile = false, style, title }) {
  const id = useId().replace(/:/g, "");
  const a11y = { role: title ? "img" : undefined, "aria-label": title, "aria-hidden": title ? undefined : "true" };
  const scan = (
    <>
      <pattern id={`ot-scan-${id}`} width="10" height="10" patternUnits="userSpaceOnUse"><rect width="10" height="6.4" fill="#fff" /></pattern>
      <mask id={`ot-mask-${id}`} maskUnits="userSpaceOnUse" x="0" y="0" width="1300" height="600"><rect width="1300" height="600" fill={`url(#ot-scan-${id})`} /></mask>
    </>
  );
  if (tile) {
    return (
      <svg width={size} height={size} viewBox="0 0 64 64" style={{ display: "block", flexShrink: 0, ...style }} {...a11y}>
        <defs>{scan}</defs>
        <rect width="64" height="64" rx="12" fill="#0c0e0f" />
        <g transform="translate(5 18) scale(.047)" fill="#62d4dc" mask={`url(#ot-mask-${id})`}>{FACETS.map((d) => <path key={d} d={d} />)}</g>
      </svg>
    );
  }
  return (
    <svg height={size} width={Math.round(size * 2.16)} viewBox="30 20 1145 530" style={{ display: "block", flexShrink: 0, ...style }} {...a11y}>
      <defs>{scan}</defs>
      <g fill="var(--mark, #62d4dc)" mask={`url(#ot-mask-${id})`}>{FACETS.map((d) => <path key={d} d={d} />)}</g>
    </svg>
  );
}

// Mark + wordmark (+ an optional mono designation), the lockup for the sidebar and sign-in.
export function BrandLockup({ size = 28, sub, tag }) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: Math.round(size * 0.4) }}>
      <OpenTakeoffMark size={Math.round(size * 0.74)} />
      <span style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
        <OpenTakeoffWordmark size={size * 0.78} />
        {sub && <span className="ot-mono-tag" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{sub}</span>}
      </span>
      {tag && <span className="ot-mono-tag ot-brand-tag">{tag}</span>}
    </span>
  );
}

// Kept for the files that import them (Shell, Login, the assistant panels).
export function BrandWordmark(props) { return <OpenTakeoffWordmark {...props} />; }
export function BrandMark(props) { return <OpenTakeoffMark {...props} />; }

// The small accent square used inline in buttons and status lines.
export function Pip({ size = 7, color = "var(--cobalt)" }) {
  return <span aria-hidden="true" style={{ display: "inline-block", width: size, height: size, background: color, verticalAlign: "middle", flexShrink: 0 }} />;
}

// The scan star — the assistant's mark. A four-point star cut by the same horizontal scan rows
// as the OT mark. Row half-widths follow a pinched astroid, w = reach·(1 − |y|^p)^q, so the points
// draw out thin; the centre row runs tip to tip. Few rows (icon sizes) get a softer pinch and
// fatter bars so the star still reads at 14px. Drawn in its own space: y in −1..1, x in
// −reach..reach. `rows` should be odd.
export function scanStarRows(rows = 23, reach = 2.4) {
  const [p, q, fill] = rows <= 7 ? [0.9, 1.5, 0.7] : rows <= 11 ? [0.8, 1.7, 0.64] : [0.7, 1.9, 0.64];
  const pitch = 2 / rows, h = pitch * fill, mid = (rows - 1) / 2;
  return Array.from({ length: rows }, (_, i) => {
    const y = -1 + pitch * (i + 0.5);
    const w = i === mid ? reach : Math.max(h / 2, reach * Math.max(0, 1 - Math.abs(y) ** p) ** q);
    return { x: -w, y: y - h / 2, w: 2 * w, h, ring: Math.abs(i - mid) };
  });
}

// `size` is the star's height; it is `reach` times as wide. Small sizes get fewer rows so each bar
// still lands on a pixel. `working` ripples the rows out from the centre (the assistant is busy).
export function ScanStar({ size = 24, rows, reach = 1, working = false, color = "currentColor", title, className = "", style }) {
  const n = rows || (size <= 24 ? 7 : size <= 56 ? 11 : 23);
  const a11y = title ? { role: "img", "aria-label": title } : { "aria-hidden": "true" };
  return (
    <svg className={`ot-scan-star${working ? " is-working" : ""}${className ? ` ${className}` : ""}`}
      width={Math.round(size * reach)} height={size} viewBox={`${-reach} -1 ${2 * reach} 2`}
      style={{ display: "block", flexShrink: 0, ...style }} focusable="false" {...a11y}>
      {scanStarRows(n, reach).map((r) => (
        <rect key={r.ring + ":" + r.y} x={r.x} y={r.y} width={r.w} height={r.h} fill={color} style={{ "--ring": r.ring }} />
      ))}
    </svg>
  );
}
