// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
// see THIRD-PARTY-NOTICES.md.
// The Copy text receipt (ported from the open-source app, 2026-11-20): what went on the clipboard, that the page's text
// layer read it, and the first words to check against the sheet. If the clipboard refused the write, the receipt keeps
// the whole text in a read-only textarea with its own Copy button. Decisions live in lib/copyText.js; this is its face.
import React, { useRef, useState } from "react";
import { retryCopy, receiptKeyDown } from "../lib/copyText.js";
import { tx } from "../i18n/index.js";

export default function CopyTextReceipt({ receipt: r, onClose, onCopyPage, onCopied }) {
  const taRef = useRef(null);
  const [retryFailed, setRetryFailed] = useState(false);
  const retry = async () => {
    const ta = taRef.current;
    const ok = await retryCopy(r.text, {
      clipboard: typeof navigator !== "undefined" ? navigator.clipboard : undefined,
      select: () => { ta?.focus(); ta?.select(); },
      execCopy: () => document.execCommand("copy"),
    });
    if (ok) onCopied?.(); else setRetryFailed(true);
  };
  return (
    <div data-copy-receipt role={r.failed ? "dialog" : "status"} aria-label={tx("Copy text result")}
      style={{ width: 340, maxWidth: "calc(100vw - 20px)", background: "var(--paper, #fff)", border: `1px solid ${r.failed ? "var(--c-danger)" : "var(--ink-faint)"}`,
        boxShadow: "0 6px 18px rgba(0,0,0,.18)", fontSize: 12, color: "var(--ink)", marginTop: 6 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "baseline", padding: "6px 8px", borderBottom: "1px solid var(--ink-faint)" }}>
        <b style={{ color: r.failed ? "var(--c-danger)" : "var(--c-positive, #249268)" }}>{r.failed ? tx("Couldn't copy automatically — use Copy below") : tx("Copied")}</b>
        <span>{r.lineCount}{" "}{tx("line")}{r.lineCount === 1 ? "" : "s"}{r.scope === "page" ? " " + tx("· whole page") : ""}</span>
        <span style={{ marginLeft: "auto", color: "var(--ink-muted)" }}>{r.reader}{r.skipped > 0 ? " " + tx("· {{skipped}} rotated left out", { skipped: r.skipped }) : ""}</span>
        <button type="button" onClick={onClose} title={tx("Close")} aria-label={tx("Close")} style={{ background: "none", border: "none", cursor: "pointer", padding: 0 }}>×</button>
      </div>
      {r.failed ? (
        <div style={{ padding: "6px 8px", display: "flex", flexDirection: "column", gap: 6 }}>
          <textarea ref={taRef} readOnly value={r.text} aria-label={tx("Copied text")} onFocus={(e) => e.currentTarget.select()} onKeyDown={(e) => receiptKeyDown(e, onClose)}
            style={{ fontFamily: "var(--font-mono, monospace)", fontSize: 11, width: "100%", boxSizing: "border-box", height: 120, resize: "none" }} />
          {retryFailed && <span>{tx("This page can't write to the clipboard. The text is selected: press ⌘C / Ctrl+C.")}</span>}
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="ot-btn ot-btn-sm" onClick={retry}>{tx("Copy")}</button>
            <button type="button" className="ot-btn ot-btn-sm" onClick={onClose}>{tx("Close")}</button>
          </div>
        </div>
      ) : (
        <div data-copy-preview style={{ fontFamily: "var(--font-mono, monospace)", fontSize: 11, padding: "6px 8px", whiteSpace: "pre-wrap", wordBreak: "break-word", maxHeight: 110, overflow: "hidden", lineHeight: 1.5 }}>{r.preview}</div>
      )}
      {r.scope === "box" && (
        <div style={{ padding: "0 8px 6px" }}>
          <button type="button" name="copy-page-text" className="ot-btn ot-btn-sm" onClick={() => onCopyPage?.(r.key)}>{tx("Copy page text")}</button>
        </div>
      )}
    </div>
  );
}
