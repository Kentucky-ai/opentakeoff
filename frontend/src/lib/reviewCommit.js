// Library › Items › Review changes: what a failed "Save" means. A reviewed batch is committed by its preview id and the
// server replays an already-applied preview (same receipt, nothing written twice), so when the outcome is unknown —
// no response (connection lost) or a server error — the honest answer is "not confirmed" with a retry of the SAME
// preview. A refusal with a status (4xx: stale library, invalid draft, no permission) is final for this preview.
import { tx } from "../i18n/index.js";

/** { message, retry, unconfirmed } for an error thrown by the commit request. */
export function commitFailure(error) {
  const status = Number(error?.status) || 0;
  if (!status || status >= 500) {
    return {
      unconfirmed: true, retry: true,
      message: tx("The result is not confirmed: the save may already have reached the library. Retry to finish it — the same reviewed changes are replayed, never applied twice."),
    };
  }
  return { unconfirmed: false, retry: false, message: error?.message || tx("Not saved ({{status}})", { status }) };
}
