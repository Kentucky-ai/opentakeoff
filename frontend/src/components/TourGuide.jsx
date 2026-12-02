// Guided coach-mark tour — dims the screen, spotlights a real UI element per step
// with a tooltip card (Back / Next / Skip), and navigates across pages so the whole
// estimator flow can be walked in one run. Steps whose target isn't on screen (e.g.
// canvas controls before a plan is loaded) fall back to a centered explainer card, so
// the tour never dead-ends. Mounted once in Shell; driven by a step list.
//
// A step's `target` is a selector, or a list of selectors tried in order (the canvas folds Export under ⋯ on a laptop,
// so that step names both). The card sits BESIDE its target, never over it (UX audit #43: tour cards covered the
// toolbar they described): right, left, below or above, whichever side has room, else the corner farthest from it.
import { useState, useEffect, useCallback, useLayoutEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useLocation, useNavigate } from "react-router";
import { tx } from "../i18n/index.js";

const DIM = "rgba(10, 16, 30, 0.58)";
const CARD_W = 340, CARD_H = 210, GAP = 14, EDGE = 12;

const selectors = (target) => (Array.isArray(target) ? target : target ? [target] : []);
// A target's box. A `display: contents` wrapper (the canvas's Measure group) has none of its own: its children's union.
function rectOf(el) {
  const r = el.getBoundingClientRect();
  if (r.width || r.height || !el.children.length) return r;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const c of el.children) {
    const b = rectOf(c);
    if (!b.width && !b.height) continue;
    x0 = Math.min(x0, b.left); y0 = Math.min(y0, b.top); x1 = Math.max(x1, b.right); y1 = Math.max(y1, b.bottom);
  }
  return x0 === Infinity ? r : { left: x0, top: y0, right: x1, bottom: y1, width: x1 - x0, height: y1 - y0 };
}
function findTarget(target) {
  for (const sel of selectors(target)) {
    const el = document.querySelector(sel);
    if (el) { const r = rectOf(el); if (r.width || r.height) return el; }
  }
  return null;
}

// Where the card goes for a spotlight `rect` in a vw × vh viewport: the first side with room for the whole card, the
// card centred on the target along that side and clamped into the viewport. Exported for tests (pure).
export function placeCard(rect, vw, vh, w = CARD_W, h = CARD_H, pad = 8) {
  const box = { left: rect.x - pad, top: rect.y - pad, right: rect.x + rect.w + pad, bottom: rect.y + rect.h + pad };
  const clampX = (x) => Math.min(Math.max(EDGE, x), vw - w - EDGE);
  const clampY = (y) => Math.min(Math.max(EDGE, y), vh - h - EDGE);
  const cx = rect.x + rect.w / 2 - w / 2, cy = rect.y + rect.h / 2 - h / 2;
  if (vw - box.right - GAP >= w + EDGE) return { side: "right", left: box.right + GAP, top: clampY(cy) };
  if (box.left - GAP >= w + EDGE) return { side: "left", left: box.left - GAP - w, top: clampY(cy) };
  if (vh - box.bottom - GAP >= h + EDGE) return { side: "below", left: clampX(cx), top: box.bottom + GAP };
  if (box.top - GAP >= h + EDGE) return { side: "above", left: clampX(cx), top: box.top - GAP - h };
  // a target bigger than the room around it (a whole panel): the corner farthest from its centre
  const right = rect.x + rect.w / 2 < vw / 2, down = rect.y + rect.h / 2 < vh / 2;
  return { side: "corner", left: right ? vw - w - EDGE : EDGE, top: down ? vh - h - EDGE : EDGE };
}

export default function TourGuide({ steps, active, onClose }) {
  const [i, setI] = useState(0);
  const [rect, setRect] = useState(null);     // target rect (viewport px) or null → centered card
  // the card's real height: a step with a long body is taller than CARD_H, and placing it by CARD_H pushed it off the
  // bottom of the screen or over its target (2026-12-02, the Labels step)
  const cardRef = useRef(null);
  const [cardH, setCardH] = useState(CARD_H);
  const loc = useLocation();
  const nav = useNavigate();
  const step = active ? steps[i] : null;

  const finish = useCallback(() => { setI(0); setRect(null); onClose(); }, [onClose]);

  // Navigate to the step's page (if it declares one and we're not there yet).
  // step.path may carry a hash (e.g. "/projects/demo-tour#scope") to select a tab,
  // so compare against pathname+hash — a hash-only change still needs a nav().
  useEffect(() => {
    if (!step) return;
    if (step.path && step.path !== loc.pathname + loc.hash) nav(step.path);
  }, [step, i]);  // eslint-disable-line react-hooks/exhaustive-deps

  // Locate the target element — poll until it mounts (page may still be loading),
  // scroll it into view, and track its rect through scroll/resize. No target → center.
  useEffect(() => {
    if (!step) { setRect(null); return; }
    if (!selectors(step.target).length) { setRect(null); return; }
    let timer = 0, tries = 0, done = false;
    const measure = (el) => { const r = rectOf(el); const next = { x: r.left, y: r.top, w: r.width, h: r.height }; setRect((prev) => (prev && prev.x === next.x && prev.y === next.y && prev.w === next.w && prev.h === next.h ? prev : next)); };
    // Scrolling an already-visible target is not just wasteful — on the canvas
    // (its own scroll/transform contexts) scrollIntoView briefly scrolls the wrong
    // container and the synchronous measure reads a stale rect, so the spotlight
    // flashes on the wrong element before the scroll handler corrects it. So only
    // scroll when the target is FULLY off-screen (a partially-visible toolbar/edge
    // control — e.g. the zoom cluster at the bottom fold — measures in place).
    const offScreen = (r) => (!r.width && !r.height) || r.bottom < 0 || r.right < 0
      || r.top > window.innerHeight || r.left > window.innerWidth;
    // Poll with setTimeout, NOT requestAnimationFrame: a step that navigates to a
    // new route mounts its target async, and rAF is paused while the tab is hidden
    // (or a user tabs away mid-tour) — so the spotlight would freeze on the prior
    // target. setTimeout keeps firing regardless of visibility. ~4s of retries
    // covers a slow project/model load before falling back to a centered card.
    const find = () => {
      const el = findTarget(step.target);
      if (el) {
        done = true;
        if (offScreen(rectOf(el))) { try { el.scrollIntoView({ block: "center", inline: "center" }); } catch { /* older */ } timer = setTimeout(() => measure(el), 0); }
        else { measure(el); }
      } else if (tries++ < 240) {
        // not on screen yet: after ~0.6 s drop the previous step's spotlight (it lit the wrong control while a step whose
        // target never shows, e.g. Suggested with none, waited out its retries) and keep looking
        if (tries === 40) setRect(null);
        timer = setTimeout(find, 16);
      }
      else setRect(null);   // never showed up → centered explainer
    };
    find();
    const track = () => { if (!done) return; const el = findTarget(step.target); if (el) measure(el); };
    window.addEventListener("resize", track);
    window.addEventListener("scroll", track, true);
    // a page that is still loading moves its content after the target was found (fix round H1: the Documents step lit an
    // empty band where the view bar had been): re-measure a few times a second while the step is up
    const settle = setInterval(track, 250);
    return () => { clearTimeout(timer); clearInterval(settle); window.removeEventListener("resize", track); window.removeEventListener("scroll", track, true); };
  }, [step, i, loc.pathname, loc.hash]);

  useEffect(() => {
    if (!active) return;
    const onKey = (e) => { if (e.key === "Escape") finish(); else if (e.key === "ArrowRight") setI((n) => Math.min(steps.length - 1, n + 1)); else if (e.key === "ArrowLeft") setI((n) => Math.max(0, n - 1)); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active, steps.length, finish]);

  useLayoutEffect(() => {
    const h = cardRef.current?.offsetHeight;
    if (h && Math.abs(h - cardH) > 1) setCardH(h);
  });

  if (!step) return null;
  const last = i === steps.length - 1;
  const pad = 8;
  const vw = window.innerWidth, vh = window.innerHeight;

  // Card placement: beside the spotlight (placeCard); centered when the step has no target on screen.
  let cardStyle;
  if (rect) {
    const at = placeCard(rect, vw, vh, CARD_W, Math.min(cardH, vh - 2 * EDGE), pad);
    cardStyle = { position: "fixed", top: at.top, left: at.left, width: CARD_W, maxHeight: vh - 2 * EDGE, overflowY: "auto" };
  } else {
    cardStyle = { position: "fixed", top: "50%", left: "50%", transform: "translate(-50%, -50%)", width: CARD_W };
  }

  const btn = (label, on, primary) => (
    <button type="button" onClick={on} className={`ot-btn ot-btn-sm ${primary ? "ot-btn-primary" : "ot-btn-ghost"}`}>{label}</button>
  );

  return createPortal(
    <div style={{ position: "fixed", inset: 0, zIndex: 9000 }}>
      {/* dim + spotlight: a box at the target with a huge shadow dims everything else */}
      {rect ? (
        <div data-tour-spot style={{ position: "fixed", top: rect.y - pad, left: rect.x - pad, width: rect.w + pad * 2, height: rect.h + pad * 2, borderRadius: 10, boxShadow: `0 0 0 9999px ${DIM}`, border: "2px solid var(--cobalt)", pointerEvents: "none", transition: "top .18s, left .18s, width .18s, height .18s" }} />
      ) : (
        <div style={{ position: "fixed", inset: 0, background: DIM }} onClick={finish} />
      )}
      <div ref={cardRef} role="dialog" aria-modal="false" aria-labelledby="ot-tour-title" data-tour-card style={{ ...cardStyle, zIndex: 9001, background: "var(--paper-cream)", color: "var(--ink)", border: "1px solid var(--ink-faint)", borderRadius: 14, boxShadow: "var(--shadow-2)", padding: "18px 18px 14px" }}>
        <div style={{ display: "flex", gap: 4, marginBottom: 12 }} aria-hidden="true">
          {steps.map((_, n) => <span key={n} style={{ flex: 1, height: 3, borderRadius: 2, background: n <= i ? "var(--cobalt)" : "var(--ink-faint)" }} />)}
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 10, marginBottom: 6 }}>
          <span id="ot-tour-title" style={{ fontFamily: "var(--f-body)", fontSize: 15.5, fontWeight: 650, color: "var(--ink)", letterSpacing: "-.01em" }}>{step.title}</span>
          <span style={{ fontFamily: "var(--f-body)", fontSize: 12, color: "var(--ink-muted)", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" }}>{i + 1}{" "}{tx("of")}{" "}{steps.length}</span>
        </div>
        <div style={{ fontFamily: "var(--f-body)", fontSize: 13.5, color: "var(--ink-soft)", lineHeight: 1.55, marginBottom: 14 }}>{step.body}</div>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          {btn("Skip", finish)}
          <div style={{ display: "flex", gap: 8 }}>
            {i > 0 && btn("Back", () => setI(i - 1))}
            {last ? btn("Done", finish, true) : btn("Next", () => setI(i + 1), true)}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
