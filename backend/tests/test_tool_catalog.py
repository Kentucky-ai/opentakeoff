"""Real catalog auth/paging and scripted bundle dispatch; no live choice grading."""
import json

import pytest

import agent_tools
import users
import suites
from agent_runtime import tool_catalog
from agent_runtime.tool_effects import effects_for
from test_assembly_library import client


def test_catalog_enforces_auth_workspace_scope_and_current_read_only_permissions(client):
    workspace = client.get("/api/assistant/tool-catalog?limit=20").json()
    assert all(not agent_tools.BY_NAME[row["name"]].get("scoped", True) for row in workspace["tools"])
    client.cookies.set("spline_session", users.make_token("Olive Owner"))
    owner = client.get("/api/projects/p1/tool-catalog?limit=20")
    owner.raise_for_status()
    assert owner.json()["tools"]
    assert all(not effects_for(row["name"]).changes_domain for row in owner.json()["tools"])
    assert "create_project" not in {row["name"] for row in owner.json()["tools"]}
    client.cookies.set("spline_session", users.make_token("Sam Estimator"))
    assert client.get("/api/projects/p1/tool-catalog").status_code == 403
    assert client.get("/api/projects/missing/tool-catalog").status_code == 404
    client.cookies.clear()
    assert client.get("/api/assistant/tool-catalog").status_code == 401
    assert client.get("/api/projects/p1/tool-catalog").status_code == 401


def test_model_projection_pages_whole_catalog_rows_without_losing_warnings(client):
    payload = client.get("/api/projects/p1/tool-catalog?limit=20").json()
    rendered = json.loads(agent_tools.result_text(payload, 4500))
    assert rendered["truncated"] and rendered["next_offset"] == len(rendered["tools"])
    assert rendered["tools"] == payload["tools"][:len(rendered["tools"])]
    assert rendered["count"] == payload["count"]


def test_explicitly_mentioned_write_tool_does_not_grant_readonly_authority(client, monkeypatch):
    monkeypatch.setattr(tool_catalog, "principal", lambda token: {"name": "Olive Owner", "role": "owner"})
    offered, _, _ = tool_catalog.selection("p1", "validated-readonly-actor",
                                           "Call create_rfi and rfi_email.")
    names = {row["name"] for row in offered}
    assert "create_rfi" not in names
    assert "rfi_email" in names


def test_reading_a_row_does_not_by_itself_request_review_tools():
    assert 'review' not in tool_catalog.initial_bundles('Read the row source description and report it.')


@pytest.mark.parametrize('message,expected', [
    ('What adhesive and substrate preparation do the uploaded specifications require?', True),
    ('Read the finish table. Do not read specification books or change prices.', False),
])
def test_retrieval_keeps_specification_evidence_dependencies_available(client, monkeypatch, message, expected):
    monkeypatch.setenv('OTP_AGENT_TOOL_MODE','retrieval')
    monkeypatch.setattr(tool_catalog,'principal',lambda token:{'name':'Pat Manager','role':'precon_manager'})
    monkeypatch.setattr('agent_runtime.tool_retrieval.ranked_names',lambda *a,**k:[])
    offered,_,_=tool_catalog.selection('p1','validated-actor',message)
    names={row['name']for row in offered}
    assert ('quote_spec_clause' in names) is expected
    if expected:assert tool_catalog.SPEC_EVIDENCE_CORE <= names


def test_assembly_inspection_tools_survive_metadata_ranking_miss(client,monkeypatch):
    monkeypatch.setenv('OTP_AGENT_TOOL_MODE','retrieval')
    monkeypatch.setattr(tool_catalog,'principal',lambda token:{'name':'Pat Manager','role':'precon_manager'})
    monkeypatch.setattr('agent_runtime.tool_retrieval.ranked_names',lambda *a,**k:[])
    offered,_,_=tool_catalog.selection('p1','validated-actor','Inspect the coating assembly components and crew productivity before using it.')
    assert {'list_library','read_costbook_records','get_project_library'} <= {r['name']for r in offered}


def test_floor_model_tools_belong_to_the_measurement_bundle():
    for name in ('floor_model_start', 'floor_model_status', 'process_floor_sheet'):
        assert tool_catalog.bundle_for(agent_tools.BY_NAME[name]) == 'measurement'


def test_process_floor_sheet_is_offered_only_with_hosted_models(monkeypatch):
    import floor_model
    import kentucky_ai
    monkeypatch.setattr(floor_model, 'configured', lambda: True)
    names = lambda: {t['name'] for t in agent_tools.schemas(project_open=True, project_id=None)}
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: False)
    assert 'process_floor_sheet' not in names() and 'floor_model_start' in names()
    monkeypatch.setattr(kentucky_ai, "has", lambda feature: feature == "hosted_models")
    assert 'process_floor_sheet' in names()


@pytest.mark.parametrize('message,absent', [
    ('apply the discount to the account', 'measurement'),
    ('the database is already ready', 'documents'),
    ('payroll export', 'flooring'),
])
def test_cues_match_whole_words_only(message, absent):
    assert absent not in tool_catalog.initial_bundles(message)


@pytest.mark.parametrize('message,bundle', [
    ("what's the finish in room 104", 'documents'),
    ('carpet in the offices', 'measurement'),
    ('count the receptacles', 'measurement'),
    ('take-off the second floor', 'measurement'),
    ('run the floor model on A-101', 'measurement'),
])
def test_trade_and_finish_words_choose_bundles(message, bundle):
    assert bundle in tool_catalog.initial_bundles(message)


def test_every_real_tool_has_a_bundle():
    integration_only = {'propose_takeoff', 'propose_symbol_count'}
    always = tool_catalog.BASE
    orphans = {n for n, s in agent_tools.BY_NAME.items()
               if tool_catalog.bundle_for(s) == 'other' and n not in integration_only | always}
    assert not orphans, orphans


@pytest.mark.parametrize("packages,company,offered", [
    ([{"id": "general", "label": "General takeoff", "trade": "general"},
      {"id": "flooring", "label": "Flooring", "trade": "flooring", "suite_id": "flooring"},
      {"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}], None, True),
    ([{"id": "general", "label": "General takeoff", "trade": "general"},
      {"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}], ["flooring", "drywall"], True),
    # General reaches the suites of the company's trades only (owner 2026-10-31: nothing they did not select)
    ([{"id": "general", "label": "General takeoff", "trade": "general"},
      {"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}], ["drywall"], False),
    ([{"id": "drywall", "label": "Drywall", "trade": "drywall", "suite_id": "drywall"}], None, False),
])
def test_flooring_tools_follow_the_enabled_packages_not_the_active_one(client, packages, company, offered):
    """Live 2026-10-18 (Multi-Trade, General active with Flooring enabled): the catalog left derive_base and
    derive_transitions out, so "Take off the wall base" traced 135 of 268 LF by hand."""
    import store
    if company is not None:
        import settings
        settings.update_settings(trades_in_scope=company)
    store.update_project("p1", work_packages=packages, active_work_package_id="general")
    names = {s["name"] for s in tool_catalog.available("p1", {"name": "Pat Manager", "role": "precon_manager"})}
    assert ({"derive_base", "derive_transitions", "set_roll_setup"} <= names) is offered
    assert not ({"derive_base", "derive_transitions"} & names) or offered
    flooring = client.get("/api/projects/p1/tool-catalog?bundle=flooring&limit=20").json()
    assert ({"derive_base", "derive_transitions"} <= {t["name"] for t in flooring["tools"]}) is offered


def test_a_turn_gets_its_suites_tools_not_the_whole_catalogue(client, monkeypatch):
    """Owner 2026-10-25: a suite's turn carries that suite's tools plus the general ones it needs, not the whole
    catalogue (140 tools, ~46k schema tokens) or ~80 picked by keyword. An estimate edit keeps its estimate tools, base and
    conduit keep theirs, and every other authorized tool stays callable by name (suite_scope.index_text)."""
    monkeypatch.setenv('OTP_AGENT_TOOL_MODE', 'stable')
    monkeypatch.setattr(tool_catalog, 'principal', lambda token: {'name': 'Pat Manager', 'role': 'precon_manager'})
    monkeypatch.setattr(tool_catalog, 'fixed_project_list', lambda: True)
    import floor_model
    monkeypatch.setattr(floor_model, 'configured', lambda: True)
    pick = lambda msg, **kw: {row['name'] for row in tool_catalog.selection('p1', 'validated-actor', msg, **kw)[0]}
    whole = {row['name'] for row in tool_catalog.available('p1', {'name': 'Pat Manager', 'role': 'precon_manager'})}
    floors = pick('Take off the floors on A8.1')
    assert len(floors) <= 60 < len(whole)
    assert {'floor_takeoff', 'get_sheet_image', 'get_sheet_vectors', 'propose_candidates', 'discover_tools'} <= floors
    assert pick('Take off the floors on A8.1', focused=True) == floors          # one rule for every model
    for msg in ('change the labor price on the LVT rows to $2.10', 'set the margin to 33 percent', 'build the estimate from the takeoff'):
        assert {'build_estimate', 'propose_price_edit'} & pick(msg), msg
    assert 'derive_base' in pick('do the base') or 'derive_base' not in whole
    index = tool_catalog.index_for('p1', 'validated-actor', [row for row in tool_catalog.selection('p1', 'validated-actor', 'hello')[0]])
    assert all(f"- {name}:" in index for name in whole - pick('hello'))
    # another trade's work on this Flooring project: its tool is in the index and runs when called by name
    assert 'measure_systems' in pick('trace the conduit') or '- measure_systems:' in index or 'measure_systems' not in whole


@pytest.mark.parametrize('package, present, absent', [
    ({'id': 'electrical', 'label': 'Electrical', 'trade': 'electrical'}, {'symbol_sweep', 'propose_symbol_count', 'measure_systems'}, {'derive_base', 'floor_takeoff'}),
    ({'id': 'doors_windows', 'label': 'Doors & Windows', 'trade': 'doors_windows', 'suite_id': 'doors_windows'}, {'doors_windows_takeoff'}, {'derive_base'}),
    ({'id': 'flooring', 'label': 'Flooring', 'trade': 'flooring', 'suite_id': 'flooring'}, {'floor_takeoff', 'derive_base'}, {'doors_windows_takeoff'}),
    ({'id': 'paint', 'label': 'Paint', 'trade': 'paint'}, {'wall_finish_takeoff', 'painter_trim_takeoff'}, {'doors_windows_takeoff'}),
])
def test_each_suite_offers_its_own_trade_tools(package, present, absent):
    from agent_runtime import suite_scope
    profile = suite_scope.profile_for_package(package)
    names = suite_scope.tool_names(profile, 'what do I need to do next?')
    assert present <= names and not (absent & names), (profile, sorted(names))
    assert suite_scope.CORE <= names


def test_general_reaches_every_trade_from_the_request():
    from agent_runtime import suite_scope
    assert 'symbol_sweep' in suite_scope.tool_names('general', 'how many receptacles are there?')
    assert 'doors_windows_takeoff' in suite_scope.tool_names('general', 'count the doors')
    assert 'floor_takeoff' in suite_scope.tool_names('general', "what's the area of these floors?")
    assert 'quote_spec_clause' in suite_scope.tool_names('general', 'what does the spec say about hardware?')
    # General's list is the same for every trade question: one cached prefix, every trade's one-call tool in it
    assert suite_scope.tool_names('general', "what's the area of these floors?") == suite_scope.tool_names('general', 'how many doors?')
    assert len(suite_scope.tool_names('general', 'hello')) <= 62     # 60 + the hand-tracing tools (2026-11-08)


def test_focused_greetings_omit_takeoff_fallback_but_keep_recovery_and_continuations(client, monkeypatch):
    monkeypatch.setenv('OTP_AGENT_TOOL_MODE', 'stable')
    monkeypatch.setattr(tool_catalog, 'scoped_enabled', lambda: False)  # legacy selector fallback
    monkeypatch.setattr(tool_catalog, 'principal', lambda token: {'name':'Pat Manager','role':'precon_manager'})
    monkeypatch.setattr(tool_catalog, 'fixed_project_list', lambda: True)
    def pick(message, **kwargs):
        return tool_catalog.selection('p1', 'validated-actor', message, focused=True, **kwargs)
    continued, context, _ = pick('continue')
    broad = {s['name'] for s in continued}
    for message in ('Hello', 'hi!', 'THANK YOU.', ' thanks '):
        offered, _, _ = pick(message)
        names = {s['name'] for s in offered}
        assert len(names) < len(broad)
        assert {'discover_tools','estimate_summary','get_annotations'} <= names
        assert not {'trace_line','framing_takeoff','electrical_takeoff'} & names
    for message in ('yes', 'go ahead', 'Hello, take off the electrical', 'Thanks, continue the framing'):
        assert 'framing_takeoff' in {s['name'] for s in pick(message)[0]}
    recovered = pick('thanks', discovered=['trace_line'], previous_context=context,
                     required=['framing_takeoff'])[0]
    assert {'trace_line','framing_takeoff'} <= {s['name'] for s in recovered}


@pytest.mark.parametrize('message', [
    'Read the roof plan and do the EPDM',
    'Review plumbing on P101',
    'Price the concrete and rebar on S101',
    'Read the HVAC plans and do the ductwork',
    'Review the sitework and asphalt paving',
    'Read the masonry and insulation details',
    'Review framing on A101',
])
def test_focused_trade_requests_keep_measurement_tools_with_other_topics(client, monkeypatch, message):
    monkeypatch.setenv('OTP_AGENT_TOOL_MODE', 'stable')
    monkeypatch.setattr(tool_catalog, 'scoped_enabled', lambda: False)  # legacy selector fallback
    monkeypatch.setattr(tool_catalog, 'principal', lambda token: {'name': 'Pat Manager', 'role': 'precon_manager'})
    monkeypatch.setattr(tool_catalog, 'fixed_project_list', lambda: True)
    selected = tool_catalog.selection('p1', 'validated-actor', message, focused=True)[0]
    names = {s['name'] for s in selected}
    assert {'get_sheet_vectors', 'trace_line', 'propose_candidates', 'measure_systems',
            'trade_takeoff', 'framing_takeoff', 'discover_tools'} <= names
