// Find in drawings — search every plan sheet's text for a finish code, room
// name or note, and open any match on the canvas framed and highlighted.
//
// The server searches (plan_search.py); lib/planSearch.js shapes the reply.
// Picking a match hands the canvas a focus walk over EVERY match (the
// Decisions evidence view), so ◀ ▶ on its bar steps through the rest without
// coming back here. Scanned pages have no text layer: the summary says how
// many were not searched instead of letting "no match" read as "not there".
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { groupHits, summaryLine } from "../lib/planSearch.js";
import { isPlanIndexerLocked } from "../lib/planContentGate.js";
import { PlanIndexerNote } from "./PaidFeatureLocked.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const DEBOUNCE_MS = 350;

export default function PlanSearch({ open, projectId, last, labelFor, onResult, onPick, onClose }) {
  const [q, setQ] = useState(last?.q || "");
  const [result, setResult] = useState(last || null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [locked, setLocked] = useState(false);   // 402: searching the drawings' text needs the Plan Indexer
  const [sel, setSel] = useState(0);
  const inputRef = useRef(null);
  const listRef = useRef(null);
  const seqRef = useRef(0);
  const ranRef = useRef(last?.q || "");

  useEffect(() => {
    if (!open) return;
    const t = setTimeout(() => { inputRef.current?.focus(); inputRef.current?.select(); }, 0);
    return () => clearTimeout(t);
  }, [open]);

  // Esc closes from anywhere in the dialog — capture phase, so the press never
  // also reaches the canvas (where Esc cancels a trace and drops a selection).
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); } };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [open, onClose]);

  async function run(text) {
    const needle = text.trim();
    if (!needle || !projectId) return;
    ranRef.current = needle;
    const seq = ++seqRef.current;
    setBusy(true); setErr("");
    try {
      const r = await api.planSearch(projectId, needle);
      if (seq !== seqRef.current) return;       // a newer search is in flight — this one is stale
      setResult(r); setSel(0); onResult?.(r);
    } catch (e) {
      if (seq !== seqRef.current) return;
      if (isPlanIndexerLocked(e)) { setLocked(true); setResult(null); return; }
      setErr(e?.message || tx("Search failed"));
    } finally {
      if (seq === seqRef.current) setBusy(false);
    }
  }

  // search as you type, once there is enough to mean something
  useEffect(() => {
    if (!open) return;
    const needle = q.trim();
    if (needle.length < 2 || needle === ranRef.current) return;
    const t = setTimeout(() => run(needle), DEBOUNCE_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, open]);

  const groups = useMemo(() => groupHits(result, labelFor), [result, labelFor]);
  const flat = useMemo(() => groups.flatMap((g) => g.matches.map((m) => m.idx)), [groups]);

  useEffect(() => {
    const el = listRef.current?.querySelector(`[data-idx="${flat[sel]}"]`);
    el?.scrollIntoView?.({ block: "nearest" });
  }, [sel, flat]);

  if (!open) return null;

  const pick = (idx) => { if (result) onPick(result, idx); };
  function onKeyDown(e) {
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, Math.max(0, flat.length - 1))); return; }
    if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); return; }
    if (e.key === "Enter") {
      e.preventDefault();
      // a fresh query searches first; on the results it already shows, ↵ opens the match
      if (q.trim() && q.trim() !== ranRef.current) run(q);
      else if (flat.length) pick(flat[sel]);
    }
  }

  const stale = result && q.trim() && q.trim() !== result.q;
  return (
    <div className="ot-overlay" style={{ alignItems: "flex-start", paddingTop: "10vh", zIndex: 220 }}
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="ot-dialog" role="dialog" aria-modal="true" aria-label={tx("Find in drawings")}
        style={{ width: "min(640px, 100%)", overflow: "hidden", display: "flex", flexDirection: "column" }}>
        <div style={{ borderBottom: "1px solid var(--ink-faint)", padding: "4px 16px", display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ color: "var(--ink-muted)", display: "inline-flex" }}><Icon name="search" size={18} /></span>
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={tx("Find a tag, room or note in every sheet…")}
            aria-label={tx("Find in drawings")}
            role="combobox" aria-expanded="true" aria-controls="ot-plansearch-list"
            aria-activedescendant={flat.length ? `ot-ps-${flat[sel]}` : undefined}
            style={{ flex: 1, minHeight: 50, border: "none", outline: "none", background: "transparent", font: "15px var(--f-body)", color: "var(--ink)" }}
          />
          {busy && <span className="ot-badge is-info is-live" style={{ flexShrink: 0 }}>{tx("Searching")}</span>}
          <span className="ot-kbd">{tx("Esc")}</span>
        </div>

        {locked && <div style={{ padding: "4px 16px", borderBottom: "1px solid var(--divider-soft)" }}>
          <PlanIndexerNote text={tx("Searching the drawings' text needs the Plan Indexer.")} /></div>}
        {!locked && (result || err) && (
          <div role="status" style={{ padding: "8px 16px", font: "12.5px/1.45 var(--f-body)", color: err ? "var(--c-danger)" : "var(--ink-muted)", borderBottom: "1px solid var(--divider-soft)", opacity: stale ? 0.6 : 1 }}>
            {err || summaryLine(result)}
          </div>
        )}

        <div ref={listRef} id="ot-plansearch-list" role="listbox" aria-label={tx("Matches")} style={{ maxHeight: 420, overflowY: "auto", padding: 6, opacity: stale ? 0.6 : 1 }}>
          {!result && !err && (
            <div style={{ padding: "26px 16px", textAlign: "center", font: "13.5px/1.5 var(--f-body)", color: "var(--ink-muted)" }}>
              <Tx k={"Searches the text of every plan sheet in this project — a tag like <0>P-2</0> or <1>E-101</1>, a room name, a keynote."} c={[<b />, <b />]} />
            </div>
          )}
          {groups.map((g) => (
            <div key={g.sheet_id}>
              <div className="ot-menu-label" style={{ display: "flex", alignItems: "center", gap: 8, paddingTop: 10 }}>
                <span style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={g.sheet_id}>{g.heading}</span>
                {g.superseded && <span className="ot-badge is-warning no-dot" title={tx("A later revision of this sheet is in the set")}>{tx("Superseded")}</span>}
                <span style={{ flexShrink: 0 }}>{g.count > g.matches.length ? `${g.matches.length} of ${g.count}` : g.count}</span>
              </div>
              {g.matches.map((m) => {
                const on = flat[sel] === m.idx;
                return (
                  <button key={m.idx} type="button" id={`ot-ps-${m.idx}`} data-idx={m.idx} role="option" aria-selected={on} tabIndex={-1}
                    className="ot-menu-item"
                    onClick={() => pick(m.idx)}
                    onMouseMove={() => { const k = flat.indexOf(m.idx); if (k !== sel) setSel(k); }}
                    style={{ background: on ? "var(--paper-shadow)" : undefined, minHeight: 36 }}>
                    <Icon name="document" size={15} />
                    <span style={{ flex: 1, minWidth: 0, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", font: "13px var(--f-body)" }}>
                      <Highlight text={m.text || tx("(match)")} needle={result?.q || ""} />
                    </span>
                    {on && <Icon name="arrowRight" size={15} />}
                  </button>
                );
              })}
            </div>
          ))}
        </div>

        <div style={{ borderTop: "1px solid var(--ink-faint)", padding: "9px 16px", display: "flex", gap: 16, font: "12px var(--f-body)", color: "var(--ink-muted)", background: "var(--paper-bright)" }}>
          <span><span className="ot-kbd">↑</span> <span className="ot-kbd">↓</span>{" "}{tx("to move")}</span>
          <span><span className="ot-kbd">↵</span>{" "}{tx("to open on the sheet")}</span>
          <span style={{ marginLeft: "auto" }}><span className="ot-kbd">◀</span> <span className="ot-kbd">▶</span>{" "}{tx("on the canvas walk every match")}</span>
        </div>
      </div>
    </div>
  );
}

// The match words in bold inside their line (case-insensitive, every occurrence).
function Highlight({ text, needle }) {
  const n = needle.trim();
  if (!n) return text;
  const lower = text.toLowerCase(), nl = n.toLowerCase();
  const out = [];
  let at = 0;
  for (let k = lower.indexOf(nl); k >= 0; k = lower.indexOf(nl, k + nl.length)) {
    if (k > at) out.push(text.slice(at, k));
    out.push(<b key={k} style={{ color: "var(--ink)" }}>{text.slice(k, k + n.length)}</b>);
    at = k + n.length;
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}
