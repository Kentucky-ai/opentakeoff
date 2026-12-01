import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import {
  applyCommentOps,
  commentAction,
  commentAnchors,
} from "../lib/commentSync.js";
import Notice from "./Notice.jsx";
import ListMore from "./ListMore.jsx";
import { PersonDot } from "./presence/Avatar.jsx";
import { useTeamColors } from "../hooks/useTeamColors.js";
import { tx, appLocale } from "../i18n/index.js";

// Bounded (owner, 2026-10-31: "This UI just makes pages longer and longer"): the newest threads first, five at a time.
const THREADS_PAGE = 5;

export default function ProjectComments({
  projectId,
  sync,
  userId,
}) {
  const [canComment,setCanComment]=useState(false);
  const team = useTeamColors(projectId, !!sync);
  const [comments, setComments] = useState([]),
    [members, setMembers] = useState([]),
    [anchors, setAnchors] = useState([]);
  const [body, setBody] = useState(""),
    [anchorIndex, setAnchorIndex] = useState(0),
    [reply, setReply] = useState(null),
    [editing, setEditing] = useState(null);
  const [mentionOnly, setMentionOnly] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(null);
  const [region, setRegion] = useState([0, 0, 100, 100]);
  const [threadLimit, setThreadLimit] = useState(THREADS_PAGE);
  // Folded like the Activity feed (owner, 2026-10-31: "it just makes the page infinitely long"): closed it is one line —
  // how many threads and the latest; a link to one comment (?comment_id=) opens it. Remembered per viewer.
  const [open, setOpen] = useState(() => { try { return localStorage.getItem("otp:comments-open") === "1"; } catch { return false; } });
  const toggleOpen = () => setOpen((v) => { try { localStorage.setItem("otp:comments-open", v ? "0" : "1"); } catch { /* per viewer */ } return !v; });
  const seq = useRef(0),
    alive = useRef(false),
    location = useLocation();
  const draftVersion = useRef(0);
  const setDraft = (value) => {
    draftVersion.current += 1;
    setBody(value);
  };
  const target = new URLSearchParams(location.search).get("comment_id");
  const projectRef = useRef(projectId);
  projectRef.current = projectId;
  const load = useCallback(async () => {
    const result = await api.getComments(projectId);
    if (alive.current && projectRef.current === projectId && result.seq >= seq.current) {
      setCanComment(result.can_comment);
      seq.current = result.seq;
      setComments(result.comments);
    }
  }, [projectId]);
  useEffect(() => {
    alive.current = true;
    seq.current = 0;
    load().catch((error) => setError(error));
    api
      .getProjectMembers(projectId)
      .then((result) => {
        if (alive.current)
          setMembers(result.members.filter((member) => member.active));
      })
      .catch((error) => setError(error));
    api
      .getProjectState(projectId)
      .then((snapshot) => {
        if (alive.current) setAnchors(commentAnchors(snapshot));
      })
      .catch((error) => setError(error));
    const off = sync?.subscribe("comment", (ops, packet) => {
      if (!alive.current) return;
      const fresh = ops.filter((op) => op.seq > seq.current);
      setComments((previous) => applyCommentOps(previous, fresh));
      seq.current = Math.max(seq.current, packet.seq_to);
      void load().catch((error) => {
        if (alive.current) setError(error);
      });
    });
    const offMembers = sync?.subscribe("member", () => {
      void load().catch(error=>{if(alive.current)setError(error);});
      return api.getProjectMembers(projectId).then((result) => {
        if (alive.current)
          setMembers(result.members.filter((member) => member.active));
      });
    });
    let online = sync?.online;
    const status = sync?.subscribe("status", (value) => {
      if (value.online && !online)
        load().catch((error) => {
          if (alive.current) setError(error);
        });
      online = value.online;
    });
    const stop = pollWhileVisible(() => {
      if (!sync?.online || sync.mode === "poll") load().catch(() => {});
    }, 5000);
    return () => {
      alive.current = false;
      off?.();
      offMembers?.();
      status?.();
      stop();
    };
  }, [projectId, sync, load]);
  useEffect(() => {
    if (target)
      document
        .querySelector(`[data-comment-id="${CSS.escape(target)}"]`)
        ?.scrollIntoView({ block: "center" });
  }, [target, comments]);
  async function recover() {
    if (error?.queuedOpId) {
      const snapshot = await api.getProjectState(projectId);
      sync.discard(error.queuedOpId);
      sync.hydrate(snapshot.seq);
    }
    setError(null);
  }
  async function send(method, args) {
    const version = draftVersion.current;
    setBusy(true);
    try {
      await recover();
      if (sync) await commentAction(sync, method, args);
      else await api[method](...args);
      if (alive.current) {
        await load();
        if (
          args.at(-1).body !== undefined &&
          draftVersion.current === version
        ) {
          setBody("");
          setReply(null);
          setEditing(null);
        }
      }
    } catch (error) {
      if (alive.current) setError(error);
    } finally {
      if (alive.current) setBusy(false);
    }
  }
  function submit(event) {
    event.preventDefault();
    if (editing) send("patchComment", [projectId, editing, { body }]);
    else {
      const chosen = anchors[anchorIndex]?.anchor;
      const anchor = chosen?.region
        ? { ...chosen, region: region.map((value) => Number(value) / 100) }
        : chosen;
      send("createComment", [
        projectId,
        { body, ...(reply ? { thread_id: reply } : { anchor }) },
      ]);
    }
  }
  const displayBody = (text) =>
    text.split(/(@<[^<>\s]+>)/g).map((part, index) => {
      const mention = /^@<([^<>\s]+)>$/.exec(part);
      return mention ? (
        <strong key={index}>
          @
          {members.find((member) => member.user_id === mention[1])?.name ||
            mention[1]}
        </strong>
      ) : (
        part
      );
    });
  const roots = comments
    .filter((comment) => comment.id === comment.thread_id)
    .sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")))
    .filter(
      (root) =>
        !mentionOnly ||
        comments.some(
          (comment) =>
            comment.thread_id === root.id && comment.mentions?.includes(userId),
        ),
    );
  const href = (comment) =>
    comment.href ||
    (comment.anchor.sheet_id
      ? `/projects/${projectId}/canvas?sheet=${encodeURIComponent(comment.anchor.sheet_id)}`
      : comment.anchor.shape_id
        ? `/projects/${projectId}/canvas?shape=${encodeURIComponent(comment.anchor.shape_id)}`
        : `/projects/${projectId}?activity_kind=${encodeURIComponent(comment.anchor.kind || "rfi")}&activity_id=${encodeURIComponent(comment.anchor.entity_id || comment.anchor.rfi_id || "root")}#${comment.anchor.rfi_id ? "rfis" : comment.anchor.kind === "project_meta" ? "bid" : "scope"}`);
  const latest = comments.reduce((a, c) => (!a || String(c.created_at || "") > String(a.created_at || "") ? c : a), null);
  const allRoots = comments.filter((c) => c.id === c.thread_id).length;
  if (!open && !target) return (
    <div className="pw-activity" data-comments-folded="">
      <button type="button" className="pw-activity-head" aria-expanded={false} onClick={toggleOpen}>
        <span className="pw-activity-sum">{allRoots ? tx("{{allRoots}} thread{{v1}} · {{length}} comment{{v2}}", { allRoots, v1: allRoots === 1 ? "" : "s", length: comments.length, v2: comments.length === 1 ? "" : "s" }) : tx("No comments yet")}
          {latest && <small>{tx("Latest:")}{" "}{latest.author_name} · {new Date(latest.created_at).toLocaleString(appLocale(), { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</small>}</span>
        <span className="pw-activity-tog">{allRoots ? tx("Show") : canComment ? tx("Comment") : tx("Show")}</span>
      </button>
    </div>
  );
  return (
    <div className="ot-card" aria-label={tx("Project comments")}>
      <div className="ot-card-head">
        <h2>{tx("Comments")}</h2>
        {!target && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-expanded onClick={toggleOpen}>{tx("Hide")}</button>}
        <button
          type="button"
          className="ot-btn ot-btn-sm"
          aria-pressed={mentionOnly}
          onClick={() => setMentionOnly((value) => !value)}
        >
          {mentionOnly ? tx("All threads") : tx("Mentions for me")}
        </button>
      </div>
      <div className="ot-card-body">
        <Notice tone="danger">{error?.message}</Notice>
        {error?.queuedOpId && (
          <button
            type="button"
            className="ot-btn ot-btn-sm"
            onClick={async () => {
              await recover();
              setBody("");
              setReply(null);
              setEditing(null);
              await load();
            }}
          >
            {tx("Discard unsent comment")}
          </button>
        )}
        {canComment && (
          <form
            onSubmit={submit}
            style={{ display: "grid", gap: 8, marginBottom: 20 }}
          >
            <h3>
              {editing
                ? tx("Edit comment")
                : reply
                  ? tx("Reply to thread")
                  : tx("New comment")}
            </h3>
            {!editing && !reply && (
              <label>
                {tx("Location")}
                <select
                  aria-label={tx("Comment location")}
                  className="ot-input"
                  value={anchorIndex}
                  onChange={(event) =>
                    setAnchorIndex(Number(event.target.value))
                  }
                >
                  {anchors.map((option, index) => (
                    <option key={index} value={index}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!editing && !reply && anchors[anchorIndex]?.anchor.region && (
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {["Left", "Top", "Width", "Height"].map((label, index) => (
                  <label key={label}>
                    {label} %
                    <input
                      type="number"
                      aria-label={`${label} percent`}
                      min="0"
                      max="100"
                      step="any"
                      value={region[index]}
                      onChange={(event) =>
                        setRegion((previous) =>
                          previous.map((value, offset) =>
                            offset === index ? event.target.value : value,
                          ),
                        )
                      }
                      className="ot-input"
                      style={{ width: 80 }}
                    />
                  </label>
                ))}
              </div>
            )}
            <textarea
              aria-label={tx("Comment text")}
              className="ot-input"
              value={body}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={tx("Add a comment…")}
              maxLength={10000}
              rows={3}
            />
            <label>
              {tx("Mention a teammate")}
              <select
                aria-label={tx("Mention a teammate")}
                className="ot-input"
                value=""
                onChange={(event) => {
                  if (event.target.value)
                    setDraft(
                      body + (body ? " " : "") + `@<${event.target.value}>`,
                    );
                }}
              >
                <option value="">{tx("Choose a teammate…")}</option>
                {members.map((member) => (
                  <option key={member.user_id} value={member.user_id}>
                    {member.name}
                  </option>
                ))}
              </select>
            </label>
            <div style={{ display: "flex", gap: 8 }}>
              <button
                type="submit"
                className="ot-btn ot-btn-primary"
                disabled={
                  busy ||
                  !sync ||
                  !body.trim() ||
                  (!reply && !editing && !anchors.length)
                }
              >
                {busy
                  ? tx("Sending…")
                  : editing
                    ? tx("Save comment")
                    : reply
                      ? tx("Send reply")
                      : tx("Post comment")}
              </button>
              {(reply || editing) && (
                <button
                  type="button"
                  className="ot-btn"
                  onClick={() => {
                    setReply(null);
                    setEditing(null);
                    setBody("");
                  }}
                >
                  {tx("Cancel")}
                </button>
              )}
            </div>
          </form>
        )}
        {!roots.length && (
          <p className="ot-empty-note">
            {mentionOnly ? tx("No mentions for you yet.") : tx("No comments yet.")}
          </p>
        )}
        {roots.slice(0, Math.max(threadLimit, roots.findIndex((root) => root.id === target || comments.some((c) => c.id === target && c.thread_id === root.id)) + 1)).map((root) => (
          <article
            key={root.id}
            data-comment-id={root.id}
            style={{
              border: "1px solid var(--ink-faint)",
              padding: 14,
              marginBottom: 12,
              borderRadius: 8,
              background: root.id === target ? "var(--paper-cream)" : undefined,
            }}
          >
            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                gap: 8,
              }}
            >
              <Link className="ot-link" to={href(root)}>
                {root.anchor_label}
              </Link>
              <span>{root.resolved_at ? tx("Resolved") : tx("Open")}</span>
            </div>
            {comments
              .filter((comment) => comment.thread_id === root.id)
              .map((comment) => (
                <div
                  key={comment.id}
                  style={{
                    marginTop: 12,
                    paddingLeft: comment.id === root.id ? 0 : 14,
                    borderLeft:
                      comment.id === root.id
                        ? undefined
                        : "2px solid var(--ink-faint)",
                  }}
                >
                  <strong><PersonDot person={{ user_id: comment.author, name: comment.author_name, color: team.get(comment.author)?.color }}>{comment.author_name}</PersonDot></strong>
                  <time
                    style={{
                      fontSize: 12,
                      marginLeft: 8,
                      color: "var(--ink-muted)",
                    }}
                    dateTime={comment.created_at}
                  >
                    {new Date(comment.created_at).toLocaleString(appLocale(), { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
                  </time>
                  {comment.mentions?.includes(userId) && (
                    <span
                      className="ot-badge no-dot is-info"
                      style={{ marginLeft: 8 }}
                    >
                      {tx("Mentioned you")}
                    </span>
                  )}
                  <p
                    style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
                  >
                    {displayBody(comment.body)}
                  </p>
                  {canComment && comment.author === userId && (
                    <button
                      type="button"
                      className="ot-btn ot-btn-sm ot-btn-ghost"
                      onClick={() => {
                        setEditing(comment.id);
                        setReply(null);
                        setDraft(comment.body);
                      }}
                    >
                      {tx("Edit comment")}
                    </button>
                  )}
                </div>
              ))}
            {canComment && (
              <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
                {!root.resolved_at && (
                  <button
                    type="button"
                    className="ot-btn ot-btn-sm"
                    onClick={() => {
                      setReply(root.id);
                      setEditing(null);
                      setDraft("");
                    }}
                  >
                    {tx("Reply")}
                  </button>
                )}
                <button
                  type="button"
                  className="ot-btn ot-btn-sm"
                  disabled={busy || !sync}
                  onClick={() =>
                    send("patchComment", [
                      projectId,
                      root.id,
                      { resolved: !root.resolved_at },
                    ])
                  }
                >
                  {root.resolved_at ? tx("Reopen thread") : tx("Resolve thread")}
                </button>
              </div>
            )}
          </article>
        ))}
        <ListMore shown={Math.min(threadLimit, roots.length)} total={roots.length} page={THREADS_PAGE} onLimit={setThreadLimit} noun={tx("threads, newest first")} />
      </div>
    </div>
  );
}
