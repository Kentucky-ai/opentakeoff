// takeoff://wiki — the static knowledge an agent reads before it measures. Readable with the app closed; reading
// never changes a project. tool-index is generated from the live catalog.

export const WIKI = [
  {
    key: "index", title: "OpenTakeoff knowledge index",
    text: `# OpenTakeoff knowledge index

Read the page that answers the current question.

| Question | Resource |
|---|---|
| How does a takeoff go, start to bid? | \`takeoff://wiki/workflow\` |
| What will the app refuse, and what do I do then? | \`takeoff://wiki/guards\` |
| Which coordinates do the tools use? | \`takeoff://wiki/coordinates\` |
| What do Kentucky AI models and the Plan Indexer cost, and who can add them? | \`takeoff://wiki/kentucky-ai\` |
| Which tools exist, in which stage? | \`takeoff://wiki/tool-index\` |

Browse a project before measuring: \`takeoff://projects\` → \`takeoff://project/{project_id}/sheets\` →
\`takeoff://project/{project_id}/sheet/{sheet_id}/text\` and \`/image\`.`,
  },
  {
    key: "workflow", title: "The takeoff workflow",
    text: `# The takeoff workflow

1. **Orient** (setup stage): \`list_projects\`, \`open_project\` or \`create_project\`, \`upload_documents\` for plan PDFs
   on this computer, then read the set: \`get_plan_index\`, \`read_sheet_text\`, \`get_sheet_image\`, \`find_schedule\`,
   \`read_room_finish_schedule\`.
2. **Scale**: quantities on a sheet are only as good as its scale. The app refuses or withholds takeoff on a sheet
   whose scale nobody set or confirmed, and says which sheet. Never measure an enlarged plan or detail at the main
   plan's scale; a \`scale_warnings\` entry on a reply means exactly that risk.
   \`set_scale\` leaves the scale for the person's one click; with \`confirm: true\` you confirm it yourself, after
   checking it against a dimension on the sheet. It is recorded as the agent's confirmation (never a person's), and a scale
   a person confirmed is never replaced by an agent.
3. **Measure** (\`open_tool_stage {stage:"measure"}\`): the trade takeoffs (\`floor_takeoff\`, \`wall_finish_takeoff\`,
   \`count_takeoff\`, \`trade_takeoff\`, …), the analyses (\`trace_room\`, \`symbol_sweep\`; the flood fill, \`one_click\` and \`detect_rooms\`, is gated as on the open-source server) that return
   candidates, and \`propose_candidates\` / \`propose_takeoff\` to land them. Everything you land is **pencil**: pending
   the estimator's review, never accepted work.
4. **Look** at what landed: \`get_sheet_image\` with \`overlay: true\` on a tight crop. Fix with \`revise_proposal\` or
   \`withdraw_proposal\` (revise stage). Withheld items are the answer, not a failure: read them, look at them,
   resolve or report them.
5. **Revise** (\`open_tool_stage {stage:"revise"}\`): conditions, RFIs (\`create_rfi\`), decisions, estimate changes.
   Price, quantity and other estimate changes ask the person: the reply is \`awaiting_approval\` with a review link.
6. **Hand off** (\`open_tool_stage {stage:"handoff"}\`): \`verify_takeoff\`, \`send_takeoff_to_estimate\`,
   \`build_estimate\`, \`estimate_summary\`, and the exports (\`export_bidsheet\`, \`export_proposal\`,
   \`export_marked_set\`, \`export_takeoff\`, \`export_dxf\`) and the vendor RFQ drafts (\`draft_rfqs\`; sending is the person's click). Pass \`save_to\` to write the file into the job folder.`,
  },
  {
    key: "guards", title: "Guards and refusals",
    text: `# Guards and refusals

Every tool runs through the app's own guards — the same ones the in-app Assistant has. A refusal names the next move.

- **Pencil, never ink.** This server acts as the add-only agent for the person who connected it. What it draws stays
  pending until a person accepts it in the app. It cannot delete or change a person's accepted work.
- **Scale gate.** A sheet without a set or confirmed scale is refused or withheld for takeoff, by sheet.
- **Exact-action approvals.** Estimate changes (prices, quantities, coverage, templates, merges, RFI deletes, a paid
  document parse) answer \`state: "awaiting_approval"\` with \`review_url\`. Nothing ran. Ask the person to open the
  link and decide; then call the same tool again with the same arguments and the \`approval_id\`. Only their own
  signed-in decision authorizes it.
- **Confirm first.** A tool marked "ask the person first" runs only with its confirm flag set to true, after the
  person said yes to the plain-words description of the change.
- **Sheet-scoped writes.** Sheet references are checked; a takeoff on the wrong kind of sheet (a ceiling plan for a
  floor takeoff) is refused with where the rooms are.
- **Rings off the drawing.** A floor ring you propose that is not on the drawn wall lines comes back under \`review\`
  ("traced off the wall line by about 3 in — check it"): look at it on a tight overlay crop and fix it with
  \`revise_proposal\` onto the room's own wall faces, or tell the person. A ring already on the lines is kept exactly.
- **Seed too common.** \`propose_symbol_count\` refuses a small seed (under 40 segments) that clears more than 50
  placements unless you pass \`variant_guard\`, \`exclude\` rects, or a larger seed.
- **Files.** An export saved with \`save_to\` never overwrites a file this server did not write unless you pass
  \`overwrite: true\`.
- **Estimate revisions.** An estimate write carries the revision this session last read; a person's change in between
  conflicts (409) instead of being overwritten — read again, then decide.`,
  },
  {
    key: "coordinates", title: "Coordinates",
    text: `# Coordinates

Sheets are named by \`sheet_id\` (\`<file>.pdf#<page>\`). Geometry is in **normalized page fractions** of the sheet as
displayed (\`verts_norm\`, \`crop\`, \`region\`: 0..1, origin top-left, y down) unless a tool says otherwise. A sheet
image's pixel (x, y) maps to (x / width_px, y / height_px).`,
  },
  {
    key: "kentucky-ai", title: "Kentucky AI from this server",
    text: `# Kentucky AI

- Your own AI agent runs on your own subscription; OpenTakeoff charges nothing for that LLM. The app never takes
  your AI key.
- **The company's Kentucky AI tools come from its Kentucky AI account** and update by themselves: one per model in
  My models (\`<model>_predict\`, \`_job\`, \`_batch\`), the Plan Indexer (\`plan_indexer_submit\`, \`_status\`,
  \`_result\`) once the company added it, \`list_models\` and \`usage\`. \`list_kentucky_tools\` shows them with each
  model's price per call. They are billed per use to your company, as in the app. There is no free indexing: anything
  that reads plan content automatically is the Plan Indexer.
- A model tool that takes an \`image\` also takes \`sheet_image\` {project_id, sheet_id, crop} (the app renders the
  sheet) or \`image_path\` (a file on this computer); one that takes a \`pdf\` also takes \`pdf_path\`.
- **The owner's spend control applies here too.** A model priced above what the company's owner lets an agent spend
  without asking (default $0) answers \`needs_confirmation\` with a quote and runs nothing. Tell the person the price;
  only after their yes, call the same tool again with the same arguments and \`confirmed: true\`. With the app closed
  the owner's setting cannot be read, so every priced call is confirmed first.
- Every member may use what the company added. Only someone who can add paid features adds a model or the Plan
  Indexer, on the Marketplace page (\`page_url\`); these tools never add or buy anything.
- Credential: a pasted Marketplace key (\`OPENTAKEOFF_KA_KEY\`), else the app's sign-in, else
  \`kentucky_sign_in\`. \`kentucky_status\` says which is in use. A 402/403 says whom to ask to add the model.`,
  },
];

export function toolIndex(tools) {
  const lines = ["# Tool index", "", "| Tool | Stage | Kind | Project | Notes |", "|---|---|---|---|---|"];
  for (const t of [...tools].sort((a, b) => (a.stage + a.name).localeCompare(b.stage + b.name))) {
    lines.push(`| \`${t.name}\` | ${t.stage} | ${t.kind} | ${t.scoped === false ? "no" : "yes"} | ${t.require ? `confirm: ${t.require}` : ""} |`);
  }
  return lines.join("\n");
}
