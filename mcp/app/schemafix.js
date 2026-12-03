// Tool schemas the Anthropic API (and other strict clients) accept. A tuple array — JSON Schema draft-07's
// `"items": [{...}, {...}]` with `additionalItems` — is refused there, and the client then drops the whole tool:
// set_scale, measure_* and place_count vanished from Claude (demo 2026-12-02). A point pair is the same as
// `"items": {"type": "number"}` with minItems/maxItems 2, so every tuple is rewritten that way before tools/list.
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

export function apiSafeSchema(node) {
  if (Array.isArray(node)) return node.map(apiSafeSchema);
  if (!node || typeof node !== "object") return node;
  const out = {};
  for (const [k, v] of Object.entries(node)) out[k] = apiSafeSchema(v);
  if (Array.isArray(out.items)) {
    const tuple = out.items;
    const kinds = tuple.filter((s, i) => tuple.findIndex((t) => same(s, t)) === i);
    out.items = kinds.length === 0 ? {} : kinds.length === 1 ? kinds[0] : { anyOf: kinds };
    if (out.additionalItems === false || out.additionalItems === undefined) {
      if (out.minItems === undefined) out.minItems = tuple.length;
      if (out.maxItems === undefined) out.maxItems = tuple.length;
    }
    delete out.additionalItems;
  }
  return out;
}

/** The tool with its inputSchema made API-safe (a new object; the catalog's copy is untouched). */
export const apiSafeTool = (t) => (t && t.inputSchema ? { ...t, inputSchema: apiSafeSchema(t.inputSchema) } : t);
