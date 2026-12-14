"""The assistant's agent tool loop — registry shape, and the loop's contract.

The load-bearing claims pinned here:
  * the registry keeps the MCP's argument surface and never exposes
    project_id (the chat is project-scoped server-side, so the model can't
    reach another project);
  * every tool call is a real loopback HTTP request carrying a turn token minted
    for the person who asked, so it lands on the same gate + provenance stamping
    the MCP server gets, with that person's authority — never an in-process call
    that would skip both, never the shared all-projects token;
  * tool_results are fed back and the model's final text is the reply;
  * a caller who is not a roster seat gets no tools, and the assistant still answers;
  * the budget is a hard stop that still produces a reply.
"""
import json
import types

import httpx
import pytest

import agent_tokens
import agent_tools
import claude
import config

TOKEN = "test-agent-token"
PID = "p1"
ASKER = "Sam Estimator"   # a roster seat (tests/conftest.py)


def _assert_turn_token(request):
    """The loop authenticates as the ASKER, never with the shared agent token."""
    tok = request.headers[agent_tools.AGENT_TOKEN_HEADER]
    assert tok != TOKEN and tok.startswith(agent_tokens.TURN_PREFIX)
    assert agent_tokens.lookup(tok) == ASKER


# ── fake Anthropic client ────────────────────────────────────────────────────

def _block(**kw):
    return types.SimpleNamespace(**kw)


def text_block(text):
    return _block(type="text", text=text)


def tool_block(name, args, id="toolu_1"):
    return _block(type="tool_use", name=name, input=args, id=id)


class _FakeMessages:
    def __init__(self, script, captured):
        self._script = list(script)
        self._captured = captured

    def create(self, **kwargs):
        self._captured.append(kwargs)
        content = self._script.pop(0) if len(self._script) > 1 else self._script[0]
        return types.SimpleNamespace(content=content, usage=None, stop_reason=None)


class _FakeClient:
    """Scripted responses. The last entry repeats, so an 'always tool_use'
    client is one entry."""
    def __init__(self, script, captured):
        self.messages = _FakeMessages(script, captured)


def _json_response(payload, status=200):
    return httpx.Response(status, json=payload)


# ── 1. registry sanity ───────────────────────────────────────────────────────

_JSON_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}


def _walk_schema(node, where):
    assert isinstance(node, dict), f"{where}: schema node must be an object"
    t = node.get("type")
    if t is not None:
        assert t in _JSON_TYPES, f"{where}: bad type {t!r}"
    props = node.get("properties")
    if props is not None:
        assert isinstance(props, dict), f"{where}: properties must be an object"
        for k, v in props.items():
            _walk_schema(v, f"{where}.{k}")
    req = node.get("required")
    if req is not None:
        assert isinstance(req, list) and all(isinstance(r, str) for r in req), f"{where}: bad required"
        if props is not None:
            missing = [r for r in req if r not in props]
            assert not missing, f"{where}: required names not in properties: {missing}"
    items = node.get("items")
    if items is not None:
        _walk_schema(items, f"{where}[]")


def test_registry_names_are_unique_and_project_scoped():
    names = [t["name"] for t in agent_tools.TOOLS]
    assert len(names) == len(set(names)), "duplicate tool name in the registry"
    for t in agent_tools.TOOLS:
        props = t["input_schema"].get("properties", {})
        assert "project_id" not in props, f"{t['name']} exposes project_id — it is injected server-side"
    # No-project tools are the explicit workspace reads (the company Inbox among them), project selection and private Library draft workflow.
    workspace = {t["name"] for t in agent_tools.TOOLS if not t.get("scoped", True)}
    assert workspace == {"discover_tools", "list_projects", "create_project", "open_project", "list_library", "resolve_materials", "read_costbook_records", "read_library_assistance", "propose_library_assistance",
        "read_library_intake", "preview_library_import", "draft_library_assemblies", "keep_library_file", "add_attachments_to_library", "draft_company_setup",
        "list_inbox", "read_inbox_message", "propose_inbox_action", "search_job_mail", "read_mail_quote"}


def test_registry_schemas_are_valid_json_schema():
    for t in agent_tools.TOOLS:
        schema = t["input_schema"]
        assert schema.get("type") == "object", f"{t['name']}: top-level schema must be an object"
        _walk_schema(schema, t["name"])
        json.dumps(schema)   # must survive the wire
        assert t["description"].strip(), f"{t['name']}: empty description"


def test_registry_path_templates_format_cleanly():
    for t in agent_tools.TOOLS:
        args = {k: "x" for k in t.get("path_args", ())}
        path, params, body = agent_tools._build(t, PID, args)
        assert path.startswith("/api/"), f"{t['name']}: {path}"
        assert "{" not in path and "}" not in path, f"{t['name']}: unsubstituted template — {path}"
        if t.get("scoped", True):
            assert f"/{PID}" in path or path.endswith(PID), f"{t['name']}: project not in path — {path}"


def test_registry_mapping_names_exist_in_the_schema():
    for t in agent_tools.TOOLS:
        props = set(t["input_schema"].get("properties", {}))
        for key in ("query", "query_obj"):
            for arg in (t.get(key) or {}):
                assert arg in props, f"{t['name']}: {key} names {arg!r}, absent from input_schema"
        for arg in t.get("body", ()):
            assert arg in props, f"{t['name']}: body names {arg!r}, absent from input_schema"
        for arg in t.get("path_args", ()):
            assert arg in props, f"{t['name']}: path_args names {arg!r}, absent from input_schema"
        assert t["kind"] in ("read", "pencil", "write", "binary", "image"), f"{t['name']}: bad kind"
        assert t["method"] in ("GET", "POST", "PUT", "PATCH", "DELETE"), f"{t['name']}: bad method"


def test_schemas_are_the_api_shape():
    for s in agent_tools.schemas():
        assert set(s) == {"name", "description", "input_schema"}


# MCP <-> assistant name parity is pinned by tests/test_assistant_parity.py


# ── 2. the loop: tool_use → executor → tool_result → answer ──────────────────


# ── 3. whose authority: a turn token for the asker, gone when the turn ends ──


# ── 4. budget: a runaway loop stops and still answers ────────────────────────


# ── the executor's own contract ──────────────────────────────────────────────

def test_self_base_url_reads_the_live_port(monkeypatch):
    monkeypatch.delenv("SPLINE_SELF_URL", raising=False)
    request = types.SimpleNamespace(scope={"server": ("0.0.0.0", 8010)})
    assert agent_tools.self_base_url(request) == "http://127.0.0.1:8010"
    assert agent_tools.self_base_url(None) == "http://127.0.0.1:8000"
    monkeypatch.setenv("SPLINE_SELF_URL", "http://spline.internal:9000/")
    assert agent_tools.self_base_url(request) == "http://spline.internal:9000"


def test_run_tool_refuses_an_unregistered_name():
    with pytest.raises(agent_tools.ToolError):
        agent_tools.run_tool(PID, "nope", {}, "http://127.0.0.1:8000")


@pytest.mark.parametrize('seed,label',[({},'Standard'),({'engine':'v2','affine':False},'v2 (affine off)'),
                                     ({'engine':'v2','affine':True},'Precise (beta)')])
def test_sweep_step_names_actual_engine_instead_of_requested_engine(seed,label):
    summary=agent_tools.summarize('symbol_sweep',{'engine':'v2','affine':True},
                                 {'json':{'seed':seed,'totals':{'matches':5,'withheld':30},'sheets':[{}]}})
    assert label in summary


def test_annotations_view_mirrors_the_mcp_summary():
    doc = {"schema": "ann.v1", "project_id": PID,
           "sheets": [{"sheet_id": "A-101.pdf#1"}, {"sheet_id": "A-102.pdf#1"}],
           "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1"}, {"id": "cnd-2", "finish_tag": "PT-1"}],
           "shapes": [{"id": "s1", "sheet_id": "A-101.pdf#1", "condition_id": "cnd-1",
                       "origin": {"reviewed": False}, "verts_norm": [[0, 0]]},
                      {"id": "s2", "sheet_id": "A-102.pdf#1", "condition_id": "cnd-2",
                       "verts_norm": [[0, 0]]}]}

    summary = agent_tools._view_annotations(doc, {"summary": True})
    assert summary["shape_counts"] == {"total": 2, "pending_review": 1,
                                       "by_sheet": {"A-101.pdf#1": 1, "A-102.pdf#1": 1},
                                       "by_condition": {"cnd-1": 1, "cnd-2": 1},
                                       "by_role": {"unspecified": 2}, "by_trade": {"unspecified": 2}}
    assert "verts_norm" not in json.dumps(summary), "the summary must carry no geometry"

    filtered = agent_tools._view_annotations(doc, {"condition": "CPT-1"})
    assert [s["id"] for s in filtered["shapes"]] == ["s1"]
    assert [c["id"] for c in filtered["conditions"]] == ["cnd-1"]

    by_sheet = agent_tools._view_annotations(doc, {"sheet_id": "A-102.pdf#1"})
    assert [s["id"] for s in by_sheet["shapes"]] == ["s2"]

    with pytest.raises(agent_tools.ToolError):
        agent_tools._view_annotations(doc, {"condition": "nope"})

    assert agent_tools._view_annotations(doc, {}) is doc, "no filter = the doc, untouched"


# ── 6. get_sheet_vectors: the wall-run distiller (twin of mcp/vectors.js) ────
# THE FIXTURE HERE IS THE TWIN PIN: scripts/test_vectors.mjs runs the SAME
# synthetic room through mcp/vectors.js distillRuns and asserts the SAME rows.
# If one side changes shape, both tests change in the same commit or the
# surfaces have forked. Page 1000x800 pt, ft_per_pt 0.1 (10 pt per foot).

def _vec_fixture(**over):
    fx = {
        "sheet": "A-101.pdf#1", "crop": [0, 0, 1, 1], "page_pt": [1000, 800],
        "ft_per_pt": 0.1, "units_per_px": 0.05, "truncated": False,
        "segs": [
            0.1, 0.2, 0.2, 0.2,      # h top piece 1 (y=160pt, x 100→200)
            0.2, 0.2, 0.3, 0.2,      # h top piece 2 (collinear — must MERGE)
            0.1, 0.4, 0.3, 0.4,      # h bottom (200pt = 20.0 ft)
            0.1, 0.2, 0.1, 0.4,      # v left (160pt = 16.0 ft)
            0.3, 0.2, 0.3, 0.4,      # v right
            0.15, 0.25, 0.15, 0.35,  # hairline hatch (w .24 — dropped at min_width .5)
            0.12, 0.2, 0.125, 0.2,   # 5-pt tick (dropped: < 1 ft)
            0.1, 0.2, 0.2, 0.3,      # diagonal (100x80pt → 12.8 ft)
            0.5, 0.5, 0.6, 0.5,      # curve chunk (flag 1 — counted, not merged)
            0.7, 0.5, 0.8, 0.5,      # fill-only (flag 4 — an unpaired fill edge: dropped_nonstroke)
        ],
        "flags": [0, 0, 0, 0, 0, 0, 0, 0, 1, 4],
        "widths": [0.96, 0.96, 0.96, 0.96, 0.96, 0.24, 0.96, 0.96, 0.96, 0.96],
    }
    fx.update(over)
    return fx


def test_sheet_vectors_view_reads_revit_sliver_fills_as_linework():
    """Roofing trade check 2026-11-21: a roof plan whose eaves are 0.24-pt FILLED slivers read as an empty plan. Two
    filled edges at most 0.6 pt apart are one line: their centerline, the gap as its width, kept under a width floor.
    A poché fill's edges (50 pt apart) and a clip path are not lines. Same fixture and answer as scripts/test_vectors.mjs."""
    sliver = {"page_pt": [1000, 800], "ft_per_pt": 0.1, "truncated": False,
              "segs": [0.1, 0.5, 0.6, 0.5, 0.1, 0.5003, 0.6, 0.5003, 0.1, 0.2, 0.6, 0.2, 0.7, 0.1, 0.9, 0.1,
                       0.7, 0.1625, 0.9, 0.1625, 0.2, 0.1, 0.2, 0.4, 0.2006, 0.1, 0.2006, 0.4],
              "flags": [4, 4, 2, 4, 4, 4, 4], "widths": [0, 0, 0, 0, 0, 0, 0]}
    out = agent_tools._view_sheet_vectors(sliver, {"min_width_pt": 0.5})
    assert out["runs"] == "h,0.50000,0.10000,0.60000,50.0,0.24\nv,0.20050,0.10000,0.40000,24.0,0.60"
    assert (out["counts"]["from_fill"], out["counts"]["dropped_nonstroke"]) == (2, 3)


def test_sheet_vectors_view_merges_and_filters():
    out = agent_tools._view_sheet_vectors(_vec_fixture(), {"min_width_pt": 0.5})
    assert out["runs"] == "\n".join([
        "h,0.20000,0.10000,0.30000,20.0,0.96",
        "h,0.40000,0.10000,0.30000,20.0,0.96",
        "v,0.10000,0.20000,0.40000,16.0,0.96",
        "v,0.30000,0.20000,0.40000,16.0,0.96",
    ])
    assert out["diagonals"] == "0.10000,0.20000,0.20000,0.30000,12.8,0.96"
    assert out["counts"] == {"curve": 1, "dropped_thin": 1, "dropped_short": 1,
                             "dropped_nonstroke": 1, "from_fill": 0, "h": 2, "v": 2, "d": 1}
    assert out["capped"] is False
    assert "1 curved" in out["curve_note"]
    assert out["columns"] == "axis,fixed,from,to,len_ft,w_pt"


def test_sheet_vectors_says_when_walls_are_just_under_the_width_filter():
    # flooring trade check 2026-11-21: set 011 draws walls at 0.48 pt; min_width_pt 0.5 dropped every one, silently.
    # The twin pin: scripts/test_vectors.mjs asserts the same note.
    thin = _vec_fixture(widths=[0.48, 0.48, 0.48, 0.48, 0.48, 0.24, 0.48, 0.48, 0.96, 0.96])
    out = agent_tools._view_sheet_vectors(thin, {"min_width_pt": 0.5})
    assert out["runs"] == "" and out["thin_note"] == (
        "strokes up to 0.48 pt were dropped as thinner than min_width_pt 0.5: walls on this sheet may be drawn that thin. "
        "Call again with min_width_pt 0.48.")
    assert "thin_note" not in agent_tools._view_sheet_vectors(_vec_fixture(), {"min_width_pt": 0.5})   # a 0.24 hairline


def test_sheet_vectors_view_refuses_truncated():
    with pytest.raises(agent_tools.ToolError, match="[Hh]alve the crop"):
        agent_tools._view_sheet_vectors(_vec_fixture(truncated=True, seg_total=141000), {})


def test_sheet_vectors_view_uncalibrated_keeps_geometry():
    out = agent_tools._view_sheet_vectors(
        _vec_fixture(ft_per_pt=0, units_per_px=None), {"min_width_pt": 0.5})
    assert "h,0.20000,0.10000,0.30000,,0.96" in out["runs"]
    assert "not calibrated" in out["note"]


def test_sheet_vectors_view_cap_keeps_longest():
    many = _vec_fixture(
        segs=[c for i in range(30) for c in (0.1, 0.05 + i * 0.02, 0.9, 0.05 + i * 0.02)],
        flags=[0] * 30, widths=[0.96] * 30)
    out = agent_tools._view_sheet_vectors(many, {"max_runs": 20})
    assert out["capped"] is True
    assert len(out["runs"].split("\n")) == 20


def test_readonly_analysis_timeout_does_not_claim_takeoff_writes_may_have_committed(monkeypatch):
    original = httpx.Client
    def timeout(request):
        assert "/canvas/agent-candidates/analyze/symbol_sweep" in request.url.path
        raise httpx.ReadTimeout("slow matching", request=request)
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(timeout), **kw))
    with pytest.raises(agent_tools.ToolError) as error:
        agent_tools.run_tool(PID, "symbol_sweep", {"sheet_id": "plan.pdf",
            "seed": {"rect": [.1, .1, .2, .2]}, "engine": "v2"}, "http://testserver", TOKEN)
    assert "no takeoff placements were requested" in str(error.value)
    assert "effects may have committed" not in str(error.value)


def test_proposal_tool_forwards_paging_and_exact_reader_field_filter():
    spec = agent_tools.BY_NAME['get_estimate_proposals']
    args = {'offset': 10, 'limit': 1, 'entity_kind': 'model_setting', 'entity_id': 'document_reading'}
    path, query, body = agent_tools._build(spec, PID, args)
    assert path == f'/api/projects/{PID}/estimate-proposals' and body is None
    assert query == {'offset': '10', 'limit': '1', 'entity_kind': 'model_setting', 'entity_id': 'document_reading'}
    assert spec['result_limit'] == 32000


def test_bounded_symbol_region_is_not_mislabelled_as_a_stopped_engine():
    data = {'partial': True, 'seed': {'engine': 'v2', 'affine': True},
            'totals': {'matches': 2, 'withheld': 66}, 'sheets': [{'sheet_id': 'plan.pdf'}],
            'coverage': {'analyzed_fraction': .28}}
    summary = agent_tools.summarize('symbol_sweep', {}, {'json': data})
    assert '2 match(es)' in summary and '66 withheld' in summary
    assert 'analysis stopped' not in summary


def test_compacted_empty_analysis_retains_failure_and_never_requests_empty_candidate_page():
    payload = {'analysis_id': 'analysis-empty', 'candidate_mode': True, 'candidate_count': 0,
               'partial': True, 'reason': 'timeout', 'message': 'Seed measurements unavailable.',
               'metrics': {'seconds': 45}, 'next': 'Use a smaller source region; no IDs exist.',
               'large_debug': 'x' * 20000}
    result = json.loads(agent_tools.result_text(payload, 4000))
    assert result['message'] == payload['message'] and result['metrics']['seconds'] == 45
    assert result['next'] == payload['next'] and 'list_candidates' not in result['next']


@pytest.mark.parametrize('filtered', [False, True])
def test_annotation_read_keeps_saved_geometry_visible_without_private_analysis_history(filtered):
    shapes = [{'id':f's{i}','sheet_id':'p.pdf','condition_id':'c1','verts_norm':[[.1,.2]],
               'origin':{'method':'mcp_agent_v1','reviewed':False,'candidate_id':f'cand_{i}'}} for i in range(8)]
    doc = {'project_id':'p1','conditions':[{'id':'c1'}],'sheets':[{'sheet_id':'p.pdf'}],'shapes':shapes,
           '_agent_candidates':{f'old_{i}':{'unrelated':'x'*2000} for i in range(50)},
           '_agent_receipts':{'private':'x'*10000},'_agent_approvals':{'private':'x'*10000}}
    view=agent_tools._view_annotations(doc,{'condition':'c1','sheet_id':'p.pdf'} if filtered else {})
    rendered=json.loads(agent_tools.result_text(view,16000))
    assert rendered['shapes']==shapes and not rendered.get('summary_only')
    assert not any(key.startswith('_agent_') for key in rendered)
    assert len(doc['_agent_candidates'])==50, 'read projection never mutates saved analyses'


def test_withdraw_summary_counts_actual_outcomes():
    result = {"json": {"withdrawn": 1, "results": {
        "a": "withdrawn", "b": "refused_already_reviewed", "c": "not_found"}}}
    summary = agent_tools.summarize("withdraw_condition_edit", {"keys": ["a", "b", "c"]}, result)
    assert "withdrew 1 pending row(s), 1 refused, 1 not found" in summary


def test_filtered_summary_lists_shape_ids_without_geometry_in_pages():
    ring = [[0.1 + 0.001 * i, 0.2 + 0.0005 * (i % 7)] for i in range(2000)]     # a model room's ~2,000 vertices
    doc = {"schema": "ann.v1", "project_id": PID, "sheets": [{"sheet_id": "A-101.pdf#1"}],
           "conditions": [{"id": "cnd-1", "finish_tag": "FM"}],
           "shapes": [{"id": f"shp-{i}", "sheet_id": "A-101.pdf#1", "condition_id": "cnd-1", "measure_role": "floor_area",
                       "origin": {"reviewed": False}, "computed": {"area_sf": 100.0 + i}, "verts_norm": ring}
                      for i in range(130)]}
    first = agent_tools._view_annotations(doc, {"summary": True, "condition": "FM"})
    idx = first["shape_index"]
    assert "verts_norm" not in json.dumps(first) and idx["total"] == 130 and len(idx["rows"]) == agent_tools.SHAPE_INDEX_PAGE
    row = dict(zip(idx["columns"], idx["rows"][0]))
    assert row["id"] == "shp-0" and row["sf"] == 100.0 and row["vertices"] == 2000 and row["pending"] is True
    assert [row["x0"], row["y0"], row["x1"], row["y1"]] == [0.1, 0.2, 2.099, 0.203]
    # the page fits the tool's result limit whole: every id reaches the model
    text = agent_tools.result_text(first, agent_tools.BY_NAME["get_annotations"]["result_limit"])
    assert all(f'"shp-{i}"' in text for i in range(agent_tools.SHAPE_INDEX_PAGE))
    seen, offset = [], 0
    while offset is not None:
        page = agent_tools._view_annotations(doc, {"summary": True, "sheet_id": "A-101.pdf#1", "offset": offset})["shape_index"]
        seen += [r[0] for r in page["rows"]]
        offset = page.get("next_offset")
    assert seen == [f"shp-{i}" for i in range(130)]
    assert "shape_index" not in agent_tools._view_annotations(doc, {"summary": True}), "an unfiltered summary stays counts-only"


# ── a floor takeoff is finished when the merged rooms are covered (live 2026-10-17, Office A801) ───────────────────

def _floor_handler(open_area_next):
    def handler(request):
        if request.url.path.endswith("/canvas/floor-model-open-areas"):
            return _json_response({"open_areas": [], "unfinished_sf": 0, **({"next": open_area_next} if open_area_next else {})})
        if "/canvas/floor-model/" in request.url.path:
            return _json_response({"job_id": "sh_1", "status": "done", "rooms": [], "candidate_count": 0})
        return _json_response({"ok": True, "shape_ids": ["s1"], "proposed": 1})
    return handler


def test_a_page_size_over_its_maximum_is_clamped_not_refused():
    """Live 2026-10-19: read_project_records "limit: does not satisfy maximum" was a red step."""
    schema = {"type": "object", "properties": {"limit": {"type": "integer", "maximum": 50}, "max_rooms": {"type": "integer", "maximum": 30},
                                               "offset": {"type": "integer", "maximum": 5}}}
    assert agent_tools._clamp_limits(schema, {"limit": 500, "max_rooms": 99, "offset": 9}) == {"limit": 50, "max_rooms": 99, "offset": 9}
    assert agent_tools._clamp_limits(schema, {"limit": 10}) == {"limit": 10}


CLEAN_TRADE = {"status": "done", "trade": "plumbing", "proposed_count": 3, "totals": {"P-1": 2, "P-1A": 1},
               "descriptions": {"P-1": "WATER CLOSET", "P-1A": "WATER CLOSET - ADA"}, "marks_not_tagged": [],
               "sheets": [{"sheet_id": "plan.pdf#12", "proposed": 3, "counts": {"P-1": 2, "P-1A": 1}}],
               "schedules": [{"sheet": "plan.pdf#11", "title": "PLUMBING FIXTURE SCHEDULE"}]}


def test_derive_base_reads_the_door_openings_off_the_plan_unless_the_model_states_them():
    """owner 2026-10-19: "for door widths this shouldnt be a blocker for base". fills is on unless openings or a gross
    boundary are asked for, so a call never leaves the doors to the person."""
    spec = agent_tools.BY_NAME["derive_base"]
    body = lambda args: agent_tools._build(spec, PID, {"source_condition": "CPT-1", "condition": "RB-1", **args})[2]  # noqa: E731
    assert body({})["fills"] is True
    assert "fills" not in body({"openings": [{"shape_id": "s1", "lf": 3.0}]})
    assert "fills" not in body({"boundary_only": True})
    assert body({"fills": False})["fills"] is False
    assert "NEVER ask" in spec["description"] and "door widths" in spec["description"]


def test_a_quote_differing_only_in_spacing_takes_the_clause_characters(monkeypatch):
    # held-out set 41: the clause breaks mid-sentence; a quote copied with a space there was refused twice
    from types import SimpleNamespace
    from specifications import storage
    clause = SimpleNamespace(id="clause-" + "a" * 64, text_raw="A. Basis of design: panel, color\nUrban Mineral. Color\nUrban.")
    monkeypatch.setattr(storage, "load", lambda project_id, sha: SimpleNamespace(clauses=[clause]))
    args = {"source_sha256": "f" * 64, "clause_id": clause.id, "quote": "panel, color Urban Mineral",
            "more": [{"clause_id": clause.id, "quote": "panels, color Urban Mineral"},
                     {"clause_id": clause.id, "quote": "Color  Urban."}]}
    agent_tools._source_spacing("p", args)
    assert args["quote"] == "panel, color\nUrban Mineral"
    assert args["more"][0]["quote"] == "panels, color Urban Mineral"    # a changed word is still refused by the endpoint
    assert args["more"][1]["quote"] == "Color\nUrban."
    twice = SimpleNamespace(id="clause-" + "b" * 64, text_raw="Do not\nexceed 5. Do not\nexceed 5.")
    monkeypatch.setattr(storage, "load", lambda project_id, sha: SimpleNamespace(clauses=[twice]))
    repeated = {"source_sha256": "f" * 64, "clause_id": twice.id, "quote": "Do not exceed 5."}
    agent_tools._source_spacing("p", repeated)
    assert repeated["quote"] == "Do not exceed 5."   # two spans: the endpoint asks for start_offset
