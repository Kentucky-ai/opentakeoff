// The Assistant's turn model — the pure half of the panel (node-tested in
// scripts/test_assistant_turns.mjs). A turn is what one message becomes:
//
//   { id, ask, images:[{thumb,name}], steps:[…], draft, reply, thinking,
//     status: "running" | "done" | "stopped" | "error", error:{code,message}|null }
//
// `applyEvent` folds the live feed (POST /api/assistant/stream) into the turn:
// thinking → a model call started; delta → words streaming in (shown as the
// draft answer); say → the model's words between tools (become a trace line);
// tool / done_tool → a step starts / finishes (with a canvas or download link);
// final / error → the turn settles. Steps are a TRACE, never controls: Accept
// still lives on the canvas.
import { tx } from "../i18n/index.js";

// Plain-words label for each tool the agent can run (backend/agent_tools.py).
// Anything unlisted falls back to its name with the underscores taken out.
// One user vocabulary (lib/vocabulary.js): suggestions you keep or dismiss, questions you answer; never "record",
// "pencil", "procedure", "candidate" (audit #59). The labels are English keys shown through tx() by stepLabel.
// i18n: translate values
export const STEP = {
  lookup_mark: 'Looking up the mark in the plans',
  room_facts: 'Reading the room from the plans',
  door_facts: 'Reading the door from the plans',
  project_status: 'Checking what is left',
  get_record: 'Reading what the plans say',
  search_record: 'Searching the plans',
  project_review: 'Reading the open review items',
  correct_record: 'Suggesting a correction for your review',
  spec_facts: 'Reading the specifications',
  schedule_facts: 'Reading the schedule',
  count_facts: 'Checking what is already counted',
  sheet_facts: 'Finding the sheets',
  project_facts: 'Reading what the drawings print',
  get_estimate_review_context: 'Checking the current bid and review coverage',
  read_review_evidence: 'Reading the source behind a review finding',
  propose_estimate_review: 'Saving cited concerns for your review',
  read_library_assistance: 'Reading your library assistance request',
  propose_library_assistance: 'Saving a library draft for your review',
  read_library_intake: 'Reading your company file',
  preview_library_import: 'Preparing an import for you to review',
  draft_library_assemblies: 'Drafting assemblies for you to review',
  keep_library_file: 'Keeping the file as a company reference',
  add_attachments_to_library: 'Reading the attached quote for your library',
  read_project_notes: "Reading saved project notes",
  read_project_records: "Reading the saved project work",
  read_costbook_records: "Reading company costs and assemblies",
  find_saved_workflows: "Finding your saved workflows",
  get_workflow_memory: "Checking a remembered allowance",
  review_saved_workflow: "Preparing your workflow review",
  get_spec_index: 'Finding specification documents',
  get_spec_sections: 'Finding specification sections',
  get_spec_coverage: 'Checking specification reading gaps',
  search_specifications: 'Finding specification requirements',
  read_spec_clause: 'Reading a specification clause',
  quote_spec_clause: 'Checking an exact specification quote',
  get_spec_instructions: 'Finding confirmed specification instructions',
  read_spec_instruction: 'Reading a confirmed specification instruction',
  get_spec_requirements: 'Finding specification requirement proposals',
  read_spec_requirement: 'Reading a specification requirement proposal',
  propose_spec_requirement: 'Saving a specification requirement for review',
  read_spec_section: 'Reading specification sections',
  get_spec_trades: 'Finding the trades in the specifications',
  get_spec_trade_packet: 'Gathering a trade\'s specification sections',
  read_spec_article: 'Reading a specification article',
  index_specification: 'Indexing the specification document',
  discover_tools: "Finding available tools",
  get_project_model: "Reading the project",
  read_project_info: "Reading the project info off the plans",
  fill_project_info: "Filling in the project info from the plans",
  set_project_info: "Saving the project info",
  rename_project: "Renaming the project",
  resolve_materials: "Looking up materials",
  get_annotations: "Reading what's on the sheets",
  read_sheet_text: "Reading the sheet text",
  verify_drawing_evidence: "Checking the current source evidence",
  query_table: "Reading schedule cells",
  read_drawing_links: "Reading linked notes and tags",
  find_schedule: "Finding schedules",
  name_sheets: "Reading sheet names",
  sheet_references: "Checking drawing references",
  compare_takeoffs: "Comparing saved takeoffs",
  schedule_plan_match: "Matching schedules to the plans",
  review_hvac_schedule: "Matching schedules to the plans",
  find_text: "Searching the drawings",
  resolve_tag: "Looking up a room in the finish schedule",
  read_drawn_doors: "Reading the doors drawn on the sheet",
  read_printed_scale: "Reading the scale printed on the sheet",
  search_drawings: "Searching every sheet",
  get_sheet_image: "Looking at the sheet",
  get_sheet_vectors: "Reading the wall lines",
  process_floor_sheet: "Finding the rooms on the sheet",
  trace_room: "Tracing a room",
  one_click: "Tracing a room",
  detect_rooms: "Finding rooms",
  propose_takeoff: "Adding suggestions to the sheet",
  propose_missed_items: "Adding what the check found missing",
  set_condition_height: "Setting a height from the drawings",
  preview_takeoff_sheets: "Checking your takeoff sheets",
  get_agent_operation: "Checking that your work was saved",
  propose_price_edit: "Suggesting a project price for your approval",
  propose_quantity_edit: "Suggesting a typed quantity for your approval",
  propose_estimate_changes: "Putting your prices, cartons and waste on one card for your approval",
  find_manufacturer_coverage: "Looking up the manufacturer's published coverage",
  propose_coverage_edit: "Suggesting the manufacturer's coverage for your approval",
  get_estimate_proposals: "Checking estimate changes waiting for your review",
  get_candidate: "Checking a measured room",
  list_candidates: "Reading more measured rooms",
  get_candidate_image: "Inspecting its outline on the drawing",
  get_candidates_image: "Checking the rooms together on the drawing",
  propose_candidates: "Adding the rooms as suggestions",
  propose_floor_from_walls: "Drawing floor areas from the wall lines",
  trace_open_area: "Tracing the open areas from the wall lines",
  detect_pours: "Outlining the slabs, footings and pads from the sheet's linework",
  withdraw_proposal: "Removing a suggestion",
  send_takeoff_to_estimate: "Sending the takeoff to the estimate",
  correct_accepted_shapes: "Correcting kept shapes",
  propose_shape_review: "Listing the shapes you named on one card for your approval",
  revise_proposal: "Revising a suggestion",
  derive_base: "Working out the base",
  combine_candidates: "Fixing room outlines",
  run_takeoff: "Running the AI takeoff",
  takeoff: "Running the takeoff: schedule, model, conditions",
  floor_takeoff: "Taking off the floor areas",
  count_takeoff: "Counting the tagged fixtures on the sheet",
  trade_takeoff: "Counting the trade's fixtures on every plan sheet",
  wall_finish_takeoff: "Taking off wall finishes room by room",
  elevation_wall_area: "Taking off wall finishes from the elevations",
  takeoff_method: "Reading the measuring method",
  ceiling_takeoff: "Taking off ceilings room by room",
  painter_trim_takeoff: "Counting painted doors, frames and trim",
  doors_windows_takeoff: "Counting doors and windows from their schedules and plan tags",
  find_doors: "Finding doors on the sheet with the door model",
  move_condition_trade: "Moving a condition to its trade",
  electrical_takeoff: "Counting electrical devices from the legend and sizing the wire",
  framing_takeoff: "Measuring the walls by wall type from the legend",
  roof_takeoff: "Reading the roof plan: roof areas, edges and drains",
  roof_accessories: "Figuring squares, drip edge, starter and ridge cap",
  concrete_card: "Figuring the pour CY, rebar, forms, vapor retarder and finish",
  masonry_card: "Figuring the masonry units, mortar, reinforcing, grout and lintels",
  earthwork_takeoff: "Figuring cut and fill by average end area, trenches, paving and footings",
  siding_takeoff: "Figuring siding area, trim and starter from the elevations",
  soffit_fascia_takeoff: "Figuring soffit and fascia",
  glazing_takeoff: "Figuring glass, lites and mullions",
  ceiling_grid: "Figuring ceiling tiles and grid",
  electrical_rollup: "Figuring wire, couplings, straps and boxes",
  plumbing_rollup: "Figuring pipe hangers, fittings and insulation",
  open_sheet: "Opening the sheet",
  stitch_sheets: "Stitching sheets across the match line",
  align_stitch: "Aligning the stitched sheets",
  floor_model_start: "Finding the rooms",
  floor_model_status: "Checking on the rooms",
  floor_model_click: "Finding the room at that point",
  derive_transitions: "Working out the transitions",
  plan_finishes: "Reading each room's finishes off the plan",
  add_condition: "Adding a condition",
  duplicate_condition: "Copying a condition",
  split_condition: "Splitting a condition",
  propose_condition_edit: "Suggesting a condition change",
  set_scale: "Setting the sheet scale",
  list_alternates: "Checking alternates",
  set_alternate: "Setting an alternate",
  add_bid_terms: "Adding a line to the bid's exclusions / inclusions",
  set_bid_terms: "Updating the bid's inclusions / exclusions",
  set_proposal_warranty: "Updating this proposal's warranty",
  withdraw_condition_edit: "Withdrawing a condition change",
  set_roll_setup: "Setting up the roll layout",
  set_estimating_rule: "Changing how the estimate figures it",
  set_multiplier: "Setting a unit count",
  log_correction: "Noting a correction",
  scope_duplicates: "Checking for duplicate scope",
  scope_merge: "Merging scope",
  list_sheet_revisions: "Checking sheet revisions",
  compare_sheets: "Comparing the revised sheet",
  addendum_changes: "Reading what the addendum changed",
  addendum_item_suggestions: "Reading the addendum's items",
  record_addendum: "Recording an addendum",
  link_sheet_revision: "Linking a revised sheet",
  list_rfis: "Checking the RFIs",
  create_rfi: "Drafting an RFI",
  resolve_rfi: "Closing an RFI",
  delete_rfi: "Removing an RFI",
  rfi_email: "Drafting the RFI email",
  rfi_package: "Building the RFI package",
  raise_decision: "Adding a question for you",
  list_decisions: "Checking open questions",
  build_estimate: "Building the estimate",
  estimate_summary: "Pricing the estimate",
  export_bidsheet: "Exporting the bid sheet",
  export_proposal: "Drafting the proposal",
  export_takeoff: "Exporting the takeoff",
  export_condition_report: "Exporting the condition report",
  export_dxf: "Exporting the CAD drawing",
  export_marked_set: "Exporting the marked set",
  annotate: "Adding a note to the sheet",
  link_annotation: "Linking a note",
  edit_annotation: "Editing a note",
  list_annotations: "Reading the notes",
  mark_verdict: "Marking a review",
  delete_verdict: "Clearing a review",
  list_projects: "Looking at your projects",
  create_project: "Starting a project",
  open_project: "Opening the project",
  draft_company_setup: "Filling in your company setup",
  list_library: "Checking your bid sheets and templates",
  list_inbox: "Checking the inbox",
  search_job_mail: "Searching job mail",
  read_mail_quote: "Reading the vendor quote",
  propose_missed_items: "Adding the missed items",
  set_condition_height: "Setting the condition height",
  read_inbox_message: "Reading the email",
  propose_inbox_action: "Lining up what the email asks for",
  draft_rfqs: "Drafting the vendor RFQs",
  draft_proposal_email: "Drafting the email to the GC",
  draft_po: "Drafting the purchase orders",
  get_project_library: "Checking which templates this project uses",
  set_project_library: "Choosing the bid sheet and templates",
  preview_estimate_template: "Previewing the estimate template",
  apply_estimate_template: "Applying the estimate template",
  add_attachments_to_project: "Saving your plans to the project",
  start_parse: "Reading the plans",
  parse_status: "Checking on the reading",
  verify_takeoff: "Checking saved quantities",
  symbol_sweep: "Counting a repeated symbol",
  trace_line: "Tracing a drawn line",
  list_systems: "Reading the drawn runs",
  get_systems_image: "Looking at the numbered runs",
  list_system_stops: "Finding the fittings on a run",
  read_riser_diagram: "Reading the riser diagram",
  measure_systems: "Measuring the runs",
  propose_symbol_count: "Suggesting the symbol counts",
  get_wall_model: "Reading the wall tile",
  get_plan_index: "Checking what the plan set holds",
  get_sheet_graph: "Reading the schedules across the set",
  read_room_finish_schedule: "Reading the room finish schedule",
  reconcile_rooms: "Checking plan rooms against the schedule",
};
// Tools whose result changes what a project's own page shows (documents, the read, the library pick,
// the estimate) — the panel tells the page to re-pull after one of these.
export const PROJECT_WRITES = new Set([
  'propose_estimate_review', 'propose_library_assistance',
  "create_project", "rename_project", "add_attachments_to_project", "start_parse", "set_project_library", "apply_estimate_template",
  "propose_price_edit", "propose_quantity_edit", "propose_estimate_changes", "propose_coverage_edit", "build_estimate", "create_rfi", "resolve_rfi", "delete_rfi", "scope_merge", "add_bid_terms", "set_bid_terms", "set_proposal_warranty",
]);
// A finished step that changed the project — a saved write, or any tool the server marks `writes`
// (pencil proposals, canvas edits, a parse): an open canvas or project page refetches what it shows.
export const wroteProject = (ev) => !!ev && ev.kind === "done_tool" && !!ev.ok && (!!ev.writes || PROJECT_WRITES.has(ev.tool));
// A call refused only because the turn's deadline or tool budget was already spent never ran, and the assistant
// repeats it next round (live 2026-10-18, Office: six "Revising a proposal" lines shown red, all succeeded one round
// later). The backend flags these with `deferred: true` on done_tool; the summary text is the fallback for stored runs.
const DEFERRED_RE = /not run: (execution deadline spent|tool or operation budget spent|backend operation budget spent)/;
export const isDeferred = (ev) => !!ev && !ev.ok && (ev.deferred === true || DEFERRED_RE.test(ev.summary || ""));

export const stepLabel = (tool) => STEP[tool] ? tx(STEP[tool]) : String(tool || tx("Working")).replace(/_/g, " ");

// One-click scales the server read off unscaled picked sheets ({sheet_id, sheet, label, why}): the turn's scale buttons.
export function cleanOffers(list) {
  return (Array.isArray(list) ? list : []).filter((o) => o && o.sheet_id && o.label).slice(0, 4)
    .map((o) => ({ sheet_id: String(o.sheet_id), sheet: String(o.sheet || o.sheet_id), label: String(o.label), why: String(o.why || "") }));
}
// The turn ledger (backend/turn_ledger.py): what this turn changed on the takeoff and estimate, what it duplicated and
// which of the person's asks it did or did not do. Shown under the reply so no change is silent.
export function cleanChanges(ledger) {
  if (!ledger || typeof ledger !== "object") return null;
  const changes = (Array.isArray(ledger.changes) ? ledger.changes : []).filter((c) => c && c.text)
    .map((c) => ({ text: String(c.text), asked: String(c.asked || "requested") })).slice(0, 60);
  const duplicates = (Array.isArray(ledger.duplicates) ? ledger.duplicates : []).filter((d) => d && d.label)
    .map((d) => ({ label: String(d.label), sheet: String(d.sheet_id || ""), shapes: (d.shape_ids || []).length })).slice(0, 20);
  const requested = (Array.isArray(ledger.requested) ? ledger.requested : []).filter((r) => r && r.text)
    .map((r) => ({ text: String(r.text), status: String(r.status || ""), reason: String(r.reason || "") })).slice(0, 20);
  // what this turn's approval cards left for after them (turn_ledger.after_approval): the panel carries on once decided
  const afterApproval = (Array.isArray(ledger.after_approval) ? ledger.after_approval : []).map(String).filter(Boolean).slice(0, 20);
  return changes.length || duplicates.length || requested.length || afterApproval.length
    ? { changes, duplicates, requested, ...(afterApproval.length ? { afterApproval } : {}) } : null;
}
// Which approval the rest of a request carries on from, once every card of an answer is decided (null = not yet / none):
// a card still pending waits; an approved card the assistant itself carries out (not in `direct`) continues on its own,
// with the rest; every card declined leaves nothing approved to carry on from.
export function carryOnTarget(records, direct = [], now = Date.now()) {
  const list = Array.isArray(records) ? records : [];
  if (!list.length || list.some((r) => !r || (r.state === "pending" && Date.parse(r.expires_at) > now))) return null;
  if (list.some((r) => r.state === "approved" && !direct.includes(r.action))) return null;
  const go = list.find((r) => r.state === "committed" || r.state === "approved");
  return go ? go.approval_id : null;
}
// A chip that only asks to see the sheet opens it (live 2026-10-19: "Show the sheet" sent a chat message instead).
export const OPEN_SHEET_CHIP = /^(show|open|view)\b.*\bsheets?\b/i;

// The closing "[[next: a | b]]" line the model ends a reply with = the next-step chips.
// Mirrors backend/assistant.py split_suggestions; while a reply streams, the line (and
// any half-typed start of it) is hidden so the person never sees raw brackets.
const NEXT_TAG = "[[next:";
export function stripNext(text) {
  const t = String(text || "");
  const i = t.search(/\[\[\s*next\s*:/i);
  if (i >= 0) return t.slice(0, i).replace(/\s+$/, "");
  for (let k = Math.min(NEXT_TAG.length - 1, t.length); k > 0; k--) {
    if (NEXT_TAG.startsWith(t.slice(-k).toLowerCase())) return t.slice(0, -k).replace(/\s+$/, "");
  }
  return t;
}

// A starter with `launch` opens the canvas's AI takeoff launcher prefilled (lib/assistantRun.js openLauncher) instead
// of sending a chat message: the person sees the trade and sheets before anything runs (audit #19).
// Trade-neutral (owner 2026-10-31: no flooring wording for a company that did not pick flooring): the launcher opens on
// the project's own trades.
export const STARTERS = [
  { title: tx("Run an AI takeoff"), prompt: "Choose the trade and the sheets, see the scope, then run the takeoff", launch: {} },
  { title: tx("Build the estimate"), prompt: "Build the estimate and summarize it" },
  { title: tx("Draft an RFI"), prompt: "Draft an RFI about " },
  { title: tx("Check my schedules"), prompt: "Check the schedules for my trades against the plans: what's missing or doesn't match? Cite the sheets." },
];
// A message asking for an AI takeoff: on the canvas it runs on the sheet on screen (Assistant.jsx).
export const TAKEOFF_ASK = /\b(take ?-?off|propose|detect (the )?rooms|measure)\b/i;
// No project open: the workspace starters — start a bid, resume one, or ask.
export const HOWTO_STARTERS = [
  { title: tx("Start a new bid"), prompt: "I have a bid coming up. Help me start a project. " },
  { title: tx("Open one of my projects"), prompt: "Show me my projects" },
  { title: tx("What can you do?"), prompt: "What can you do for me here?" },
  { title: tx("Set the scale"), prompt: "How do I set the scale on a sheet?" },
];

export function newTurn({ id, ask = "", images = [] } = {}) {
  return { id: id || "", ask, images, hadAttachments: !!images.length, steps: [], draft: "", reply: "", thinking: true,
           status: "running", error: null, startedAt: Date.now() };
}

// Fold one stream event into a turn. Returns a NEW turn (never mutates).
export function applyEvent(turn, ev) {
  if (!turn || !ev || !ev.kind) return turn;
  // the stream dropped and the panel is reading the saved run again (assistantApi reconnect): shown as
  // "Reconnecting…" until anything else arrives (audit #21: it used to sit on "Thinking" for up to 3 minutes)
  if (ev.kind === "reconnecting") return { ...turn, reconnecting: true };
  const t = { ...turn, steps: turn.steps, ...(turn.reconnecting ? { reconnecting: false } : {}) };
  switch (ev.kind) {
    case "start":
      return { ...t, id: ev.turn_id || t.id, runId: ev.run_id || t.runId };
    case "recovered_run":
      return { ...t, id: ev.turn_id || t.id, runId: ev.run_id || t.runId };
    case "route":
      // the assistant router's decision (hosted workspaces): which model answered, and why
      return { ...t, route: { tier: ev.tier, model: ev.model || "", reason: ev.reason || "",
                              ...(ev.escalated_from ? { escalated_from: ev.escalated_from } : {}) } };
    case "thinking":
      return { ...t, thinking: true, draft: "" };
    case "delta":
      return { ...t, thinking: false, draft: stripNext(t.draft + (ev.text || "")) };
    case "say":
      return { ...t, thinking: false, draft: "", steps: [...t.steps, { said: stripNext(ev.text || "") }] };
    case "tool":
      return { ...t, thinking: false, draft: "",
               steps: [...t.steps, { tool: ev.tool, label: stepLabel(ev.tool), state: "run" }] };
    case "setup":
      // the server gathering the turn's context before the first model call (backend assistant.chat)
      return { ...t, setup: ev.done ? null : { label: String(ev.label || "Getting ready"), elapsed_s: 0 } };
    case "progress":
      // a keep-alive with no tool running counts the setup's time (it starts with the turn)
      return { ...t, ...(t.setup && !ev.tool ? { setup: { ...t.setup, elapsed_s: ev.elapsed_s } } : {}),
               steps: t.steps.map(s => s.state === "run" && s.tool === ev.tool
        ? { ...s, elapsed_s: ev.elapsed_s } : s) };
    case "done_tool": {
      const steps = [...t.steps];
      for (let i = steps.length - 1; i >= 0; i--) {
        if (steps[i].tool === ev.tool && steps[i].state === "run") {
          steps[i] = { ...steps[i], state: ev.state === "waiting" && ev.link?.kind === "approval" ? "waiting" : ev.ok ? "ok" : isDeferred(ev) ? "deferred" : "fail", summary: ev.summary || "",
                       ...(ev.link ? { link: ev.link } : {}), ...(ev.writes && ev.ok ? { writes: true } : {}) };
          break;
        }
      }
      return { ...t, steps };
    }
    case "final":
      return { ...t, thinking: false, draft: "", setup: null, reply: stripNext(ev.reply) || (ev.stopped ? "" : "(no answer)"),
               ...(ev.specification_evidence ? { specificationEvidence: ev.specification_evidence } : {}),
               ...(ev.confirmed_spec_instruction_id ? { confirmedSpecInstructionId: ev.confirmed_spec_instruction_id } : {}),
               ...(ev.route ? { route: ev.route } : {}),
               ...(ev.trace ? { trace: ev.trace } : {}),
               suggestions: ev.stopped ? [] : cleanChips(ev.suggestions),
               scaleOffers: ev.stopped ? [] : cleanOffers(ev.scale_offers),
               ledger: cleanChanges(ev.changes),
               status: ev.stopped ? "stopped" : "done",
               // a step whose finish never arrived is not confirmed done: it reads "not confirmed", never ✓
               steps: t.steps.map((s) => (s.state === "run" ? { ...s, state: ev.stopped ? "stopped" : "unknown" } : s)) };
    case "question": {
      const q = cleanQuestion(ev);
      if (!q) return t;
      const rest = (t.questions || []).filter((x) => x.id !== q.id);
      return { ...t, questions: [...rest, q].slice(-4) };
    }
    case "plan":
      return { ...t, plan: cleanPlan(ev) || t.plan || null };
    case "plan_step":
      return t.plan ? { ...t, plan: { ...t.plan, items: t.plan.items.map((i) => (i.id === ev.id && PLAN_STATES.includes(ev.state) ? { ...i, state: ev.state } : i)) } } : t;
    case "error":
      return { ...t, thinking: false, setup: null, status: "error",
               error: { code: ev.code || "error", message: ev.message || tx("Something went wrong.") },
               steps: t.steps.map((s) => (s.state === "run" ? { ...s, state: "fail" } : s)) };
    default:
      return t;
  }
}

// How the router's decision reads under an answer ("" = nothing to say). Which model answered is developer
// telemetry: shown only with the panel's developer details on (audit #59).
export function routeNote(route, developer = false) {
  if (!route || !route.tier || !developer) return "";
  if (route.tier === "assistant_question") return tx("Quick answer");
  if (route.escalated_from) return tx("Escalated from {{escalated_from}}{{v1}}", { escalated_from: route.escalated_from, v1: route.reason ? ` — ${route.reason}` : "" });
  return "";
}

// Chips arrive from the server already trimmed; this is the belt for a stored turn.
export function cleanChips(list) {
  return (Array.isArray(list) ? list : []).map((c) => String(c || "").trim()).filter(Boolean).slice(0, 3);
}

// The person pressed Stop (or the connection dropped) before the server settled.
export function stopTurn(turn, why = "stopped") {
  if (!turn || turn.status !== "running") return turn;
  return { ...turn, thinking: false, status: why === "stopped" ? "stopped" : "error",
           reply: turn.reply || turn.draft, draft: "",
           error: why === "stopped" ? null : { code: why, message: ERROR_TEXT[why]?.body || tx("The connection dropped.") },
           steps: turn.steps.map((s) => (s.state === "run" ? { ...s, state: "stopped" } : s)) };
}

// A stored turn (GET /api/assistant/conversations/:id) → the panel's turn shape.
export function fromStored(t) {
  return {
    id: t.id || "", ask: t.ask || "", images: t.images || [],
    hadAttachments: !!t.had_attachments || !!t.images?.length,
    steps: (t.steps || []).map((s) => (s.said != null ? { said: s.said }
      : { ...s, label: stepLabel(s.tool), ...(s.state === "fail" && isDeferred({ ...s, ok: false }) ? { state: "deferred" } : {}),
          // a saved turn is settled: a step it never saw finish is not confirmed done, and no longer running
          ...(s.state === "run" ? { state: "unknown" } : {}) })),
    draft: "", reply: stripNext(t.reply || ""), thinking: false, suggestions: cleanChips(t.suggestions),
    scaleOffers: cleanOffers(t.scale_offers),
    ledger: cleanChanges(t.changes),
    status: t.error ? "error" : t.stopped ? "stopped" : "done",
    error: t.error ? { code: t.error_code || "error", message: t.error } : null,
    ...(t.route ? { route: t.route } : {}),
    ...(t.trace ? { trace: t.trace } : {}),
    ...(cleanPlan(t.plan) ? { plan: cleanPlan(t.plan) } : {}),
    ...(Array.isArray(t.questions) && t.questions.some(cleanQuestion) ? { questions: t.questions.map(cleanQuestion).filter(Boolean).slice(0, 4) } : {}),
    ...(t.specification_evidence ? { specificationEvidence: t.specification_evidence } : {}),
    ...(t.confirmed_spec_instruction_id ? { confirmedSpecInstructionId: t.confirmed_spec_instruction_id } : {}),
  };
}

// Every link a turn's steps produced, de-duplicated (the panel shows them as buttons).
export function turnLinks(turn) {
  const out = [];
  const seen = new Set();
  for (const s of turn?.steps || []) {
    const l = s.link;
    if (!l) continue;
    if (l.kind === "citations") continue; // rendered beside and inside the answer
    const key = l.kind === "library_import" ? `li:${l.preview_id}` : l.kind === "library_assemblies" ? `la:${l.intake_id}:${(l.drafts || []).map((d) => d.index).join(",")}`
      : l.kind === "workflow_review" ? `w:${l.project_id}:${l.workflow_id}:${l.workflow_revision}` : l.kind === "quantity_check" ? `q:${l.project_id}:${l.artifact_id}` : l.kind === "approval" ? `a:${l.project_id}:${l.approval_id}` : l.kind === "download" ? `d:${l.path}` : l.kind === "project" ? `j:${l.project_id}`
      : l.kind === "parse" ? `p:${l.project_id}` : l.kind === "floor_job" ? `f:${l.job_id}` : l.kind === "source" ? `s:${l.sheet_id || ""}`
      : l.kind === "inbox_action" ? `ia:${l.message_id}`
      : l.kind === "takeoff_result" ? `tr:${l.trade}:${(l.sheets || []).map((s) => s.sheet_id).join(",")}:${l.status}`
      : l.kind === "canvas" ? `c:${l.sheet_id || ""}` : `${l.kind}:${l.sheet_id || ""}`;   // an unlisted kind never shares the canvas key
    if (l.kind === "estimate_proposals") {
      // several estimate writes in one answer: one card with every proposal id
      const prev = out.find((o) => o.kind === "estimate_proposals" && o.project_id === l.project_id);
      if (prev) { prev.proposal_ids = [...new Set([...(prev.proposal_ids || []), ...(l.proposal_ids || [])])]; continue; }
    }
    if (seen.has(key)) {
      // live 2026-10-19: a floor run's other link on the same sheet took the canvas key, prev was undefined and the
      // panel died with "Cannot read properties of undefined (reading 'count')"
      if (l.kind === "canvas") { const prev = out.find((o) => o.kind === "canvas" && (o.sheet_id || "") === (l.sheet_id || "")); if (prev) prev.count = (prev.count || 0) + (l.count || 0); }
      continue;
    }
    seen.add(key);
    out.push({ ...l });
  }
  return out;
}

// A parse job (GET /api/projects/:id/parse-status) as the progress card shows it.
// state: running | done | error | idle (nothing started / server restarted).
export function parseView(job) {
  const state = job?.state || "idle";
  const msg = String(job?.message || "").trim();
  if (job?.mode === "index") {
    if (state === "running") return { state, tone: "run", title: tx("Indexing documents"), detail: msg || tx("Finding sheets and native text.") };
    if (state === "done") return { state, tone: "ok", title: tx("Documents indexed"), detail: msg || tx("Review source coverage before deriving scope.") };
    if (state === "error") return { state, tone: "bad", title: tx("Indexing stopped"), detail: msg || tx("Review the available source coverage.") };
  }
  if (state === "running") return { state, tone: "run", title: tx("Reading your plans"), detail: msg || tx("This takes a few minutes. You can keep working.") };
  if (state === "done") return { state, tone: "ok", title: tx("Done reading your plans"), detail: msg || tx("The finish schedule, rooms and scope are ready.") };
  if (state === "error") return { state, tone: "bad", title: tx("Reading stopped"), detail: msg || tx("Something went wrong while reading the plans.") };
  return { state: "idle", tone: "idle", title: tx("Waiting to read"), detail: tx("Nothing is running right now.") };
}

export const projectHref = (projectId) => (projectId ? `/projects/${encodeURIComponent(projectId)}` : "");

export function canvasHref(projectId, sheetId) {
  if (!projectId) return "";
  const base = `/projects/${encodeURIComponent(projectId)}/canvas`;
  return sheetId ? `${base}?sheet=${encodeURIComponent(sheetId)}` : base;
}

// A download link is only ever an in-app API path (the server builds it); strip
// the /api prefix for the authed download helper, refuse anything else.
export function downloadPath(path) {
  const p = String(path || "");
  const match = p.match(/^\/api\/projects\/[a-z0-9][a-z0-9-]*\/([\w./-]+)(\?[\w=&%.+-]*)?$/);
  if (!match || match[1].split('/').some(part => !part || part === '.' || part === '..')) return "";
  return p.slice(4);
}

// The model history for a turn when there is no stored conversation (fallback).
export function historyFrom(turns, max = 6) {
  return turns.filter((t) => t.status === "done" && t.reply).slice(-max)
    .flatMap((t) => [{ role: "user", content: t.ask || "(sent a screenshot)" }, { role: "assistant", content: t.reply }]);
}

// What each failure looks like in the panel. Every one has a next step (audit #59): retry, add Kentucky AI models
// (`addModels`), the Kentucky AI account in Settings (`settings`), or
// `review` — open the canvas where anything already done is waiting — when running it again could repeat work.
export const ERROR_TEXT = {
  // also a drawing image a step returned to a model that reads text only (full stack 2026-11-21: DeepSeek); the
  // server's sentence, shown as the detail, says which
  unsupported_capability: { title: tx("This model can't read that"), body: tx("The model can't read this kind of content (an attachment, or a drawing image a step returned). Nothing was dropped silently and no request was sent."), retry: true },
  incomplete_model_response: { title: tx("The answer was cut off"), body: tx("Nothing from the unfinished part was saved. Anything done before it is on the canvas."), retry: true, review: true },
  // no_key is the backend's code for "this workspace has no Kentucky AI models"; there is no key of your own to add.
  // Kentucky AI refused for want of a card (backend chat_runtime): Turn shows the "add a card" card, not a failure
  card_required: { title: tx("The Assistant runs once a card is on file"), body: tx("Nothing was charged; everything you made is saved.") },
  no_key: { title: tx("Add Kentucky AI models"), body: tx("The assistant runs on Kentucky AI models, and this account doesn't have them yet."), addModels: true },
  key_rejected: { title: tx("Kentucky AI refused this account"), body: tx("Kentucky AI refused the sign-in. Sign in again in Settings › Account & AI."), settings: true },
  // the Kentucky AI sign-in ended (a 401) and the platform failing (a 5xx), in words a person acts on (QA 2026-11-30:
  // both read "Couldn't reach the AI service")
  signed_out: { title: tx("Your Kentucky AI sign-in ended"), body: tx("Sign in again in Settings › Account & AI. Your work is saved."), settings: true },
  service_error: { title: tx("Kentucky AI had a problem"), body: tx("Try again in a moment. Your work is saved."), retry: true },
  rate_limited: { title: tx("Usage limit reached"), body: tx("Your Kentucky AI account hit its usage limit. Wait a minute, then retry."), retry: true },
  overloaded: { title: tx("AI service busy"), body: tx("The AI service is busy right now. Retry in a moment."), retry: true },
  provider_unreachable: { title: tx("Couldn't reach the AI service"), body: tx("The server couldn't reach the AI service. Retry shortly."), retry: true },
  // The service answered and refused this request (a 4xx): it was reached, so "couldn't reach" would send people to
  // check their network for nothing (full stack 2026-11-21).
  request_refused: { title: tx("The AI service refused this request"), body: tx("Nothing from this response ran; anything done before it is saved. Try asking differently or with another model."), retry: true, review: true },
  offline: { title: tx("You're offline"), body: tx("Check your connection — your message wasn't sent."), retry: true },
  network: { title: tx("Connection lost"), body: tx("The connection dropped before the answer finished. Anything already proposed is saved on the canvas."), retry: true },
  run_interrupted: { title: tx("The request stopped partway"), body: tx("The server stopped before it finished. Anything it already suggested is on the canvas for review; check it before asking again."), review: true },
  run_redacted: { title: tx("This request was cleared"), body: tx("Its details were removed, so it can't run again. Anything it suggested is still on the canvas."), review: true },
  execution_evidence_unavailable: { title: tx("Paused to keep your work safe"), body: tx("The server couldn't save its progress, so it stopped. Anything already suggested is on the canvas."), review: true },
  turn_conflict: { title: tx("Already sent"), body: tx("This message is already being answered. Nothing new started."), review: true },
  forbidden: { title: tx("Not available on this seat"), body: tx("This seat can't use the assistant on this project. Ask your workspace admin for access.") },
  provider_refused: { title: tx("The AI service refused the connection"), body: tx("Contact support; manual takeoff keeps working.") },
  // A Kentucky AI paid feature this workspace has not added (402 paid_feature_locked): Settings › AI & data adds it.
  paid_feature_locked: { title: tx("This needs a Kentucky AI feature"), body: tx("Sign in to Kentucky AI, or add the feature in the Marketplace. Manual takeoff keeps working."), settings: true },
  error: { title: tx("Something went wrong"), body: tx("The assistant couldn't finish. Anything already suggested is on the canvas."), retry: true, review: true },
};
// The friendly body stays (it says what was saved, exactly when it matters); the server's own sentence is added when
// it is a sentence for people, never a raw exception or transport message ("TypeError: …", "the connection dropped").
const RAW_ERROR = /(^|\s)(\w*Error|Exception|Traceback)\b|^\s*at\s+\S+\s+\(|\b(undefined|null) is not\b|Cannot read propert|^\d{3} \w|^(the connection|couldn't reach the server|the connection stalled|the assistant stopped without)/i;
const OWN_WORDS = new Set(["network", "offline", "run_interrupted", "run_redacted", "execution_evidence_unavailable", "turn_conflict",
  "incomplete_model_response", "unsupported_capability", "provider_unreachable", "overloaded", "rate_limited", "key_rejected", "no_key",
  "signed_out", "service_error"]);
export function errorView(err) {
  const base = ERROR_TEXT[err?.code] || ERROR_TEXT.error;
  const msg = String(err?.message || "").trim();
  const usable = !!msg && !RAW_ERROR.test(msg) && msg !== base.body;
  if (!OWN_WORDS.has(err?.code)) return { ...base, body: usable ? msg : base.body };
  return { ...base, ...(usable ? { detail: msg } : {}) };
}

// "Revising a proposal" -> "Revising proposals" for a run of the same step.
export function pluralLabel(label) {
  const m = /^(\w+ing) (?:a|an|the) (.+)$/i.exec(label || "");
  if (!m) return label;
  const noun = m[2];
  // already plural ("the wall lines", "the sheets"): just drop the article (live 2026-11-06: "Reading wall lineses ×2")
  if (/[^su]s$/i.test(noun)) return `${m[1]} ${noun}`;
  return `${m[1]} ${/(s|x|ch|sh)$/i.test(noun) ? noun + "es" : /[^aeiou]y$/i.test(noun) ? noun.slice(0, -1) + "ies" : noun + "s"}`;
}

// The trace as display rows: consecutive steps of the same tool fold into one row with counts (a 30-proposal
// revision was 30 identical lines). A said-line, or a different tool, ends the run. `settled` says the turn went on
// past the step, so a deferred call reads "deferred to the next round" rather than "not run".
export function groupSteps(steps) {
  const rows = [];
  (steps || []).forEach((s) => {
    const last = rows[rows.length - 1];
    if (s.tool && last && last.group && last.tool === s.tool) { last.steps.push(s); return; }
    const prev = rows[rows.length - 1];
    if (s.tool && prev && prev.tool && !prev.group && prev.tool === s.tool) {
      rows[rows.length - 1] = { group: true, tool: s.tool, label: s.label, steps: [prev.step, s] }; return;
    }
    rows.push(s.tool ? { tool: s.tool, step: s } : { said: s.said });
  });
  return rows.map((r) => {
    if (!r.group) return r.tool ? r.step : { said: r.said };
    const n = (st) => r.steps.filter((x) => x.state === st).length;
    const failed = n("fail"), deferred = n("deferred"), running = n("run"), waiting = n("waiting"), unknown = n("unknown");
    const ran = r.steps.length - deferred;
    // A call that failed and was then run again with success is that success (live 2026-10-19, a floor takeoff that
    // timed out once and then ran showed "×2 · 1 failed" in red; owner: "this is disappointing"). The failure stays
    // behind the click and in details.
    const lastRan = [...r.steps].reverse().find((x) => x.state !== "deferred");
    const recovered = failed > 0 && lastRan && lastRan.state === "ok";
    return { group: true, tool: r.tool, label: ran > 1 ? `${pluralLabel(r.label)} \u00d7${ran}` : r.label, steps: r.steps,
             failed: recovered ? 0 : failed, deferred, running, waiting,
             state: running ? "run" : failed && !recovered ? "fail" : waiting ? "waiting" : unknown ? "unknown" : deferred === r.steps.length ? "deferred" : "ok" };
  });
}

// The one line a running turn shows outside details: what it is doing now, never a list of tool calls (owner,
// 2026-10-19: "i thought we werent going to show ll the tool calls like this").
// Before any step, the server's turn setup (a "setup" event) is the activity, with its elapsed time.
export function currentActivity(steps, setup = null) {
  const live = [...(steps || [])].reverse().find((s) => s.tool && s.state === "run");
  if (live) return { tool: live.tool, label: live.label, elapsed_s: live.elapsed_s };
  return setup ? { label: setup.label, elapsed_s: setup.elapsed_s } : null;
}

// Tools that run a Kentucky AI drawing model. Its service sleeps when nobody uses it, so the first run after a quiet
// spell waits for it to start (measured 2026-12-02: about 3.5 min cold, about 6 s warm). Past MODEL_SLOW_S the work card
// says so, instead of a bare timer that reads as a hang.
export const MODEL_TOOLS = new Set(["find_doors", "floor_model_start", "floor_model_click"]);
export const MODEL_SLOW_S = 20;
export const modelStarting = (activity) => !!activity && MODEL_TOOLS.has(activity.tool) && (activity.elapsed_s || 0) >= MODEL_SLOW_S;

// How many display rows a trace shows: one per group, one per lone step.
export const traceLineCount = (steps) => groupSteps(steps).length;

// ── the work card ─────────────────────────────────────────────────────────────
// A server-announced plan (backend/assistant_plan.py): only steps the server already knows, so the checklist is a
// record of real work. Without one, the card's checklist is the grouped tool steps that actually ran.
export const PLAN_STATES = ["pending", "active", "done", "skipped", "failed"];
export function cleanPlan(plan) {
  if (!plan || !Array.isArray(plan.items)) return null;
  const items = plan.items.filter((i) => i && i.id && i.label).slice(0, 12)
    .map((i) => ({ id: String(i.id), label: String(i.label), state: PLAN_STATES.includes(i.state) ? i.state : "pending" }));
  return items.length ? { goal: String(plan.goal || ""), items } : null;
}

const STEP_STATE = { run: "active", ok: "done", fail: "failed", waiting: "waiting", deferred: "skipped", stopped: "skipped", unknown: "unknown" };

// What the card shows for a turn: goal, checklist, and counts taken from the tools' own links (never the model's words).
export function workCard(turn) {
  if (!turn) return null;
  const steps = turn.steps || [];
  const plan = cleanPlan(turn.plan);
  const items = plan ? plan.items.map(({ label, state }) => ({ label, state }))
    : groupSteps(steps).filter((r) => r.tool || r.group).map((r) => ({ label: r.label, state: STEP_STATE[r.state] || "done" }));
  const sheets = new Set(), links = turnLinks(turn);
  for (const s of steps) {
    const sid = s.link && s.link.sheet_id;
    if (sid) sheets.add(String(sid).replace(/#1$/, ""));
  }
  const proposed = links.filter((l) => l.kind === "canvas").reduce((n, l) => n + (Number(l.count) || 0), 0)
    + links.filter((l) => l.kind === "takeoff_result").reduce((n, l) => n + (Number(l.proposed_count) || 0), 0);
  const waiting = steps.filter((s) => s.state === "waiting").length;
  const failed = items.filter((i) => i.state === "failed").length;
  const changes = steps.filter((s) => s.writes).length;
  const done = items.filter((i) => i.state === "done").length;
  return { goal: plan?.goal || "", fromPlan: !!plan, items, sheets: sheets.size, proposed, waiting, failed, done, total: items.length, changes };
}

// A step's summary as the person reads it: the tool's receipt line without its tool name and in the product's words
// ("floor_takeoff — 4 proposed as pencil, 31 refused by the server" → "4 suggested, 31 not saved"); raw server
// errors read "didn't finish" (developer details show the line as it was).
export function plainSummary(summary) {
  const s = String(summary || "").replace(/^[\w-]+(?: \w+)? — /, "").trim();
  if (!s) return "";
  if (RAW_ERROR.test(s) || /\b(not run|budget spent|deadline)\b/i.test(s)) return "didn't finish";
  return s.replace(/proposed as pencil/gi, "suggested").replace(/\bpencil\b/gi, "suggestion").replace(/refused by the server/gi, "not saved")
    .replace(/\bproposed\b/gi, "suggested").replace(/\bdecision\(s\)/gi, "questions");
}

// The sheets a running chat turn has worked on, one word each ("A101 3 suggested · A102 working"): from the tools' own
// links, never the model's words (audit #21).
export function sheetLine(turn) {
  const by = new Map();
  for (const s of turn?.steps || []) {
    const sid = s.link && s.link.sheet_id && String(s.link.sheet_id).replace(/#1$/, "");
    if (!sid) continue;
    const prev = by.get(sid) || { label: sid.replace(/\.pdf(#|$)/i, "$1"), count: 0, running: false };
    if (s.link.kind === "canvas") prev.count += Number(s.link.count) || 0;
    prev.running = s.state === "run";
    by.set(sid, prev);
  }
  return [...by.values()].map((v) => `${v.label} ${v.running ? "working" : v.count ? `${v.count} suggested` : "read"}`).join(" · ");
}

// One line for a finished turn's card: what the tools did, in counts.
export function workSummary(card) {
  if (!card || !card.total) return "";
  const parts = [`${card.done} of ${card.total} step${card.total === 1 ? "" : "s"} done`];
  if (card.sheets) parts.push(`${card.sheets} sheet${card.sheets === 1 ? "" : "s"}`);
  if (card.proposed) parts.push(`${card.proposed} suggestion${card.proposed === 1 ? "" : "s"} to review`);
  else if (card.changes) parts.push(`${card.changes} change${card.changes === 1 ? "" : "s"} saved`);
  if (card.waiting) parts.push(`${card.waiting} waiting for your approval`);
  if (card.failed) parts.push(`${card.failed} failed`);
  return parts.join(" · ");
}

// Collects stream events and hands them over once per animation frame (or on flush), in order. Outside a browser it
// applies each event at once.
export function frameBatcher(apply, schedule = typeof requestAnimationFrame === "function" ? requestAnimationFrame : null) {
  let queue = [], pending = false;
  const flush = () => { pending = false; if (!queue.length) return; const events = queue; queue = []; apply(events); };
  return {
    push(ev) {
      queue.push(ev);
      if (!schedule) { flush(); return; }
      if (!pending) { pending = true; schedule(flush); }
    },
    flush,
  };
}

// A question a tool result raised (backend/assistant_questions.py): text, detail lines, choices. A choice with an
// `action` runs in the app (show_rooms, skip); "ask", or none, sends its reply to the assistant (audit #22).
export const CHOICE_ACTIONS = ["show_rooms", "skip", "ask"];
export function cleanQuestion(q) {
  if (!q || !q.id || !q.text) return null;
  const choices = (Array.isArray(q.choices) ? q.choices : []).filter((c) => c && c.label && c.reply).slice(0, 3)
    .map((c) => ({ label: String(c.label), reply: String(c.reply), ...(CHOICE_ACTIONS.includes(c.action) ? { action: c.action } : {}) }));
  const spots = (Array.isArray(q.spots) ? q.spots : []).filter((s) => s && s.sheet_id && Array.isArray(s.bbox_norm) && s.bbox_norm.length === 4)
    .slice(0, 20).map((s) => ({ sheet_id: String(s.sheet_id), bbox_norm: s.bbox_norm.map(Number), label: String(s.label || "") }));
  return { id: String(q.id), text: String(q.text), detail: (Array.isArray(q.detail) ? q.detail : []).map(String).slice(0, 8), choices, rfi: !!q.rfi,
           ...(spots.length ? { spots } : {}), ...(q.sheet_id ? { sheet_id: String(q.sheet_id) } : {}) };
}

// A next-step chip that answers the reply's scale button ("Yes, use 1/4" = 1'-0"", "Set the A261A scale", "Scale is set —
// run it"): the offers it confirms, so the click sets the scale before its words go to the chat. Live 2026-11-07 (Office Building):
// both chips only sent their words and the sheet stayed unscaled. A chip that names another scale or sheet, opens a
// sheet, asks or says no confirms nothing.
export function scaleChipOffers(text, offers) {
  const t = String(text || "").trim();
  const list = Array.isArray(offers) ? offers.filter((o) => o && o.sheet_id && o.label) : [];
  if (!t || !list.length || t.endsWith("?") || /\b(no|not|don't|wrong|different|open|show)\b/i.test(t)) return [];
  const fractions = t.match(/\d+(?:-\d+)?\/\d+|\d+(?=")/g) || [];
  if (!/\bscales?\b/i.test(t) && !fractions.length) return [];
  const frac = (label) => (String(label).match(/\d+(?:-\d+)?\/\d+|\d+(?=")/) || [""])[0];
  const norm = (s) => String(s || "").toUpperCase().replace(/[^A-Z0-9.]/g, "");
  const upper = norm(t);
  const namesSheet = list.filter((o) => o.sheet && upper.includes(norm(o.sheet)));
  return (namesSheet.length ? namesSheet : list).filter((o) => !fractions.length || fractions.includes(frac(o.label)));
}
