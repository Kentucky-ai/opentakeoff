// SaveStatus — where the Send to Scope button used to be.
//
// The canvas has sent its own work since 2026-09-16 (lib/autosend.js); the button
// and its amber unsent count were the last thing asking an estimator to think
// about "scope". Drawing counts instantly now, and this line only says so:
// "Saved to estimate ✓ 12:04 PM" / "Saving…". It speaks up — and offers the one
// click — only when a person has to act: the held reconcile question ("is CPT7
// the same finish as one already in the estimate?"), which is never answered for
// him, or a send that failed. The wording is lib/suggestions.sendStatus (tested).
// A manual "Save to estimate now" stays in the ⋯ menu for recovery.
import React from "react";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";

const TONE = {
  ok: { color: "var(--c-positive)", border: "transparent", bg: "transparent" },
  busy: { color: "var(--ink-muted)", border: "transparent", bg: "transparent" },
  ask: { color: "var(--ink)", border: "var(--c-warning)", bg: "color-mix(in srgb, var(--c-warning) 22%, transparent)" },
  error: { color: "var(--c-danger)", border: "var(--c-danger)", bg: "transparent" },
  // a submitted bid (lib/bidLock.js): informational, never an alarm — nothing is wrong
  locked: { color: "var(--ink)", border: "var(--ink-faint)", bg: "transparent" },
  // teammates' unsent work (lib/suggestions.sendStatus `others`): a calm fact with a Send, never a spinner
  note: { color: "var(--ink)", border: "var(--ink-faint)", bg: "transparent" },
};

export default function SaveStatus({ status, onAction, compact = false }) {
  if (!status) return null;
  const t = TONE[status.tone] || TONE.busy;
  return (
    <span data-tour="send-to-scope" data-save-status={status.tone} role="status" aria-live="polite"
      title={status.detail || (status.tone === "ok"
        ? (status.short && status.short !== status.text ? status.text : tx("Everything you keep is in the estimate a few seconds after you stop editing — there's nothing to press."))
        : status.text)}
      style={{ display: "inline-flex", alignItems: "center", gap: 8, padding: status.action ? "3px 4px 3px 10px" : "6px 4px", border: `1px solid ${t.border}`, background: t.bg, color: t.color, borderRadius: 6, fontFamily: "var(--f-body)", fontSize: 12, fontWeight: 500, whiteSpace: "nowrap", lineHeight: 1 }}>
      {status.tone === "ask" && <Icon name="flag" size={12} />}
      {status.tone === "locked" && <Icon name="stamp" size={12} />}
      {status.tone === "ok" && <span className="cv-save-ok" aria-hidden="true"><Icon name="check" size={13} /></span>}
      <span className="cv-save-text" style={{ maxWidth: compact ? 210 : 360, overflow: "hidden", textOverflow: "ellipsis" }}>{compact && status.short ? status.short : status.text}</span>
      {status.action && (
        <button type="button" name={`save-status-${status.action}`} onClick={() => onAction?.(status.action)}
          style={{ padding: "5px 10px", border: "none", borderRadius: 5, background: status.tone === "error" ? "var(--c-danger)" : "var(--ink)", color: "var(--paper-bright)", cursor: "pointer", fontFamily: "var(--f-body)", fontSize: 12, fontWeight: 600 }}>
          {status.actionLabel}
        </button>
      )}
    </span>
  );
}
