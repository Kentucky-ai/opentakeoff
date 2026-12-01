import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import RecordExport from "./RecordExport.jsx";
import HistoryPreview from "./HistoryPreview.jsx";
import { historyAction } from "../../lib/historySync.js";
import Notice from "../../components/Notice.jsx";
import { mergeActivityHead } from "../../lib/activityPages.js";
import { PersonDot } from "../../components/presence/Avatar.jsx";
import { useTeamColors } from "../../hooks/useTeamColors.js";
import { tx, appLocale } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

export default function ActivityFeed({ projectId, sync, canEdit, actionBusy }) {
  const team = useTeamColors(projectId, true);
  const [entries, setEntries] = useState([]);
  const [next, setNext] = useState(null);
  const pagesRef = useRef({ entries: [], next: null });   // what is loaded, for merging a fresh head into it
  pagesRef.current = { entries, next };
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const generation = useRef(0);
  const requestCounter = useRef(0);
  const [preview, setPreview] = useState(null);
  const [pending, setPending] = useState(null);
  const [failed, setFailed] = useState(null);
  async function revert(entry) {
    setError("");
    setPending(null);
    if (failed) {
      sync.discard(failed);
      setFailed(null);
    }
    setBusy(true);
    try {
      await historyAction(
        sync,
        "revertProject",
        [
          projectId,
          entry.group_id ? { group_id: entry.group_id } : { seq: entry.seq_to },
        ]
      );
      await load();
    } catch (err) {
      setError(err.message);
      setFailed(err.queuedOpId || null);
    } finally {
      setBusy(false);
    }
  }
  const load = useCallback(async (before = null, token = generation.current) => {
    const requestId = ++requestCounter.current;
    setBusy(true);
    setError("");
    try {
      const response = await api.getProjectActivity(projectId, before);
      if (token !== generation.current || requestId !== requestCounter.current) return;
      if (before == null) {
        // a live change reloads the newest page; the older pages already shown stay (lib/activityPages.js)
        const merged = mergeActivityHead(pagesRef.current.entries, pagesRef.current.next, response);
        setEntries(merged.entries); setNext(merged.next);
      } else {
        setEntries((old) => [...old, ...response.entries]);
        setNext(response.next_before_seq);
      }
    } catch (err) {
      if (token === generation.current && requestId === requestCounter.current) setError(err.message);
    } finally {
      if (token === generation.current && requestId === requestCounter.current) setBusy(false);
    }
  }, [projectId]);
  useEffect(() => {
    const token = ++generation.current;
    setEntries([]);
    setNext(null);
    pagesRef.current = { entries: [], next: null };   // another project's pages never merge in
    load(null, token);
    return () => {
      generation.current += 1;
    };
  }, [projectId, load]);
  useEffect(() => sync?.subscribe("*", () => load()), [sync, load]);
  // Collapsible (owner, 2026-10-31: "it just makes the page infinitely long"): closed by default it is one line —
  // how many changes and the latest; open, the newest few, "Show more", and the record export behind its own toggle.
  // Bookkeeping entries (a save's own timestamp, "last canvas put ts") are not activity a person did, so they are left out.
  const [open, setOpen] = useState(() => { try { return localStorage.getItem("otp:activity-open") === "1"; } catch { return false; } });
  const toggle = () => setOpen((v) => { try { localStorage.setItem("otp:activity-open", v ? "0" : "1"); } catch { /* per viewer */ } return !v; });
  const [shown, setShown] = useState(5);
  const [exportOpen, setExportOpen] = useState(false);
  const noise = (e) => /\b(last canvas put ts|put ts|_ts)\b/i.test(e.summary || "") || (e.changes || []).every((c) => /\b(last canvas put ts|put ts|_ts)\b/i.test(c.summary || ""));
  const real = entries.filter((e) => !noise(e));
  const latest = real[0];
  const when = (ts) => { const d = new Date(ts); return Number.isNaN(+d) ? "" : d.toLocaleString(appLocale(), { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }); };
  return (
    <div className="pw-activity" data-activity-feed data-open={open ? "" : undefined}>
      <button type="button" className="pw-activity-head" aria-expanded={open} onClick={toggle}>
        <span className="pw-activity-sum">{real.length ? `${real.length}${next != null ? "+" : ""} change${real.length === 1 ? "" : "s"}` : busy ? tx("Loading…") : tx("No activity yet")}
          {latest && <small>{tx("Latest:")}{" "}{latest.actor} · {when(latest.ts)}</small>}</span>
        <span className="pw-activity-tog">{open ? tx("Hide") : tx("Show")}</span>
      </button>
      {open && <div className="pw-activity-body">
        <div className="pw-activity-tools">
          <button type="button" className="ot-link" disabled={busy} onClick={() => load()}>{tx("Refresh")}</button>
          <button type="button" className="ot-link" aria-expanded={exportOpen} onClick={() => setExportOpen((v) => !v)}>{tx("Export a session record…")}</button>
        </div>
        {exportOpen && <RecordExport key={projectId} projectId={projectId} />}
        <Notice tone="danger">{error}</Notice>
        {!real.length && (
          <p className="ot-empty-note">
            {busy
              ? tx("Loading activity…")
              : error
                ? tx("Activity could not load.")
                : tx("No activity yet.")}
          </p>
        )}
        {preview != null && (
          <HistoryPreview
            key={preview}
            projectId={projectId}
            seq={preview}
            actionBusy={actionBusy}
            sync={sync}
            onClose={() => setPreview(null)}
            onSaved={() => load()}
          />
        )}
        {pending && (
          <div className="ot-card" style={{ padding: 12, marginBottom: 12 }}>
            <p>
              <Tx k={"Revert <0/>? Later changes to the same fields will be refused."} c={[pending.summary]} />
            </p>
            <button className="ot-btn" onClick={() => setPending(null)}>
              {tx("Cancel")}
            </button>{" "}
            <button
              className="ot-btn"
              disabled={busy || !sync}
              onClick={() => revert(pending)}
            >
              {tx("Confirm revert")}
            </button>
          </div>
        )}
        <ol style={{ listStyle: "none", padding: 0, margin: 0 }}>
          {real.slice(0, shown).map((entry) => (
            <li
              key={
                entry.group_id == null
                  ? `seq:${entry.seq_to}`
                  : `group:${entry.group_id}`
              }
              style={{
                padding: "12px 0",
                borderBottom: "1px solid var(--ink-faint)",
              }}
            >
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: 12,
                }}
              >
                <strong><PersonDot person={entry.actor_kind === "user" || entry.actor_kind === "agent" ? { user_id: entry.actor_id, name: entry.actor, actor_kind: entry.actor_kind, color: team.get(entry.actor_id)?.color } : null}>{entry.actor}</PersonDot></strong>
                <time
                  dateTime={entry.ts}
                  style={{ fontSize: 12, color: "var(--ink-muted)" }}
                >
                  {when(entry.ts)}
                </time>
              </div>
              {entry.changes.length === 1 ? (
                <p style={{ margin: "6px 0" }}>
                  <Link className="ot-link" to={entry.changes[0].href}>
                    {entry.summary}
                  </Link>
                </p>
              ) : (
                <details style={{ marginTop: 6 }}>
                  <summary>
                    {entry.summary} · {entry.changes.length}{" "}{tx("changes")}
                  </summary>
                  <ul style={{ paddingLeft: 20 }}>
                    {entry.changes.map((change) => (
                      <li key={change.seq} style={{ marginTop: 6 }}>
                        <Link className="ot-link" to={change.href}>
                          {change.summary}
                        </Link>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <button
                type="button"
                className="ot-btn ot-btn-sm"
                onClick={() => setPreview(entry.seq_to)}
              >
                {tx("View version")}
              </button>
              {canEdit &&
                entry.changes.every(
                  (change) =>
                    !["member", "comment", "project_meta"].includes(
                      change.kind,
                    ),
                ) && (
                  <button
                    type="button"
                    className="ot-btn ot-btn-sm"
                    style={{ marginLeft: 8 }}
                    disabled={busy || !sync}
                    onClick={() => setPending(entry)}
                  >
                    {tx("Revert change")}
                  </button>
                )}
            </li>
          ))}
        </ol>
        {(real.length > shown || next != null) && (
          <button
            type="button"
            className="ot-btn ot-btn-sm"
            disabled={busy}
            onClick={() => (real.length > shown ? setShown((n) => n + 10) : load(next))}
            style={{ marginTop: 12 }}
          >
            {busy ? tx("Loading…") : tx("Show more")}
          </button>
        )}
      </div>}
    </div>
  );
}
