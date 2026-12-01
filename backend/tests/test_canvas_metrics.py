"""Real HTTP saves cannot forge or omit quantities; scale changes use the same ruler."""
import json
import pytest
from fastapi.testclient import TestClient
import main,store
import pdf_fixtures as fitz


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(store,'PROJECTS_DIR',tmp_path)
    source=tmp_path/'fictional'/'source';source.mkdir(parents=True)
    (source.parent/'project.json').write_text(json.dumps({'id':'fictional','name':'Fictional geometry project',
        'source_files':[{'name':'plan.pdf'}]}))
    pdf=fitz.open();pdf.new_page(width=400,height=300);pdf.save(source/'plan.pdf');pdf.close()
    return TestClient(main.app)


URL='/api/projects/fictional/canvas/annotations'

def body():
    return {'sheets':[{'sheet_id':'plan.pdf','units_per_px':.05}],
        'conditions':[{'id':'area','trade':'general','measure_kind':'area'},
                      {'id':'count','trade':'electrical','measure_kind':'count'}],
        'shapes':[{'id':'a','sheet_id':'plan.pdf','condition_id':'area','measure_role':'floor_area',
            'verts_norm':[[.1,.1],[.2,.1],[.2,.2],[.1,.2]],'computed':{'area_sf':99999,'perimeter_lf':99999}},
            {'id':'b','sheet_id':'plan.pdf','condition_id':'count','measure_role':'count','verts_norm':[[.5,.5]],'computed':{'count':999}}]}


def test_forged_quantities_are_recomputed_and_geometry_only_saves_are_measured(client):
    payload=body();assert client.put(URL,json=payload).status_code==200
    saved=client.get(URL).json()
    assert saved['shapes'][0]['computed']=={'area_sf':12,'perimeter_lf':14}
    assert saved['shapes'][1]['computed']=={'count':1}
    saved['base_rev']=saved['rev'];saved['shapes'][0].pop('computed')
    assert client.put(URL,json=saved).status_code==200
    assert client.get(URL).json()['shapes'][0]['computed']['area_sf']==12


def test_scale_change_recomputes_saved_geometry_and_missing_scale_is_explicit(client):
    payload=body();payload['sheets'][0]['units_per_px']=.1
    assert client.put(URL,json=payload).status_code==200
    saved=client.get(URL).json();assert saved['shapes'][0]['computed']['area_sf']==48
    saved['base_rev']=saved['rev'];saved['sheets'][0]['units_per_px']=0
    assert client.put(URL,json=saved).status_code==200
    shape=client.get(URL).json()['shapes'][0]
    assert 'computed' not in shape and shape['quantity_status']['state']=='unavailable'


def test_quantity_only_history_stays_explicitly_unverified_instead_of_inventing_geometry(client):
    payload={'conditions':[{'id':'area','trade':'general','measure_kind':'area'}],
             'shapes':[{'id':'history','condition_id':'area','computed':{'area_sf':12}}]}
    assert client.put(URL,json=payload).status_code==200
    shape=client.get(URL).json()['shapes'][0]
    assert shape['computed']=={'area_sf':12}
    assert shape['quantity_status']=={'state':'unverified','reason':'quantity_only_record_without_source_geometry'}
