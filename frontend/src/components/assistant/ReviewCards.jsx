// Review inside the chat. ChangeSetCard: the assistant's suggested takeoff on a sheet, kept or dismissed one by one or
// together through the open canvas's own Keep / Dismiss (lib/proposalReview.js), so the saved result is exactly what
// the canvas would save. Rows are grouped by condition with their own subtotal (a header never adds SF to EA), a row
// highlights its shape on the plan on hover and zooms to it on click, and the row buttons are always visible
// (audit #60, #62). QuestionCard: an uncertainty a tool result raised, answered with one click (the choice is sent as
// the next message) or turned into an RFI draft.
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { proposalGroups, proposalSummary, requestProposals } from "../../lib/proposalReview.js";
import { REVIEW, plural } from "../../lib/vocabulary.js";
import { Ico } from "./icons.jsx";
import "../../styles/review.css";
import { tx, appLocale } from "../../i18n/index.js";

const fmt = (q) => (q == null ? "" : Number(q).toLocaleString(appLocale(), { maximumFractionDigits: q >= 100 ? 0 : 2 }));
const SHOWN = 12;   // rows before "Show all N"; groups always show their header and subtotal

export function ChangeSetCard({ link, projectId, busy, onOpenCanvas, skipped }) {
  const sheet = (link.sheet_id || "").replace(/\.pdf(#|$)/i, "$1");
  const [items, setItems] = useState(null);     // null: no canvas for this project is open
  const [all, setAll] = useState(false);
  const [note, setNote] = useState("");
  const [confirmDismiss, setConfirmDismiss] = useState(false);
  const [expanded, setExpanded] = useState(false);   // one line and one action until the person opens it
  const refresh = useCallback(() => setItems(requestProposals(projectId, "list", { sheetId: link.sheet_id || "" })), [projectId, link.sheet_id]);
  useEffect(() => {
    refresh();
    const again = () => setTimeout(refresh, 50);
    window.addEventListener("otp:assistant-wrote", again);
    window.addEventListener("focus", again);
    return () => { window.removeEventListener("otp:assistant-wrote", again); window.removeEventListener("focus", again); };
  }, [refresh, busy]);
  const act = (op, ids) => {
    const r = requestProposals(projectId, op, { ids });
    if (!r) { setNote(tx("Open the sheet to review these suggestions.")); return; }
    if (r.refused) { setNote(r.refused); return; }
    setNote(op === "accept" ? tx("Kept {{done}}. Undo is on the canvas.", { done: r.done }) : tx("Dismissed {{done}}. Undo is on the canvas.", { done: r.done }));
    setConfirmDismiss(false);
    setTimeout(refresh, 60);   // the canvas commits its state on the next render
  };
  // hover highlights the shape on the plan; a click opens its sheet and zooms to it
  const locate = (ids, zoom) => requestProposals(projectId, "locate", { ids, zoom });
  const open = () => onOpenCanvas(link.sheet_id);
  const notAdded = skipped ? skipped.q.detail.length || 1 : 0;
  if (!items) {
    const card = (
      <button type="button" className="as-link-card" onClick={open}>
        <span className="as-link-ico">{Ico.canvas(16)}</span>
        <span><strong>{plural(link.count || 0, "suggestion")}{" "}{tx("to review")}</strong><small>{tx("Open the sheet to keep or dismiss them")}{sheet ? ` · ${sheet}` : ""}</small></span>
      </button>
    );
    return skipped ? <div className="as-review-stack">{card}<QuestionCard {...skipped} /></div> : card;
  }
  const sum = proposalSummary(items);
  if (!items.length) {
    return (
      <div className="as-review as-review-done" data-testid="change-set">
        <span className="as-review-ico">{Ico.check(14)}</span>
        <span><strong>{tx("Nothing left to review")}{sheet ? ` on ${sheet}` : ""}</strong><small>{note || tx("Every suggestion from this request was kept or dismissed. Only kept takeoff reaches the estimate.")}</small>
          <Link className="as-review-next" to={`/projects/${encodeURIComponent(projectId)}#estimate`}>{tx("Open the estimate →")}</Link></span>
        {skipped && <QuestionCard {...skipped} inCard />}
      </div>
    );
  }
  const groups = proposalGroups(items);
  const unflagged = items.filter((i) => i.band !== "review").map((i) => i.id);
  // the header names the groups, never a sum across units ("3 conditions", not "1,240 SF · 34 EA")
  const headline = [plural(groups.length, "condition"), sheet, sum.flagged ? `${sum.flagged} to check` : "", notAdded ? `${plural(notAdded, "room")} not added` : ""].filter(Boolean).join(" · ");
  let budget = all ? Infinity : SHOWN;
  return (
    <section className="as-review" aria-label={tx("Suggested takeoff to review")} data-testid="change-set" data-expanded={expanded || undefined}>
      <header className="as-review-head">
        <span className="as-review-title"><strong>{plural(sum.total, "suggestion")}</strong><span>{headline}</span></span>
        {!expanded && (sum.flagged
          ? <button type="button" className="as-btn as-btn-primary" onClick={() => setExpanded(true)} aria-expanded={false}>{REVIEW.review}</button>
          : <button type="button" className="as-btn as-btn-primary" onClick={() => act("accept", unflagged)}>{REVIEW.keepAll}</button>)}
        {!expanded && !sum.flagged && <button type="button" className="as-link-btn" onClick={() => setExpanded(true)} aria-expanded={false}>{tx("See each")}</button>}
        {expanded && <button type="button" className="as-link-btn" onClick={() => setExpanded(false)} aria-expanded>{tx("Hide")}</button>}
      </header>
      {expanded && (
        <>
          {groups.map((g) => {
            if (budget <= 0) return null;
            const rows = g.items.slice(0, budget);
            budget -= rows.length;
            return (
              <div key={g.key} className="rv-chat-group" data-review-group={g.tag}>
                <div className="rv-chat-group-head">
                  <span className="rv-swatch" style={{ borderColor: g.color || undefined }} aria-hidden />
                  <strong>{g.tag}</strong>
                  <span>{g.items.length}{g.flagged ? " " + tx("· {{flagged}} to check", { flagged: g.flagged }) : ""}</span>
                  <span className="rv-chat-group-qty">{g.mixed ? "" : `${fmt(g.qty)} ${g.unit}`}</span>
                </div>
                <ul className="as-review-list">
                  {rows.map((i) => (
                    <li key={i.id} data-band={i.band} onMouseEnter={() => locate([i.id], false)}>
                      <button type="button" className="as-review-main rv-chat-locate" onClick={() => locate([i.id], true)}
                        title={tx("Show it on the plan")} aria-label={tx("Show {{tag}} {{v1}} on the plan", { tag: i.tag, v1: i.label || "" })}>
                        <span className="as-review-what">{i.label ? (/^\d/.test(String(i.label)) ? tx("Room {{label}}", { label: i.label }) : i.label) : i.sheet}</span>
                        {i.flags.length > 0 && <small className="as-review-flag">{i.flags.join(" · ")}</small>}
                      </button>
                      <span className="as-review-qty">{i.qty != null ? `${fmt(i.qty)} ${i.unit}` : ""}</span>
                      <span className="as-review-acts rv-always">
                        <button type="button" className="as-row-btn" onClick={() => act("accept", [i.id])} aria-label={`${REVIEW.keep} ${i.tag} ${i.label}`} title={REVIEW.keep}>{Ico.check(14)}</button>
                        <button type="button" className="as-row-btn" onClick={() => act("reject", [i.id])} aria-label={`${REVIEW.dismiss} ${i.tag} ${i.label}`} title={REVIEW.dismiss}>{Ico.close(12)}</button>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
          {items.length > SHOWN && <button type="button" className="as-link-btn" onClick={() => setAll(!all)}>{all ? tx("Show fewer") : tx("Show all {{length}}", { length: items.length })}</button>}
          <footer className="as-review-foot">
            {unflagged.length > 0 && <button type="button" className="as-btn as-btn-primary" onClick={() => act("accept", unflagged)}
              title={tx("Keep every suggestion with no review flag; flagged ones stay for you")}>{REVIEW.keep} {unflagged.length}{" "}{tx("unflagged")}</button>}
            <button type="button" className="as-btn as-btn-quiet" onClick={open}>{tx("Open on canvas")}</button>
            <span className="as-review-gap" />
            {confirmDismiss
              ? <button type="button" className="as-link-btn as-review-danger" onClick={() => act("reject", items.map((i) => i.id))}>{REVIEW.dismissAll} {items.length}?</button>
              : <button type="button" className="as-link-btn" onClick={() => setConfirmDismiss(true)}>{REVIEW.dismissAll}…</button>}
          </footer>
        </>
      )}
      {skipped && <QuestionCard {...skipped} inCard />}
      {note && <p className="as-review-note" role="status">{note}</p>}
    </section>
  );
}

export function QuestionCard({ q, busy, onChip, answered, onAnswered, inCard = false }) {
  const [open, setOpen] = useState(false);
  const send = (c) => { onAnswered?.(q.id); onChip(c.reply, c); };   // the choice itself: its action runs in the app (Turn.jsx)
  // a single withheld room's sentence already says why; its raw reason adds nothing for the person
  const withheld = q.id.startsWith("withheld:");
  const showDetail = q.detail.length > (withheld ? 1 : 0);
  const whyLabel = withheld ? tx("Why, room by room") : tx("Details");
  const choices = [...q.choices, ...(q.rfi ? [{ label: tx("Draft an RFI"), reply: `Draft an RFI about this, for my review before anything is sent: ${q.text} Cite the sheets.` }] : [])];
  return (
    <section className={`as-question${inCard ? " as-question-in" : ""}`} aria-label={tx("A question for you")} data-testid="question-card" data-answered={answered || undefined}>
      <p className="as-question-text">{q.text}
        {showDetail && <> <button type="button" className="as-link-btn" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? tx("Hide") : whyLabel}</button></>}</p>
      {open && <ul className="as-question-detail">{q.detail.map((d, i) => <li key={i}>{d}</li>)}</ul>}
      <div className="as-question-choices" role="group" aria-label={tx("Answer")}>
        {choices.map((c) => <button key={c.label} type="button" className="as-choice" disabled={busy || answered} onClick={() => send(c)}>{c.label}</button>)}
      </div>
    </section>
  );
}
