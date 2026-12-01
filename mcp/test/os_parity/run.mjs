// Runs the OS-parity steps through any MCP client `call(name, args) → { isError, data, text, image }`.
export async function runSteps(call, list, { log = () => {}, person = null } = {}) {
  const ctx = {};
  const results = [];
  for (const s of list) {
    if (s.person) { if (person) await person(s.person, ctx); continue; }
    const args = typeof s.args === "function" ? s.args(ctx) : s.args;
    const started = Date.now();
    let r;
    try { r = await call(s.tool, args); } catch (e) { r = { isError: true, text: String(e?.message || e), data: null }; }
    const data = r.data && typeof r.data === "object" ? r.data : {};
    let picked = {};
    if (!r.isError) {
      try { s.save?.(data, ctx); } catch { /* a missing id shows up in the next step */ }
      try { picked = s.pick ? s.pick(data) : {}; } catch (e) { picked = { pick_error: String(e) }; }
    }
    const row = { tool: s.tool, args, isError: !!r.isError, image: !!r.image, picked, ms: Date.now() - started,
      text: String(r.text || "").slice(0, 600) };
    results.push(row);
    log(row);
  }
  return results;
}
