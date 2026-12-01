// A small preview of a cited source region: the server's crop of the drawing (canvas/sheet-image) with the cited box
// outlined, the sheet, the band ("Supported": a cited region backs it) and, separately, whether the citation names a
// saved drawing version (a version alone never earns "Supported", audit #64). Hover or focus shows it; a click on
// the citation itself still opens the canvas (unchanged behaviour). Several sources page with ◀ ▶ (1/N). Shared by
// the assistant's inline citations and the Schedules workspace (styles/ui.css .ot-peek).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { boxInCrop, cropAround, cropImageUrl } from "../lib/decisionFocus.js";
import { evidenceBox } from "../lib/planEvidence.js";
import { reviewState } from "../lib/reviewState.js";
import "../styles/review.css";
import { tx } from "../i18n/index.js";

const sheetName = (id) => String(id || "").replace(/\.pdf(#|$)/i, "$1");

// A cited row of a wide schedule crops to a sliver: give the preview at least a 2.4:1 frame (more rows of context).
export function readableCrop(c, maxAspect = 2.4) {
  if (!c) return c;
  const w = c[2] - c[0], h = c[3] - c[1];
  if (w / h <= maxAspect) return c;
  const nh = Math.min(1, w / maxAspect), cy = (c[1] + c[3]) / 2;
  const y0 = Math.max(0, Math.min(1 - nh, cy - nh / 2));
  return [c[0], y0, c[2], y0 + nh];
}

export function peekView(c) {
  const box = evidenceBox(c?.bbox_norm || c?.bbox || c?.region);
  const sheet = String(c?.sheet_id || c?.sheet || "").replace(/#1$/, "");
  if (!box || !sheet) return null;
  const crop = readableCrop(cropAround(box, { pad: 0.35, minSpan: 0.08 }));
  return { sheet, crop, frame: boxInCrop(box, crop), label: c.sheet_label || sheetName(sheet), ref: c.ref || c.text || "",
    versioned: !!c.source_sha256 };
}

export default function SourcePeek({ projectId, citations, start = 0, anchor, onOpen, onClose, id }) {
  const [at, setAt] = useState(start);
  const [loaded, setLoaded] = useState(false);
  const [pos, setPos] = useState({ left: -9999, top: -9999 });
  const ref = useRef(null);
  const list = (citations || []).filter((c) => peekView(c));
  const c = list[Math.min(at, list.length - 1)];
  const v = peekView(c);
  useEffect(() => { setAt(start); }, [start]);
  useEffect(() => { setLoaded(false); }, [v?.sheet, v?.crop?.join(",")]);
  useLayoutEffect(() => {
    if (!anchor || !ref.current) return;
    const r = anchor.getBoundingClientRect(), me = ref.current.getBoundingClientRect();
    const below = r.bottom + 8 + me.height <= window.innerHeight;
    setPos({
      left: Math.max(12, Math.min(window.innerWidth - me.width - 12, r.left)),
      top: below ? r.bottom + 6 : Math.max(12, r.top - me.height - 6),
    });
  }, [anchor, at, loaded]);
  useEffect(() => {
    const key = (e) => { if (e.key === "Escape") onClose?.(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  if (!v || !projectId) return null;
  // Audit #64: "Supported" means a cited source REGION backs the value — which every peek has (peekView needs the
  // box). Whether the citation also names the drawing version is said separately and never upgrades the band; a
  // saved version on its own is not proof of source.
  const state = reviewState("supported");
  return (
    <div ref={ref} id={id} className="ot-peek" role="dialog" aria-label={tx("Source: {{label}}", { label: v.label })} style={pos} data-source-peek
      onMouseEnter={() => anchor?.dispatchEvent(new Event("peek-hold"))} onMouseLeave={onClose}
      onFocus={() => anchor?.dispatchEvent(new Event("peek-hold"))}
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget) && e.relatedTarget !== anchor) onClose?.(); }}>
      <div className="ot-peek-crop" data-loading={loaded ? undefined : ""}>
        <img className="ot-sheet-image" src={cropImageUrl(projectId, v.sheet, v.crop, 900)} alt={tx("{{label}} (cropped source region)", { label: v.label })} onLoad={() => setLoaded(true)} />
        {loaded && v.frame && <div className="ot-peek-box" style={{ left: `${v.frame.left}%`, top: `${v.frame.top}%`, width: `${v.frame.width}%`, height: `${v.frame.height}%` }} />}
      </div>
      <div className="ot-peek-head"><strong>{v.label}</strong>{v.ref && <span title={v.ref}>{v.ref}</span>}</div>
      <div className="ot-peek-foot">
        {list.length > 1 && <>
          <button type="button" aria-label={tx("Previous source")} onClick={() => setAt((at - 1 + list.length) % list.length)}>◀</button>
          <span>{at + 1}/{list.length}</span>
          <button type="button" aria-label={tx("Next source")} onClick={() => setAt((at + 1) % list.length)}>▶</button>
        </>}
        {onOpen && <button type="button" onClick={() => onOpen(c, list, at)}>{tx("Open on plan")}</button>}
        <span className="ot-state" data-state={state.key} title={tx("{{hint}} (the outlined box on {{label}})", { hint: state.hint, label: v.label })}>{state.label}</span>
        <span className="ot-peek-version" title={v.versioned ? tx("The citation names the exact drawing version it read") : tx("The citation does not name a drawing version — if the sheet was revised, check it against the current drawing")}>
          {v.versioned ? tx("Drawing version saved") : tx("Drawing version not saved")}</span>
      </div>
    </div>
  );
}

// Hover/focus wiring for any trigger element: a short delay on hover, immediate on keyboard focus; moving into the
// preview keeps it open.
export function usePeek(delay = 280) {
  const [peek, setPeek] = useState(null);
  const timer = useRef(null);
  const hold = useRef(false);
  const show = useCallback((anchor, payload, now = false) => {
    clearTimeout(timer.current);
    const go = () => setPeek({ anchor, ...payload });
    if (now) go(); else timer.current = setTimeout(go, delay);
  }, [delay]);
  const hide = useCallback(() => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { if (!hold.current) setPeek(null); }, 160);
  }, []);
  const close = useCallback(() => { clearTimeout(timer.current); hold.current = false; setPeek(null); }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (!peek?.anchor) return undefined;
    const a = peek.anchor, onHold = () => { hold.current = true; };
    a.addEventListener("peek-hold", onHold);
    return () => { a.removeEventListener("peek-hold", onHold); hold.current = false; };
  }, [peek?.anchor]);
  return { peek, show, hide, close };
}
