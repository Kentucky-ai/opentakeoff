// SweepReviewPanel — see every match, then decide.
//
// The review bar says how many; this panel shows WHAT. "Is that the same
// device?" is a question about shape, not about a percentage, so each match
// and each held question is drawn as a tile of the sheet's OWN linework under
// that placement. The overview tiles use cached segments (lib/sweepThumb.js).
// Only the selected example and placement replay the PDF, so the estimator
// can check actual shading and text without a full page render per tile.
//
// Ported from OpenTakeoff's SweepReviewPanel, wired to this app's review
// state (lib/sweepReview.js): label groups you untick to leave out, questions
// you walk with the keyboard (↵ keep · X dismiss · ←/→), why each one was held
// in plain words (never a raw score), and ONE count and ONE Keep button
// (UI rewrite 2026-10-30, audit #61): "7 found: 5 sure, 2 to check". A match
// tile is a button — a click shows that placement on the plan and offers to
// leave just that one out, so one false positive never costs a whole group.
import { SweepCompare } from "./SweepSetReview.jsx";
import React, { useMemo, useState, useEffect, useRef } from "react";
import { buildSegIndex, segmentsInBox, matchBox, tileLines, normRect } from "../lib/sweepThumb.js";
import { NO_LABEL, tagGroups, questionState, questionTag, commitCount, toggleTag, toggleMatch, answerQuestion, plainSweepReason, matchWord, sweepTally, isLowConfidenceQuestion, dismissAllOpen, dismissLowConfidenceOpen, onlyTag, reopenQuestion, sweepFilterSummary } from "../lib/sweepReview.js";
import { REVIEW } from "../lib/vocabulary.js";
import { splitByTagNote } from "../lib/sweepTagHint.js";
import "../styles/review.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const QUESTION = "var(--c-warning)";
// Only render one page per group, even for thousands of devices.
const MATCH_THUMBS = 12;
// the engine's "Discard 6 matches" in the product's verb pair
const asDismiss = (t) => String(t || "").replace(/^Discard/, REVIEW.dismiss);


/** One placement, as it is drawn on the sheet. `rotation` is the row's own
 * disclosed angle — continuous when `transform` is present, one of
 * 0/90/180/270 otherwise — so the tile is sized for the actual placement. */
function Thumb({ segs, index, seedRect, at, rotation = 0, transform, size = 46, color, dim, mark }) {
  const box = useMemo(() => matchBox(at, seedRect, undefined, rotation), [at, seedRect, rotation]);
  const lines = useMemo(
    () => (box && segs && index ? tileLines(segs, segmentsInBox(segs, index, box), box) : []),
    [segs, index, box],
  );
  if (!box) return null;
  // stroke in the tile's own units so a 40px symbol and a 570px assembly both
  // come out legible at 46 screen px
  const sw = Math.max(box.w / size, box.w / 90);
  const title = transform
    ? tx("{{rotation_deg}}° · {{scale_x}}× / {{scale_y}}× scale · {{shear_deg}}° shear{{v1}}", { rotation_deg: transform.rotation_deg, scale_x: transform.scale_x, scale_y: transform.scale_y, shear_deg: transform.shear_deg, v1: transform.mirrored ? " " + tx("· mirrored") : "" })
    : undefined;
  return (
    <svg width={size} height={size} viewBox={`0 0 ${box.w} ${box.h}`} aria-hidden="true"
      style={{ display: "block", background: "var(--paper-bright)", border: `1px solid ${color}`, opacity: dim ? 0.4 : 1, flexShrink: 0 }}>
      {title && <title>{title}</title>}
      {lines.map(([ax, ay, bx, by], i) => (
        <line key={i} x1={ax} y1={ay} x2={bx} y2={by} stroke="var(--ink)" strokeWidth={sw} strokeLinecap="round" />
      ))}
      {/* nothing under the placement is not the same as a tile that failed to draw */}
      {lines.length === 0 && (
        <text x={box.w / 2} y={box.h / 2} textAnchor="middle" dominantBaseline="middle" fill="var(--ink-muted)" fontSize={box.w / 4}>?</text>
      )}
      {mark ? (
        <text x={box.w * 0.06} y={box.h * 0.22} fill={color} fontSize={box.w / 5} fontWeight="700" fontFamily="var(--f-mono)">{mark}</text>
      ) : null}
    </svg>
  );
}

/** "Count as" — where a reviewed sweep lands. Shared by the review panel and
 * the cross-sheet list so neither can commit to nowhere (lib/sweepCommitTarget.js
 * resolves it). An existing condition that takes counts, or "New count…" with
 * a name typed right here. The capture-phase answer keys (↵ / X / arrows) skip
 * INPUT/SELECT targets, so typing a name never answers a question; ↵ in the
 * name commits, Esc just leaves the box. */
export function SweepCountTarget({ options, target, onTarget, resolved, error, onSubmit, label = "COUNT AS", ariaLabel = "Count as", emptyLabel = "— choose a condition —", showHint = true }) {
  const value = target?.kind === "existing" ? `c:${target.id}` : target?.kind === "new" ? "__new__" : "";
  const reuse = target?.kind === "new" && resolved?.ok && resolved.kind === "existing" ? resolved.cond : null;
  const hint = error || (resolved && !resolved.ok ? resolved.hint : reuse ? tx("Adds to the existing {{finish_tag}}.", { finish_tag: reuse.finish_tag }) : "");
  // a name read off the drawing (lib/sweepTagHint.js) is a SUGGESTION — say
  // so for as long as it stands; editing the name or picking another target
  // drops the marker (the new target object carries no `suggested`)
  const suggested = target?.suggested && (target.kind === "existing" || target.name === target.suggested) ? target.suggested : "";
  return (
    <div data-sweep-target style={{ display: "flex", flexDirection: "column", gap: 4, flex: "1 1 auto", minWidth: 0 }}>
      <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "var(--fs-2xs)", fontWeight: 700, letterSpacing: ".05em", color: "var(--ink-muted)" }}>
        {label}
        <select aria-label={ariaLabel} value={value}
          onChange={(e) => { const v = e.target.value; onTarget(v === "__new__" ? { kind: "new", name: "" } : v ? { kind: "existing", id: v.slice(2) } : null); }}
          style={{ flex: 1, minWidth: 0, padding: "3px 4px", fontSize: 12, fontWeight: 400, letterSpacing: 0, background: "var(--paper-bright)", color: "var(--ink)", border: "1px solid var(--ink-faint)", borderRadius: "var(--cv-r, 0)" }}>
          <option value="">{emptyLabel}</option>
          {options.map((c) => (
            <option key={c.id} value={`c:${c.id}`}>{c.finish_tag}{c.trade ? ` · ${c.measure_kind}` : ""}</option>
          ))}
          <option value="__new__">{tx("New count…")}</option>
        </select>
      </label>
      {target?.kind === "new" && (
        <input autoFocus={!suggested} aria-label={tx("{{ariaLabel}}: new count name", { ariaLabel })} value={target.name} maxLength={120} placeholder={tx("e.g. SD-3 supply diffuser")}
          onChange={(e) => onTarget({ kind: "new", name: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === "Enter") { e.preventDefault(); onSubmit?.(); }
            else if (e.key === "Escape") e.currentTarget.blur();
          }}
          style={{ padding: "4px 6px", fontSize: 12, background: "var(--paper-bright)", color: "var(--ink)", border: "1px solid var(--cobalt)", borderRadius: "var(--cv-r, 0)" }} />
      )}
      {suggested && (
        <span data-sweep-target-suggested style={{ fontSize: "var(--fs-xs)", lineHeight: 1.4, color: "var(--c-warning)" }}>
          <Tx k={"from drawing: <0/> — edit if wrong"} c={[<b style={{ fontFamily: "var(--f-mono)" }}>{suggested}</b>]} />
        </span>
      )}
      {showHint && hint && (
        <span data-sweep-target-hint role={error ? "alert" : "status"}
          style={{ fontSize: "var(--fs-xs)", lineHeight: 1.4, color: error ? "var(--c-danger)" : reuse ? "var(--ink-soft)" : "var(--c-warning)" }}>{hint}</span>
      )}
    </div>
  );
}


const STATE_WORDS = { accepted: "added", dismissed: "dismissed", open: "to check" };

export default function SweepReviewPanel({ sweep, setSweep, segs, onCommit, onDiscard, targetTag, canCommit = true, countTarget, discardText = "Discard", discardArmed = false,
  tagGroupRows = null, groupOptions = [], onGroup, commitHint = "", onLocate, loadPage, onAllSheets, tagsLocked = false }) {
  const seedRect = useMemo(() => normRect(sweep?.seedRect), [sweep?.seedRect]);
  // Built once per sweep, not per tile: a sheet runs to 100k+ segments. Cell
  // size follows the seed footprint, so one tile query touches a few cells.
  const segIndex = useMemo(() => {
    if (!segs || !segs.length) return null;
    const cell = seedRect ? Math.max(32, Math.min(256, Math.max(seedRect.w, seedRect.h))) : 64;
    return buildSegIndex(segs, cell);
  }, [segs, seedRect]);
  // a sheet whose linework was evicted reviews as text, never a broken tile
  const canThumb = !!(segIndex && seedRect && sweep.seed?.segments !== 0);
  const [picked, setPicked] = useState(null);   // the match tile last clicked: located on the plan, can be left out

  const [pages, setPages] = useState({});
  const questions = useRef(null);
  useEffect(() => {
    setPicked(null);
    const list = questions.current;
    const item = list?.children[sweep.qIndex];
    if (item) list.scrollTop += item.getBoundingClientRect().top - list.getBoundingClientRect().top;
  }, [sweep.qIndex]);
  const seedTag = sweep.labels?.[0]?.label || null;
  const groups = tagGroups(sweep);
  const off = new Set(sweep.excludedTags || []);
  const gone = new Set(sweep.removedMatches || []);
  const states = sweep.withheld.map((_, i) => questionState(sweep, i));
  const tally = sweepTally(sweep);
  const lowOpen = sweep.withheld.filter((q, i) => states[i] === "open" && isLowConfidenceQuestion(q)).length;
  const filterNotes = sweepFilterSummary(sweep);
  const tc = sweep.transformCompetition;
  const matchIdx = (tag) => sweep.matches.map((m, i) => [m, i]).filter(([, i]) => {
    const l = sweep.matches[i]?.label || sweep.labels?.[1 + i];
    return ((l && l.label) || NO_LABEL) === tag;
  });
  const pick = (i) => { const m = sweep.matches[i]; setPicked(i); onLocate?.(m?.at, { rotation: m?.transform?.rotation_deg ?? m?.rotation ?? 0 }); };
  // a card's own Keep / Dismiss (owner 2026-12-04: the keys alone were not enough): answers THAT question
  const answer = (i, verdict) => setSweep((s) => (s ? answerQuestion({ ...s, qIndex: i }, verdict) : s));
  const dismissText = asDismiss(discardText);

  return (
    <div data-sweep-review role="region" aria-label={tx("Symbol count review")}
      style={{ position: "absolute", right: "calc(92px + var(--cv-ref-right, 0px))", top: 12, width: "min(320px, calc(100% - 104px))", zIndex: 9, background: "var(--paper-cream)", border: "1px solid var(--ink-faint)", boxShadow: "var(--shadow-pop)", display: "flex", flexDirection: "column", fontSize: "var(--fs-m)", maxHeight: "calc(100% - 96px)", borderRadius: "var(--cv-r, 0)" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 8, padding: "10px 12px", borderBottom: "1px solid var(--ink-faint)" }}>
        <span style={{ fontSize: "var(--fs-s)", fontWeight: 700, color: "var(--ink)" }}>{tx("Symbol count")}</span>
        <span style={{ flex: 1 }} />
        {sweep.exact
          ? <span title={tx("Every placement of the same CAD block — an exact count")} style={{ fontSize: "var(--fs-xs)", fontWeight: 650, color: "var(--c-positive)", border: "1px solid var(--c-positive)", padding: "2px 6px" }}>{tx("Exact block count")}</span>
          : (sweep.complete === false || sweep.candidates?.dropped > 0)
            ? <span title={tx("The search stopped before it had looked everywhere — there may be more")} style={{ fontSize: "var(--fs-xs)", fontWeight: 650, color: "var(--ink)", background: "var(--c-warning)", padding: "3px 6px" }}>{tx("At least this many: not a total")}</span>
            : <span title={tx("The whole sheet was searched")} style={{ fontSize: "var(--fs-xs)", fontWeight: 650, color: "var(--c-positive)", border: "1px solid var(--c-positive)", padding: "2px 6px" }}>{tx("Whole sheet searched")}</span>}
      </div>
      <div data-sweep-body style={{ padding: "10px 12px", display: "flex", flexDirection: "column", gap: 8, flex: "1 1 auto", minHeight: 0, overflowY: "auto" }}>
        {/* the one count (audit #61): what was found, what is sure, what needs a look */}
        <div data-sweep-tally role="status" style={{ fontSize: "var(--fs-m)" }}>
          <b style={{ fontFamily: "var(--f-display)", fontSize: "var(--fs-xl)" }}>{tally.found}</b> {" "}<Tx k={"found: <0/> sure, <1/> to check"} c={[<b>{tally.sure}</b>, <b style={{ color: tally.open ? QUESTION : "inherit" }}>{tally.open}</b>]} />
          {tally.added ? <>, {tally.added}{" "}{tx("you added")}</> : null}{tally.out ? <>, {tally.out}{" "}{tx("left out")}</> : null}
          {tally.counted && !sweep.recount ? <>, <b data-sweep-counted>{tally.counted}</b>{" "}{tx("already counted")}</> : null}
          {tally.counted ? (
            <button type="button" data-sweep-recount onClick={() => setSweep((s) => (s ? { ...s, recount: !s.recount } : s))}
              title={tx("These sit on count markers already on this sheet. Keep leaves them out so nothing is counted twice; count them again only if they are separate items.")}
              style={{ display: "block", marginTop: 2, padding: 0, border: 0, background: "none", cursor: "pointer", font: "inherit", fontSize: "var(--fs-xs)", color: sweep.recount ? "var(--c-warning)" : "var(--cobalt)", textDecoration: "underline dotted" }}>
              {sweep.recount ? tx("Counting the {{counted}} already counted again (double counts)", { counted: tally.counted }) : tx("The {{counted}} already counted: left out · count them again", { counted: tally.counted })}
            </button>
          ) : null}
          <button type="button" onClick={() => setSweep((s) => (s ? { ...s, seedCounted: !s.seedCounted } : s))}
            title={tx("The one you boxed is counted with the matches. Leave it out if you boxed a legend or detail drawing, not installed work.")}
            style={{ display: "block", marginTop: 2, padding: 0, border: 0, background: "none", cursor: "pointer", font: "inherit", fontSize: "var(--fs-xs)", color: sweep.seedCounted ? "var(--cobalt)" : "var(--ink-muted)", textDecoration: "underline dotted" }}>
            {tx("The one you boxed:")}{" "}{sweep.seedCounted ? tx("counted ✓") : "left out"}
          </button>
        </div>
        {sweep.seed?.segments === 0 && <small>{tx("Text symbol · check the letters and their surroundings before keeping.")}</small>}
        {onAllSheets && <div className="sw-line">
          <button data-sweep-all type="button" className="ot-btn ot-btn-sm" onClick={()=>onAllSheets(false)} disabled={!!sweep.splitByTag}>{tx("All sheets…")}</button>
          <button data-sweep-legend type="button" className="ot-btn ot-btn-sm" onClick={()=>onAllSheets(true)} disabled={!!sweep.splitByTag}>{tx("Use as legend…")}</button>
          <small>{sweep.splitByTag ? tx("Turn off tag splitting to search other sheets.") : tx("Legend mode skips this entire sheet.")}</small>
        </div>}
        {filterNotes.length > 0 && (
          <div data-sweep-filter-summary style={{ display: "flex", flexDirection: "column", gap: 2, padding: "5px 8px", background: "var(--tint-08)", border: "1px solid var(--ink-faint)", fontSize: "var(--fs-xs)", lineHeight: 1.4, color: "var(--ink-soft)" }}>
            {filterNotes.map((line, i) => <span key={i}>{line}</span>)}
          </div>
        )}
        {tc && tc.affine_cited_additions > 0 && (
          <div data-sweep-transform style={{ fontSize: "var(--fs-xs)", lineHeight: 1.45, color: "var(--ink-soft)" }}>
            {tc.affine_cited_additions}{" "}{tx("more found by allowing for symbols drawn slightly stretched or skewed, each next to its tag")}
            {tc.affine_deferred ? tx("; {{affine_deferred}} of those held for you to check", { affine_deferred: tc.affine_deferred }) : ""}.
          </div>
        )}
        {groups.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
            {groups.length > 1 && (
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                <span style={{ fontSize: "var(--fs-2xs)", fontWeight: 700, letterSpacing: ".05em", color: "var(--ink-muted)" }}>{tx("BY DRAWN TAG — UNTICK ONE TO LEAVE IT OUT")}</span>
                {seedTag && (
                  <button type="button" className="ot-btn ot-btn-sm" data-sweep-only-seed-tag
                    onClick={() => setSweep((s) => (s ? onlyTag(s, seedTag) : s))}>
                    {tx("Only {{tag}}", { tag: seedTag })}
                  </button>
                )}
              </div>
            )}
            {groups.map((g) => {
              const start = Object.hasOwn(pages,g.tag) ? pages[g.tag] : 0;
              const end = Math.min(g.n, start + MATCH_THUMBS);
              const jump = (offset) => { setPicked(null); setPages(prev=>({...prev,[g.tag]:offset})); };
              const isSeedTag = seedTag && g.tag === seedTag;
              const isOff = off.has(g.tag);
              return (
                <div key={g.tag} data-sweep-tag={g.tag} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  {groups.length > 1 && (
                    <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "var(--fs-s)", cursor: "pointer", color: isOff ? "var(--text-faint)" : !isSeedTag && g.tag !== NO_LABEL ? "var(--c-warning)" : "var(--ink)" }}>
                      <input type="checkbox" checked={!isOff} onChange={() => setSweep((s) => (s ? toggleTag(s, g.tag) : s))} />
                      <span style={{ fontFamily: "var(--f-mono)", fontWeight: 600 }}>{g.tag === NO_LABEL ? tx("no tag") : g.tag}</span>
                      <span>×{g.n}</span>
                      {isSeedTag && <span style={{ fontSize: "var(--fs-xs)", color: "var(--ink-muted)" }}>{tx("same tag as the one you boxed")}</span>}
                      {!isSeedTag && g.tag !== NO_LABEL && !isOff && <span style={{ fontSize: "var(--fs-xs)" }}>{tx("different device?")}</span>}
                    </label>
                  )}
                  {(canThumb || loadPage) && (
                    <div role="group" aria-label={tx("{{v1}} matches — click one to see it on the plan", { v1: g.tag === NO_LABEL ? "Untagged" : g.tag })}
                      style={{ display: "flex", flexWrap: "wrap", gap: 4, paddingLeft: groups.length > 1 ? 22 : 0 }}>
                      {matchIdx(g.tag).slice(start, end).map(([m, i]) => (
                        <button key={i} type="button" className="rv-tile" data-sweep-match={i} aria-pressed={picked === i} data-out={gone.has(i) || undefined}
                          aria-label={tx("Match {{v1}}{{v2}} — show it on the plan", { v1: i + 1, v2: gone.has(i) ? " " + tx("(left out)") : "" })} onClick={() => pick(i)}>
                          {canThumb ? <Thumb segs={segs} index={segIndex} seedRect={seedRect} at={m.at}
                            rotation={m.transform?.rotation_deg ?? m.rotation} transform={m.transform}
                            color={isOff ? "var(--ink-faint)" : "var(--cobalt)"} dim={isOff} /> : <span style={{padding:6}}>{i+1}</span>}
                        </button>
                      ))}
                      {g.n > MATCH_THUMBS && (
                        <div className="sw-line" style={{ width:"100%", justifyContent:"space-between" }}>
                          <button className="ot-btn ot-btn-sm" type="button" data-sweep-prev disabled={!start} onClick={()=>jump(start-MATCH_THUMBS)}>{tx("Previous")}</button>
                          <span>{start+1}–{end} / {g.n}</span>
                          <button className="ot-btn ot-btn-sm" type="button" data-sweep-next disabled={end===g.n} onClick={()=>jump(end)}>{tx("Next")}</button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
            {picked != null && <SweepCompare seed={sweep} sheet={sweep.key} item={sweep.matches[picked]} caption={tx("Match {{n}}", { n:picked+1 })} loadPage={loadPage} />}
            {picked != null && sweep.matches[picked] && (
              <div data-sweep-picked style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "var(--fs-xs)", padding: "4px 0" }}>
                <span style={{ flex: 1 }}><Tx k={"Match <0/> is outlined on the plan."} c={[picked + 1]} /></span>
                <button type="button" className="ot-btn ot-btn-sm" onClick={() => setSweep((s) => (s ? toggleMatch(s, picked) : s))}>
                  {gone.has(picked) ? tx("Count it again") : tx("Leave this one out")}</button>
              </div>
            )}
          </div>
        )}
        {sweep.withheld.length > 0 && (
          <>
            <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              <div style={{ fontSize: "var(--fs-s)" }}>
                <b style={{ color: tally.open ? QUESTION : "var(--ink)" }}>{tally.open}{" "}{tx("to check")}</b>
                {tally.open ? <span style={{ color: "var(--ink-soft)" }}> — ↵ {REVIEW.keep.toLowerCase()} {" "}<Tx k={"· X <0/> · ←/→ next"} c={[REVIEW.dismiss.toLowerCase()]} /></span> : <span style={{ color: "var(--ink-soft)" }}>{" "}{tx("— all answered")}</span>}
              </div>
              {tally.open > 0 && (
                <div data-sweep-bulk-actions style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {lowOpen > 0 && lowOpen < tally.open && (
                    <button type="button" className="ot-btn ot-btn-sm" data-sweep-dismiss-low
                      title={tx("Dismiss the {{n}} low-confidence hits and keep only close matches to review", { n: lowOpen })}
                      onClick={() => setSweep((s) => (s ? dismissLowConfidenceOpen(s) : s))}>
                      {tx("Dismiss {{n}} low", { n: lowOpen })}
                    </button>
                  )}
                  <button type="button" className="ot-btn ot-btn-sm" data-sweep-dismiss-all
                    title={tx("Dismiss every remaining item to check — your {{sure}} sure matches stay kept", { sure: tally.sure })}
                    onClick={() => setSweep((s) => (s ? dismissAllOpen(s) : s))}>
                    {tx("Dismiss all {{n}}", { n: tally.open })}
                  </button>
                </div>
              )}
            </div>
            {picked == null && <SweepCompare seed={sweep} sheet={sweep.key} item={sweep.withheld[sweep.qIndex]} caption={tx("To review")} loadPage={loadPage} />}
            <div ref={questions} style={{ display: "flex", flexDirection: "column", gap: 4, maxHeight: 230, minHeight: 155, overflowY: "auto" }}>
              {/* the SELECTED question shows why it was held (all of them at once is a wall of text) */}
              {sweep.withheld.map((q, i) => {
                const st = states[i];
                const col = st === "accepted" ? "var(--c-positive)" : st === "dismissed" ? "var(--text-faint)" : QUESTION;
                const tag = questionTag(sweep, i);
                return (
                  <div key={i} role="button" tabIndex={0} data-sweep-question={i} aria-current={i === sweep.qIndex ? "true" : undefined}
                    onClick={() => { setPicked(null); setSweep((s) => (s ? { ...s, qIndex: i } : s)); onLocate?.(q.at, { rotation: q.transform?.rotation_deg ?? q.rotation ?? 0 }); }}
                    style={{ display: "flex", flexDirection: "column", alignItems: "stretch", gap: 4, padding: "5px 8px", fontFamily: "var(--f-body)", fontSize: "var(--fs-s)", textAlign: "left", background: i === sweep.qIndex ? "var(--tint-08)" : "transparent", border: `1px solid ${i === sweep.qIndex ? QUESTION : "var(--ink-faint)"}`, color: st === "dismissed" ? "var(--text-faint)" : "var(--ink)", cursor: "pointer" }}>
                    <span style={{ display: "flex", alignItems: "center", gap: 8, textDecoration: st === "dismissed" ? "line-through" : "none" }}>
                      {canThumb && (
                        <Thumb segs={segs} index={segIndex} seedRect={seedRect} at={q.at} size={40}
                          rotation={q.transform?.rotation_deg ?? q.rotation} transform={q.transform}
                          color={st === "accepted" ? "var(--c-positive)" : st === "dismissed" ? "var(--ink-faint)" : QUESTION} dim={st === "dismissed"} />
                      )}
                      <span aria-hidden style={{ fontFamily: "var(--f-mono)", fontWeight: 700, color: col }}>{st === "accepted" ? "✓" : st === "dismissed" ? "×" : "?"}</span>
                      <span>{matchWord(q.score)}{tag !== NO_LABEL ? ` · ${tag}` : ""}<span style={{ color: "var(--ink-muted)" }}> · {STATE_WORDS[st]}</span></span>
                    </span>
                    {i === sweep.qIndex && (
                      <span style={{ fontSize: "var(--fs-xs)", lineHeight: 1.45, color: "var(--ink-soft)", whiteSpace: "normal" }}>{plainSweepReason(q.reason)}</span>
                    )}
                    {st !== "open" && <button type="button" className="ot-btn ot-btn-sm" onClick={e=>{
                      e.stopPropagation(); setPicked(null); setSweep(s=>s && reopenQuestion(s,i));
                    }}>{tx("Reopen")}</button>}
                    {st === "open" && (
                      <span data-sweep-question-actions style={{ display: "flex", gap: 6 }}>
                        <button type="button" className="ot-btn ot-btn-sm" data-sweep-keep={i} aria-label={tx("Keep match {{n}}", { n: i + 1 })}
                          onClick={(e) => { e.stopPropagation(); answer(i, "accepted"); }}>{REVIEW.keep}</button>
                        <button type="button" className="ot-btn ot-btn-sm" data-sweep-dismiss={i} aria-label={tx("Dismiss match {{n}}", { n: i + 1 })}
                          onClick={(e) => { e.stopPropagation(); answer(i, "dismissed"); }}>{REVIEW.dismiss}</button>
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          </>
        )}
        {/* Split by nearby tag — OPT-IN, off by default. Each marker's group
            is the one short code within about a symbol's size of it (none or
            two competing → "No clear tag"); a suggestion to confirm, never a
            grouping the app decided. Every row's name and target stay editable. */}
        {!sweep.exact && splitByTagNote(tagsLocked) && (
          <div data-sweep-split-locked style={{ borderTop: "1px solid var(--ink-faint)", paddingTop: 8, fontSize: "var(--fs-xs)", color: "var(--ink-muted)", lineHeight: 1.45 }}>
            {splitByTagNote(tagsLocked)}
          </div>
        )}
        {!sweep.exact && !splitByTagNote(tagsLocked) && (
          <div data-sweep-split style={{ display: "flex", flexDirection: "column", gap: 6, borderTop: "1px solid var(--ink-faint)", paddingTop: 8 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "var(--fs-s)", cursor: "pointer" }}>
              <input type="checkbox" checked={!!sweep.splitByTag} onChange={() => setSweep((s) => (s ? { ...s, splitByTag: !s.splitByTag } : s))} />
              <span>{tx("Split by nearby tag")}</span>
              <span style={{ fontSize: "var(--fs-xs)", color: "var(--ink-muted)" }}>{tx("read from the drawing — check each")}</span>
            </label>
            {tagGroupRows && tagGroupRows.map(({ group: g, state: st, resolved }) => (
              <div key={g.key || "∅"} data-sweep-tag-group={g.key} style={{ display: "flex", flexDirection: "column", gap: 4, padding: "6px 8px", border: "1px solid var(--ink-faint)", opacity: st.include ? 1 : 0.55 }}>
                <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: "var(--fs-s)", cursor: "pointer" }}>
                  <input type="checkbox" checked={st.include} onChange={() => onGroup?.(g, { include: !st.include })} aria-label={tx("Include {{v1}}", { v1: g.tag || tx("no clear tag") })} />
                  <span style={{ fontFamily: g.tag ? "var(--f-mono)" : "var(--f-body)", fontWeight: 600 }}>{g.tag || tx("No clear tag")}</span>
                  <span>×{g.rows.length}</span>
                  {!g.tag && <span style={{ fontSize: "var(--fs-xs)", color: "var(--ink-muted)" }}>{tx("counts as the main target below")}</span>}
                </label>
                {g.tag && st.include && (
                  <SweepCountTarget options={groupOptions} target={st.target} onTarget={(t) => onGroup?.(g, { target: t })}
                    resolved={resolved} label={tx("AS")} ariaLabel={tx("{{tag}} count as", { tag: g.tag })} emptyLabel={tx("— same as Count as —")} onSubmit={onCommit} />
                )}
              </div>
            ))}
          </div>
        )}
      </div>
      <div style={{ padding: "10px 12px", borderTop: "1px solid var(--ink-faint)", display: "flex", flexDirection: "column", gap: 8, flexShrink: 0 }}>
        {countTarget}
        {/* Escape on reviewed work arms instead of throwing it away (TakeoffCanvas'
            global Escape) — this line is the second look */}
        {discardArmed && (
          <span data-sweep-discard-armed role="alert" style={{ fontSize: "var(--fs-xs)", lineHeight: 1.4, color: "var(--c-danger)", fontWeight: 600 }}>
            {dismissText}<Tx k={"? Esc again or click <0/> — <1/> saves them."} c={[REVIEW.dismiss, REVIEW.keep]} />
          </span>
        )}
        {tagGroupRows && commitHint && (
          <span data-sweep-commit-hint role="status" style={{ fontSize: "var(--fs-xs)", lineHeight: 1.4, color: "var(--c-warning)" }}>{commitHint}</span>
        )}
        <div style={{ display: "flex", gap: 6 }}>
          {(() => {
            // split: what the ticked groups write; otherwise the whole set
            const incl = tagGroupRows ? tagGroupRows.filter((r) => r.state.include) : null;
            const n = incl ? incl.reduce((k, r) => k + r.group.rows.length, 0) : commitCount(sweep);
            const live = !!n && canCommit;
            const as = incl ? (incl.length > 1 ? ` in ${incl.length} groups` : "") : targetTag ? ` as ${targetTag}` : "";
            return (
              <button type="button" onClick={onCommit} disabled={!live} data-sweep-commit
                title={canCommit ? tx("{{keep}} {{n}} — they become counts{{as}}; the {{v1}} still to check stay out", { keep: REVIEW.keep, n, as, v1: tally.open || "no" }) : commitHint}
                style={{ flex: 1, minWidth: 0, padding: "5px 12px", background: live ? "var(--cobalt)" : "var(--paper-bright)", border: "1.5px solid var(--cobalt)", color: live ? "var(--paper-bright)" : "var(--cobalt)", fontSize: 12, fontWeight: 700, cursor: live ? "pointer" : "default", opacity: live ? 1 : 0.45, borderRadius: "var(--cv-r, 0)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {REVIEW.keep} {n}{as}
              </button>
            );
          })()}
          <button type="button" onClick={onDiscard} data-sweep-discard
            style={{ padding: "5px 12px", background: discardArmed ? "var(--c-danger)" : "var(--paper-bright)", border: `1px solid ${discardArmed ? "var(--c-danger)" : "var(--ink-faint)"}`, color: discardArmed ? "var(--paper-bright)" : "var(--ink-muted)", fontSize: 12, cursor: "pointer", borderRadius: "var(--cv-r, 0)", whiteSpace: "nowrap" }}>
            {dismissText}
          </button>
        </div>
      </div>
    </div>
  );
}
