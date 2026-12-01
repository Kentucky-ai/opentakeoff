// RevisionCloud — wraps a block that changed (an addendum's lines, a re-priced assembly) in the scalloped amber
// outline drawings use, optionally with its delta triangle at the top-left corner and a short tag. The outline is
// SVG measured from the wrapped block (ResizeObserver), so it follows reflow; it "drafts" in once with a stroke
// animation, and appears at once when the user prefers reduced motion. The outline never takes pointer events.
//
//   <RevisionCloud delta={2} label="Addendum 2" changes={["base height 4 in → 6 in", "two rooms added"]}>
//     <EstimateLines … />
//   </RevisionCloud>
import { useLayoutEffect, useRef, useState } from "react";
import Delta from "./Delta.jsx";
import { cloudBulge, cloudPath } from "./setModel.js";

const SCALLOP = 18;
const PAD = Math.ceil(cloudBulge(SCALLOP) + 3);

/**
 * @param {object} p
 * @param {React.ReactNode} p.children
 * @param {number} [p.delta]                 revision number / change count shown in a Delta at the corner
 * @param {string} [p.label]                 short tag beside the delta ("Addendum 2")
 * @param {string|string[]} [p.changes]      what changed (the delta's tooltip)
 * @param {string} [p.since]
 * @param {boolean} [p.active]               false hides the outline but keeps the layout (e.g. after review)
 * @param {"div"|"section"|"li"} [p.as]
 */
export default function RevisionCloud({ children, delta, label, changes, since, active = true, as: Tag = "div", className = "" }) {
  const ref = useRef(null);
  const [box, setBox] = useState(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const measure = () => {
      const w = el.offsetWidth, h = el.offsetHeight;
      setBox((b) => (b && b.w === w && b.h === h ? b : { w, h }));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const d = box ? cloudPath(box.w, box.h, { pad: PAD, scallop: SCALLOP }) : "";
  return (
    <Tag ref={ref} className={`set-cloud ${className}`.trim()} data-active={active ? "" : undefined} style={{ "--set-cloud-pad": `${PAD}px` }}>
      {active && d && (
        <svg className="set-cloud-line" width={box.w + PAD * 2} height={box.h + PAD * 2} aria-hidden="true" focusable="false">
          <path d={d} pathLength="1000" />
        </svg>
      )}
      {active && (delta != null || label) && (
        <span className="set-cloud-tag">
          {delta != null && <Delta count={delta} changes={changes} since={since} size="sm" />}
          {label && <span className="set-cloud-label">{label}</span>}
        </span>
      )}
      {children}
    </Tag>
  );
}
