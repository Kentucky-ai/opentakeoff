// Suggested by OpenTakeoff — the canvas's surfaces for an agent's unreviewed work.
//
// The rules live in lib/suggestions.js; this file is presentation only, so TakeoffCanvas
// keeps a two-line mount instead of another 40 lines of inline JSX.
//
//   <SuggestionsBar>  top bar (and focus-mode float). The primary action keeps what is on
//                     the sheet in front of the estimator — "Keep 73 on this sheet" —
//                     never the whole job, and never the flagged ones (audit #2). The
//                     menu walks the job: review one by one, dismiss this sheet, the
//                     sheets with their counts, and a job-wide Keep that is summarised
//                     and confirmed before it runs. Button and menu read ONE plan, so
//                     their numbers always agree.
//   <SuggestionCard>  floats over the plan while the selection is all suggestions: what
//                     it is, its band (Supported / Needs review / Saved, not
//                     source-checked), why it is there and where it came from ("Show
//                     source"), and the answers — Keep (↵), Dismiss (⌫), Change condition,
//                     and the repair tools (audit #24, #26, #64).
import React, { useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../brand/icons.jsx";
import ToolMenu from "./ToolMenu.jsx";
import SourcePeek, { usePeek } from "./SourcePeek.jsx";
import { keepAllLabel, keepHereLabel, mainReviewTarget } from "../lib/suggestions.js";
import { reviewState } from "../lib/reviewState.js";
import { REVIEW, plural } from "../lib/vocabulary.js";
import "../styles/review.css";
import { tx, appLocale } from "../i18n/index.js";

/**
 * summary     lib/suggestions.suggestionSummary(shapes, conditions)
 * herePlan    lib/suggestions.keepHerePlan(shapes, currentKeys)
 * currentKeys the sheet keys on screen (a group is several)
 * sheetLabel  key → display name
 * condRows    [{ id, tag, count }] conditions holding suggested materials
 */
export function SuggestionsBar({ summary, jobSummary = null, herePlan, currentKeys = [], sheetLabel = (k) => k, condRows = [], onKeepHere, onReview,
  onKeepAll, onDismissHere, existingCount = 0, onDismissExisting, onOpenSheet, onOpenCondition, onMenuOpenChange, compact = false, onlySuggestions = false, onToggleOnly = null }) {
  if (!summary || !summary.total) return null;
  const job = jobSummary || summary;
  const plan = herePlan || { ids: [], flagged: 0, total: 0 };
  const hereLabel = keepHereLabel(plan, { sheets: currentKeys.length });
  const keepHere = plan.ids.length > 0;
  // nothing on this sheet: the primary action is the walk, which opens the first sheet that has some
  // the noun is its own span so a narrow top bar can drop it ("Review 80"); the button's title keeps the full sentence
  const target = mainReviewTarget(summary, condRows);
  const rowsOnly = !plan.total && target.kind === "rows";
  // one wording at every width: "Keep 2 on this sheet"; a narrow bar hides the tail (.rv-word), it never rewrites it ("Keep 2 here")
  const hereNum = (keepHere ? plan.ids.length : plan.flagged).toLocaleString(appLocale());
  const hereTail = keepHere ? (currentKeys.length > 1 ? "on these sheets" : "on this sheet") : "flagged";
  const mainLabel = plan.total ? <>{keepHere ? REVIEW.keep : REVIEW.review} {hereNum}<span className="rv-word"> {hereTail}</span></> : <>{REVIEW.review} {summary.total.toLocaleString(appLocale())}<span className="rv-word"> {rowsOnly ? (summary.total === 1 ? tx("suggested row") : tx("suggested rows")) : summary.total === 1 ? "suggestion" : "suggestions"}</span></>;
  const mainAct = keepHere ? onKeepHere : rowsOnly ? () => onOpenCondition(target.condId) : onReview;
  const mainTitle = keepHere
    ? tx("{{hereLabel}} — they become yours, same as if you drew them.{{v1}} Undo takes it back.", { hereLabel, v1: plan.flagged ? " " + tx("{{plural}} (marked in amber) {{v1}} for you to look at.", { plural: plural(plan.flagged, "flagged suggestion"), v1: plan.flagged === 1 ? "stays" : "stay" }) : "" })
    : rowsOnly ? tx("Open {{tag}}'s materials: each suggested row has its own Keep / Dismiss", { tag: target.tag })
    : plan.total ? tx("Every suggestion on this sheet is flagged — walk them one by one (← → to step, ↵ keeps, ⌫ dismisses)")
      : tx("Walk OpenTakeoff's suggestions one by one, sheet by sheet (← → to step, ↵ keeps, ⌫ dismisses)");
  // The menu reads top-down as where you are, then further out: this sheet, the other sheets, the material rows the
  // assistant suggested on conditions, then the whole job. The main button already keeps this sheet, so the menu
  // never repeats it; a single sheet you are already on is not listed as somewhere to go.
  const others = summary.sheets.filter((s) => !currentKeys.includes(s.key));
  const othersCount = others.reduce((n, s) => n + s.count, 0);
  const hereName = currentKeys.length === 1 ? sheetLabel(currentKeys[0]) : "these sheets";
  const items = [
    // what they are first, then what to do; the keys live in the tooltips, not in the way
    ...(plan.total ? [
      { section: `${plural(plan.total, "suggested takeoff")} on ${hereName}${plan.flagged ? ` · ${plan.flagged} flagged` : ""}` },
      { note: tx("Dashed with a ? on the plan. They're not in your estimate until you keep them.") },
      { id: "review", icon: "focus", label: tx("Go through them one by one"), onSelect: onReview,
        title: tx("Steps to each suggestion in turn: ↵ keeps it, ⌫ dismisses it, ← → move between them") },
      { id: "dismiss-here", icon: "close", label: tx("Dismiss all {{total2}} on {{hereName}}…", { total2: plan.total.toLocaleString(appLocale()), hereName }), onSelect: onDismissHere,
        title: tx("Asks you to confirm first") },
      ...(existingCount > 0 && onDismissExisting ? [{ id: "dismiss-existing", icon: "close",
        label: tx("Dismiss all {{existingCount2}} existing-looking on {{hereName}}…", { existingCount2: existingCount.toLocaleString(appLocale()), hereName }), onSelect: onDismissExisting,
        title: tx("Renovation set: the plan's marks could not tell these from existing walls. Asks you to confirm first") }] : []),
    ] : [
      { section: `Nothing suggested on ${hereName}` },
      { id: "review", icon: "focus", label: tx("Go through the suggestions one by one"), onSelect: onReview,
        title: tx("Opens the first sheet that has some: ↵ keeps one, ⌫ dismisses it, ← → move between them") },
    ]),
    ...(others.length ? [
      { section: `${plural(othersCount, "more suggested takeoff")} on other sheets` },
      ...others.map((s) => ({
        id: `sheet:${s.key}`, icon: "sheets", label: `${sheetLabel(s.key)}${s.flagged ? " " + tx("· {{flagged}} flagged", { flagged: s.flagged }) : ""}`, count: s.count,
        title: tx("Open {{sheetLabel}} — {{plural}}{{v1}}", { sheetLabel: sheetLabel(s.key), plural: plural(s.count, "suggestion"), v1: s.flagged ? tx(", {{flagged}} flagged", { flagged: s.flagged }) : "" }),
        onSelect: () => onOpenSheet(s.key),
      })),
    ] : []),
    ...(condRows.length ? [
      { section: `${plural(summary.rows, "suggested material row")}` },
      { note: tx("Material lines the assistant added to these conditions' pricing. Open one to keep or dismiss them.") },
      ...condRows.map((c) => ({
        id: `cond:${c.id}`, icon: "list", label: c.tag, count: c.count,
        title: tx("Open {{tag}}'s materials — each suggested row has its own Keep / Dismiss", { tag: c.tag }),
        onSelect: () => onOpenCondition(c.id),
      })),
    ] : []),
    ...((others.length || summary.rows || job.total > summary.total) ? [
      "divider",
      // spelled out, so it never reads as a different count from the main button: "76 takeoffs + 4 material rows".
      // Counted over the whole job (every trade), which is what this Keep keeps and its confirmation lists
      { id: "keep-all", icon: "check", label: tx("Keep everything: {{filter2}}…", { filter2: [
          job.shapes ? `${plural(job.shapes, "takeoff")}${job.sheets.length > 1 ? ` on ${job.sheets.length} sheets` : ""}` : "",
          job.rows ? plural(job.rows, "material row") : "",
        ].filter(Boolean).join(" + ") }),
        title: tx("{{keepAllLabel}} — shows what would be kept on every sheet, per condition, before anything changes. Flagged suggestions stay unless you include them.", { keepAllLabel: keepAllLabel(job) }),
        onSelect: onKeepAll },
    ] : []),
    ...(onToggleOnly ? [
      "divider",
      { id: "only", icon: "eye", label: tx("Dim my kept work"), checked: !!onlySuggestions, stayOpen: true, onSelect: onToggleOnly,
        title: onlySuggestions ? tx("Show kept takeoff at full strength again") : tx("Dim everything already kept, so only the suggestions stand out") },
    ] : []),
  ];
  return (
    <span data-suggestions className="rv-suggest" data-lens={onlySuggestions || undefined}>
      <button type="button" name="keep-suggestions" className="rv-suggest-main" onClick={mainAct} title={mainTitle}>
        {keepHere ? <Icon name="check" size={14} /> : <span className="rv-q" aria-hidden>?</span>}
        {mainLabel}
        {plan.flagged > 0 && keepHere && !compact && <span className="rv-flag-count" title={tx("{{plural}} stay for you", { plural: plural(plan.flagged, "flagged suggestion") })}>· {plan.flagged}{" "}{tx("flagged")}</span>}
      </button>
      <ToolMenu title={tx("Review OpenTakeoff's suggestions — takeoff the Assistant or a model placed in pencil. None of it is in the estimate until you keep it.")} onOpenChange={onMenuOpenChange}
        faceStyle={{ border: "1px dashed var(--cobalt)", color: "var(--cobalt)", background: "transparent", padding: "0 9px", minHeight: 28, borderTopLeftRadius: 0, borderBottomLeftRadius: 0 }}
        face={compact ? null : <span>{plural(summary.total, "suggestion")}</span>}
        menuStyle={{ minWidth: 300 }} items={items} />
    </span>
  );
}

const BAND_KEY = { supported: "supported", review: "review", unchecked: "unchecked" };

/**
 * What a selected suggestion is, and the answers.
 *   count      how many suggestions are selected
 *   readout    the shape readout (one selected) — "CPTT-1 · 1,339 SF · 148.8 SY"
 *   evidence   lib/suggestions.suggestionEvidence(shape) for one, null for several
 *   conditions [{ id, finish_tag }] the "Change condition" choices
 *   tools      [{ id, label, title, onSelect }] repair / split / merge for this selection
 */
export function SuggestionCard({ count, readout, evidence, conditionId = "", conditions = [], projectId, tools = [], onKeep, onDismiss,
  onChangeCondition, onOpenSource, position = null }) {
  const peek = usePeek(200);
  const [flagsOpen, setFlagsOpen] = useState(false);
  if (!count) return null;
  const band = evidence ? reviewState(BAND_KEY[evidence.band] || "review") : null;
  const flags = evidence?.flags || [];
  return (
    <div data-suggestion-card className="rv-card" role="group" aria-label={REVIEW.by} data-band={evidence?.band || undefined}
      onPointerDown={(e) => e.stopPropagation()}>
      <div className="rv-card-head">
        <span className="rv-card-by"><span className="rv-q" aria-hidden>?</span>{REVIEW.pending}{count > 1 ? " " + tx("· {{countN}} selected", { countN: count }) : ""}</span>
        {band && (
          <span className="rv-band" data-band={evidence.band} title={band.hint}>
            {evidence.band === "review" && <Icon name="flag" size={11} />}{band.label}
          </span>
        )}
        {evidence && <span className="rv-card-reason" title={evidence.reason}>{evidence.reason}</span>}
        {evidence?.citation && (
          <button type="button" className="rv-link" name="show-source"
            onMouseEnter={(e) => peek.show(e.currentTarget, { citation: evidence.citation })}
            onMouseLeave={peek.hide}
            onFocus={(e) => peek.show(e.currentTarget, { citation: evidence.citation }, true)}
            onClick={(e) => peek.show(e.currentTarget, { citation: evidence.citation }, true)}
            aria-describedby={peek.peek ? "rv-card-source" : undefined}>{tx("Show source")}</button>
        )}
        {position && <span className="rv-mode-pos" aria-label={tx("Suggestion {{v1}} of {{n}}", { v1: position.i + 1, n: position.n })}>{position.i + 1} / {position.n}</span>}
      </div>
      {flags.length > 0 && (
        <p className="rv-card-flags">
          <b>{tx("Check first:")}</b> {flagsOpen || flags.length < 2 ? flags.join(" · ") : flags[0]}
          {flags.length > 1 && <button type="button" className="rv-link" aria-expanded={flagsOpen} onClick={() => setFlagsOpen(!flagsOpen)}>{flagsOpen ? "less" : `+${flags.length - 1}`}</button>}
        </p>
      )}
      <div className="rv-card-body">
        <span className="rv-card-qty" title={readout}>{count > 1 ? tx("{{countN}} suggestions selected", { countN: count }) : readout}</span>
        <div className="rv-card-actions">
          {onChangeCondition && conditions.length > 1 && (
            <select className="rv-select" name="change-condition" aria-label={count > 1 ? tx("Change condition of {{countN}} suggestions", { countN: count }) : tx("Change condition")}
              value="" onChange={(e) => { if (e.target.value) onChangeCondition(e.target.value); }}
              title={tx("Move the selection to another condition — it stays suggested until you keep it")}>
              <option value="">{tx("Change condition…")}</option>
              {conditions.filter((c) => c.id !== conditionId).map((c) => <option key={c.id} value={c.id}>{c.finish_tag || tx("Untitled")}</option>)}
            </select>
          )}
          {tools.length > 0 && (
            <ToolMenu title={tx("Fix this suggestion before you keep it")} face={<span>{tx("Fix")}</span>}
              faceStyle={{ minHeight: 28, padding: "0 10px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" }}
              items={tools.map((t) => ({ id: t.id, label: t.label, title: t.title, disabled: t.disabled, onSelect: t.onSelect }))} />
          )}
          <button type="button" name="dismiss-suggestion" className="ot-btn ot-btn-sm" onClick={onDismiss}
            title={tx("{{dismiss}} — it's removed and OpenTakeoff won't suggest it again (⌫)", { dismiss: REVIEW.dismiss })}>
            <Icon name="close" size={13} />{REVIEW.dismiss}<span className="rv-kbd" aria-hidden>⌫</span>
          </button>
          <button type="button" name="keep-suggestion" className="ot-btn ot-btn-sm ot-btn-primary" onClick={onKeep}
            title={tx("{{keep}} — it becomes yours, same as if you drew it, and its quantity goes to the estimate (↵)", { keep: REVIEW.keep })}>
            <Icon name="check" size={13} />{REVIEW.keep}<span className="rv-kbd" aria-hidden>↵</span>
          </button>
        </div>
      </div>
      {/* portalled: the card is transformed, which would make the fixed-position preview relative to it */}
      {peek.peek && createPortal(
        <SourcePeek id="rv-card-source" projectId={projectId} citations={[peek.peek.citation]} anchor={peek.peek.anchor}
          onClose={peek.close} onOpen={onOpenSource ? (c) => { peek.close(); onOpenSource(c); } : undefined} />, document.body
      )}
    </div>
  );
}
