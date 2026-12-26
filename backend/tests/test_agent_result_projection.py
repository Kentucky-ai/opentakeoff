import copy
from conftest import hosted_models_on
import json

import pytest

import agent_tools


@pytest.mark.parametrize("limit", (256, 500, 1000, 8000, 20000))
def test_nested_oversized_results_remain_bounded_parseable_and_disclose_omissions(limit):
    payload = {"shapes": [{"id": str(i), "vertices": [[0.1, 0.2]] * 400} for i in range(500)],
               "coverage": {"unsearched_pages": [2, 9], "method": "native_text_only"},
               "partial": True, "warnings": ["Scanned sheets were not searched."], "total": 500}
    original = copy.deepcopy(payload)
    result = agent_tools.result_text(payload, limit)
    summary = json.loads(result)
    assert len(result) <= limit and summary["summary_only"] and summary["truncated"]
    assert payload == original
    assert "cannot establish absence" in summary["next"]
    if "data" in summary:
        assert summary["data"]["partial"] is True and summary["data"]["total"] == 500
        if summary["data"]["coverage"]:
            assert summary["data"]["coverage"]["method"] == "native_text_only"
        assert summary["omission_count"] >= len(summary["omissions"]) > 0


def test_unsearched_coverage_is_prioritized_even_after_large_geometry():
    payload = {"geometry": "x" * 100000, **{f"field{i}": "x" * 1000 for i in range(30)},
               "coverage": {"not_searched": [7, 12]}, "partial": True, "has_more": True, "next_offset": 25}
    summary = json.loads(agent_tools.result_text(payload, 3000))
    assert summary["data"]["coverage"]["not_searched"] == [7, 12]
    assert summary["data"]["has_more"] is True and summary["data"]["next_offset"] == 25
    assert summary["data"]["partial"] is True


def test_sweep_seed_and_engine_survive_large_candidate_summary():
    payload = {**{f"field{i}": "x" * 2000 for i in range(30)},
               "seed": {"engine": "v2", "affine": True, "segments": 65},
               "totals": {"matches": 5, "withheld": 30},
               "sheets": [{"matches": [{"candidate_id": str(i)} for i in range(200)]}]}
    summary = json.loads(agent_tools.result_text(payload, 3000))
    assert summary["data"]["seed"] == payload["seed"]
    assert summary["data"]["totals"] == payload["totals"]
    payload.update(candidate_mode=True,analysis_id='analysis_fixture',candidate_count=6)
    summary=json.loads(agent_tools.result_text(payload,3000))
    assert summary['seed']==payload['seed']
    assert summary['totals']==payload['totals']


def test_string_suffix_is_marked_omitted_instead_of_presented_as_complete():
    summary = json.loads(agent_tools.result_text("long room text " * 1000, 1000))
    omission = summary["omissions"][0]
    assert omission["kind"] == "characters" and omission["total"] == 15000
    assert omission["shown"] == len(summary["data"]) < 15000


def test_short_results_keep_the_existing_domain_shape():
    payload = {"hits": [], "coverage": {"not_searched": [7]}}
    assert json.loads(agent_tools.result_text(payload, 8000)) == payload


def test_table_view_preserves_every_value_and_cell_box_within_the_model_budget():
    headers = [f"COLUMN-{i}" for i in range(9)] + ["NOTES"]
    matches = []
    for number in range(12):
        cells = {name: {"text": f"LITERAL-{number}-{column} *", "bbox": [.1, .2, .3, .4], "sheet": "fictional.pdf"}
                 for column, name in enumerate(headers)}
        matches.append({"sheet": "fictional.pdf", "kind": "room-finish", "title": {"text": "FICTIONAL SCHEDULE"},
                        "headers": headers, "row": {"key": str(101 + number), "cells": cells, "all_cells": cells}})
    payload = {"coverage": {"complete": False, "failed": [{"reason": "unread_grid_region"}]},
               "count": 12, "matches": matches, "has_more": False, "next_offset": None, "offset": 0}
    original = copy.deepcopy(payload)
    assert len(json.dumps(payload)) > 8000
    result = agent_tools.result_text(payload, 8000)
    view = json.loads(result)
    assert len(result) <= 8000 and view["model_view"] == "cited_table_cells"
    assert view["coverage"] == payload["coverage"] and view["count"] == 12
    table = view["tables"][0]
    assert table["columns"] == headers and len(table["rows"]) == 12
    for source, row in zip(matches, table["rows"]):
        assert row["key"] == source["row"]["key"]
        assert row["values"] == {name: source["row"]["cells"][name]["text"] for name in headers}
        assert row["cell_boxes"] == [source["row"]["cells"][name]["bbox"] for name in headers]
    assert payload == original


def test_narrow_column_extra_cells_cannot_be_silently_dropped():
    from agent_runtime.result_projection import cited_table_json
    cell = {"text": "TEST-1", "sheet": "fictional.pdf", "bbox": [.1, .2, .3, .4]}
    payload = {"coverage": {"complete": True}, "matches": [{"sheet": "fictional.pdf", "headers": ["FLOOR"],
        "row": {"key": "101", "cells": {"FLOOR": cell}, "all_cells": {"FLOOR": cell, "BASE": {**cell, "text": "TEST-2"}}}}]}
    original=copy.deepcopy(payload)
    out=json.loads(cited_table_json(payload,8000))
    assert out['tables'][0]['rows'][0]['values']=={'FLOOR':'TEST-1','BASE':'TEST-2'}
    assert out['tables'][0]['additional_source_columns']==['BASE']
    assert out['tables'][0]['rows'][0]['cell_boxes']==[cell['bbox'],cell['bbox']]
    assert payload==original


def test_large_table_projection_pages_complete_cells_instead_of_emptying_them():
    cell = {"text": "LITERAL *", "sheet": "fictional.pdf", "bbox": [.1, .2, .3, .4]}
    headers = [f"FIELD-{i}" for i in range(10)]
    matches = [{"sheet": "fictional.pdf", "headers": headers, "row": {"key": str(i),
                "cells": {header: cell for header in headers}}} for i in range(100)]
    original = {"coverage": {"complete": True}, "count": 100, "offset": 20, "matches": matches,
                "has_more": False, "next_offset": None}
    result = json.loads(agent_tools.result_text(original, 8000))
    # rows compact to values in column order and one row box before any page is cut (2026-10-25)
    assert result["model_view"] == "cited_table_rows" and result["model_page_shortened"]
    rows = result["tables"][0]["rows"]
    assert 0 < len(rows) < 100 and result["next_offset"] == 20 + len(rows)
    assert result["has_more"] and result["truncated"] and not result["coverage"]["complete"]
    assert result["tables"][0]["columns"] == headers
    assert all(row["v"] == ["LITERAL *"] * 10 and row["box"] == [.1, .2, .3, .4] for row in rows)
    assert len(original["matches"]) == 100 and original["coverage"]["complete"]


def test_a_whole_schedule_comes_back_in_one_query_table_read():
    """2026-10-22 audit: "list every door on the door schedule" paged query_table up to 47 times. A 40-row, 9-column
    schedule now fits query_table's result allowance whole, every row cited."""
    headers = ["DOOR NO.", "FROM ROOM", "TO ROOM", "W", "HT", "TYPE", "MATL", "FINISH", "HARDWARE SET NO."]
    matches = [{"sheet": "fictional.pdf#26", "headers": headers, "title": "DOOR SCHEDULE", "row": {"key": f"1{i:02d}",
                "cells": {h: {"text": f"{h[:4]}-{i}", "sheet": "fictional.pdf#26", "bbox": [.1 + i / 1000, .2, .1 + i / 1000 + .05, .21]}
                          for h in headers}}} for i in range(40)]
    payload = {"coverage": {"complete": True}, "count": 40, "offset": 0, "matches": matches, "has_more": False}
    result = json.loads(agent_tools.result_text(payload, agent_tools.BY_NAME["query_table"]["result_limit"]))
    rows = result["tables"][0]["rows"]
    assert len(rows) == 40 and not result.get("has_more") and not result.get("truncated")
    assert all(row.get("box") or row.get("cell_boxes") for row in rows)


# The same fictional/authenticated workspace fixture used by durable UI tests.
from test_agent_runs import files


@pytest.mark.parametrize('target,field,key',[('finish_price','finish_price_overrides','price'),('labor_override','labor_rate_overrides','rate')])
def test_price_edit_reports_saved_override_without_claiming_cost_is_unblocked(target,field,key):
    args={'target':target,'fields':{'label':' Fictional  fixture ',key:100}}
    result=agent_tools._view_price_edit({field:{'fictional fixture':100},'rev':8},args)
    assert result['state']=='applied' and result['value']==100 and result['rev']==8
    assert not result['cleared'] and 'scope responsibility' in result['note']
    result=agent_tools._view_price_edit({field:{},'rev':9},args)
    assert result['state']=='applied' and result['cleared'] and result['value'] is None


def test_priced_summary_preserves_scope_hold_instead_of_misreporting_missing_price():
    result=agent_tools._view_priced_summary({'lines':[{'item':'Fictional fixture','qty':3,'extended':None,
        'responsibility_pending':True,'matched_by':'scope_unresolved','scope_issue':'Wrong package ownership',
        'work_package_id':'wrong-package','scope_ownership':'unresolved'}]}, {})
    row=result['needs_attention'][0]
    assert row['why']=='resolve scope responsibility'
    assert row['scope_issue']=='Wrong package ownership' and row['matched_by']=='scope_unresolved'


def test_explicit_rates_do_not_inherit_an_unused_placeholder_feed_warning():
    result=agent_tools._view_priced_summary({'source':'stub','stub':True,'stub_lines':0,'note':'Placeholder prices — every unit is $1',
        'lines':[{'item':'Fictional fixture','qty':3,'extended':300,'matched_by':'override','unit_price':100,'unit':'ea'}]}, {})
    assert result['stub'] is False
    assert 'No sample prices were used' in result['note'] and 'Placeholder prices' not in result['note']
    assert result['pricing_feed_source']=='stub' and 'source' not in result
    assert result['line_price_sources'][0]['matched_by']=='override'
    assert result['line_price_sources'][0]['unit_price']==100
    assert result['line_price_sources_total']==1
    legacy=agent_tools._view_priced_summary({'stub':True,'stub_lines':1,'note':'Historical sample pricing','lines':[]},{})
    assert legacy['stub'] is True and legacy['note']=='Historical sample pricing'
    assert 'source' in legacy and 'pricing_feed_source' not in legacy
    assert 'line_price_sources' not in legacy, 'preserve the historical sample-pricing reply'


def test_mixed_explicit_and_sample_rates_are_not_reported_as_all_one_dollar():
    result = agent_tools._view_priced_summary({'stub': True, 'stub_lines': 1,
        'note': 'Placeholder prices — every unit is $1', 'lines': [
            {'item': 'Known floor', 'matched_by': 'override', 'unit_price': 5, 'extended': 500},
            {'item': 'Unmeasured recess', 'matched_by': 'stub', 'unit_price': 1,
             'qty': None, 'extended': None, 'needs_qty': True}]}, {})
    assert result['stub'] is True
    assert '1 row(s) still carry sample rates' in result['note']
    assert 'every unit' not in result['note']
    assert result['needs_attention'][0]['why'] == 'needs quantity'
    assert 'mixed explicit/sample rates' in agent_tools.summarize('estimate_summary', {}, {'json': result})


def test_priced_summary_retains_engine_margin_handling_and_tax_basis():
    totals = {'material_cost':2535.05,'labor_cost':1091.60,'freight':50.70,
        'hard_material_cost':2585.75,'hard_material_bid':3693.93,'material_bid':3693.93,
        'labor_bid':1559.43,'material_margin_pct':30,'labor_margin_pct':30,
        'freight_rate_pct':2,'tax_rate_pct':6,'tax':221.64,'bid_total':5474.99,
        'overhead':0,'contingency':0,'bond':0,'rounding_adj':0}
    result = agent_tools._view_priced_summary({'totals':totals,'lines':[]}, {})
    assert result['totals'] == totals, 'project actual engine facts; do not recalculate a second pricing model'


def test_mixed_rate_summary_names_sample_holds_without_claiming_they_contribute_cost():
    rows=[{'item':'Known rate','matched_by':'override','qty':10,'unit_price':5,'extended':50},
          {'item':'Missing recess','matched_by':'stub','qty':None,'unit_price':1,'extended':None,'needs_qty':True},
          {'item':'Unpriced wall remainder','matched_by':'unpriced','qty':None,'unit_price':None,'extended':None,'needs_qty':True}]
    result=agent_tools._view_priced_summary({'stub':True,'stub_lines':1,'lines':rows}, {})
    assert result['sample_rate_rows']==1 and result['sample_rate_rows_contributing_cost']==0
    assert result['line_price_source_limit'] == 30 and len(result['line_price_sources']) == 3
    assert result['line_price_sources'][1]['matched_by']=='stub'
    assert result['line_price_sources'][1]['qty'] is None and result['line_price_sources'][1]['needs_qty'] is True
    assert result['line_price_sources'][2]['unit_price'] is None
    assert 'do not expose exact internal' in result['totals_precision']
    assert result['line_status_counts']['non_sample_rows_with_cost_extension'] == 1
    assert result['line_status_counts']['sample_rows_without_cost_extension'] == 1
    assert result['line_status_counts']['non_sample_rows_without_cost_extension'] == 1
    assert result['line_status_counts']['needs_attention_rows'] == 2


def test_lossless_compact_result_precedes_sampling_without_raising_allowance():
    payload={'line_price_sources':[{'item':f'Fixture {i}','qty':10,'unit_price':3,'unit':'sf'} for i in range(17)]}
    compact=json.dumps(payload,separators=(',',':'))
    limit=len(compact)+1
    assert len(json.dumps(payload,indent=1))>limit
    text=agent_tools.result_text(payload,limit)
    assert len(text)<=limit and json.loads(text)==payload


def test_compact_shape_view_retains_all_current_geometry_and_review_evidence_under_budget():
    doc={'schema':'fixture','project_id':'p','rev':7,'sheets':[{'sheet_id':'plan.pdf'}],
         'rejected_proposals':[{'history':'x'*9000}],
         'conditions':[{'id':'c','finish_tag':'WB-1','buildup':[{'spec':'x'*9000}]}],
         'shapes':[{'id':f's{i}','sheet_id':'plan.pdf','condition_id':'c','measure_role':'linear',
            'label':f'Room base {i}','verts_norm':[[.1,i/20],[.2,i/20]],'computed':{'perimeter_lf':10},
            'edits':[{'history':'x'*1000}], 'origin':{'reviewed':i<5,'candidate_id':f'cand_{i}',
              'accepted_ts':str(i) if i<5 else None,'source_hash':'a'*64,'actor':'agent',
              'proposed_verts_norm':[[.1,.1]]*100}} for i in range(10)]}
    before=copy.deepcopy(doc)
    view=agent_tools._view_annotations(doc,{'condition':'c','compact_shapes':True})
    text=agent_tools.result_text(view,8000)
    result=json.loads(text)
    assert not result.get('summary_only') and len(result['shapes'])==10
    assert result['coverage']['complete'] and not result['coverage']['has_more']
    assert result['shape_counts']['reviewed']==5 and result['shape_counts']['pending_review']==5
    assert result['shape_counts']['unrecorded_review']==0
    for row in result['shapes']:
        original=next(s for s in doc['shapes'] if s['id']==row['id'])
        assert row['verts_norm']==original['verts_norm'] and row['origin']['reviewed']==original['origin']['reviewed']
        assert row['origin']['candidate_id']==original['origin']['candidate_id']
        assert 'proposed_verts_norm' not in row['origin'] and 'edits' not in row
    assert result['history_omitted'] and result['buildup_omitted']
    assert 'buildup' not in result['conditions'][0] and 'rejected_proposals' not in result
    assert doc==before
    assert agent_tools._view_annotations(doc,{'condition':'c'})['rejected_proposals']==doc['rejected_proposals']


def test_compact_shape_view_keeps_cuts_shape_id_for_reconciled_deducts():
    """A compact read is what MCP takeoff_summary pages. Dropping cuts_shape_id
    makes a reconciled hole look like a standalone deduct and the same cut is
    subtracted twice. Keep the link; omit the key when the shape has none."""
    doc = {"schema": "fixture", "project_id": "p", "rev": 1,
           "sheets": [{"sheet_id": "plan.pdf"}],
           "conditions": [{"id": "c", "finish_tag": "CPT-1"}],
           "shapes": [
               {"id": "floor", "sheet_id": "plan.pdf", "condition_id": "c", "measure_role": "floor_area",
                "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]],
                "computed": {"area_sf": 90}, "origin": {"reviewed": True}},
               {"id": "hole", "sheet_id": "plan.pdf", "condition_id": "c", "measure_role": "deduct",
                "cuts_shape_id": "floor",
                "verts_norm": [[0.2, 0.2], [0.3, 0.2], [0.3, 0.3], [0.2, 0.3]],
                "computed": {"area_sf": 10}, "origin": {"reviewed": True, "method": "cutout_v1"}},
               {"id": "standalone", "sheet_id": "plan.pdf", "condition_id": "c", "measure_role": "deduct",
                "verts_norm": [[0.6, 0.6], [0.7, 0.6], [0.7, 0.7], [0.6, 0.7]],
                "computed": {"area_sf": 4}, "origin": {"reviewed": True}},
           ]}
    before = copy.deepcopy(doc)
    view = agent_tools._view_annotations(doc, {"compact_shapes": True, "limit": 20})
    by_id = {s["id"]: s for s in view["shapes"]}
    assert by_id["hole"]["cuts_shape_id"] == "floor"
    assert "cuts_shape_id" not in by_id["floor"]
    assert "cuts_shape_id" not in by_id["standalone"]
    one = agent_tools._view_annotations(doc, {"compact_shapes": True, "shape_ids": ["hole"]})
    assert one["shapes"][0]["cuts_shape_id"] == "floor"
    paged = agent_tools._view_annotations(doc, {"compact_shapes": True, "limit": 2, "offset": 0})
    assert paged["coverage"]["returned"] == 2 and paged["coverage"]["has_more"]
    assert doc == before


def test_compact_shape_paging_and_exact_ids_do_not_infer_acceptance_or_absence():
    doc={'schema':'fixture','project_id':'p','conditions':[{'id':'c','finish_tag':'WB-1'}],
        'shapes':[{'id':f's{i}','sheet_id':'p','condition_id':'c'} for i in range(5)]}
    first=agent_tools._view_annotations(doc,{'compact_shapes':True,'limit':2})
    assert first['coverage']=={'total':5,'returned':2,'offset':0,'complete':False,'has_more':True,'next_offset':2}
    assert first['shape_counts']['unrecorded_review']==5 and first['shape_counts']['reviewed']==0
    last=agent_tools._view_annotations(doc,{'compact_shapes':True,'offset':4,'limit':2})
    assert not last['coverage']['has_more'] and not last['coverage']['complete']
    selected=agent_tools._view_annotations(doc,{'compact_shapes':True,'shape_ids':['s3']})
    assert [s['id'] for s in selected['shapes']]==['s3'] and selected['coverage']['complete']
    with pytest.raises(agent_tools.ToolError,match='missing'):
        agent_tools._view_annotations(doc,{'compact_shapes':True,'shape_ids':['missing']})


def test_price_source_pages_expose_later_crew_binding_without_sample_or_repricing():
    rows=[{'id':f'EL-{n:04}','role':'finish','item':f'Material {n}','qty':1,'unit_price':2}for n in range(1,20)]
    rows.append({'id':'EL-0020','role':'labor','finish_tag':'C8B','qty':262.67,'unit':'sf','unit_price':8,
        'extended':2101.36,'matched_by':'productivity','crew_id':'crew-import','crew_rate':128,
        'units_per_hour':16,'crew_hours':16.416875,'worker_hours':32.83375,
        'quantity_path':{'basis':'wall_sf','purchase_quantity':262.67,'rationale':'not needed in bounded row'}})
    raw={'lines':rows,'source':'live','rev':48};before=json.dumps(raw,sort_keys=True)
    page=agent_tools._view_priced_summary(raw,{'line_role':'labor','line_limit':5})
    assert page['total']==1 and page['project_lines_total']==20 and page['next_offset'] is None
    assert page['lines'][0]['crew_rate']==128 and page['lines'][0]['worker_hours']==32.83375
    assert page['lines'][0]['matched_by']=='productivity' and page['lines'][0]['quantity_path']['basis']=='wall_sf'
    assert 'rationale' not in page['lines'][0]['quantity_path']
    assert json.dumps(raw,sort_keys=True)==before
    unfiltered=agent_tools._view_priced_summary(raw,{'line_offset':15,'line_limit':5,'expected_pricing_revision':agent_tools._view_priced_summary(raw,{'line_offset':0})['pricing_revision']})
    assert unfiltered['lines'][-1]['id']=='EL-0020' and len(unfiltered['lines'])==5


def test_price_source_response_shortens_with_actionable_offset_without_skipping_lines():
    payload={'schema':'opentakeoff.priced_line_sources.v1','lines':[
        {'id':str(n),'item':'Material '+('a'*150),'qty':n}for n in range(10)],
        'offset':10,'total':40,'has_more':True,'next_offset':20,'limit':10}
    text=agent_tools.result_text(payload,1500);page=json.loads(text)
    assert len(text)<=1500 and len(page['lines'])<10
    assert page['next_offset']==10+len(page['lines']) and page['has_more']
    assert [r['id']for r in page['lines']]==[str(n)for n in range(len(page['lines']))]
    single={**payload,'lines':[{'id':'blocked','item':'x'*5000}]}
    blocked=json.loads(agent_tools.result_text(single,500))
    assert blocked['summary_only'] and blocked['blocked_line_id']=='blocked' and blocked['next_offset']==10


def test_large_price_summary_preserves_totals_and_exact_source_recovery_instructions():
    rows=[{'id':f'EL-{n:04}','item':'Fixture material '+('long scope '*20),'role':'finish',
           'qty':10,'unit_price':2,'extended':20,'matched_by':'override'}for n in range(20)]
    raw={'totals':{'bid_total':10988.86},'lines':rows,'stub':False}
    result=agent_tools._view_priced_summary(raw,{})
    view=json.loads(agent_tools.result_text(result,6000))
    assert view['totals']['bid_total']==10988.86
    assert view['line_price_sources_omitted'] and view['line_price_sources_total']==20
    assert view['crew_audit_tool']['arguments']['line_role']=='labor'
    assert 'line_price_sources' not in view
    page=agent_tools._view_priced_summary(raw,{'line_offset':15,'line_limit':5,'expected_pricing_revision':agent_tools._view_priced_summary(raw,{'line_offset':0})['pricing_revision']})
    assert page['totals']['bid_total']==10988.86


def test_price_source_empty_role_filter_reports_actual_role_names():
    raw={'lines':[{'id':'a','role':'finish'},{'id':'b','role':'labor'}]}
    page=agent_tools._view_priced_summary(raw,{'line_role':'material'})
    assert page['lines']==[] and page['total']==0
    assert page['available_line_roles']==['finish','labor']
    assert page['filters']=={'line_role':'material'}


def test_raw_mixed_rate_receipt_does_not_claim_all_prices_are_placeholders():
    raw={'stub':True,'stub_lines':1,'note':'Historic raw source note',
         'lines':[{'matched_by':'stub'},{'matched_by':'productivity','extended':2101.36}]}
    assert 'mixed explicit/sample rates' in agent_tools.summarize('estimate_summary',{}, {'json':raw})


def test_all_sample_summary_keeps_legacy_contract_but_source_page_exposes_audit_totals():
    raw = {'stub': True, 'stub_lines': 1, 'source': 'stub',
           'totals': {'bid_total': 12, 'material_margin_pct': 30},
           'lines': [{'item': 'Placeholder', 'matched_by': 'stub', 'qty': 10,
                      'unit_price': 1, 'extended': 10}],
           'display_total_reconciliation': {'difference': 0}}
    summary = agent_tools._view_priced_summary(raw, {})
    assert summary['stub'] and summary['source'] == 'stub'
    assert summary['totals'] == {'bid_total': 12}
    assert not {'line_status_counts', 'totals_precision', 'display_total_reconciliation'} & summary.keys()
    page = agent_tools._view_priced_summary(raw, {'line_offset': 0})
    assert page['totals'] == raw['totals']
    assert page['lines'][0]['matched_by'] == 'stub'
    assert raw['totals']['material_margin_pct'] == 30


def test_source_lines_survive_duplicate_word_expansion_without_eight_line_sampling():
    from agent_tools import result_text
    lines=[{'text':f'{n}. Original complete obligation with punctuation.', 'bbox':[.1,n/100,.8,(n+1)/100],
            'sources':['ocr'],'words':[{'text':'duplicated word '*30,'confidence':.72,'source':'ocr'}]*3}for n in range(1,41)]
    data={'sheet':'drawing.pdf#1','crop':[0,0,1,1],'lines':lines,'words':[w for line in lines for w in line['words']],
          'truncated':False,'coverage':{'complete':False,'failed':[{'reason':'source_review_required'}]}}
    view=json.loads(result_text(data,8000))
    assert view['model_view']=='cited_source_lines' and view['model_lines_omitted']==0
    assert [line['text']for line in view['lines']]==[line['text']for line in lines]
    assert view['lines'][0]['sources']==['ocr']and view['lines'][0]['word_confidence_min']==.72
    assert not view['coverage']['complete']and view['word_metadata_omitted']


def test_source_line_budget_omits_whole_lines_with_a_crop_for_remaining_text():
    from agent_runtime.result_projection import cited_lines_json
    lines=[{'text':str(n)+' original suffix','bbox':[.1,n/100,.8,(n+1)/100]}for n in range(1,50)]
    view=json.loads(cited_lines_json({'sheet':'drawing.pdf#1','lines':lines,'truncated':True},1500))
    assert view['truncated']and view['model_lines_omitted']>0
    assert all(line['text'].endswith(' original suffix')for line in view['lines'])
    box=view['omitted_lines_region']
    assert all(box[0]<=line['bbox'][0]and box[1]<=line['bbox'][1]and box[2]>=line['bbox'][2]and box[3]>=line['bbox'][3]
               for line in lines[len(view['lines']):])


def test_model_omissions_cannot_retain_complete_source_delivery_flags():
    from agent_runtime.result_projection import cited_lines_json
    payload={'sheet':'schedule.pdf#41','truncated':False,
             'coverage':{'complete':True,'searched':['schedule.pdf#41'],'not_searched':[]},
             'lines':[{'text':f'{n} complete source cell','bbox':[.1,n/100,.8,(n+1)/100]}
                      for n in range(1,50)]}
    original=copy.deepcopy(payload)
    view=json.loads(cited_lines_json(payload,1800))
    assert view['model_lines_omitted']>0 and view['truncated']
    assert view['source_truncated'] is False
    assert view['coverage']['complete'] is False
    assert view['coverage']['searched']==['schedule.pdf#41']
    assert view['coverage']['not_searched']==[{'reason':'model_result_limit'}]
    assert payload==original
    full=json.loads(cited_lines_json(payload,20000))
    assert full['model_lines_omitted']==0 and full['truncated'] is False
    assert full['coverage']['complete'] is True


def test_model_table_projection_retains_governing_region_and_separates_repeated_tables():
    from agent_runtime.result_projection import cited_table_json
    matches=[]
    for region in ([.1,.1,.45,.5],[.55,.1,.9,.5]):
        matches.append({'sheet':'fictional.pdf','sheet_no':'M-TEST','kind':'equipment',
            'title':{'text':'SCHEDULE'},'region':region,'headers':['MARK','NOTES'],
            'row':{'key':'UNIT-1','cells':{'MARK':{'text':'UNIT-1','bbox':region},
                    'NOTES':{'text':'1, 2','bbox':region}}}})
    text=cited_table_json({'matches':matches,'coverage':{'complete':True}},8000)
    projected=json.loads(text)
    assert len(projected['tables'])==2
    assert [table['region']for table in projected['tables']]==[m['region']for m in matches]
    assert all(t['sheet_no']=='M-TEST'for t in projected['tables'])
    assert 'governing table region' in projected['note']


def test_table_compaction_retains_row_identity_verification_and_qualifications():
    from agent_runtime.result_projection import cited_table_json
    cell = {'text': 'CPT-1', 'bbox': [.2, .3, .4, .35], 'sheet': 'plan.pdf'}
    identity = {'header': 'ROOM', 'text': '101', 'bbox': [.1, .3, .2, .35]}
    payload = {'coverage': {'complete': False}, 'partial': True,
               'verified_row_evidence_id': 'row_' + 'a' * 64,
               'note': 'Only the returned row was rechecked, not the full schedule.',
               'warnings': ['North wall finish remains unread.'],
               'matches': [{'sheet': 'plan.pdf', 'headers': ['FLOOR'],
                            'source_identity': {'source_sha256': 'b' * 64},
                            'warnings': ['Check continuation on next sheet.'],
                            'row': {'key': '101', 'identity': identity, 'cells': {'FLOOR': cell},
                                    'evidence_id': 'row_' + 'a' * 64,
                                    'required_context_omitted': True}}]}
    original = copy.deepcopy(payload)
    view = json.loads(cited_table_json(payload, 8000))
    assert view['verified_row_evidence_id'] == payload['verified_row_evidence_id']
    assert view['partial'] and view['warnings'] == payload['warnings']
    assert view['note'] == payload['note'] and 'partial coverage' in view['projection_note']
    table = view['tables'][0]
    assert table['warnings'] == payload['matches'][0]['warnings']
    assert table['source_identity'] == payload['matches'][0]['source_identity']
    assert table['rows'][0]['identity'] == identity
    assert table['rows'][0]['required_context_omitted'] is True
    assert table['rows'][0]['values'] == {'FLOOR': 'CPT-1'}
    assert payload == original


def test_table_pages_cannot_merge_different_source_qualifications():
    from agent_runtime.result_projection import cited_table_json
    match = {'sheet': 'plan.pdf', 'headers': ['FINISH'],
             'row': {'key': '101', 'cells': {'FINISH': {'text': 'P-1', 'bbox': [.1, .1, .2, .2]}}}}
    matches = [{**match, 'warnings': [message]} for message in ('Continuation unread', 'Source reviewed')]
    view = json.loads(cited_table_json({'matches': matches, 'coverage': {'complete': False}}, 8000))
    assert [table['warnings'] for table in view['tables']] == [match['warnings'] for match in matches]


def test_drawing_source_exclusions_survive_generic_model_compaction():
    payload={'hits':[{'text':'x'*1000}for _ in range(100)],'search_scope':'drawing_sources',
             'excluded_sources':[{'file':'manual.pdf','reason':'classified_specification'}]}
    projected=json.loads(agent_tools.result_text(payload,2000))
    assert projected['data']['search_scope']=='drawing_sources'
    assert projected['data']['excluded_sources']==payload['excluded_sources']


@pytest.mark.parametrize("field,value",[("unit_price",9),("qty",3),("unit","lf"),("crew_rate",128),("matched_by","override")])
def test_price_paging_refuses_changed_rate_even_without_a_project_revision_change(field,value):
    raw={'rev':2,'lines':[{'id':str(i),'qty':1,'unit_price':4}for i in range(8)],'totals':{'bid_total':32}}
    original=copy.deepcopy(raw)
    first=agent_tools._view_priced_summary(raw,{'line_offset':0,'line_limit':3})
    args={'line_offset':3,'line_limit':3,'expected_pricing_revision':first['pricing_revision']}
    second=agent_tools._view_priced_summary(raw,args)
    assert second['pricing_revision']==first['pricing_revision'] and second['lines'][0]['id']=='3'
    assert raw==original
    with pytest.raises(agent_tools.ToolError,match='requires expected_pricing_revision'):
        agent_tools._view_priced_summary(raw,{'line_offset':3})
    raw['lines'][-1][field]=value
    with pytest.raises(agent_tools.ToolError,match='Pricing evidence changed'):
        agent_tools._view_priced_summary(raw,args)


def test_annotation_summary_retains_revision_for_followup_reads():
    assert agent_tools._view_annotations({'rev':37,'sheets':[],'conditions':[],'shapes':[]},{'summary':True})['rev']==37


def test_oversize_pricing_row_preserves_snapshot_identity_in_blocked_result():
    payload={'schema':'opentakeoff.priced_line_sources.v1','lines':[{'id':'blocked','item':'x'*9000}],
             'offset':0,'pricing_revision':'a'*64,'rev':5,'total':1,'has_more':False,'next_offset':None}
    out=json.loads(agent_tools.result_text(payload,700))
    assert out['pricing_revision']=='a'*64 and out['rev']==5 and out['next_offset']==0


def test_pricing_source_route_requires_one_version_and_filter_scope(monkeypatch):
    import main
    from fastapi.testclient import TestClient
    raw={'stub':False,'rev':2,'lines':[{'id':str(i),'role':'labor','qty':1,'unit_price':4}for i in range(8)],'totals':{'bid_total':32}}
    monkeypatch.setattr(main,'priced_estimate',lambda *a,**k:raw)
    client=TestClient(main.app);path='/api/projects/p1/priced-estimate/sources'
    first=client.get(path,params={'line_limit':3});assert first.status_code==200,first.text
    token=first.json()['pricing_revision']
    args={'line_offset':3,'line_limit':3,'expected_pricing_revision':token}
    assert client.get(path,params=args).json()['lines'][0]['id']=='3'
    assert client.get(path,params={'line_offset':3}).status_code==422
    assert client.get(path,params={**args,'line_offset':99}).status_code==422
    assert client.get(path,params={**args,'line_role':'labor'}).status_code==409
    raw['lines'][0]['unit_price']=9
    assert client.get(path,params=args).status_code==409
    assert client.get(path,params={'line_offset':0}).status_code==200


@pytest.mark.parametrize("limit", (1500, 4000, 16000))
def test_a_sampled_floor_takeoff_keeps_what_it_proposed_and_what_was_refused(limit):
    """Live 2026-10-27, Office Building A161A (31 rooms, 0 proposed): a floor_takeoff over its 16k limit was sampled and the
    fields that said nothing was proposed were not among those always kept."""
    rows = [{"candidate_id": f"c{i}", "room": str(100 + i), "sf": 120.5, "why": "x" * 300} for i in range(31)]
    payload = {"coverage_image": "x" * 30000, "seconds": 80.1, "model_timing": {f"t{i}": i for i in range(40)},
               **{f"extra{i}": "y" * 400 for i in range(30)}, "status": "none_proposed", "sheet_id": "a.pdf#1",
               "proposed": [], "conditions_created": [], "already_on_canvas": [], "rooms_found": 31,
               "needs_you": rows[:4], "refused": rows, "errors": [{"step": "add_condition", "code": "CPT-1"}],
               "proposed_count": 0, "next": "NOTHING WAS PROPOSED by this run: say so plainly."}
    data = json.loads(agent_tools.result_text(payload, limit))["data"]
    for key in ("status", "proposed_count", "refused", "errors"):
        assert key in data, key
    assert data["status"] == "none_proposed" and data["proposed_count"] == 0 and data["refused"]
    if limit >= 4000:
        for key in ("needs_you", "rooms_found", "already_on_canvas", "conditions_created", "next"):
            assert key in data, key
