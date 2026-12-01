import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { useProjectVisit } from "../hooks/useProjectVisit.js";
import { dismissKey, isDismissed, regionCounts, sheetRegionsShown, stripText, tintRect, visitOnce } from "../lib/catchup.js";
import { plural } from "../lib/vocabulary.js";
import { useCatchUp } from "./CatchUpPanel.jsx";
import { identityColor } from "./LineProvenance.jsx";
import { useTeamColors } from "../hooks/useTeamColors.js";
import "../styles/catchup.css";
import { tx } from "../i18n/index.js";

// Changed-since-last-visit on the canvas, light touch: when a sheet opens, the regions teammates changed on it since
// this person last opened it are tinted (in the changer's identity colour; a removed area hatched where it was) until
// they turn the tints off or move on — the server records the sheet as seen on open, so the next open is clean. A
// one-line strip over the drawing says what changed since they left and offers the catch-up. Collaboration only.
// Mounted beside PresenceCursors inside the canvas container, in the same sheet coordinates; draws nothing that
// takes a pointer (the strip is portalled to the page so the canvas's drawing handlers never see its clicks).
const TINTS_KEY = "otp-canvas-change-tints";
// The canvas takes the pointer on press (pan, draw, lasso) and the click that follows lands elsewhere, so the strip's
// controls act on press; a keyboard press (click with detail 0) still works.
const press = (fn) => ({
  onPointerDown: (e) => { if (e.button === 0) { e.preventDefault(); e.stopPropagation(); fn(); } },
  onClick: (e) => { if (e.detail === 0) fn(); },
});

export default function ChangeTints({ projectId, enabled, sheetKey, panels, transform }) {
  useProjectVisit(projectId, enabled);
  const [catchUp] = useCatchUp(projectId, enabled);
  const team = useTeamColors(projectId, enabled);
  const [state, setState] = useState({ sheet: null, regions: [] });
  const [show, setShow] = useState(() => { try { return localStorage.getItem(TINTS_KEY) !== "off"; } catch { return true; } });
  const [hidden, setHidden] = useState(() => { try { return localStorage.getItem(dismissKey(projectId)); } catch { return null; } });
  const [stripGone, setStripGone] = useState(false);
  const anchor = useRef(null);
  const nav = useNavigate();
  const [pos, setPos] = useState(null);

  useEffect(() => {
    if (!enabled || !projectId || !sheetKey) return undefined;
    let live = true;
    visitOnce(projectId, () => api.projectVisit(projectId)).catch(() => null)
      .then(() => api.sheetSeen(projectId, sheetKey))
      .then((r) => { if (live) setState({ sheet: sheetKey, regions: r?.regions || [] }); })
      .catch(() => { if (live) setState({ sheet: sheetKey, regions: [] }); });
    return () => { live = false; };
  }, [enabled, projectId, sheetKey]);

  // The strip joins the canvas's one top-centre notice stack (components/presence/CanvasCollab.jsx: follow, "viewing
  // your screen", the author lens, then this), in flow under the others, so it never covers their buttons. Only when
  // that stack is not mounted does it float on its own, centred 12px under the top of the drawing.
  const [slot, setSlot] = useState(null);
  useLayoutEffect(() => {
    const el = anchor.current?.parentElement;
    if (!el) return undefined;
    const host = el.parentElement;
    const place = () => {
      const found = host?.querySelector(":scope > [data-canvas-notices] > [data-canvas-notice-slot]") || null;
      setSlot((cur) => (cur === found ? cur : found));
      const r = el.getBoundingClientRect();
      setPos({ top: r.top + 12, left: r.left + r.width / 2 });
    };
    place();
    const mo = host && typeof MutationObserver !== "undefined" ? new MutationObserver(place) : null;
    mo?.observe(host, { childList: true });
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(place) : null;
    ro?.observe(el);
    window.addEventListener("resize", place);
    return () => { mo?.disconnect(); ro?.disconnect(); window.removeEventListener("resize", place); };
  }, [enabled]);

  if (!enabled) return null;
  const news = catchUp && !catchUp.empty && !isDismissed(hidden, catchUp) ? catchUp : null;
  // a sheet's changed areas follow the project catch-up's away rule: none for a person the catch-up has nothing for
  const regions = sheetRegionsShown(news, state.sheet === sheetKey ? state.regions : []);
  const panel = panels?.find((p) => p.key === sheetKey);
  const toggle = () => {
    const next = !show;
    setShow(next);
    try { localStorage.setItem(TINTS_KEY, next ? "on" : "off"); } catch { /* this view only */ }
  };
  const text = stripText(news, regions.length);
  const counts = regionCounts(regions);
  const dismiss = () => {
    setStripGone(true);
    if (news) {
      try { localStorage.setItem(dismissKey(projectId), String(news.seq)); } catch { /* this view only */ }
      setHidden(String(news.seq));
    }
  };
  return <>
    <span ref={anchor} hidden />
    {show && panel && regions.map((r) => {
      const rect = tintRect(r.box, panel, transform);
      return rect && <div key={r.id} className="ct-region" data-change={r.change} data-change-tint={r.id} data-change-by={r.user_id || undefined} aria-hidden="true"
        style={{ ...rect, "--ct-c": r.user_id ? identityColor(r.user_id, team) : "var(--set-accent)" }} />;
    })}
    {text && !stripGone && (slot || pos) && createPortal(
      <div className="ct-strip" role="status" data-canvas-catchup="" data-placement={slot ? "stack" : "float"} style={slot ? undefined : { top: pos.top, left: pos.left }}
        title={regions.length ? [counts.added && `${counts.added} added`, counts.changed && `${counts.changed} changed`, counts.removed && `${counts.removed} removed`].filter(Boolean).join(" · ") : undefined}>
        <span className="ct-strip-dot" aria-hidden="true" />
        <span className="ct-strip-text"><strong>{tx("Since you left")}</strong> · {text}</span>
        {regions.length > 0 && <button type="button" className="ct-link" {...press(toggle)} aria-pressed={show}>
          {show ? tx("Hide tints") : tx("Show {{plural}}", { plural: plural(regions.length, "change") })}</button>}
        {news && <button type="button" className="ct-link ct-hide-narrow" {...press(() => nav(`/projects/${projectId}#overview`))}>{tx("Catch up")}</button>}
        <button type="button" className="ot-icon-btn" aria-label={tx("Close")} {...press(dismiss)}><Icon name="close" size={13} /></button>
      </div>, slot || document.body)}
  </>;
}
