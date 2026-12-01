"""New reading-tool contracts: mirror the MCP's names, types and GET routes."""
def _schema(properties, required=()):
    return {"type":"object","properties":properties,"required":list(required),"additionalProperties":False}


def _text(limit):
    return {"type":"string","minLength":1,"maxLength":limit}


def _limit(maximum):
    return {"type":"integer","minimum":1,"maximum":maximum}


def _tool(name,description,properties,route,required=(),timeout=None):
    return {"name":name,"description":description,"input_schema":_schema(properties,required),"method":"GET",
            "path":"/api/projects/{project_id}/reading/"+route,"query":{key:key for key in properties},"kind":"read",
            **({"timeout":timeout} if timeout else {})}


TOOLS = [
    _tool("query_table","Read schedule cells by table title, row tag or column. For a known room/tag, start with row_key alone. title filters the printed title, not the schedule kind. If a narrowed query is empty, remove guessed filters and retry. Values retain source-sheet and box citations; partial coverage limits absence claims, not positively returned cells. Quote codes exactly; expand only from a cited legend/specification. Returned row_evidence IDs can be rechecked with expected_row_evidence_id and the same filters/include_cells:true. IDs verify the observation snapshot, not OCR or interpretation.",
          {"title":_text(200),"row_key":_text(120),"column":_text(120),"cell_value":_text(200),"cell_contains":_text(200),"limit":_limit(1000),
           "sheet_id":_text(200),"include_cells":{"type":"boolean","description":"For an entire schedule, true returns every row with its cited cells in one read (follow next_offset only if the result says it was cut)."},
           "offset":{"type":"integer","minimum":0,"maximum":100000},
           "expected_row_evidence_id":{"type":"string","pattern":"^row_[a-f0-9]{64}$","description":"Recheck a returned row ID using the same source/table/row filters and include_cells:true. Changed evidence refuses409."}},"query-table"),
    _tool("find_schedule","Find logical schedules across current sheets by title or kind, including continuations, reader source and uncalibrated confidence. Every result includes coverage.",
          {"title":_text(200),"kind":_text(80),"limit":_limit(1000),"sheet_id":_text(200)},"find-schedule"),
    _tool("name_sheets","Read every current page's sheet number and drawing title with source citations; disclose unread or ambiguous titles.",
          {"max_sheets":_limit(2000),"q":_text(200),"offset":{"type":"integer","minimum":0,"maximum":100000},"limit":_limit(2000),
           "order":{"type":"string","enum":["sheet_number","page"],"description":"sheet_number (default) = by discipline, then sheet number in natural order (G001, G020, G102, A106A, A200 ...), sheets with no number last in page order; page = the PDF page order. Every row carries page_index either way."}},"name-sheets"),
    _tool("sheet_references","Find printed drawing references missing from the loaded current set. Unread sheet numbers or partial coverage make missing targets unverifiable.",
          {"max_sheets":_limit(2000)},"sheet-references"),
    _tool("compare_takeoffs","Compare quantity changes between two saved takeoffs of this project. Read-only; unknown measurements and ambiguous condition identities remain unresolved. Pending proposals are excluded by default.",
          {"before":{"type":"string","pattern":"^rev_[a-f0-9]+_[a-f0-9]+$"},"after":{"type":"string","pattern":"^rev_[a-f0-9]+_[a-f0-9]+$"},"include_pending":{"type":"boolean"}},"compare-takeoffs",("before","after")),
    _tool("schedule_plan_match","Compare printed schedule quantities with exact tags grounded on compatible current-plan geometry. Return every row/instance citation, text-only marks and unresolved duplicate views. Empty partial searches never establish absence.",
          {"table":_text(200),"max_rows":_limit(2000),"max_sheets":_limit(200)},"schedule-plan-match",timeout=80),
    _tool("read_drawing_links","Read full cited drawing notes and trace tags through schedule rows, all cell columns and explicit note/sheet/schedule references. Filter tag or sheet_id; kind=note lists note paragraphs. Follow next_offset and target IDs using node_id; page relationships with relationship_offset/relationship_limit when relationships_has_more. Page large target sets with target_offset/target_limit when targets_has_more; follow next_tool. Every duplicate candidate stays ambiguous; unresolved references and incomplete source coverage never establish absence. Relationships provide context, not accepted quantities or verified applicability. OCR notes retain text_sources, confidence_min and recognition_status=ocr_unverified. Confidence is uncalibrated; verify uncertain wording against the cited image and preserve all qualifiers. candidate_ids are unsupported matches for inspection, not resolved dependencies. Printed specification citations (SECTION/SPEC 22 14 29, DIVISION 08) are spec_reference/spec_division_reference relationships resolved against the current specification books: follow spec_targets[].next_tool (read_spec_section). An unresolved citation keeps its reason; spec_candidates are unconfirmed nearby numbers, never the cited section; raise the mismatch with the design team. tag='22 14 29' lists every drawing that cites a section.",
          {"tag":_text(120),"sheet_id":_text(200),"table_title":_text(200),
           "kind":{"type":"string","enum":["note","tag","row","cell","table","legend","reference","sheet"]},
           "node_id":_text(100),"relationship_offset":{"type":"integer","minimum":0,"maximum":100000},"relationship_limit":_limit(100),"target_offset":{"type":"integer","minimum":0,"maximum":100000},"target_limit":_limit(100),"offset":{"type":"integer","minimum":0,"maximum":100000},"limit":_limit(100)},"source-links"),
]
# At least one filter is required. The route enforces it (422); a top-level anyOf in the schema would
# make Anthropic reject the whole request, every tool with it (input_schema allows no top-level anyOf).
TOOLS[0]["description"] += " Give at least one of title, row_key, column, cell_value, cell_contains or sheet_id."
TOOLS[0]["input_schema"]["properties"]["title"]["description"] = "Printed schedule-title text, not a kind such as room-finish. Omit guessed titles when querying a known room/tag."
TOOLS[0]["description"] += " For an entire schedule use sheet_id (or title) with include_cells=true: every row comes back in one read. Sheet numbers and their sheet_ids are in the SHEET INDEX."
TOOLS[1]["description"] += " title is the printed schedule title, not a sheet number; resolve a sheet with name_sheets(q), then pass sheet_id."
TOOLS[2]["description"] += " Use q for a requested sheet number/title, or limit/offset to page all results. An omitted sample cannot establish that a sheet is missing."
TOOLS[2]["description"] += " Sheets come in sheet-number order (discipline, then number) with page_index = their place in the PDF page order; order='page' lists them in page order."

TOOLS[0]["description"] += " source_links supplies linked notes/definitions from all columns. If omitted or paged, follow source_links_next_tool or read_drawing_links(node_id=source_links_id); preserve note conditions and exceptions before estimating."
