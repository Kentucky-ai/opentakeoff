// The on-canvas key for AI review (audit #3): what a suggestion looks like next to kept work, how many are
// on the sheets on screen, and the "Show only suggestions" lens that dims everything already kept (the
// Bobyard pattern: systems not under review are dimmed during review). Shown while the sheets on screen hold
// a suggestion, or while the lens is on — so the lens can always be turned back off.
import React from "react";
import { REVIEW, plural } from "../lib/vocabulary.js";
import "../styles/review.css";
import { tx, appLocale } from "../i18n/index.js";

function Swatch({ kept }) {
  return (
    <svg width={34} height={16} viewBox="0 0 34 16" aria-hidden="true">
      {kept ? (
        <rect x={1} y={2} width={22} height={12} fill="var(--cobalt)" fillOpacity={0.3} stroke="var(--cobalt)" strokeWidth={1.6} />
      ) : (
        <>
          <rect x={1} y={2} width={22} height={12} fill="none" stroke="var(--cobalt)" strokeWidth={1.6} strokeDasharray="4 2.5" />
          <circle cx={28} cy={8} r={5.5} fill="var(--paper-bright)" stroke="var(--cobalt)" strokeWidth={1.2} strokeDasharray="2 1.5" />
          <text x={28} y={11} textAnchor="middle" fontSize={8} fontWeight={700} fill="var(--cobalt)" fontFamily="var(--f-mono)">?</text>
        </>
      )}
    </svg>
  );
}

export default function PendingLegend({ here = 0, flagged = 0, onlySuggestions = false, onToggle, onReview }) {
  if (!here && !onlySuggestions) return null;
  return (
    <div className="rv-legend" role="group" aria-label={tx("Suggested and kept takeoff")} data-pending-legend
      onPointerDown={(e) => e.stopPropagation()}>
      <span className="rv-legend-key" title={tx("Dashed, unfilled, marked ?: OpenTakeoff suggested it. Not in the estimate until you keep it.")}>
        <Swatch />{REVIEW.pending}{here ? ` · ${here.toLocaleString(appLocale())}` : ""}
      </span>
      {flagged > 0 && (
        <span className="rv-legend-key" title={tx("Amber: the suggestion's own record says to look first (traced from the image, a weak match…)")}>
          <svg width={16} height={16} viewBox="0 0 16 16" aria-hidden="true"><rect x={1} y={2} width={14} height={12} fill="none" stroke="var(--c-warning)" strokeWidth={2.2} strokeDasharray="4 2.5" /></svg>
          {tx("Needs review ·")}{" "}{flagged}
        </span>
      )}
      <span className="rv-legend-key" title={tx("Solid and filled: kept — yours, and in the estimate")}><Swatch kept />{REVIEW.kept}</span>
      <button type="button" className="ot-btn ot-btn-sm rv-legend-toggle" aria-pressed={onlySuggestions} onClick={onToggle}
        title={onlySuggestions ? tx("Show kept takeoff at full strength again") : tx("Dim everything already kept, so only the suggestions stand out")}>
        {tx("Show only suggestions")}
      </button>
      {here > 0 && onReview && (
        <button type="button" className="ot-btn ot-btn-sm" onClick={onReview} title={tx("Walk the {{plural}} on screen one by one", { plural: plural(here, "suggestion") })}>{REVIEW.review}</button>
      )}
    </div>
  );
}
