// Decisions — the cited multiple-choice questions the documents leave to the
// estimator (a first-class surface of the app).
//
// One card per question: the decision in one line, the evidence, 2-4 options
// with the recommended one first and the CARRIED one marked (what the estimate
// uses until somebody answers — never a gate), a note, and the answer. Every
// evidence thumbnail is a link: it opens the canvas on that sheet, zoomed to
// the cited region with the question's areas highlighted (the estimator must be able to click a screenshot and land on the full page with the
// conflicts or question areas highlighted).
//
// UI rewrite 2026-10-30: each option is a button that says what it is (never a bare "A"); the header names the carried
// answer; an answer that differs from what the estimate carries offers "Apply to estimate" with a preview of the shapes
// that move and the estimate lines and dollars that change (backend/decision_apply.py, audit #28); the one counter here
// is the same list the chat's run card counts (audit #63); a question the assistant raised says "Suggested by
// OpenTakeoff", never an internal actor name.
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { boxInCrop, cropAround, cropImageUrl, focusHref, isLocatable, questionSpots } from "../lib/decisionFocus.js";
import { assistantApi } from "./assistant/assistantApi.js";
import { confirmDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import { formatMoney } from "../lib/displayFormat.js";
import { REVIEW, plural } from "../lib/vocabulary.js";
import { fmtQty, plainError } from "../lib/assistantRun.js";
import "./decisionsPanel.css";
import { Delta, SetEmpty } from "./set/index.js";
import ListMore, { useListLimit } from "./ListMore.jsx";

// Bounded (owner, 2026-10-31: pages must not grow without end): the first ten questions of the view, ten more at a time;
// a link to one question (#questions/q/<id>) opens far enough to show it.
const QUESTIONS_PAGE = 10;
import { QUESTION_STAGES, linesForQuestion, questionLineFlags, questionStage } from "../lib/projectWorkspace.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// Who raised a question, in people's words: the assistant and the engines are OpenTakeoff; a person is their name.
export function raisedBy(q) {
  const by = String(q.raised_by || "");
  if (q.source === "agent" || /^agent[:\s]|^service$|mcp/i.test(by)) return REVIEW.by;
  if (String(q.source || "").startsWith("engine:") || by === "OpenTakeoff") return tx("Raised by OpenTakeoff");
  return by ? tx("Raised by {{by}}", { by }) : "";
}
const optionLabel = (q, key) => (q.options || []).find((o) => o.key === key)?.label || key;

// "Apply to estimate": the preview first (what moves, what it costs), then one click.
function ApplyAnswer({ projectId, q, onApplied }) {
  const [preview, setPreview] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  useEffect(() => {
    let live = true;
    setPreview(null); setErr(""); setDone(null);
    assistantApi.decisionApplyPreview(projectId, q.id, q.choice).then((p) => { if (live) setPreview(p); })
      .catch((e) => { if (live) setErr(plainError(e, tx("Couldn't work out what the answer changes."))); });
    return () => { live = false; };
  }, [projectId, q.id, q.choice]);
  const apply = async () => {
    setBusy(true);
    try {
      const r = await assistantApi.applyDecision(projectId, q.id, q.choice);
      setDone(r);
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
      const money = r.bid_total_before != null && r.bid_total_after != null && r.bid_total_before !== r.bid_total_after
        ? ` Bid total ${formatMoney(r.bid_total_before, preview?.estimate?.currency)} → ${formatMoney(r.bid_total_after, preview?.estimate?.currency)}.` : "";
      if (r.removed?.length) { toast.success(tx("Removed {{removed2}} from the estimate.{{money}}", { removed2: r.removed.join(", "), money }), { key: `apply:${q.id}` }); onApplied?.(); return; }
      toast.success(r.dismissed ? tx("Dismissed {{dismissed}} suggestion{{v1}}.{{money}}", { dismissed: r.dismissed, v1: r.dismissed === 1 ? "" : "s", money })
        : tx("Moved {{moved}} shape{{v1}} to {{tag}}.{{money}}", { moved: r.moved, v1: r.moved === 1 ? "" : "s", tag: r.target?.tag, money }), { key: `apply:${q.id}` });
      onApplied?.();
    } catch (e) {
      toast.error(tx("Couldn't apply the answer: {{plainError}}", { plainError: plainError(e) }), { action: { label: tx("Retry"), onClick: apply } });
    } finally { setBusy(false); }
  };
  const est = preview?.estimate;
  return (
    <div className="decision-apply" role="group" aria-label={tx("Apply the answer to the estimate")}>
      <p><Tx k={"The answer (<0/>) differs from what the estimate carries ("} c={[optionLabel(q, q.choice)]} />{optionLabel(q, q.carried)}).</p>
      {err && <p role="alert">{err}</p>}
      {!preview && !err && <p className="decision-muted">{tx("Working out what it changes…")}</p>}
      {preview && !preview.applicable && !done && <p>{preview.why}</p>}
      {preview?.applicable && !done && (
        <>
          <ul className="decision-moves">
            {preview.kind === "rows" && preview.remove.map((r) => (
              <li key={r.condition_id + r.row_key}><Tx k={"Remove <0/> from"} c={[r.item]} />{" "} {r.tag || tx("the condition")}</li>
            ))}
            {preview.moves.map((m) => (
              <li key={m.shape_id}>{preview.leave_out ? tx("Dismiss") : tx("Move")} {fmtQty(m.qty, m.unit)} {m.unit}{m.kept ? "" : ` (${REVIEW.pending.toLowerCase()})`}{" "}{tx("from")}{" "}{m.from.tag || tx("no condition")}{preview.leave_out ? "" : ` to ${m.to.tag}`}</li>
            ))}
          </ul>
          {est && !est.changes && <p className="decision-muted">{est.note}</p>}
          {est?.changes && est.priced && (
            <>
              {est.lines.length > 0 && (
                <table className="decision-lines">
                  <caption className="ot-sr">{tx("Estimate lines that change")}</caption>
                  <thead><tr><th scope="col">{tx("Line")}</th><th scope="col">{tx("Quantity")}</th><th scope="col">{tx("Amount")}</th></tr></thead>
                  <tbody>{est.lines.map((l, i) => (
                    <tr key={i}><th scope="row">{l.item}{l.role ? ` · ${l.role}` : ""}</th>
                      <td>{fmtQty(l.qty_before, l.unit)} → {fmtQty(l.qty_after, l.unit)} {l.unit}</td>
                      <td>{l.delta > 0 ? "+" : ""}{formatMoney(l.delta, est.currency)}</td></tr>
                  ))}</tbody>
                </table>
              )}
              {est.delta != null && <p><b>{tx("Bid total:")}</b> {formatMoney(est.bid_total_before, est.currency)} → {formatMoney(est.bid_total_after, est.currency)} ({est.delta > 0 ? "+" : ""}{formatMoney(est.delta, est.currency)})</p>}
              {est.note && <p className="decision-muted">{est.note}</p>}
            </>
          )}
          {est?.changes && !est.priced && <p className="decision-muted">{est.note}</p>}
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={apply}>{busy ? tx("Applying…") : tx("Apply to estimate")}</button>
        </>
      )}
      {done?.removed?.length > 0 && <p role="status"><Tx k={"Applied: <0/> removed from the condition."} c={[done.removed.join(", ")]} /></p>}
      {done && !done.removed?.length && <p role="status">{tx("Applied:")}{" "}{done.dismissed ? `${done.dismissed} suggestion${done.dismissed === 1 ? "" : "s"} dismissed` : tx("{{moved}} shape{{v1}} now under {{tag}}", { moved: done.moved, v1: done.moved === 1 ? "" : "s", tag: done.target?.tag })}.</p>}
    </div>
  );
}

const HL = { fill: "rgba(255, 214, 10, .38)", edge: "#e8590c" };   // the crop_cite.py yellow / orange

// "FINISH SCHEDULE" → "Finish schedule": sheet titles print in capitals; a caption reads in sentence case. A token with a
// digit or no vowel (A631, RCP) keeps its capitals.
export function sentenceTitle(title) {
  const words = String(title || "").trim().split(/\s+/).filter(Boolean);
  return words.map((w, i) => {
    if (/\d/.test(w) || !/[AEIOUY]/i.test(w)) return w;
    const low = w.toLowerCase();
    return i === 0 ? low[0].toUpperCase() + low.slice(1) : low;
  }).join(" ");
}

// One source as a thumbnail (fix round H1, 2026-10-31: the Documents tab's sheet cards, not the old bordered crops): the
// cropped region with what the question cites highlighted, captioned "A631 · Finish schedule" and the words it cites.
// The whole card opens the canvas on that sheet, zoomed to the region.
function Source({ projectId, q, n, cite, spotIndex, sheetOf, option }) {
  const crop = cropAround(cite.bbox_norm, { pad: 0.35, minSpan: 0.08 });
  if (!crop) return null;
  const frame = boxInCrop(cite.bbox_norm, crop);
  const hls = (cite.highlights || []).map((h) => boxInCrop(h, crop)).filter(Boolean);
  const { no, title } = sheetOf(cite);
  const where = [no, title].filter(Boolean).join(" · ");
  const words = cite.text || cite.ref || "";
  return (
    <li>
      <Link to={focusHref(projectId, q, n, spotIndex)} className="qn-src" title={tx("Open {{v1}} on the canvas, zoomed to this region", { v1: cite.sheet_label || tx("the sheet") })}>
        {/* the image sets the inner box's size, so the %-placed highlights land exactly on the crop; the frame centres it */}
        <span className="qn-src-pic"><span className="qn-src-img">
          <img src={cropImageUrl(projectId, cite.sheet_id, crop, 480)} alt={tx("{{where}}, the cited region", { where })} loading="lazy"
            onLoad={(e) => { e.currentTarget.parentElement.dataset.ready = ""; }} onError={(e) => { e.currentTarget.parentElement.dataset.failed = ""; }} />
          {(hls.length ? hls : frame ? [frame] : []).map((h, i) => (
            <span key={i} className="qn-src-hl" style={{ left: `${h.left}%`, top: `${h.top}%`, width: `${h.width}%`, height: `${h.height}%`, background: HL.fill, outlineColor: HL.edge }} />
          ))}
        </span></span>
        <span className="qn-src-cap">
          <span className="qn-src-where"><span className="qn-src-no">{no}</span>{title && <span className="qn-src-title"> · {title}</span>}</span>
          {words && <span className="qn-src-words" title={words}>{option ? `${option}: ` : ""}{words}</span>}
        </span>
      </Link>
    </li>
  );
}

// Every source of a question in one strip: its own citations, then each option's (an option's citation of the same
// region as the question's is not repeated). Spot indices follow questionSpots(), so a card opens the canvas on its spot.
// A citation with no drawn region is a plain line under the strip.
function Sources({ projectId, q, n, sheetOf }) {
  const groups = new Map(), refs = [];
  let k = 0;
  const own = q.citations || [];
  const add = (c, option) => {
    if (isLocatable(c)) {
      const at = k++;
      if (option && own.some((x) => x.sheet_id === c.sheet_id && x.ref === c.ref)) return;
      // several options citing the same region are one thumbnail (its words once when they agree)
      const key = `${c.sheet_id}|${(c.bbox_norm || []).map((v) => Number(v).toFixed(3)).join(",")}`;
      const g = groups.get(key);
      if (g) g.cites.push({ c, option });
      else groups.set(key, { at, cites: [{ c, option }] });
    } else if (!(option && own.some((x) => x.sheet_id === c.sheet_id && x.ref === c.ref))) {
      refs.push({ c, option });
    }
  };
  for (const c of own) add(c, "");
  for (const o of q.options || []) for (const c of o.citations || []) add(c, o.label);
  const cards = [...groups.values()].map(({ at, cites }) => {
    const words = [...new Set(cites.map(({ c }) => c.text || c.ref || "").filter(Boolean))];
    const one = cites.length === 1 ? cites[0] : null;
    const cite = { ...cites[0].c, text: words.join(" · ") };
    return <Source key={`s${at}`} projectId={projectId} q={q} n={n} cite={cite} spotIndex={at} sheetOf={sheetOf} option={one?.option || ""} />;
  });
  if (!cards.length && !refs.length) return null;
  return (
    <div className="qn-sources">
      <span className="set-label">{tx("Sources")}</span>
      {cards.length > 0 && <ul className="qn-src-grid">{cards}</ul>}
      {refs.length > 0 && <ul className="qn-refs">{refs.map(({ c, option }, i) => (
        <li key={i} title={tx("Cited reference (no drawn region to open)")}>
          <span className="qn-src-no">{sheetOf(c).no}</span>{sheetOf(c).title ? ` · ${sheetOf(c).title}` : ""}{c.ref && c.ref !== c.sheet_label ? ` · ${c.ref}` : ""}
          {c.text ? <span className="qn-refs-words"> — {option ? `${option}: ` : ""}“{c.text}”</span> : null}
        </li>
      ))}</ul>}
    </div>
  );
}

/** A question the estimator raises by hand: what is open, where it comes from (a sheet, note or spec paragraph — a
 *  question with no source is not ready to ask), and two answers; the first is what the estimate carries meanwhile. */
function AddQuestion({ onAdd, onCancel, busy }) {
  const [f, setF] = useState({ title: "", ref: "", a: "", b: "" });
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }));
  const ready = f.title.trim() && f.ref.trim() && f.a.trim() && f.b.trim();
  const submit = (e) => {
    e.preventDefault();
    if (!ready) return;
    onAdd({ title: f.title.trim(), citations: [{ ref: f.ref.trim() }], options: [{ key: "A", label: f.a.trim() }, { key: "B", label: f.b.trim() }],
      recommended: "A", carried: "A" });
  };
  return (
    <form className="qn-add" onSubmit={submit} aria-label={tx("Add a question")}>
      <label className="qn-add-f is-wide"><span>{tx("The question")}</span>
        <input className="ot-input" autoFocus value={f.title} onChange={set("title")} placeholder={tx("e.g. Is the low-roof parapet coping included in our scope?")} maxLength={200} /></label>
      <label className="qn-add-f is-wide"><span>{tx("Where it comes from")}</span>
        <input className="ot-input" value={f.ref} onChange={set("ref")} placeholder={tx("Sheet, note or spec paragraph, e.g. A121 note 4")} maxLength={200} /></label>
      <label className="qn-add-f"><span>{tx("Answer the estimate carries for now")}</span>
        <input className="ot-input" value={f.a} onChange={set("a")} placeholder={tx("e.g. Included")} maxLength={120} /></label>
      <label className="qn-add-f"><span>{tx("The other answer")}</span>
        <input className="ot-input" value={f.b} onChange={set("b")} placeholder={tx("e.g. By others")} maxLength={120} /></label>
      <div className="qn-add-act is-wide">
        <button type="button" className="ot-btn" onClick={onCancel}>{tx("Cancel")}</button>
        <button type="submit" className="ot-btn ot-btn-primary" disabled={!ready || busy} title={ready ? undefined : tx("Fill in the question, where it comes from and both answers")}>{tx("Add question")}</button>
      </div>
    </form>
  );
}

function QuestionCard({ projectId, q, n, onAnswer, onDelete, onSendAsRfi, openRfis, busy, onApplied, lines = [], rfis = [], onGo, sheetOf }) {
  const stage = questionStage(q, { rfis, lines });
  const touched = linesForQuestion(q, lines);
  const flagged = q.status === "decided" ? touched.filter((l) => (questionLineFlags([q], lines)).has(l.id)) : [];
  const [note, setNote] = useState(q.note || "");
  const storedNote = useRef(q.note || "");
  useEffect(() => {
    const previous = storedNote.current, next = q.note || "";
    setNote((draft) => draft === previous ? next : draft);
    storedNote.current = next;
  }, [q.note]);
  const decided = q.status === "decided";
  const spots = questionSpots(q).length;
  const tags = [...new Set(touched.map((l) => l.finish_tag).filter(Boolean))].join(", ");
  const untouched = (q.relates_to?.finish_tags || []).join(", ");
  return (
    // one line per question (2026-10-31): number, the question, its stage, what the estimate carries or the answer;
    // it opens in place (a deep link #questions/q/<id> opens it: the section reveal opens the <details> it lands on).
    // Opened (fix round H1): the question, what the estimate carries now, the options as one choice list, the sources
    // as sheet thumbnails, then the note and the two actions on one line.
    <details id={`decision-${q.id}`} data-section={`q/${q.id}`} data-activity-kind="question" data-activity-id={q.id} className="qn-card" data-stage={stage}>
      <summary className="qn-row">
        <span className="qn-no">{tx("Q")}{n}</span>
        <span className="qn-title">{q.title}{!q.reviewed && <span className="ot-badge no-dot is-info" title={tx("Raised by the Assistant — a draft until you answer it")}>{tx("Draft")}</span>}</span>
        <span className="qn-stage" data-stage={stage}>{QUESTION_STAGES.find(([k]) => k === stage)?.[1]}</span>
        <span className="qn-carry" data-decided={decided ? "" : undefined} title={decided ? tx("Answered: {{optionLabel}}", { optionLabel: optionLabel(q, q.choice) }) : tx("Carrying: {{optionLabel}}", { optionLabel: optionLabel(q, q.carried) })}>
          {decided ? tx("Answered: {{optionLabel}}", { optionLabel: optionLabel(q, q.choice) }) : tx("Carrying: {{optionLabel}}", { optionLabel: optionLabel(q, q.carried) })}</span>
        <Icon name="chevronDown" size={16} />
      </summary>
      <div className="qn-body">
        {q.context && <p className="qn-context">{q.context}</p>}

        {/* what the estimate carries now, and the lines the answer touches (never a silent no-op) */}
        <dl className="qn-now">
          <div>
            <dt>{tx("The estimate carries")}</dt>
            <dd>{optionLabel(q, q.carried) || tx("Nothing yet")}{decided && q.choice !== q.carried ? <span className="qn-now-ans">{tx("· answered")}{" "}{optionLabel(q, q.choice)}</span> : null}</dd>
          </div>
          <div>
            <dt>{tx("Lines")}</dt>
            <dd>
              {touched.length > 0
                ? (decided && flagged.length
                  ? <><Delta size="sm" count={flagged.length} changes={flagged.map((l) => l.item)} since={tx("the answer")} /><b>{plural(flagged.length, "line")}{" "}{tx("to check after the answer")}</b>{tags ? ` · ${tags}` : ""}</>
                  : <>{plural(touched.length, "estimate line")}{tags ? ` · ${tags}` : ""}</>)
                : untouched ? <><Tx k={"No line carries <0/> yet"} c={[untouched]} /></> : <>{tx("No estimate line yet")}</>}
              {onGo && touched.length > 0 && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("estimate", decided && flagged.length ? "answered" : `line/${touched[0].id}`)}>{decided && flagged.length ? tx("Check the lines") : tx("Open the lines")}</button>}
              {onGo && !touched.length && untouched && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onGo("takeoff", "scope")} title={tx("Where these tags get measured")}>{tx("Open the scope")}</button>}
            </dd>
          </div>
        </dl>

        {/* the options: one choice list; picking one answers, picking the answer again clears it */}
        <div className="qn-opts" role="radiogroup" aria-label={tx("Answer: {{title}}", { title: q.title })}>
          {(q.options || []).map((o) => {
            const picked = decided && q.choice === o.key;
            return (
              <button key={o.key} type="button" role="radio" aria-checked={picked} className="qn-opt" disabled={busy}
                onPointerDown={(event) => {
                  // The click saves choice + current note together. A blur
                  // autosave here disables this button before click arrives.
                  event.preventDefault();
                }}
                onClick={() => onAnswer(q, { choice: picked ? "" : o.key, note })}
                title={picked ? tx("Clear the answer (back to what the estimate carries)") : tx("Answer: {{label}}", { label: o.label })}>
                <span className="qn-opt-dot" aria-hidden="true">{picked && <Icon name="check" size={12} />}</span>
                <span className="qn-opt-text"><span className="qn-opt-label">{o.label}</span>{o.detail && <span className="qn-opt-detail">{o.detail}</span>}</span>
                <span className="qn-opt-tags">
                  {o.key === q.recommended && <span className="qn-tag">{tx("Recommended")}</span>}
                  {o.key === q.carried && <span className="qn-tag" data-carried="" title={tx("What the estimate uses until somebody answers")}>{tx("Carried now")}</span>}
                </span>
              </button>
            );
          })}
        </div>

        {q.changed_from_carried && <ApplyAnswer projectId={projectId} q={q} onApplied={onApplied} />}

        <Sources projectId={projectId} q={q} n={n} sheetOf={sheetOf} />

        <div className="qn-act">
          <textarea value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} rows={1} placeholder={tx("Note: what the PM said, why…")}
            aria-label={tx("Note for {{title}}", { title: q.title })}
            onBlur={() => { if (note !== (q.note || "")) onAnswer(q, { note }); }}
            className="ot-input ot-input-sm qn-note" />
          {note !== (q.note || "") && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => onAnswer(q, { note })}>{tx("Save note")}</button>}
          {spots > 0 && (
            <Link to={focusHref(projectId, q, n, 0)} className="ot-btn ot-btn-sm"
              title={tx("Step through every cited region of this question on the canvas")}><Tx k={"Show <0/> on the sheet"} c={[spots]} /></Link>
          )}
          {/* Only a person makes an RFI: from here, with the question, its references and what we carry filled in */}
          {q.rfi_id
            ? <button type="button" className="ot-btn ot-btn-sm" onClick={() => openRfis?.()} title={tx("This question went out as an RFI")}>{tx("RFI drafted · open RFIs")}</button>
            : onSendAsRfi && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => onSendAsRfi(q)}
                title={tx("Ask the GC or architect: makes an RFI from this question and opens its email (a draft in your mailbox by default)")}>{tx("Send as RFI")}</button>}
          <button type="button" className="ot-icon-btn qn-withdraw" onClick={() => onDelete(q)} disabled={busy} title={tx("Withdraw this question")} aria-label={tx("Withdraw this question")}>
            <Icon name="trash" size={16} /></button>
        </div>
        <p className="qn-meta">{[q.audience === "pm" ? "For the PM" : q.audience === "owner" ? "For the owner" : "For the estimator", raisedBy(q),
          decided && q.answered_by ? `answered by ${q.answered_by}` : ""].filter(Boolean).join(" · ")}</p>
      </div>
    </details>
  );
}

export default function DecisionsPanel({ projectId, onCounts, client = api, modelRevision, onSendAsRfi, openRfis, lines = [], rfis = [], onGo, onChanged, stageFilter = "", adding: addingProp, onAdding }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  // whether the Add a question form is open: the Questions view's tools hold it when they offer the button (DecisionsTab)
  const [addingOwn, setAddingOwn] = useState(false);
  const adding = addingProp ?? addingOwn;
  const setAdding = (v) => { setAddingOwn(v); onAdding?.(v); };
  const [limit, setLimit] = useListLimit(QUESTIONS_PAGE, stageFilter);
  const loadEpoch = useRef(0), queued = useRef(0), writes = useRef(Promise.resolve());
  // the sheet index, so a source reads "A631 · Finish schedule" and not only its number
  const [sheets, setSheets] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve(client.planIndex?.(projectId, true)).then((r) => { if (live) setSheets(r?.sheets || []); }).catch(() => { if (live) setSheets([]); });
    return () => { live = false; };
  }, [client, projectId]);
  // a citation's sheet as people name it: its number (the citation's, else the index's) and its title in sentence case
  const sheetOf = (cite) => {
    const s = (sheets || []).find((x) => x.sheet_id === cite.sheet_id) || (sheets || []).find((x) => cite.sheet_label && x.sheet_no === cite.sheet_label);
    return { no: cite.sheet_label || s?.sheet_no || (s?.page ? `Page ${s.page}` : "Sheet"), title: s?.title ? sentenceTitle(s.title) : "" };
  };

  const apply = (d) => { setData(d); onCounts?.(d.counts); onChanged?.(d); };
  useEffect(() => {
    if (queued.current) return;
    let live = true;
    const epoch = ++loadEpoch.current;
    setErr("");
    client.listQuestions(projectId).then((d) => { if (live && epoch === loadEpoch.current) apply(d); })
      .catch((e) => { if (live && epoch === loadEpoch.current) setErr(e.message); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId, modelRevision, loadAttempt]);

  function mutate(action) {
    queued.current += 1; loadEpoch.current += 1;
    setBusy(true); setErr("");
    // Blur may save a note just before an answer click. Keep both writes in order
    // and never allow an earlier question-list response to undo their receipts.
    const next = writes.current.then(action).then(apply).catch((e) => setErr(e.message)).finally(() => {
      queued.current -= 1;
      if (!queued.current) setBusy(false);
    });
    writes.current = next;
    return next;
  }

  async function answer(q, body) {
    await mutate(() => client.answerQuestion(projectId, q.id, body));
  }
  async function sendAsRfi(q) {
    await mutate(() => onSendAsRfi(q));
  }
  async function remove(q) {
    if (!await confirmDialog({ title: tx("Withdraw “{{title}}”?", { title: q.title }), body: tx("It leaves the Questions list; the estimate keeps what it carries now."),
      confirmLabel: tx("Withdraw"), tone: "danger" })) return;
    await mutate(() => client.deleteQuestion(projectId, q.id));
  }
  const reload = () => setLoadAttempt((n) => n + 1);

  if (!data) return <div style={{ color: "var(--ink-muted)", fontSize: 13 }}>{err
    ? <><p role="alert">{err}</p><button type="button" className="ot-btn" onClick={() => setLoadAttempt((n) => n + 1)}>{tx("Retry")}</button></>
    : tx("Loading questions…")}</div>;
  const { questions } = data;
  const inView = questions.map((q, i) => [q, i]).filter(([q]) => !stageFilter || questionStage(q, { rfis, lines }) === stageFilter);
  const wanted = (/q\/([^/?#]+)/.exec(typeof window !== "undefined" ? window.location.hash : "") || [])[1];
  const reach = Math.max(limit, wanted ? inView.findIndex(([q]) => q.id === decodeURIComponent(wanted)) + 1 : 0);

  return (
    <div>
      {err && <div role="alert" style={{ color: "var(--c-danger)", fontSize: 13, marginBottom: 8 }}>{err}</div>}
      {adding && <AddQuestion busy={busy} onCancel={() => setAdding(false)}
        onAdd={async (body) => {
          try { apply(await client.raiseQuestion(projectId, body, modelRevision)); setAdding(false); toast.success(tx("Question added. The estimate carries your first answer until it is decided."), { key: "q-add" }); }
          catch (e) { toast.error(e.message, { key: "q-add" }); }
        }} />}
      {questions.length === 0 ? (!adding &&
        <SetEmpty size="panel" drawing="search" title={tx("No questions yet")}
          body={tx("Calls the documents leave open land here with their sources; the estimate carries the recommended answer meanwhile.")}
          action={<button type="button" className="ot-btn ot-btn-primary" onClick={() => setAdding(true)}><Icon name="plus" size={15} />{tx("Add a question")}</button>}
        />
      ) : (
        <div className="qn-list">
          {inView.slice(0, reach).map(([q, i]) => (
            <QuestionCard key={q.id} projectId={projectId} q={q} n={i + 1} onAnswer={answer} onDelete={remove} busy={busy} lines={lines} rfis={rfis} onGo={onGo} sheetOf={sheetOf}
              onSendAsRfi={onSendAsRfi ? sendAsRfi : null} openRfis={openRfis} onApplied={reload} />
          ))}
          <ListMore shown={Math.min(reach, inView.length)} total={inView.length} page={QUESTIONS_PAGE} onLimit={setLimit} noun="questions" />
        </div>
      )}
    </div>
  );
}
