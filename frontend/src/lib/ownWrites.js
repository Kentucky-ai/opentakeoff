// Whether the annotations writes since a rev were all this tab's own (backend writer_sessions.py, X-OTP-Writers on GET
// annotations). The HVAC card's Add to sheet writes the sheet on the server for the person who pressed it; its writes are
// stamped with this tab's session (authToken.js), so the canvas does not call them "another session" or announce them as
// work that arrived from elsewhere (live test 2026-12-15). Pure: no React, no API.

/** "12:uuid,13:,14:uuid" -> [[12, "uuid"], [13, ""], [14, "uuid"]]; [] for nothing or anything unreadable. */
export function parseWriters(header) {
  return String(header || "").split(",").map((pair) => {
    const at = pair.indexOf(":");
    const rev = Number(pair.slice(0, at));
    return at > 0 && Number.isInteger(rev) ? [rev, pair.slice(at + 1).trim()] : null;
  }).filter(Boolean);
}

/** True when every rev after `fromRev` up to `toRev` is known and was written by `session`. Unknown is never own: a
 *  rev the log does not hold (a restart, an older server) or a write with no session reads as someone else's. */
export function ownWritesOnly(writers, fromRev, toRev, session) {
  if (!session || !Number.isInteger(fromRev) || !Number.isInteger(toRev) || toRev <= fromRev) return false;
  const by = new Map((writers || []).map(([rev, s]) => [rev, s]));
  for (let rev = fromRev + 1; rev <= toRev; rev++) if (by.get(rev) !== session) return false;
  return true;
}
