// opentakeoff-mcp: the OpenTakeoff MCP server for the local app.
//
// Every agent tool the app's in-app Assistant has (backend/agent_tools.py TOOLS) is listed here with the app's own
// schema and runs in the app through POST /api/mcp/tools/{name} — agent_tools.run_tool_v1 with a turn token for the
// person who connected this install — so an MCP call meets exactly the guards an Assistant call meets (scale gate,
// pencil proposals, exact-action approvals, sheet-scoped writes, confirm-first). This server adds only what belongs
// on the agent's machine: finding the app, staged exposure, takeoff:// resources, saving exports into a folder
// without destroying files it didn't write, putting local files into a project, and Kentucky AI tools that work
// with the app closed.
import { apiSafeTool } from "./schemafix.js";
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import {
  CallToolRequestSchema, ListResourcesRequestSchema, ListResourceTemplatesRequestSchema, ListToolsRequestSchema,
  ReadResourceRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";
import { openAsBlob, readFileSync } from "node:fs";
import { readFile, stat } from "node:fs/promises";
import { homedir } from "node:os";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { AppClient, OPEN_APP } from "./client.js";
import { loadCatalog, splitArgs, toMcpTool } from "./catalog.js";
import { StageState, STAGED_INSTRUCTIONS, closedToolMessage, stagedFromEnv, OPENABLE } from "./staging.js";
import { safeWrite, OVERWRITE_DESC } from "./safewrite.js";
import { Kentucky, KentuckyError, SIGN_IN_HELP } from "./kentucky.js";
import { WIKI, toolIndex } from "./wiki.js";
import { GATE_MESSAGE, OS_NAMES, OsState, isGated, isOsCall, osStage, osToolDef, runOs } from "./oscompat.js";

const VERSION = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8")).version;
const CHUNK_BYTES = 64 * 1024 * 1024;
const MAX_IMAGE_BYTES = 20 * 1024 * 1024;
const MAX_PDF_BYTES = 30 * 1024 * 1024;
export const KA_POLL_S = 300;

export const INSTRUCTIONS = [
  "OpenTakeoff: construction takeoff, estimating and bids in the OpenTakeoff app on this computer, driven by you.",
  "You act for the person who connected you, as an add-only agent: everything you draw lands as PENCIL (pending their review), never ink, and estimate changes need their own decision in the app.",
  "Start with connection_status if a call says the app is not reachable. Read takeoff://wiki for the workflow and guards; browse takeoff://projects → takeoff://project/{project_id}/sheets before measuring.",
  "Standard finish: orient (list_projects, read the set) → check each sheet's scale → measure (takeoffs/analyses → propose) → LOOK with get_sheet_image overlay:true on a tight crop and fix → verify_takeoff → build/summarize the estimate → export with save_to into the job folder, and give the person the file paths.",
  "A count takeoff of tagged marks (fixtures, air devices, equipment) is count_takeoff {sheet_id, trade, marks}; count_marks, its 0.9 name, still runs it.",
  "WITHHELD IS NOT A FAILURE — IT IS THE ANSWER. Takeoffs, sweeps and derives say what they declined to propose and why. Read those, look at them, resolve or report them.",
  "state:\"awaiting_approval\" means nothing ran: give the person the review_url, wait for their decision, then call the same tool again with the approval_id. Never say a change was made before that.",
  "Your own model costs nothing here. The Kentucky AI tools (the company's own computer-vision models, the Plan Indexer, usage) come from the company's Kentucky AI account and update by themselves as models are added; they are billed per use to the company — when you run one on several sheets, say so in one line as you go (a statement, not a question). An explicit instruction to do the whole job (\"trace everything\", \"do all the sheets\") is the person's approval: run it to the end without asking them to confirm or whether to keep going; only a tool that stops for approval (awaiting_approval, a price over the company's auto-approve amount) is put to them, once. list_kentucky_tools shows them; with no account it says how to sign in.",
].join("\n");

const text = (data) => ({ content: [{ type: "text", text: typeof data === "string" ? data : JSON.stringify(data, null, 1) }] });
const ok = (data) => ({ ...text(data), ...(data && typeof data === "object" && !Array.isArray(data) ? { structuredContent: data } : {}) });
const fail = (msg) => ({ isError: true, ...text(msg) });

function localPath(p) {
  return path.resolve(p.startsWith("~/") ? path.join(homedir(), p.slice(2)) : p);
}

async function localFile(p) {
  const abs = localPath(p);
  let st;
  try { st = await stat(abs); } catch { throw new Error(`no such file: ${abs}`); }
  if (!st.isFile()) throw new Error(`not a file: ${abs}`);
  if (!st.size) throw new Error(`empty file: ${abs}`);
  return { path: abs, name: path.basename(abs), bytes: st.size };
}

const STATIC_TOOLS = [
  {
    name: "connection_status", stage: "setup",
    description: "Is the OpenTakeoff app reachable from this server, is this install connected, and who it acts for. Also Kentucky AI: which credential the Kentucky AI tools would use. Never shows a token. Call it when another call says the app is not reachable.",
    inputSchema: { type: "object", properties: {} }, readOnly: true,
  },
  {
    name: "upload_documents", stage: "setup",
    description: "Put files from THIS computer into a project (the Documents drop zone). kind 'source' (default) = plans, specs, addenda (PDF, PNG/JPG plan images, one .zip planset): they feed the canvas and takeoffs. kind 'attachment' = ITB, bid form, proposal — kept for the record, never read. Every path is checked before the first byte moves; large sources go up in chunks. Re-sending a file is harmless; a same-named source with new content is recorded as a revision.",
    inputSchema: { type: "object", required: ["project_id", "paths"], properties: {
      project_id: { type: "string", minLength: 1 },
      paths: { type: "array", minItems: 1, maxItems: 40, items: { type: "string", minLength: 1 }, description: "files on this computer (absolute, or ~/…)" },
      kind: { type: "string", enum: ["source", "attachment"] },
      role: { type: "string", maxLength: 60, description: "attachment tag, e.g. itb, bid-form" },
    } },
  },
  {
    name: "kentucky_status", stage: "setup",
    description: "Whether a Kentucky AI account is connected for the Kentucky AI tools, and through what (a pasted Marketplace key, the app's sign-in, or this server's own sign-in). Works with the app closed. Never shows a token.",
    inputSchema: { type: "object", properties: {} }, readOnly: true,
  },
  {
    name: "kentucky_sign_in", stage: "setup",
    description: "Sign in to Kentucky AI from the browser so the Kentucky AI tools work even with the app closed (the same sign-in as the app). Returns the link to open; waits up to wait_s seconds for the person to finish. Not needed when the app is signed in or a Marketplace key is set.",
    inputSchema: { type: "object", properties: { wait_s: { type: "integer", minimum: 10, maximum: 600 } } },
  },
  {
    name: "kentucky_sign_out", stage: "setup",
    description: "Remove this server's own Kentucky AI sign-in. A pasted key and the app's sign-in are not touched.",
    inputSchema: { type: "object", properties: {} },
  },
  {
    name: "list_kentucky_tools", stage: "setup",
    description: "The company's Kentucky AI tools, from its Kentucky AI account: one per model in My models (<model>_predict, _job, _batch), the Plan Indexer when added, usage and the model list. They appear as tools of this server and update by themselves when the company adds or removes a model. Shows each tool's model, price per call and Marketplace page. refresh:true asks the platform now. With no account it says how to sign in.",
    inputSchema: { type: "object", properties: { refresh: { type: "boolean" } } }, readOnly: true,
  },
];

export function buildServer({ env = process.env, fetchImpl = fetch, client, kentucky, staged = stagedFromEnv(env), openUrl,
  kaPollS = Number(env.OPENTAKEOFF_KA_POLL_S || KA_POLL_S) } = {}) {
  client ??= new AppClient({ env, fetchImpl });
  kentucky ??= new Kentucky({ env, fetchImpl, app: client, openUrl });
  const stages = new StageState(staged);
  // the open-source OpenTakeoff server's tools, with its arguments (oscompat.js): on unless OPENTAKEOFF_LEGACY_TOOLS=0
  const legacyOn = env.OPENTAKEOFF_LEGACY_TOOLS !== "0";
  const osState = new OsState(env);
  const server = new Server({ name: "opentakeoff", version: VERSION }, {
    capabilities: { tools: { listChanged: true }, resources: {} },
    instructions: INSTRUCTIONS + (staged ? `\n${STAGED_INSTRUCTIONS}` : ""),
  });
  let catalog = null;          // { tools, source, error? }
  let catalogLoading = null;
  let currentProject = null;   // the last project a call named: takeoff://sheets lists its sheets
  // the company's Kentucky AI tools (kentucky.js catalogue): listed under their own names, polled with If-None-Match
  let ka = { tools: [], version: null, via: null, error: null, loaded: false };
  let kaLoading = null;

  const getCatalog = async (force = false) => {
    if (catalog && !force && catalog.source === "app") return catalog;
    catalogLoading ??= loadCatalog(client, env).finally(() => { catalogLoading = null; });
    const before = catalog?.source;
    const loaded = await catalogLoading;
    catalog = { ...loaded, tools: loaded.tools.filter((t) => !isGated(t.name, env)) };   // One-Click's flood stays off the agent surface
    if (before && before !== "app" && catalog.source === "app") server.sendToolListChanged().catch(() => {});
    return catalog;
  };
  const byName = async () => new Map((await getCatalog()).tools.map((t) => [t.name, t]));

  // ── Kentucky AI catalogue ──────────────────────────────────────────────────
  const refreshKa = async ({ notify = true } = {}) => {
    kaLoading ??= (async () => {
      const before = ka.version;
      try {
        const c = await kentucky.catalogue();
        ka = { tools: c.tools, version: c.version, via: c.via, error: null, loaded: true };
      } catch (e) {
        // signed out (or the account changed): its tools go away; offline keeps the last catalogue
        if (e instanceof KentuckyError && e.code === "offline" && ka.tools.length) ka = { ...ka, error: e.message };
        else ka = { tools: [], version: null, via: null, error: e.message, loaded: true };
      }
      if (notify && before !== ka.version) server.sendToolListChanged().catch(() => {});
      return ka;
    })().finally(() => { kaLoading = null; });
    return kaLoading;
  };
  const kaTools = async () => (ka.loaded ? ka : refreshKa({ notify: false }));
  let kaTimer = null;
  if (kaPollS > 0) {
    kaTimer = setInterval(() => { refreshKa().catch(() => {}); }, kaPollS * 1000);
    kaTimer.unref?.();
  }
  server.onclose = () => { if (kaTimer) clearInterval(kaTimer); };
  const reserved = async () => new Set([...(await getCatalog()).tools.map((t) => t.name), ...STATIC_TOOLS.map((t) => t.name), "open_tool_stage",
    ...(legacyOn ? OS_NAMES : [])]);
  const kaMcpName = (name, taken) => (taken.has(name) ? `ka_${name}` : name);

  const localDefs = () => [
    ...STATIC_TOOLS.map((t) => ({ name: t.name, description: t.description, inputSchema: t.inputSchema,
      annotations: { readOnlyHint: !!t.readOnly, openWorldHint: t.name.includes("kentucky") || t.name.includes("vision") || t.name.includes("indexer") },
      _meta: { "opentakeoff/stage": t.stage } })),
    ...(staged ? [{
      name: "open_tool_stage",
      description: "Enable a stage of this server's tools. Exposure is staged to match the takeoff workflow: \"setup\" (orient and set the project up: projects, sheets, text, images, schedules and the read-only lists, plus the setup writes that come before measuring: a sheet's scale, the project's name and info, page rotation and order, documents, bid terms and the company library) is always on; \"measure\" (takeoffs, analyses, proposals), \"revise\" (edits, conditions, RFIs, estimate changes) and \"handoff\" (verification, estimates, exports) open here on demand. Idempotent, never closes another; the reply lists the tools that just became available.",
      inputSchema: { type: "object", required: ["stage"], properties: { stage: { type: "string", enum: OPENABLE } } },
      annotations: { readOnlyHint: true }, _meta: { "opentakeoff/stage": "setup" },
    }] : []),
  ];
  const localStage = (name) => STATIC_TOOLS.find((t) => t.name === name)?.stage ?? "setup";

  /** Every tool this server serves, as tools/list lists it; `open` keeps only the stages open now. */
  const toolDefs = async ({ open = true } = {}) => {
    const isOpen = (stage) => !open || stages.isOpen(stage);
    const { tools } = await getCatalog();
    const listed = localDefs().filter((t) => isOpen(t._meta["opentakeoff/stage"]));
    const names = new Set(listed.map((t) => t.name));
    const osNames = new Set(legacyOn ? OS_NAMES : []);
    for (const t of tools) {
      if (!isOpen(t.stage) || names.has(t.name) || isGated(t.name, env)) continue;
      listed.push(osNames.has(t.name) ? osToolDef(t.name, t, toMcpTool) : toMcpTool(t));
      names.add(t.name);
    }
    const appNames = new Set(tools.map((t) => t.name));
    for (const n of osNames) if (!appNames.has(n) && !names.has(n) && !isGated(n, env) && isOpen(osStage(n))) { listed.push(osToolDef(n, null, toMcpTool)); names.add(n); }
    const taken = await reserved();
    for (const t of (await kaTools()).tools) {
      const def = kaMcpTool(t, kaMcpName(t.name, taken));
      if (isOpen(def._meta["opentakeoff/stage"])) listed.push(def);
    }
    return listed.map(apiSafeTool);   // tuple arrays refused by the Anthropic API would drop the tool (app/schemafix.js)
  };

  server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools: await toolDefs() }));

  /**
   * discover_tools searches THIS server's tools (every stage), the list it is advertised for — not the in-app
   * Assistant's catalog (QA: it searched the Assistant's 18 tools and said the MCP had no tool it lists). A tool of a
   * stage not open yet says so, with the one call that opens it.
   */
  const discoverTools = async (a) => {
    const q = String(a.q ?? a.query ?? "").trim();
    const offset = Math.max(0, Number.parseInt(a.offset, 10) || 0);
    const limit = Math.min(20, Math.max(1, Number.parseInt(a.limit, 10) || 10));
    const bundle = String(a.bundle || "all");
    let rows = (await toolDefs({ open: false })).map((d) => ({ name: d.name, description: d.description || "",
      stage: d._meta?.["opentakeoff/stage"] || "setup", input_schema: d.inputSchema }));
    const STAGES = ["setup", "measure", "revise", "handoff"];
    if (STAGES.includes(bundle)) rows = rows.filter((r) => r.stage === bundle);
    let search = {};
    if (q) {
      const words = q.toLowerCase().split(/[^a-z0-9²³]+/).filter((w) => w.length > 1);
      const exact = rows.find((r) => r.name === q || r.name === q.replace(/\s+/g, "_"));
      const score = (r) => {
        if (r === exact) return 1e6;
        const name = r.name.toLowerCase(), nameWords = name.split("_"), text = `${name} ${r.description}`.toLowerCase();
        let s = 0;
        for (const w of words) {
          if (nameWords.includes(w)) s += 8; else if (name.includes(w)) s += 5;
          const stem = w.length > 4 ? w.slice(0, -1) : w;
          const hits = text.match(new RegExp(`\\b${stem.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`, "g"));
          if (hits) s += Math.min(3, hits.length);
        }
        return s;
      };
      rows = rows.map((r) => [score(r), r]).filter(([s]) => s > 0).sort((x, y) => y[0] - x[0] || x[1].name.localeCompare(y[1].name)).map(([, r]) => r);
      search = { q, search_notice: "Ranked over this MCP server's own tools (names and descriptions). Clear q to browse them all." };
    }
    const page = rows.slice(offset, offset + limit).map((r) => ({ ...r,
      ...(staged && !stages.isOpen(r.stage) ? { mcp_stage: r.stage, mcp_note: `Not listed yet: call open_tool_stage {stage:"${r.stage}"}, then ${r.name}.` } : {}) }));
    const all = await toolDefs({ open: false });
    return ok({ ...search, schema: "opentakeoff.mcp_tool_catalog.v1", namespace: "mcp", tools: page,
      available_count: all.length, count: rows.length, offset,
      next_offset: offset + page.length < rows.length ? offset + page.length : null,
      bundles: [{ id: "all", count: all.length }, ...STAGES.map((id) => ({ id, count: all.filter((d) => (d._meta?.["opentakeoff/stage"] || "setup") === id).length }))],
      ...(q && !rows.length ? { note: `No tool of this server matches "${q}". Clear q to list every tool (${all.length}).` } : {}) });
  };

  const handlers = {
    connection_status: async () => (await getCatalog(true), ok({ app: await client.status(), kentucky_ai: await kentucky.status(),
      // the free account is offered, never required (owner 2026-11-21): one sign-in for the app, this server and the marketplace
      ...((await kentucky.status()).connected ? {} : { sign_in_offer: "Sign in to Kentucky AI (free) for mailbox, backup, sharing " +
        "and marketplace tools: call kentucky_sign_in, or sign in under Settings → Account & AI in the app. Everything else " +
        "works without an account." }),
      tools: await (async () => {
        // count = every tool this server serves, the same number discover_tools calls available_count (review
        // 2026-12-03: this said 200, the app's tools alone, while discover_tools said 243); listed = the stages open now.
        const all = await toolDefs({ open: false });
        const listed = (await toolDefs()).length;
        return { source: catalog.source, count: all.length, listed, app_tools: catalog.tools.length,
          other_tools: all.length - catalog.tools.length,
          note: (listed < all.length ? `${listed} of ${all.length} are listed now; the rest open by stage: open_tool_stage("measure" | "revise" | "handoff"), or discover_tools with a query. ` : "") +
            `app_tools: the app's own agent tools; other_tools: this server's own, the open-source server's tool names and Kentucky AI tools.` };
      })() })),
    open_tool_stage: async ({ stage }) => {
      const res = stages.openStage(stage, [...(await getCatalog()).tools, ...STATIC_TOOLS]);
      if (res.enabled.length) server.sendToolListChanged().catch(() => {});
      return ok(res);
    },
    upload_documents: (a) => uploadDocuments(client, a),
    kentucky_status: async () => ok(await kentucky.status()),
    kentucky_sign_in: async ({ wait_s = 300 } = {}) => {
      // review 2026-12-03: the call waited for the person to finish before answering, so the agent never had the link
      // to give them (and a wait that ran out answered with no link at all). The link comes back as soon as it exists;
      // the sign-in finishes in the background (kentucky_status says when).
      let link = null, linkReady;
      const haveLink = new Promise((r) => { linkReady = r; });
      const flow = kentucky.signIn({ waitMs: wait_s * 1000, onUrl: (u) => { link = u; console.error(`Kentucky AI sign-in: ${u}`); linkReady(); } });
      const first = await Promise.race([haveLink.then(() => null), flow.then((res) => ({ res }), (err) => ({ err }))]);
      if (first?.err) throw first.err;                         // nothing to open (sign-in unavailable): no link handed out
      if (first?.res) { await refreshKa(); return ok({ ...first.res, url: link, kentucky_tools: ka.tools.length }); }
      flow.then(() => refreshKa(), () => {}).catch(() => {});
      return ok({ signed_in: false, waiting: true, url: link, wait_s,
        next: `Give the person this link to open in their browser and sign in to Kentucky AI (it stays good for ${wait_s} s). ` +
          "Then call kentucky_status: it says signed in once they finish." });
    },
    kentucky_sign_out: async () => { const r = await kentucky.signOut(); await refreshKa(); return ok(r); },
    list_kentucky_tools: async ({ refresh = false } = {}) => {
      const c = refresh ? await refreshKa() : await kaTools();
      if (!c.tools.length && c.error) return fail(c.error.includes("No Kentucky AI account") ? SIGN_IN_HELP : c.error);
      const taken = await reserved();
      return ok({ via: c.via, version: c.version, count: c.tools.length, tools: c.tools.map((t) => ({
        name: kaMcpName(t.name, taken), title: t.title || t.name, source: t.source || null, method: t.http?.method || null,
        ...(t.model ? { model: { slug: t.model.slug, name: t.model.name, task: t.model.task ?? null,
          price_per_call_usd: t.model.price_per_call_usd ?? null, page_url: t.model.page_url ?? null } } : {}),
      })), note: "Billed per use to the company. Every member can use these; adding a model is done on the Marketplace." });
    },
  };

  const appCall = async (name, pid, a) => {
    try { return await client.runTool(name, pid, a); } catch (e) { return { is_error: true, error: e?.message || String(e) }; }
  };
  /** One call to an app tool by its own name and arguments (the project the last call named when none is given). */
  const runApp = async (name, args) => {
    const spec = (await byName()).get(name);
    if (!spec) return fail(`Unknown tool ${name}.`);
    if (!stages.isOpen(spec.stage)) return fail(closedToolMessage(name, spec.stage));
    const { sent, local } = splitArgs(compatArgs(spec, args));
    if (spec.scoped !== false && !local.project_id && legacyOn && OS_NAMES.includes(name) && currentProject) local.project_id = currentProject;
    if (spec.scoped !== false && !local.project_id) return fail(`${name} works on a project: pass project_id (list_projects names them).`);
    if (local.project_id) currentProject = local.project_id;
    const scopeFor = spec.scoped === false ? null : local.project_id;
    const res = await client.runTool(name, scopeFor, sent);
    return present(client, spec, res, local, env);
  };
  const osCtx = {
    ok, fail, staged, client, state: osState,
    pid: (a) => {
      const p = a.project_id || currentProject;
      if (!p) throw new Error("Which project? Pass project_id (list_projects names them), or call load_plan {path} first.");
      currentProject = p;
      return p;
    },
    current: () => currentProject,
    setProject: (p) => { currentProject = p; },
    call: appCall,
    raw: async (name, pid, a) => {
      const r = await client.runTool(name, pid, a);
      if (r.is_error) throw new Error(r.error || JSON.stringify(r.json));
      return r.json ?? {};
    },
    image: (res) => ({ content: [{ type: "image", data: res.image.data, mimeType: res.image.media_type || "image/png" },
      { type: "text", text: JSON.stringify(res.json ?? {}, null, 1) }] }),
    upload: (pid, paths) => uploadDocuments(client, { project_id: pid, paths }),
    save: (p, bytes, overwrite) => safeWrite(p, bytes, { overwrite, env }),
    clientInfo: () => server.getClientVersion() || { name: "unknown", version: "0" },
    passthrough: (name, a) => runApp(name, a),
    openStage: async (stage) => {
      const res = stages.openStage(stage, [...(await getCatalog()).tools, ...STATIC_TOOLS]);
      if (res.enabled.length) server.sendToolListChanged().catch(() => {});
      return ok(res);
    },
  };

  server.setRequestHandler(CallToolRequestSchema, async (req) => {
    const name = req.params.name;
    const args = req.params.arguments || {};
    try {
      if (isGated(name, env)) return fail(GATE_MESSAGE);
      if (name === "open_tool_stage" && !staged) return ok({ enabled: [], note: "Every tool is listed already on this server (no stages)." });
      if (legacyOn && OS_NAMES.includes(name)) {
        const spec = (await byName()).get(name);
        if (!spec || isOsCall(name, args, spec)) {
          const stage = spec?.stage ?? osStage(name);
          if (!stages.isOpen(stage)) return fail(closedToolMessage(name, stage));
          if (args.project_id) currentProject = args.project_id;
          return await runOs(name, args, osCtx);
        }
      }
      if (name === "discover_tools") return await discoverTools(args);
      if (handlers[name]) {
        if (!stages.isOpen(localStage(name))) return fail(closedToolMessage(name, localStage(name)));
        return await handlers[name](args);
      }
      const spec = (await byName()).get(name);
      if (!spec) {
        const taken = await reserved();
        const kt = (await kaTools()).tools.find((t) => kaMcpName(t.name, taken) === name);
        if (kt) {
          const stage = kaStage(kt);
          if (!stages.isOpen(stage)) return fail(closedToolMessage(name, stage));
          return await runKaTool(client, kentucky, kt, args);
        }
        return fail(`Unknown tool ${name}. tools/list names every tool; takeoff://wiki/tool-index lists them by stage. ` +
          "A Kentucky AI tool that was just removed from the company's models is gone too (list_kentucky_tools).");
      }
      return await runApp(name, args);
    } catch (e) {
      if (e instanceof KentuckyError && e.code === "signed_out") return fail(SIGN_IN_HELP);
      return fail(e?.message || String(e));
    }
  });

  // ── resources ──────────────────────────────────────────────────────────────
  const wikiRes = () => [...WIKI.map((p) => ({ uri: p.key === "index" ? "takeoff://wiki" : `takeoff://wiki/${p.key}`, name: `wiki-${p.key}`,
    title: p.title, mimeType: "text/markdown" })),
  { uri: "takeoff://wiki/tool-index", name: "wiki-tool-index", title: "Tool index", mimeType: "text/markdown" }];

  server.setRequestHandler(ListResourcesRequestSchema, async () => ({
    resources: [
      { uri: "takeoff://projects", name: "projects", title: "Projects", description: "Every project this install can see. Read first.", mimeType: "application/json" },
      { uri: "takeoff://sheets", name: "sheets", title: "Sheets of the current project", description: "The sheets of the project the last call named (or how to pick one).", mimeType: "application/json" },
      ...wikiRes(),
    ],
  }));
  server.setRequestHandler(ListResourceTemplatesRequestSchema, async () => ({
    resourceTemplates: [
      { uriTemplate: "takeoff://project/{project_id}/sheets", name: "project-sheets", title: "A project's sheets", mimeType: "application/json" },
      { uriTemplate: "takeoff://project/{project_id}/sheet/{sheet_id}", name: "sheet", title: "One sheet's metadata", mimeType: "application/json" },
      { uriTemplate: "takeoff://project/{project_id}/sheet/{sheet_id}/text", name: "sheet-text", title: "A sheet's text", mimeType: "text/plain" },
      { uriTemplate: "takeoff://project/{project_id}/sheet/{sheet_id}/image", name: "sheet-image", title: "A sheet rendered", mimeType: "image/png" },
      { uriTemplate: "takeoff://wiki/{page}", name: "wiki", title: "OpenTakeoff knowledge", mimeType: "text/markdown" },
    ],
  }));

  const runOrThrow = async (name, pid, args) => {
    const r = await client.runTool(name, pid, args);
    if (r.is_error) throw new Error(r.error || JSON.stringify(r.json));
    return r;
  };

  server.setRequestHandler(ReadResourceRequestSchema, async (req) => {
    const uri = req.params.uri;
    const json = (data) => ({ contents: [{ uri, mimeType: "application/json", text: JSON.stringify(data, null, 1) }] });
    if (uri === "takeoff://wiki" || uri.startsWith("takeoff://wiki/")) {
      const key = uri === "takeoff://wiki" ? "index" : decodeURIComponent(uri.slice("takeoff://wiki/".length));
      const page = key === "tool-index" ? { text: toolIndex((await getCatalog()).tools) } : WIKI.find((p) => p.key === key);
      if (!page) throw new Error(`No wiki page ${key}; takeoff://wiki lists them.`);
      return { contents: [{ uri, mimeType: "text/markdown", text: `OpenTakeoff MCP ${VERSION}. Reading changes nothing.\n\n${page.text}` }] };
    }
    if (uri === "takeoff://projects") return json((await runOrThrow("list_projects", null, {})).json);
    let m;
    if (uri === "takeoff://sheets") {
      if (!currentProject) return json({ sheets: [], next: "No project picked yet: read takeoff://projects, then takeoff://project/{project_id}/sheets (or call any tool with project_id)." });
      return json(await sheetsOf(currentProject));
    }
    if ((m = /^takeoff:\/\/project\/([^/]+)\/sheets$/.exec(uri))) return json(await sheetsOf(decodeURIComponent(m[1])));
    if ((m = /^takeoff:\/\/project\/([^/]+)\/sheet\/([^/]+)(\/text|\/image)?$/.exec(uri))) {
      const pid = decodeURIComponent(m[1]);
      const sheet = decodeURIComponent(m[2]);
      currentProject = pid;
      if (m[3] === "/text") {
        const r = await runOrThrow("read_sheet_text", pid, { sheet_id: sheet });
        const lines = r.json?.lines;
        const body = Array.isArray(lines) ? lines.map((l) => (typeof l === "string" ? l : l.text)).filter(Boolean).join("\n") : JSON.stringify(r.json, null, 1);
        return { contents: [{ uri, mimeType: "text/plain", text: body }] };
      }
      if (m[3] === "/image") {
        const r = await runOrThrow("get_sheet_image", pid, { sheet_id: sheet });
        if (!r.image?.data) throw new Error("the app rendered no image for this sheet");
        return { contents: [{ uri, mimeType: r.image.media_type || "image/png", blob: r.image.data }] };
      }
      const all = await sheetsOf(pid);
      const row = (all.sheets || []).find((s) => s.sheet_id === sheet);
      if (!row) throw new Error(`No sheet ${sheet} in project ${pid}; read takeoff://project/${encodeURIComponent(pid)}/sheets.`);
      return json(row);
    }
    throw new Error(`Unknown resource ${uri}; resources/list and resources/templates/list name them.`);
  });

  async function sheetsOf(pid) {
    const r = await runOrThrow("get_annotations", pid, { summary: true });
    const sheets = (r.json?.sheets || []).map((s) => ({
      sheet_id: s.sheet_id, label: s.label || s.page_label || null, scale_set: typeof s.units_per_px === "number",
      units_per_px: s.units_per_px ?? null,
      uri: `takeoff://project/${encodeURIComponent(pid)}/sheet/${encodeURIComponent(s.sheet_id)}`,
    }));
    const seen = new Set(sheets.map((s) => s.sheet_id));
    for (const sp of r.json?.source_pages || []) {      // pages not opened on the canvas yet (open_sheet opens one)
      if (seen.has(sp.sheet_id)) continue;
      sheets.push({ sheet_id: sp.sheet_id, label: null, scale_set: false, units_per_px: null, on_canvas: false,
        uri: `takeoff://project/${encodeURIComponent(pid)}/sheet/${encodeURIComponent(sp.sheet_id)}` });
    }
    return { project_id: pid, sheets, count: sheets.length,
      ...(sheets.length ? {} : { next: "No sheets are on the canvas yet: upload_documents puts plans in, and get_plan_index lists the set." }) };
  }

  server.getCatalog = getCatalog;
  server.refreshKa = refreshKa;
  server.stages = stages;
  return server;
}

/** 0.9 argument names on tools that kept their name: sheet → sheet_id, and path → save_to on a file export. */
export function compatArgs(spec, args) {
  const props = spec?.input_schema?.properties || {};
  const out = { ...args };
  if ("sheet" in out && !("sheet" in props) && "sheet_id" in props && !("sheet_id" in out)) { out.sheet_id = out.sheet; delete out.sheet; }
  if ("path" in out && !("path" in props) && spec?.kind === "binary" && !("save_to" in out)) { out.save_to = out.path; delete out.path; }
  return out;
}

/** The app's tool answer → an MCP result. Saves a binary export when save_to was given. */
async function present(client, spec, res, local, env) {
  if (res.state === "awaiting_approval") return ok(res);
  if (res.is_error) {
    const extra = res.conflict ? `\n${JSON.stringify(res.conflict)}` : "";
    return fail(`${res.error || JSON.stringify(res.json)}${extra}`);
  }
  let data = res.json;
  if (res.scale_warnings?.length && data && typeof data === "object" && !Array.isArray(data)) {
    data = { ...data, scale_warnings: res.scale_warnings };
  }
  if (spec.kind === "binary" && data?.download_path && data.nothing_to_export) {
    // an empty export is not a file to hand over (QA: an empty estimate and a $0 bid sheet were called "ready")
    data = { ...data, note: data.note || `Nothing to export yet: ${data.reason}.` };
  } else if (spec.kind === "binary" && data?.download_path) {
    if (local.save_to) {
      const bytes = await client.download(data.download_path);
      const saved = await safeWrite(local.save_to, bytes, { overwrite: local.overwrite === true, env });
      data = { ...data, saved_to: saved.path, saved_bytes: saved.bytes,
        note: `Saved to ${saved.path}. Give the person this path.` };
    } else {
      data = { ...data, note: "The file is ready in the app. Pass save_to (a file path on this computer) to save it into the job folder." };
    }
  }
  if (res.image?.data) {
    return { content: [{ type: "image", data: res.image.data, mimeType: res.image.media_type || "image/png" },
      { type: "text", text: JSON.stringify(data, null, 1) }] };
  }
  return ok(data ?? {});
}

async function uploadDocuments(client, { project_id, paths, kind = "source", role = "" }) {
  const pid = encodeURIComponent(project_id);
  const files = [];
  for (const p of paths) files.push(await localFile(p));
  const dupe = files.map((f) => f.name).find((n, i, a) => a.indexOf(n) !== i);
  if (dupe) throw new Error(`two paths share the file name "${dupe}" — the project keys files by name; rename one`);
  const send = async (route, form) => {
    const res = await client.request("POST", `/api/projects/${pid}${route}`, undefined, { raw: true, form, timeoutMs: 10 * 60_000 });
    return res.json();
  };
  if (kind === "attachment") {
    const big = files.find((f) => f.bytes > CHUNK_BYTES);
    if (big) throw new Error(`${big.name} is over 64 MB — attachments go up whole. A planset belongs under kind 'source'.`);
  }
  const uploaded = [];
  const revised = [];
  let last = null;
  let added = 0;
  const small = kind === "attachment" ? files : files.filter((f) => f.bytes <= CHUNK_BYTES);
  const large = kind === "attachment" ? [] : files.filter((f) => f.bytes > CHUNK_BYTES);
  if (small.length) {
    const form = new FormData();
    for (const f of small) form.append("files", await openAsBlob(f.path), f.name);
    last = await send(kind === "attachment" ? `/attachments${role ? `?role=${encodeURIComponent(role)}` : ""}` : "/upload", form);
    added += last?.added || 0;
    if (Array.isArray(last?.revised)) revised.push(...last.revised);
    for (const f of small) uploaded.push({ name: f.name, bytes: f.bytes, via: "whole" });
  }
  for (const f of large) {
    const blob = await openAsBlob(f.path);
    const total = Math.ceil(f.bytes / CHUNK_BYTES);
    const uploadId = randomUUID();
    for (let i = 0; i < total; i++) {
      const form = new FormData();
      form.append("upload_id", uploadId); form.append("name", f.name);
      form.append("index", String(i)); form.append("total", String(total));
      form.append("chunk", blob.slice(i * CHUNK_BYTES, Math.min(f.bytes, (i + 1) * CHUNK_BYTES)), f.name);
      last = await send("/upload-chunk", form);
    }
    added += last?.added || 0;
    if (Array.isArray(last?.revised)) revised.push(...last.revised);
    uploaded.push({ name: f.name, bytes: f.bytes, via: `chunked×${total}` });
  }
  return ok({ project_id, kind, uploaded, added, revised, source_files: last?.source_files || [] });
}

// ── Kentucky AI catalogue tools ─────────────────────────────────────────────
// No per-model code: a catalogue entry's own name, description and JSON Schema become the MCP tool. The one addition is
// generic and keyed on the schema's shape: an input that takes a base64 `image` (or `pdf`) also takes `image_path` /
// `sheet_image` (a sheet rendered by the app) / `pdf_path`, filled in here — an agent cannot paste megabytes of base64.

const isB64 = (p) => p && p.type === "string" && (p.contentEncoding === "base64" || /base64/i.test(p.description || ""));

export const kaStage = (t) => (String(t.http?.method || "GET").toUpperCase() === "GET" ? "setup" : "measure");

export function kaMcpTool(t, name) {
  const schema = structuredClone(t.input_schema && typeof t.input_schema === "object" ? t.input_schema : { type: "object" });
  schema.type = "object";
  schema.properties ??= {};
  const helpers = [];
  if (isB64(schema.properties.image)) {
    schema.properties.image_path = { type: "string", minLength: 1, description: "Instead of image: a PNG/JPEG on this computer." };
    schema.properties.sheet_image = { type: "object", required: ["project_id", "sheet_id"], description:
      "Instead of image: a sheet of an OpenTakeoff project, rendered by the app (crop as page fractions [x0,y0,x1,y1]).",
      properties: { project_id: { type: "string" }, sheet_id: { type: "string" },
        crop: { type: "array", minItems: 4, maxItems: 4, items: { type: "number", minimum: 0, maximum: 1 } },
        px: { type: "integer", minimum: 256, maximum: 4096 } } };
    helpers.push("image");
  }
  if (isB64(schema.properties.pdf)) {
    schema.properties.pdf_path = { type: "string", minLength: 1, description: "Instead of pdf: a PDF on this computer." };
    helpers.push("pdf");
  }
  if (Array.isArray(schema.required)) schema.required = schema.required.filter((k) => !helpers.includes(k));
  const price = t.model?.price_per_call_usd;
  const note = [`Kentucky AI${t.model?.name ? ` — ${t.model.name}` : ""}: billed per use to the company${typeof price === "number" ? ` ($${price} a call)` : ""}.`];
  if (typeof price === "number" && price > 0) {
    // the owner's spend control (agent_core.settings auto_approve_usd_per_call) applies however a model is called
    schema.properties.confirmed = { type: "boolean", description:
      "true only after the person agreed to the price this tool quoted (needs_confirmation). Never set it on a first call." };
    note.push("Priced above what the company's owner lets an agent spend without asking, the first call answers " +
      "needs_confirmation with a quote and runs nothing: ask the person, then call again with the same arguments and " +
      "confirmed: true.");
  }
  if (t.model?.page_url) note.push(`Model page: ${t.model.page_url}`);
  return {
    name,
    description: [t.description || t.title || t.name, ...note].join(" "),
    inputSchema: schema,
    annotations: { title: t.title || t.name, readOnlyHint: kaStage(t) === "setup", openWorldHint: true },
    _meta: { "opentakeoff/stage": kaStage(t), "opentakeoff/kind": "kentucky_ai", "kentucky/tool": t.name },
  };
}

async function runKaTool(client, kentucky, t, a) {
  const args = { ...a };
  let frame = null;
  if (args.image_path) {
    const f = await localFile(args.image_path);
    const ext = path.extname(f.name).toLowerCase();
    if (![".png", ".jpg", ".jpeg"].includes(ext)) throw new Error("image_path must be a .png or .jpg");
    if (f.bytes > MAX_IMAGE_BYTES) throw new Error(`${f.name} is over ${MAX_IMAGE_BYTES / 1048576} MB`);
    args.image = (await readFile(f.path)).toString("base64");
    frame = { source: "file", name: f.name };
  } else if (args.sheet_image) {
    const si = args.sheet_image;
    const r = await client.runTool("get_sheet_image", si.project_id,
      { sheet_id: si.sheet_id, ...(si.crop ? { crop: si.crop } : {}), ...(si.px ? { px: si.px } : {}) });
    if (r.is_error || !r.image?.data) throw new Error(r.error || "the app rendered no image for this sheet");
    args.image = r.image.data;
    frame = { source: "sheet", project_id: si.project_id, sheet_id: si.sheet_id, crop: si.crop || [0, 0, 1, 1],
      width_px: r.json?.width_px ?? null, height_px: r.json?.height_px ?? null,
      note: "A pixel (x, y) in the answer is page fraction crop[0] + x/width_px·(crop[2]−crop[0]), likewise y." };
  }
  if (args.pdf_path) {
    const f = await localFile(args.pdf_path);
    if (f.bytes > MAX_PDF_BYTES) throw new Error(`${f.name} is over ${MAX_PDF_BYTES / 1048576} MB`);
    args.pdf = (await readFile(f.path)).toString("base64");
    frame = { source: "file", name: f.name };
  }
  delete args.image_path; delete args.sheet_image; delete args.pdf_path;
  const { via, data, quote } = await kentucky.callTool(t.name, args);
  if (quote) return ok({ via, tool: t.name, state: "needs_confirmation", quote,
    next: "Nothing ran and nothing was billed. Tell the person the price; only if they say yes, call this tool again with the same arguments and confirmed: true." });
  return ok({ via, tool: t.name, ...(frame ? { frame } : {}), result: data,
    ...(kaStage(t) === "measure" ? { note: "Evidence to review, not takeoff: look where the model found things before proposing quantities." } : {}) });
}

export { OPEN_APP, OVERWRITE_DESC };
