import { commentAction } from './commentSync.js';

// A new confirmed history action replaces a refused history command. Keep the
// delivered cursor so reconnect catches up every change missed while paused.
export function historyAction(sync,method,args) {
  const refused=sync.lastConflict?.item;
  if(refused?.ops.every(op=>op.kind==='history_write')){
    for(const op of refused.ops)sync.discard(op.client_op_id);
    sync.hydrate(sync.lastSeq);
  }
  return commentAction(sync,method,args,'history_write');
}
