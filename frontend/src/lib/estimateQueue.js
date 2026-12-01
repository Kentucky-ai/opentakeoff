import { estimateWriteArgs } from "./modelSync.js";

export function queuedEstimateApi(source, { getSync, onRecovered, onAcknowledged, getModel }) {
  const client = { ...source };
  for (const method of Object.keys(estimateWriteArgs)) {
    client[method] = async (...args) => {
      const sync = getSync();
      if (!sync) return source[method](...args);
      const op = {
        kind: "model_write",
        id: crypto.randomUUID(),
        op: "create",
        fields: { method, args: structuredClone(args) },
      };
      return new Promise((resolve, reject) => {
        let id;
        const offAck = sync.subscribe("ack", async (receipt) => {
          if (!receipt.ops?.some((op) => op.client_op_id === id)) return;
          cleanup();
          if (receipt.recovered) {
            try {
              await onRecovered();
              reject(
                Object.assign(
                  new Error(
                    "This change was already saved before reconnection. The current estimate is shown.",
                  ),
                  { cancelled: true },
                ),
              );
            } catch (error) {
              reject(error);
            }
          } else {
            try {
              await onAcknowledged?.(receipt);
              const result = receipt.result;
              const response =
                result?.model === "root"
                  ? { ...getModel() }
                  : result?.model === "field"
                    ? { ...result.body, model: getModel() }
                    : result?.model === null
                      ? result.body
                      : result;
              if (response && typeof response === "object")
                Object.defineProperties(response, {
                  _savedModelRev: { value: result?.rev },
                  _queuedRequest: { value: { method, args } },
                });
              resolve(response);
            } catch (error) {
              reject(error);
            }
          }
        });
        const offConflict = sync.subscribe("conflict", ({ error, item }) => {
          if (!item.ops.some((op) => op.client_op_id === id)) return;
          cleanup();
          error.queuedOpId = id;
          reject(error);
        });
        // discarded unsent (a conflict resolution, a reload): a cancellation, so the caller's busy
        // count drops instead of waiting forever for an ack that will never come
        const offDiscard = sync.subscribe("discard", (receipt) => {
          if (!receipt.ops?.some((op) => op.client_op_id === id)) return;
          cleanup();
          reject(Object.assign(new Error("This change was discarded before it saved."), { cancelled: true, queuedOpId: id }));
        });
        const cleanup = () => {
          offAck();
          offConflict();
          offDiscard();
        };
        id = sync.enqueue([op]).ops[0].client_op_id;
      });
    };
  }
  return client;
}

export function requestDraftResets(method, args) {
  const resets = {};
  const add = (kind, id, fields, prefix = "") => {
    for (const [field, value] of Object.entries(fields || {}))
      resets[`${kind}:${id}:${prefix}${field}`] = value;
  };
  if (method === "setScopeMeasure") add("scope_item", args[1], args[2], "measure.");
  if (method === "edit") {
    const target = args[1],
      body = args[2] || {};
    const kind = {
      addon_update: "addon",
      alternate_update: "alternate",
      scope_item: "scope_item",
      rfi: "rfi",
      product: "product",
    }[target];
    if (kind) add(kind, body.id, body.fields);
    if (target === "labor_override") resets[`labor_override:${body.id}:rate`] = body.fields?.rate;
    if (target === "finish_price")
      resets[`finish_price_override:${body.id}:price`] = body.fields?.price;
  }
  return resets;
}
