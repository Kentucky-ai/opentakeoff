// Staged tool exposure (ported from the open-source server's src/staging.ts). 188 tool schemas is real token
// weight for a session that may never touch half of them, so the surface grows along the workflow the
// instructions teach: setup (orient: projects, sheets, text, images, schedules, the read-only lists; and the project's
// own setup writes that come before measuring: scale, name and info, pages, documents, bid terms, library) is enabled at start; "measure"
// (takeoffs, traces, sweeps, proposals), "revise" (edit, annotate, approve-gated estimate changes) and "handoff"
// (summaries, estimates, exports) open with open_tool_stage. Opening is instant, idempotent, never closes anything.
// Each tool's stage comes from the app (mcp_api.stage_of), so the table can never drift from the registry.
// OPENTAKEOFF_MCP_STAGED_TOOLS=0 turns staging off (every tool listed at once).

export const STAGES = ["setup", "measure", "revise", "handoff"];
export const OPENABLE = ["measure", "revise", "handoff"];

export const STAGED_INSTRUCTIONS =
  "TOOL EXPOSURE IS STAGED: only the setup tools are enabled at start: reading the set (projects, sheets, text, images, " +
  "schedules, the read-only lists) and the project's own setup, which does write (a sheet's scale, the project's name and " +
  "info, page rotation and order, documents, bid terms, the company library). Before measuring, call open_tool_stage " +
  "{stage:\"measure\"}; likewise \"revise\" for edits, conditions, RFIs and estimate changes, and \"handoff\" for " +
  "summaries, estimates and exports. Opening a stage is instant, idempotent, and never closes anything. A tool you " +
  "don't see may be in a stage that isn't open: never tell the person a tool doesn't exist, or that they must do " +
  "something by hand, before discover_tools {q} has searched for it (it names the stage that lists each tool it finds) " +
  "or you have opened every stage.";

export function stagedFromEnv(env = process.env) {
  return (env.OPENTAKEOFF_MCP_STAGED_TOOLS ?? "1").trim() !== "0";
}

export class StageState {
  constructor(staged) {
    this.staged = staged;
    this.open = new Set(staged ? ["setup"] : STAGES);
  }

  isOpen(stage) { return !this.staged || this.open.has(stage ?? "setup"); }

  /** Opens `stage`; returns the names that became available from `tools` ({name, stage}). */
  openStage(stage, tools) {
    if (!OPENABLE.includes(stage)) throw new Error(`stage must be one of ${OPENABLE.join(", ")}`);
    const was = this.open.has(stage);
    this.open.add(stage);
    return {
      stage,
      enabled: was ? [] : tools.filter((t) => t.stage === stage).map((t) => t.name),
      open_stages: STAGES.filter((s) => this.open.has(s)),
      closed_stages: STAGES.filter((s) => !this.open.has(s)),
    };
  }
}

/** A refusal names the next move. */
export function closedToolMessage(tool, stage) {
  return `Tool ${tool} is in the "${stage}" stage, which is not open yet. Call open_tool_stage {stage:"${stage}"} and ` +
    `then call ${tool} again. Opening a stage is instant, idempotent, and never closes anything.`;
}
