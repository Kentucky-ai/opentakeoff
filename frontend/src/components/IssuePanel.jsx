// Issue Desk — per-sheet issue workspace inside the Takeoff Canvas.
// Groups every flag/RFI/code/risk by plan sheet, gives each a live status the
// estimator resolves/dismisses, and lets them correct a hallucination or add
// context inline — never leaving the page. Every change is a stored training record
// (backend writes it to the training corpus). Build-order 1–3 of ISSUE_DESK_SPEC.

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const KIND_LABEL = { rfi: "RFI", spec_gap: tx("SPEC GAP"), code: "CODE", risk: "RISK", flag: "FLAG" };
const PRIORITY_DOT = { blocking: "var(--c-danger)", high: "var(--c-warning)", nice_to_have: "var(--text-faint)" };
const CLEARED = new Set(["resolved", "dismissed"]);

// loose sheet-code match (e.g. "17-A-160-FINISH PLAN.pdf" ↔ "A-160 Finish Schedule")
function sheetCode(s) {
  const m = String(s || "").toUpperCase().match(/[A-Z]{1,3}-?\d{2,3}/);
  return m ? m[0].replace("-", "") : "";
}

function IssueCard({ issue, busy, onAction }) {
  const [mode, setMode] = useState(null); // "note" | "correct" | null
  const [draft, setDraft] = useState("");
  const cleared = CLEARED.has(issue.status);

  const open = (m) => { setMode(m); setDraft(m === "correct" ? issue.text : ""); };
  const submit = () => {
    if (!draft.trim()) return;
    onAction(mode === "note" ? { action: "add_note", note: draft } : { action: "edit_text", text: draft });
    setMode(null); setDraft("");
  };

  return (
    <div style={{ border: "1px solid var(--ink-faint)", borderRadius: 10, padding: "10px 12px", marginBottom: 8, background: cleared ? "var(--paper-bright)" : "var(--paper-cream)", opacity: cleared ? 0.7 : 1 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 5, flexWrap: "wrap" }}>
        <span style={{ width: 8, height: 8, borderRadius: 8, background: PRIORITY_DOT[issue.priority] || "var(--text-faint)" }} title={issue.priority} />
        <span style={{ fontSize: 9.5, fontWeight: 700, letterSpacing: 0.5, color: "var(--ink-muted)" }}>{KIND_LABEL[issue.kind] || issue.kind.toUpperCase()}</span>
        {(issue.indicators || []).map((ind) => (
          <span key={ind} style={{ fontSize: 9.5, background: "var(--paper-shadow)", borderRadius: 4, padding: "1px 5px", color: "var(--ink-muted)" }}>{ind}</span>
        ))}
        <span style={{ marginLeft: "auto", fontSize: 9.5, fontWeight: 700, color: cleared ? "var(--c-positive)" : "var(--c-danger)" }}>{issue.status.replace("_", " ")}</span>
      </div>
      <div style={{ fontSize: 12.5, lineHeight: 1.35, color: "var(--ink)" }}>{issue.text}</div>
      {issue.original_text && issue.original_text !== issue.text && (
        <div style={{ fontSize: 10.5, color: "var(--text-faint)", marginTop: 3 }}>{tx("was:")}{" "}{issue.original_text}</div>
      )}
      {(issue.notes || []).map((n, i) => (
        <div key={i} style={{ fontSize: 11, color: "var(--ink-secondary)", marginTop: 4, paddingLeft: 8, borderLeft: "2px solid var(--ink-faint)" }}>📝 {n.text}{n.by ? <span style={{ color: "var(--text-faint)" }}> — {n.by}</span> : null}</div>
      ))}

      {mode && (
        <div style={{ marginTop: 6 }}>
          <textarea autoFocus value={draft} onChange={(e) => setDraft(e.target.value)} rows={mode === "correct" ? 3 : 2}
            placeholder={mode === "note" ? tx("Add context…") : tx("Corrected text…")}
            style={{ width: "100%", fontSize: 12, padding: 6, borderRadius: 6, border: "1px solid var(--ink-faint)", boxSizing: "border-box" }} />
          <div style={{ display: "flex", gap: 6, marginTop: 4 }}>
            <button onClick={submit} disabled={busy} style={btn(true)}>{tx("Save")}</button>
            <button onClick={() => setMode(null)} style={btn(false)}>{tx("Cancel")}</button>
          </div>
        </div>
      )}

      {!mode && (
        <div style={{ display: "flex", gap: 8, marginTop: 7, flexWrap: "wrap" }}>
          {cleared ? (
            <Act disabled={busy} onClick={() => onAction({ action: "set_status", status: "open" })}>{tx("Reopen")}</Act>
          ) : (
            <>
              <Act disabled={busy} onClick={() => onAction({ action: "resolve" })}>{tx("Resolve")}</Act>
              <Act disabled={busy} onClick={() => onAction({ action: "dismiss" })}>{tx("Dismiss")}</Act>
              <Act disabled={busy} onClick={() => open("note")}>{tx("Add note")}</Act>
              <Act disabled={busy} onClick={() => open("correct")}>{tx("Correct")}</Act>
              <Act disabled={busy} onClick={() => onAction({ action: "request_reread" })}>{tx("Re-read")}</Act>
            </>
          )}
        </div>
      )}
    </div>
  );
}

const Act = ({ children, ...p }) => (
  <button {...p} style={{ fontSize: 11, color: "var(--cobalt)", background: "none", border: "none", padding: 0, cursor: "pointer" }}>{children}</button>
);
const btn = (primary) => ({ fontSize: 11, padding: "4px 10px", borderRadius: 6, cursor: "pointer", border: primary ? "none" : "1px solid var(--ink-faint)", background: primary ? "var(--c-warning)" : "transparent", color: primary ? "var(--paper-cream)" : "inherit" });
const tab = (active) => ({ fontSize: 13, fontWeight: 700, padding: "2px 4px", border: "none", borderBottom: active ? "2px solid var(--c-warning)" : "2px solid transparent", background: "none", color: active ? "var(--ink)" : "var(--text-faint)", cursor: "pointer" });

const ACTION_LABEL = { resolve: "resolved", dismiss: "dismissed", set_status: "status", add_note: "noted", edit_text: "corrected", request_reread: tx("re-read queued") };

function ReviewList({ projectId }) {
  const [rows, setRows] = useState([]);
  const [status, setStatus] = useState("loading");
  useEffect(() => {
    setStatus("loading");
    api.changes(projectId, "7d")
      .then((r) => { setRows(r.changes || []); setStatus("ready"); })
      .catch(() => setStatus("error"));
  }, [projectId]);
  if (status === "loading") return <div style={{ fontSize: 12, color: "var(--text-faint)" }}>{tx("Loading changes…")}</div>;
  if (status === "error") return <div style={{ fontSize: 12, color: "var(--c-danger)" }}>{tx("Couldn't load changes.")}</div>;
  if (!rows.length) return <div style={{ fontSize: 12, color: "var(--text-faint)" }}>{tx("No changes in the last 7 days.")}</div>;
  return (
    <div>
      <div style={{ fontSize: 11, color: "var(--text-faint)", marginBottom: 8 }}>{rows.length} {" "}<Tx k={"change<0/> · last 7 days"} c={[rows.length === 1 ? "" : "s"]} /></div>
      {rows.slice().reverse().map((r, i) => (
        <div key={i} style={{ border: "1px solid var(--ink-faint)", borderRadius: 8, padding: "8px 10px", marginBottom: 6, background: "var(--paper-cream)" }}>
          <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 3 }}>
            <span style={{ fontSize: 9.5, fontWeight: 700, color: "var(--ink-muted)" }}>{(r.kind || "").toUpperCase()}</span>
            <span style={{ fontSize: 11, fontWeight: 600, color: "var(--c-warning)" }}>{ACTION_LABEL[r.action] || r.action}</span>
            {r.applied === false && <span style={{ fontSize: 9.5, color: "var(--c-danger)" }}>{tx("queued")}</span>}
            <span style={{ marginLeft: "auto", fontSize: 9.5, color: "var(--text-faint)" }}>{(r.ts || "").slice(5, 16).replace("T", " ")}</span>
          </div>
          <div style={{ fontSize: 11.5, color: "var(--ink)" }}>
            {r.sheet && r.sheet !== "Unassigned" ? <span style={{ color: "var(--text-faint)" }}>{r.sheet} · </span> : null}
            {r.was ? <span style={{ textDecoration: "line-through", color: "var(--text-faint)" }}>{String(r.was).slice(0, 60)}</span> : null}
            {r.was && r.changed_to ? " → " : ""}
            {r.changed_to ? <span>{String(r.changed_to).slice(0, 80)}</span> : null}
          </div>
          {r.reason ? <div style={{ fontSize: 10.5, color: "var(--ink-secondary)", marginTop: 2 }}>{tx("reason:")}{" "}{r.reason}</div> : null}
        </div>
      ))}
    </div>
  );
}

export default function IssuePanel({ projectId, activeSheet, onClose }) {
  const [sheets, setSheets] = useState([]);
  const [status, setStatus] = useState("loading");
  const [err, setErr] = useState("");
  const [collapsed, setCollapsed] = useState({});
  const [busy, setBusy] = useState("");
  const [view, setView] = useState("issues"); // issues | review

  const load = useCallback(() => {
    setStatus("loading");
    api.issues(projectId, "sheet")
      .then((r) => { setSheets(r.sheets || []); setStatus("ready"); })
      .catch((e) => { setErr(String(e.message || e)); setStatus("error"); });
  }, [projectId]);

  useEffect(() => { load(); }, [load]);

  const activeCode = sheetCode(activeSheet);
  const totalOpen = useMemo(() => sheets.reduce((n, s) => n + s.open_count, 0), [sheets]);

  const act = (issueId, body) => {
    setBusy(issueId);
    api.patchIssue(projectId, issueId, body)
      .then(() => load())
      .catch((e) => setErr(String(e.message || e)))
      .finally(() => setBusy(""));
  };

  return (
    <div className="cv-issues-panel" role="region" aria-label={tx("Issues and review")} style={{ width: 340, flexShrink: 0, borderLeft: "1px solid var(--ink-faint)", background: "var(--paper-bright)", height: "100%", overflowY: "auto", padding: "12px 12px 40px" }}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
        <button onClick={() => setView("issues")} style={tab(view === "issues")}>{tx("Issues")}</button>
        <button onClick={() => setView("review")} style={tab(view === "review")}>{tx("Review")}</button>
        {view === "issues" && <span style={{ fontSize: 11, background: totalOpen ? "var(--c-warning)" : "var(--text-faint)", color: "var(--accent-contrast)", borderRadius: 10, padding: "1px 8px" }}>{totalOpen}{" "}{tx("open")}</span>}
        {view === "issues" && <button onClick={load} title={tx("Refresh")} style={{ marginLeft: "auto", border: "none", background: "none", cursor: "pointer", fontSize: 13 }}>↻</button>}
        {onClose && <button onClick={onClose} title={tx("Close")} style={{ marginLeft: view === "issues" ? 0 : "auto", border: "none", background: "none", cursor: "pointer", fontSize: 14 }}>✕</button>}
      </div>

      {view === "review" && <ReviewList projectId={projectId} />}

      {view === "issues" && status === "loading" && <div style={{ fontSize: 12, color: "var(--text-faint)" }}>{tx("Loading issues…")}</div>}
      {view === "issues" && status === "error" && <div style={{ fontSize: 12, color: "var(--c-danger)" }}>{err}</div>}
      {view === "issues" && status === "ready" && sheets.length === 0 && <div style={{ fontSize: 12, color: "var(--text-faint)" }}>{tx("No issues — run a parse first, or all clear.")}</div>}

      {view === "issues" && status === "ready" && sheets.map((g) => {
        const isActive = activeCode && sheetCode(g.sheet) === activeCode;
        const isCollapsed = collapsed[g.sheet] ?? (!isActive && g.open_count === 0);
        const openIssues = g.issues.filter((i) => !CLEARED.has(i.status));
        const clearedIssues = g.issues.filter((i) => CLEARED.has(i.status));
        return (
          <div key={g.sheet} style={{ marginBottom: 12, border: isActive ? "1px solid var(--c-warning)" : "1px solid transparent", borderRadius: 10, padding: isActive ? 6 : 0 }}>
            <div onClick={() => setCollapsed((c) => ({ ...c, [g.sheet]: !isCollapsed }))}
              style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer", padding: "4px 2px" }}>
              <span style={{ fontSize: 11 }}>{isCollapsed ? "▸" : "▾"}</span>
              <span style={{ fontSize: 12.5, fontWeight: 600, color: isActive ? "var(--c-warning)" : "var(--ink)" }}>{g.sheet}</span>
              <span style={{ fontSize: 10.5, color: "var(--text-faint)" }}>{g.open_count}{" "}{tx("open")}{g.cleared_count ? " " + tx("· {{cleared_count}} cleared", { cleared_count: g.cleared_count }) : ""}</span>
              {isActive && <span style={{ marginLeft: "auto", fontSize: 9.5, color: "var(--c-warning)", fontWeight: 700 }}>{tx("VIEWING")}</span>}
            </div>
            {!isCollapsed && (
              <div style={{ paddingTop: 4 }}>
                {openIssues.map((iss) => <IssueCard key={iss.id} issue={iss} busy={busy === iss.id} onAction={(b) => act(iss.id, b)} />)}
                {clearedIssues.length > 0 && (
                  <details style={{ marginTop: 2 }}>
                    <summary style={{ fontSize: 11, color: "var(--text-faint)", cursor: "pointer" }}>{tx("Cleared (")}{clearedIssues.length})</summary>
                    <div style={{ paddingTop: 6 }}>
                      {clearedIssues.map((iss) => <IssueCard key={iss.id} issue={iss} busy={busy === iss.id} onAction={(b) => act(iss.id, b)} />)}
                    </div>
                  </details>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
