// Ported from Kentucky AI research opentakeoff/web/src/components/NextStepCard.jsx @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// Adapted to Premium's server-index states and sheet-gallery navigation.
import React from 'react';
import { tx } from "../i18n/index.js";
// The next step, offered on the drawing while there is no takeoff yet: the drawings are being read, or they are
// ready and the takeoff is one click away. Before this, the only sign was "Indexed · schedules ready" in the status
// bar, and nothing said what to do next.
// SHOULD THIS BE ON THE SHARED PATH? No: it decides nothing; it shows the reading's state and opens the Takeoff screen.

/**
 * @param {{ state: "reading"|"ready"|"failed"|"restoring", reading?: string|null, restoring?: string|null,
 *   found?: { noText: boolean, title: string, text: string } | null,
 *   readerFailure?: { title: string, text: string } | null,
 *   onOpenTakeoff: () => void, onOpenSchedules?: () => void, onDismiss: () => void, rightInset?: number }} props
 *   rightInset: px a docked panel takes at the window's right (the run panel); the card centres on what is left.
 *   restoring: the takeoffs a reopened project is running again, in words.
 *   found: the reading found nothing to take off (readingFound.js); said instead of "ready".
 *   readerFailure: a table reader did not finish on this computer (readingFound.js): "ready" says so, not "The
 *   schedules have been read".
 */
export default function NextStepCard({ state, title, message, reading = null, restoring = null, found = null, readerFailure = null, onOpenTakeoff, onOpenSchedules, onDismiss, rightInset = 0 }) {
  const failed = state === "failed", back = state === "restoring";
  const empty = state === "ready" && !!found;
  const ready = state === "ready" && !empty;
  const partial = ready && !!readerFailure;
  return (
    <div role="status" aria-live="polite" data-next-step={state}
      data-next-step-found={empty ? (found.noText ? "no-text" : "none") : undefined}
      data-next-step-partial={partial ? "" : undefined}
      style={{
        position: "fixed", left: rightInset ? `calc((100vw - ${rightInset}px) / 2)` : "50%", bottom: "var(--cv-toast-bottom, 44px)", transform: "translateX(-50%)", zIndex: 60,
        width: `min(560px, calc(100vw - ${32 + rightInset}px))`, display: "flex", alignItems: "center", gap: 14,
        padding: "12px 14px 12px 16px", borderRadius: "var(--r-1)", background: "var(--paper-cream)", color: "var(--ink)",
        border: `1px solid ${ready ? "var(--cobalt)" : "var(--ink-faint)"}`, boxShadow: "var(--shadow-pop)",
        ...(empty || partial ? { borderLeft: "4px solid var(--c-warning)" } : {}),
        fontFamily: "var(--f-body)", fontSize: "var(--fs-m)", lineHeight: 1.45,
      }}>
      {!ready && !failed && !empty && <span aria-hidden="true" style={{
        width: 16, height: 16, flex: "0 0 auto", borderRadius: "50%", border: "3px solid var(--ink-faint)",
        borderTopColor: "var(--cobalt)", animation: "next-step-spin 0.9s linear infinite",
      }} />}
      <span style={{ flex: 1, minWidth: 0 }}>
        <strong style={{ display: "block", fontSize: "var(--fs-l)" }}>
          {title || (back ? tx("Bringing back your takeoff…") : empty ? found.title : partial ? tx("Your drawings are ready, but {{lowerFirst}}", { lowerFirst: lowerFirst(readerFailure.title) })
            : ready ? tx("Your drawings are ready") : failed ? tx("The schedules could not be read") : tx("Reading your drawings…"))}
        </strong>
        <span style={{ color: "var(--ink-secondary)" }}>
          {message || (back ? tx("Reading {{v1}} again from the drawings. Your confirmations, corrections and added lines come back with it.", { v1: restoring || tx("your takeoff") })
            : empty ? found.text
            : partial ? readerFailure.text
            : ready ? tx("Review the sheets and schedules to continue your takeoff.")
              : failed ? tx("You can still look at the plans and measure by hand. See what happened in Schedules.")
                : tx("{{v1}} You can look around the plans while it works.", { v1: reading || tx("Finding the schedules.") }))}
        </span>
      </span>
      {failed || (empty && !found.noText)
        ? onOpenSchedules && <button type="button" onClick={onOpenSchedules} style={btn(false)}>{tx("Review sheets")}</button>
        : empty ? null
        : <button type="button" data-next-step-go onClick={onOpenTakeoff} style={btn(ready)}>{tx("View sheets")}</button>}
      <button type="button" aria-label={tx("Hide this")} title={tx("Hide this")} onClick={onDismiss}
        style={{ border: "none", background: "transparent", cursor: "pointer", color: "var(--ink-secondary)", fontSize: "var(--fs-xl)", lineHeight: 1, padding: "2px 4px" }}>
        ×
      </button>
    </div>
  );
}

const lowerFirst = (text) => (text ? text[0].toLowerCase() + text.slice(1) : text);

function btn(primary) {
  return {
    flex: "0 0 auto", minHeight: "var(--ctl-l)", padding: "7px 14px", borderRadius: "var(--r-1)", cursor: "pointer",
    fontFamily: "var(--f-body)", fontSize: "var(--fs-m)", fontWeight: 650, whiteSpace: "nowrap",
    border: "1px solid var(--cobalt)", background: primary ? "var(--cobalt)" : "var(--paper-cream)",
    color: primary ? "var(--accent-contrast)" : "var(--cobalt)",
  };
}
