// Which fold-in a canvas payload was built after (collaboration mode).
//
// The canvas diffs what it would save (buildPayload, built from one render's React state) against its copy of the
// server document (the diff base). A teammate's change moves the diff base the moment it arrives, but the canvas's
// state only catches up on its next render — and a send awaits its capture enrichment first, so it can hold a payload
// built several hundred milliseconds earlier. Diffing that older payload against the newer base reads the teammate's
// change as "this person changed it back" and sends the old values in their name (FIX3 three-person run, 2026-11-01:
// Sam moved Dana's rect, Dana's auto-send reverted it, then her next save moved it again).
//
// Every fold-in bumps an epoch; each render stamps the payloads it builds with the epoch it rendered under; a save
// whose payload predates the current epoch is not diffed (the next render's save carries any real edit).
const epochs = new WeakMap();

/** Remember the adoption epoch `payload` was built under; returns the payload. */
export function stampPayloadEpoch(payload, epoch) {
  if (payload && typeof payload === "object" && Number.isInteger(epoch)) epochs.set(payload, epoch);
  return payload;
}

/** True when `payload` was built before the current adoption epoch (an unstamped payload is never stale). */
export function payloadIsStale(payload, current) {
  return !!payload && typeof payload === "object" && epochs.has(payload) && epochs.get(payload) !== current;
}
