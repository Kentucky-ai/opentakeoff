import { useEffect, useState } from "react";
import { api } from "../api.js";
import { formatDay } from "../lib/displayFormat.js";
import { useTeamColors } from "../hooks/useTeamColors.js";
import { memberColor } from "../lib/identityColor.js";
import { provenanceRows } from "../lib/provenance.js";
import { tx } from "../i18n/index.js";

// A person's identity colour: the one the project assigned them (stored on the member record, `members` from
// hooks/useTeamColors.js) — the same one their cursor and avatar use — else the avatar's own fallback.
export function identityColor(userId, members) {
  return userId ? memberColor(userId, members) : "var(--ink-muted)";
}

// Line-level provenance in the Estimate inspector (backend estimate_record_api.py): who measured the line's areas,
// who accepted the AI drafts among them and who reviewed the line, the sheet and its revision, and what kind of number
// it is — measured by hand, an AI draft, read from the documents, typed, an allowance. Everything comes from the
// project's records; work from before attribution existed says "unknown (before tracking)" rather than a name.
const cache = new Map();   // projectId|revision → promise

export function useProvenance(projectId, revision) {
  const [data, setData] = useState(null);
  useEffect(() => {
    if (!projectId) return undefined;
    let live = true;
    const key = `${projectId}|${revision}`;
    if (!cache.has(key)) cache.set(key, api.estimateProvenance(projectId).catch((e) => { cache.delete(key); throw e; }));
    cache.get(key).then((d) => { if (live) setData(d); }).catch(() => { if (live) setData({ lines: {}, failed: true }); });
    return () => { live = false; };
  }, [projectId, revision]);
  return data;
}

function Person({ p, team }) {
  return <span className="lp-person"><span className="lp-dot" aria-hidden="true" style={{ background: p.unknown ? "var(--ink-faint)" : p.actor_kind === "agent" ? "var(--ink-muted)" : identityColor(p.user_id, team) }} />
    {p.name}{p.count != null && <span className="lp-n">{p.count}</span>}{p.at && <span className="lp-at">{formatDay(p.at)}</span>}</span>;
}

export default function LineProvenance({ projectId, revision, line }) {
  const data = useProvenance(projectId, revision);
  const team = useTeamColors(projectId);
  if (!line) return null;
  if (!data) return <p className="lp-wait" role="status">{tx("Reading who measured this line…")}</p>;
  const record = data.lines?.[line.id];
  if (!record) return data.failed ? <p className="lp-wait">{tx("Who measured this line could not be read just now.")}</p> : null;
  const rows = provenanceRows(record, line);
  return (
    <div className="lp" data-provenance={record.source}>
      <p className="set-label">{tx("Who and where")}</p>
      <dl className="set-fields lp-fields">
        {rows.map((r) => <div key={r.key} style={{ display: "contents" }}>
          <dt>{r.label}</dt>
          <dd>{r.kind === "people" ? <span className="lp-people">{r.people.map((p, i) => <Person key={i} p={p} team={team} />)}</span>
            : r.kind === "pill" ? <span className="lp-kind" data-source={r.source}>{r.text}</span>
            : <span data-tone={r.tone || undefined}>{r.text}</span>}</dd>
        </div>)}
      </dl>
    </div>
  );
}
