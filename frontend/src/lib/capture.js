// The canvas's interaction hooks (tool picks, draw/pan/zoom episodes, AI proposal outcomes). The hosted app streamed
// these to POST /api/projects/{id}/events as a usage corpus; the local app sends nothing anywhere, so every hook is a
// no-op that keeps the canvas's call sites unchanged. Nothing here may throw or affect drawing.
const noop = () => undefined;

export function createCapture() {
  return {
    startSession: () => null,
    emit: noop,
    beginEpisode: noop,
    endEpisode: noop,
    abortEpisode: noop,
    noteVertex: noop,
    noteUndo: noop,
    samplePoint: noop,
    samplingActive: () => false,
    setSheet: noop,
    flush: noop,
  };
}

export const capture = createCapture();
