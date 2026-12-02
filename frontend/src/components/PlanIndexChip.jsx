// Plan-set index status in the gallery header — and the schedules it found.
//
// The backend reads every page of every discipline when plans arrive
// (backend/plan_index.py): sheet numbers, titles, drawn scales, the text and
// CAD lettering search runs on, and the set-wide sheet graph (schedules, rooms,
// tags). This chip says where that stands ("Reading sheets 20/51", "51 pages
// read · 23 schedules"), lists what could not be read with "Re-read these pages"
// and "Open page" (components/UnreadPages.jsx, UX audit #9), and lists the
// schedules it found — click one to open its sheet. It also hands the gallery
// the sheet numbers and scales the index read, so a card is labelled before its
// thumbnail is ever rasterized.
import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { planIndexStatus, unreadGroups } from "../lib/planIndexStatus.js";
import UnreadPages from "./UnreadPages.jsx";
import { useMarketplaceOpen } from "../lib/marketplace.js";
import PaidFeatureLocked, { indexerLocked, indexLockDetail, paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { tx } from "../i18n/index.js";
export default function PlanIndexChip({ projectId, index: idx, onOpenSheet, onOpenSchedule, labelOf }) {
  const status = planIndexStatus(idx, labelOf);
  const [open, setOpen] = useState(false);
  const market = useMarketplaceOpen();
  const [tables, setTables] = useState(null);
  // The schedules, rooms, tags and callouts come from the Plan Indexer (a Kentucky AI paid feature): without it the
  // summary says "locked" (or the graph answers 402) and the list says so instead of "No schedules found".
  const [lockDetail, setLockDetail] = useState(null);
  const locked = indexerLocked(idx) || !!lockDetail;
  useEffect(() => {
    setTables(null); setLockDetail(null);
    if (!open || !projectId || idx?.state !== "ready" || indexerLocked(idx)) return;
    let alive = true;
    api.sheetGraph(projectId, { part: "summary" }).then((r) => { if (alive) setTables(r.tables || []); })
      .catch((e) => { if (!alive) return; if (paidFeatureOf(e)) setLockDetail(paidFeatureOf(e)); setTables([]); });
    return () => { alive = false; };
  }, [open, projectId, idx]);

  if (!status || (status.locked && !market)) return null;   // no Indexer chip until the Marketplace opens
  const g = idx.state === "ready" && !indexerLocked(idx) ? idx.graph : null;
  const busy = idx.state === "indexing" || idx.state === "stale";
  const trouble = unreadGroups(idx, labelOf).filter((x) => x.whole || x.pages.some((p) => !p.minor));
  const troublePages = trouble.reduce((n, x) => n + (x.whole ? 1 : x.pages.filter((p) => !p.minor).length), 0);
  const text = status.busy
    ? `${status.stageLabel}${status.determinate ? ` ${status.done}/${status.total}` : ""}`
    : status.ready && !status.noSchedules ? status.message : status.title;

  return (
    <span style={{ position: "relative" }}>
      <button type="button" data-tour="plan-index" data-plan-index={idx.state} onClick={() => setOpen((v) => !v)} aria-expanded={open}
        title={busy
          ? tx("The Plan Indexer is reading every sheet: sheet numbers, scales, text and schedules. Search and the gallery use it as soon as it's done.")
          : status.locked ? tx("Without the Plan Indexer the sheets are named from the file and page, and nothing on them is read")
          : tx("Every sheet, indexed by the Plan Indexer when the plans arrived: sheet numbers, scales, searchable text, and the schedules, rooms and tags across the set")}
        style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: `1px solid ${status.warning ? "var(--c-danger)" : "var(--ink-faint)"}`, background: "transparent", color: busy ? "var(--ink-muted)" : "var(--ink)", cursor: "pointer", fontFamily: "var(--f-body)", fontSize: 11.5 }}>
        <Icon name={status.warning ? "warning" : "search"} size={12} />{text.replace(/\.$/, "")}{troublePages ? " " + tx("· {{troublePages}} to re-read", { troublePages }) : ""}
      </button>
      {open && (
        <div role="dialog" aria-label={tx("Plan-set index")} data-plan-index-panel
          style={{ position: "absolute", right: 0, top: "calc(100% + 6px)", zIndex: 60, width: 400, maxHeight: 480, overflow: "auto", background: "var(--paper-bright)", border: "1px solid var(--ink)", boxShadow: "0 8px 24px rgba(0,0,0,.18)", padding: 12, fontFamily: "var(--f-body)", fontSize: 12, color: "var(--ink)" }}>
          <div className="ot-section-title" style={{ marginBottom: 6 }}>{tx("Sheet index")}</div>
          {status.locked ? <PaidFeatureLocked feature="plan_indexer" detail={indexLockDetail(idx)} compact /> : <>
          <div style={{ color: "var(--ink-muted)", lineHeight: 1.5 }}>
            {status.message}
            {idx.shx_labels ? " " + tx("{{shx_labels}} labels read from drawn CAD lettering.", { shx_labels: idx.shx_labels }) : ""}
            {g ? " " + tx("{{rooms}} room tags, {{tags}} tags, {{callouts}} detail callouts found.", { rooms: g.rooms, tags: g.tags, callouts: g.callouts }) : ""}
          </div>
          {status.note && <div data-plan-index-note style={{ marginTop: 6, color: "var(--ink-muted)", lineHeight: 1.5 }}>{status.note}</div>}
          {(idx.files || []).map(file => (
            <div key={file.sha256} style={{ marginTop: 6 }}>
              <b>{file.name}</b>{file.superseded_by ? " " + tx("(replaced by a newer upload)") : ""}: {file.error ? tx("could not be read") : file.indexed ? `${file.pages} page${file.pages === 1 ? "" : "s"} read` : `${file.pages_read || 0}/${file.pages || "…"} pages`}
              {file.reading_degraded && " " + tx("· read in the basic mode")}
            </div>
          ))}
          {!busy && (trouble.length > 0 || idx.state === "error") && (
            <>
              <div className="ot-section-title" style={{ margin: "12px 0 4px" }}>{tx("Needs a look")}</div>
              <UnreadPages projectId={projectId} index={idx} labelOf={labelOf} compact minor={false}
                onOpenPage={(key) => { setOpen(false); onOpenSheet?.(key); }} />
            </>
          )}
          <div className="ot-section-title" style={{ margin: "12px 0 4px" }}>{tx("Schedules")}{g ? ` (${g.tables})` : ""}</div>
          {busy && <div style={{ color: "var(--ink-muted)" }}>{tx("Listed when the index finishes.")}</div>}
          {locked && !busy && <PaidFeatureLocked feature="plan_indexer" detail={lockDetail || indexLockDetail(idx)} compact />}
          {!locked && idx.state === "ready" && tables === null && <div style={{ color: "var(--ink-muted)" }}>{tx("Loading…")}</div>}
          {!locked && idx.state === "ready" && tables && !tables.length && <div style={{ color: "var(--ink-muted)" }}>{tx("No schedules found in the text of this set.")}</div>}
          {!locked && idx.state === "ready" && tables && tables.map((t) => (
            <button key={t.index} type="button" data-plan-index-table={t.index}
              onClick={() => { setOpen(false); if (onOpenSchedule) onOpenSchedule(t); else onOpenSheet?.(t.sheet); }}
              style={{ display: "flex", width: "100%", gap: 8, alignItems: "baseline", padding: "5px 2px", border: 0, borderBottom: "1px solid var(--ink-faint)", background: "transparent", cursor: "pointer", textAlign: "left", color: "var(--ink)", fontFamily: "var(--f-body)", fontSize: 12 }}>
              <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{t.title || (t.headers || []).slice(0, 3).join(" / ") || tx("Untitled table")}</span>
              <span style={{ color: "var(--ink-muted)", fontFamily: "var(--f-mono)", fontSize: 10.5 }}>{labelOf?.(t.sheet) || t.sheet} · {t.rows}{" "}{tx("row")}{t.rows === 1 ? "" : "s"}</span>
            </button>
          ))}
          </>}
        </div>
      )}
    </span>
  );
}
