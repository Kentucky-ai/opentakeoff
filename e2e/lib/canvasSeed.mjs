// A hand-seeded shape has no group ID. Hydration backfills it, then the debounce
// stores that repair. A resting label can appear before this first save starts.
export async function waitForCanvasSeed(readState, shapeIds, {
  timeoutMs = 20000, now = () => Date.now(), wait = () => new Promise(resolve => setTimeout(resolve, 100)),
} = {}) {
  const deadline = now() + timeoutMs;
  while (now() <= deadline) {
    const state = await readState();
    const shapes = new Map((state?.annotations?.shapes || []).map(shape => [shape.id, shape]));
    if (shapeIds.every(id => typeof shapes.get(id)?.gid === 'string' && shapes.get(id).gid.length > 0)) return;
    await wait();
  }
  throw new Error('Seeded canvas repair was not stored before the reopen check');
}
