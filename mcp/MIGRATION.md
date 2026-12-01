# Moving from opentakeoff-mcp 0.9 to 1.0

1.0 drives the OpenTakeoff desktop app: work lives in projects, sheets are named `file.pdf` / `file.pdf#2`, points are sheet-normalized (`verts_norm`, 0..1), conditions have ids, and every shape an agent draws is pencil until the person accepts it.

The 0.9 names still work (set `OPENTAKEOFF_LEGACY_TOOLS=0` to hide them). Each either runs its 1.0 tool with the arguments translated — `sheet` → `sheet_id`, image px at render scale 2 → `verts_norm` from the page size, a finish tag → its condition (made if missing), `path` → `save_to` — or answers with the tool to use. The project is the one `load_plan` made or the last call named, or pass `project_id`.

| 0.9 tool | 1.0 | How |
|---|---|---|
| `load_plan` | create_project + upload_documents | Runs it: Open a plan PDF from disk into a new project (merge:true adds it to the current project). |
| `sheet_info` | get_annotations (summary) + get_sheet_vectors + read_printed_scale | Runs it: One sheet's scale, page size and the scale note printed on it (a suggestion: set_scale applies one). |
| `view_sheet` | get_sheet_image | Runs it: Render a sheet or a px region of it (overlay:true draws the shapes). |
| `measure_polygon` | propose_takeoff (floor_area / deduct) | Runs it: Area and perimeter of a px polygon; with condition it is proposed as a floor shape (pencil). |
| `measure_line` | propose_takeoff (linear) | Runs it: Length of a px polyline; with condition it is proposed as a linear run. |
| `measure_surface` | propose_takeoff (surface_area) | Runs it: Wall SF: a px wall run × height_ft, proposed under condition. |
| `place_count` | propose_takeoff (count) | Runs it: One count marker per px point, proposed under condition. |
| `cut_out` | correct_accepted_shapes | Answers with the tool to use: Cut-outs are made on the canvas (Cut out tool) or by sending the shape's new outline with correct_accepted_shapes {changes:[{shape_id, verts_norm}]}. |
| `edit_shape` | correct_accepted_shapes / withdraw_proposal + propose_takeoff | Runs it: New verts for a shape (accepted shapes are corrected; a pending one is withdrawn and proposed again). |
| `delete_shape` | withdraw_proposal | Runs it: Withdraw a pencil shape by id. |
| `list_shapes` | get_annotations (compact_shapes) | Runs it: Every shape's id, sheet, condition and quantities. |
| `undo_last` | withdraw_proposal | Answers with the tool to use: There is no undo stack over MCP: everything you draw is pencil, so withdraw_proposal {shape_ids} takes back what you proposed. |
| `takeoff_summary` | get_annotations | Runs it: Per-condition totals: SF per area, LF per linear, EA per count, split into accepted and pencil (pending review). |
| `export_report` | export_takeoff (json) | Runs it: The quantities document; path saves it. |
| `export_marked_pdf` | export_marked_set | Runs it: The marked-up planset PDF; path saves it. |
| `export_estimate` | export_takeoff (xlsx, bid prices) | Runs it: The priced workbook; path saves it. |
| `import_takeoff` | the app's Import | Answers with the tool to use: Bring a 0.9 takeoff in with the app: Projects → Import (it reads .takeoff.json, .otk, .otkx and .otprofile) — then open_project. |
| `count_marks` | count_takeoff | Runs it: Count every tag of the given marks on each plan sheet (or one sheet) as pencil count markers, one condition per mark. |
| `sweep_schedule_row` | propose_symbol_count / find_schedule | Answers with the tool to use: Read the row with find_schedule, then count its mark with propose_symbol_count. |
| `resolve_tag` | resolve_tag | The same name in 1.0: plan tag → room-finish row → finish definitions (free without the Plan Indexer). |
| `apply_rules` | set_estimating_rule | Answers with the tool to use: Correction rules are estimating rules now: set_estimating_rule; the takeoff tools apply them. |
| `edit_condition` | propose_condition_edit | Answers with the tool to use: Condition changes are proposed for the person's review: propose_condition_edit. |
| `edit_materials` | propose_condition_edit | Answers with the tool to use: Build-up (materials) rows are proposed for review: propose_condition_edit {add / change rows}. |
| `sheet_context` | sheet_facts | Runs it: What a sheet is and what it holds. |
| `sheet_graph` | get_sheet_graph | Runs it: The plan-set index. |
| `rotate_page` | the app's Page tools | Answers with the tool to use: Rotating, reordering and splitting pages is done in the app (Plan set → Page tools); the project keeps the original file. |
| `reorder_pages` | the app's Page tools | Answers with the tool to use: Rotating, reordering and splitting pages is done in the app (Plan set → Page tools); the project keeps the original file. |
| `extract_pages` | the app's Page tools | Answers with the tool to use: Rotating, reordering and splitting pages is done in the app (Plan set → Page tools); the project keeps the original file. |
| `merge_documents` | upload_documents | Answers with the tool to use: Put more documents into the project with upload_documents {project_id, paths}; the plan set is the project's documents together. |
| `list_stitches` | get_annotations | Answers with the tool to use: Stitched sheets are listed in get_annotations {summary:true}; stitch_sheets makes one. |
| `set_pricing` | propose_price_edit | Answers with the tool to use: Prices are set by the person; propose one with propose_price_edit for their review. |
| `set_estimate_settings` | set_bid_terms | Answers with the tool to use: Estimate settings (tax, margin, terms) are set_bid_terms / set_multiplier, or the person's Estimate settings in the app. |
| `edit_annotation` | list_annotations | Answers with the tool to use: Annotation text is edited in the app; list_annotations reads them and annotate adds one. |
| `assistant_open` | the app's Assistant | Answers with the tool to use: You are the assistant now: this server drives the app directly. The in-app Assistant is opened by the person. |
| `assistant_say` | the app's Assistant | Answers with the tool to use: Talk to the person in your own chat; this server drives the app directly. |
| `open_suite` | open_tool_stage / discover_tools | Runs it: Trade tools: opens the measure stage (discover_tools finds one by name). |
| `one_click` | trace_room / propose_takeoff | Answers with the tool to use: One-Click is gone: trace the room from the sheet's linework (get_sheet_vectors → propose_takeoff), or trace_room. |
| `open_tool_stage` | open_tool_stage | Same tool; on a server with no stages it answers that every tool is listed. |
| `assistant_listen` | — | Removed (voice). |

Tools that kept their name (`set_scale`, `symbol_sweep`, `get_sheet_vectors`, `export_takeoff`, …) also accept 0.9's `sheet` and `path` arguments.
