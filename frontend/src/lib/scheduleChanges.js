// Words for an addendum's schedule changes (revisions plan 3.4; components/AddendumSchedules.jsx) — pure, no DOM,
// node-testable (scripts/test_revision_ui.mjs). The server (backend/schedule_changes.py) sends the rows as data; the
// reader's language is said here.
import { tx } from "../i18n/index.js";

const cellsText = (cells) => Object.entries(cells || {}).filter(([, v]) => v).map(([k, v]) => `${k} ${v}`).join(" · ");

/** One changed row: "104 FLOOR VCT-1 → LVT-1", "Door 112B added · HDW SET HW-2", "Row 111 added · FLOOR SC-1 · …". */
export function changeText(kind, ch) {
  if (!ch) return "";
  const door = kind === "door";
  if (ch.type === "row_added") {
    const head = door ? tx("Door {{key}} added", { key: ch.key }) : tx("Row {{key}} added", { key: ch.key });
    const rest = cellsText(ch.cells);
    return rest ? `${head} · ${rest}` : head;
  }
  if (ch.type === "row_removed") return door ? tx("Door {{key}} removed", { key: ch.key }) : tx("Row {{key}} removed", { key: ch.key });
  if (ch.type === "column_added") return tx("Column {{column}} added", { column: ch.column });
  if (ch.type === "column_removed") return tx("Column {{column}} removed", { column: ch.column });
  const who = door ? tx("Door {{key}}", { key: ch.key }) : ch.key;
  return `${who} ${ch.column} ${ch.before || "—"} → ${ch.after || "—"}`;
}

/** What follows a room-finish change in the takeoff. */
export function finishFollowText(ch) {
  const f = ch?.follow;
  if (!f) return "";
  if (ch.type === "row_added") return tx("nothing measured in room {{room}} for it yet", { room: f.room });
  if (!f.shape_ids?.length) {
    return f.to_exists ? tx("no {{from}} takeoff left in room {{room}}", { from: ch.before, room: f.room })
      : tx("no {{from}} takeoff in room {{room}}", { from: ch.before, room: f.room });
  }
  const n = f.shape_ids.length;
  const qty = `${Number(f.qty || 0).toLocaleString()} ${f.unit}`;
  return n === 1 ? tx("{{qty}} of {{from}} in room {{room}} (1 takeoff)", { qty, from: f.from_condition || ch.before, room: f.room })
    : tx("{{qty}} of {{from}} in room {{room}} ({{n}} takeoffs)", { qty, from: f.from_condition || ch.before, room: f.room, n });
}

const signedN = (v) => (v > 0 ? `+${v}` : v < 0 ? `−${Math.abs(v)}` : "0");

/** What follows the door schedule's changes: doors and hardware sets, counted. */
export function doorFollowText(follow) {
  if (!follow) return "";
  const parts = [];
  if (follow.doors) parts.push(Math.abs(follow.doors) === 1 ? tx("{{n}} door", { n: signedN(follow.doors) }) : tx("{{n}} doors", { n: signedN(follow.doors) }));
  for (const [set, v] of Object.entries(follow.hardware || {})) parts.push(`${set} ${signedN(v)}`);
  return parts.length ? tx("Follows: {{list}}", { list: parts.join(" · ") }) : tx("No door or hardware count changes.");
}

/** Another trade's schedule that changed (named only on the free path). */
export function otherText(o) {
  const title = o?.title || tx("A schedule");
  const n = Number(o?.rows_changed) || 0;
  return n === 1 ? tx("{{title}}: 1 row changed", { title }) : tx("{{title}}: {{n}} rows changed", { title, n });
}
