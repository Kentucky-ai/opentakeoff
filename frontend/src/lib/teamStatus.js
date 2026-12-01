// What the team pill says about a shared project's link to the Teams relay (backend teams_sync.Link / teams_api.team_here).
// A shared project whose link is not live must say why: edits made meanwhile wait on this computer and go out when it is back.
import { tx } from "../i18n/index.js";
// [label, title] of each status, read when shown so they follow the app's language
const words = (status) => ({
  live: ["", tx("Shared with your team: edits and presence are live")],
  offline: [tx("connecting"), tx("Shared with your team: reconnecting. Edits made now are kept and sent when the connection is back.")],
  catching_up: [tx("catching up"), tx("Shared with your team: catching up with teammates' edits.")],
  teams_required: [tx("paused · Teams is off"), tx("Teams is not active on this Kentucky AI account right now, so edits are not being shared. They are kept here and sent when Teams is back.")],
  seats_full: [tx("paused · no seat"), tx("Your Teams seat was removed or all seats are in use, so edits are not being shared. They are kept here and sent when you have a seat.")],
  unauthorized: [tx("paused · sign in"), tx("Sign in to Kentucky AI to keep sharing. Edits made now are kept here and sent after you sign in.")],
  member_required: [tx("paused · no seat"), tx("Your account is not a member of the team's Teams plan, so edits are not being shared. They are kept here.")],
})[status];

/** The team's cloud storage in the app's language (the backend's `storage.text` is English, for MCP and logs). */
export function storageText(storage) {
  if (!storage || typeof storage !== "object") return "";
  const gb = (b) => (Number(b || 0) / 1e9).toFixed(1);
  const used = gb(storage.used_bytes), quota = gb(storage.quota_bytes);
  if (storage.state === "read_only") {
    const until = String(storage.deletes_at || "").slice(0, 10);
    return until ? tx("Teams was cancelled — read-only until {{until}}. Download what you need", { until })
      : tx("Teams was cancelled — read-only until the grace period ends. Download what you need");
  }
  if (storage.state === "deleted") return tx("Teams was cancelled and its cloud storage has been deleted. Your own copies of the projects are unchanged.");
  if (Number(storage.over_bytes) > 0) return tx("Over by {{over}} GB — billed $1 per extra 25 GB ({{used}} of {{quota}} GB used)", { over: gb(storage.over_bytes), used, quota });
  if (!Number(storage.quota_bytes)) return tx("{{used}} GB used", { used });
  return tx("{{used}} of {{quota}} GB used", { used, quota });
}

const editsKept = (n) => (n === 1 ? tx(" (1 edit kept here)") : tx(" ({{n}} edits kept here)", { n }));
const editsWaiting = (n) => (n === 1 ? tx(" (1 edit waiting)") : tx(" ({{n}} edits waiting)", { n }));

export function teamPill(status, pending = 0, storage = null) {
  if (storage?.state === "read_only") {   // Teams was cancelled: live editing is off for the grace period, downloads still work
    const kept = pending > 0 ? editsKept(pending) : "";
    return { live: false, readOnly: true, label: " " + tx("· read-only{{kept}}", { kept }), title: storageText(storage) };
  }
  const [label, title] = words(status) || [status ? String(status).replace(/_/g, " ") : tx("connecting"),
    tx("Shared with your team: {{status}}", { status: status || tx("connecting") })];
  const kept = pending > 0 && status !== "live" ? editsWaiting(pending) : "";
  return { live: status === "live", label: label ? ` · ${label}${kept}` : "", title };
}
