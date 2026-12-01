// Premium's existing masks remain authoritative; clean staged seals recover refused proposals.
import {floodRegionSealed, sealRadiiFor} from './candidates/oneclick.ts';
import {floodSignals, traceConfidence} from './candidates/confidence.ts';
import {floodRegion} from '../oneclick.js';

export function recoverRoom(mask, x, y, sensitivity = .5, unitsPerPx = 0) {
  const mppf = unitsPerPx > 0 ? mask.ws / unitsPerPx : 0;
  const candidate = floodRegionSealed({...mask, mppf}, x, y, sensitivity, sealRadiiFor(mppf));
  if (candidate.status !== 'ok') return candidate;
  return {...candidate, readingEngine:'master-plan-seals', proposal:true,
    review:traceConfidence(floodSignals(candidate, {mppf}))};
}

export function floodRoomProposal(mask, x, y, sensitivity = .5, minRoomPx = 0, options = {}) {
  const original = floodRegion(mask, x, y, sensitivity, minRoomPx);
  if (original.status === 'ok' || !['on','shadow'].includes(options.mode)) return original;
  const recovered = recoverRoom(mask, x, y, sensitivity, options.unitsPerPx || 0);
  if (options.mode === 'shadow' || recovered.status !== 'ok' || (minRoomPx && recovered.count < minRoomPx)) return original;
  return recovered;
}
