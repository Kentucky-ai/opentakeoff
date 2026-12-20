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

/** Remember the adoption epoch `payload` was built under (and, given, the render sequence: stampPayloadSeq); returns
 *  the payload. */
export function stampPayloadEpoch(payload, epoch, seq) {
  if (payload && typeof payload === "object" && Number.isInteger(epoch)) epochs.set(payload, epoch);
  if (seq !== undefined) stampPayloadSeq(payload, seq);
  return payload;
}

/** True when `payload` was built before the current adoption epoch (an unstamped payload is never stale). */
export function payloadIsStale(payload, current) {
  return !!payload && typeof payload === "object" && epochs.has(payload) && epochs.get(payload) !== current;
}

// Which render a payload was built in (files mode too). A send to the estimate builds its payload, awaits its capture
// enrichment, then saves: a scale set meanwhile saved first, and the send's older payload landed over it — the scale was
// gone a few seconds after it was set (W1). A payload older than one this canvas already sent is never written; the save
// rebuilds from the latest render, which holds everything the older one did.
const seqs = new WeakMap();

/** Remember the render sequence `payload` was built in; returns the payload. */
export function stampPayloadSeq(payload, seq) {
  if (payload && typeof payload === "object" && Number.isInteger(seq)) seqs.set(payload, seq);
  return payload;
}

/** The render sequence `payload` was built in, or null when it was never stamped. */
export function payloadSeq(payload) {
  return payload && typeof payload === "object" && seqs.has(payload) ? seqs.get(payload) : null;
}

/** True when `payload` was built before the newest payload already sent (`sentSeq`). Unstamped is never stale. */
export function payloadOlderThanSent(payload, sentSeq) {
  const seq = payloadSeq(payload);
  return seq != null && Number.isInteger(sentSeq) && seq < sentSeq;
}
