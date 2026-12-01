"""Manual quantities remain consistent through actual publication and revision writes."""
import hashlib
import json

from test_canvas_commit import client
from conftest import put_ann
from pdf_fixtures import Document
import store
from modules.estimator_guide import pipeline


def fixture(*, create_source=True):
    root = store.PROJECTS_DIR / 'p1'
    if create_source:
        source = root / 'source'
        source.mkdir(exist_ok=True)
        pdf = Document(); pdf.new_page().insert_text((50, 50), 'OWNED MANUAL TAKEOFF FIXTURE')
        pdf.save(source / 'A101.pdf')
        sha = hashlib.sha256((source / 'A101.pdf').read_bytes()).hexdigest()
        record = json.loads((root / 'project.json').read_text())
        record['source_files'] = [{'name': 'A101.pdf', 'kind': 'plan', 'sha256': sha}]
        (root / 'project.json').write_text(json.dumps(record))
    conds = [{'id': cid, 'finish_tag': tag, 'flooring_type': kind} for cid, tag, kind in
             [('a', 'LEFT', 'carpet_tile'), ('b', 'RIGHT', 'lvt'), ('t', 'TRANS', 'transition'), ('tile', 'TILE', 'ceramic')]]
    poly = lambda x0, x1, y1: [[x0/1224,100/1584],[x1/1224,100/1584],[x1/1224,y1/1584],[x0/1224,y1/1584]]
    shapes = [dict(id=sid, condition_id=cid, sheet_id='A101.pdf', measure_role='floor_area',
        verts_norm=poly(x0,x1,500), computed={'area_sf':100}) for sid,cid,x0,x1 in [('left','a',100,500),('right','b',500,900)]]
    shapes += [dict(id='transition',gid='retained',condition_id='t',sheet_id='A101.pdf',measure_role='linear',
        verts_norm=[[500/1224,100/1584],[500/1224,500/1584]],computed={'area_sf':0,'perimeter_lf':999},
        origin={'method':'derive_transitions_v1','reviewed':True,'derived':{'link_version':1,
          'key':json.dumps(['t',['left','right'],0],separators=(',',':')),'source_shape_ids':['left','right'],'between':['LEFT','RIGHT'],'gap_in':0}}),
        dict(id='tile-wall',condition_id='tile',sheet_id='A101.pdf',measure_role='surface_area',height_ft=8,
          verts_norm=[[100/1224,700/1584],[900/1224,700/1584]],computed={'area_sf':999,'perimeter_lf':999},
          wall={'openings':[{'id':'door','kind':'door','u_ft':2,'width_ft':3,'sill_ft':0,'head_ft':7}]})]
    return {'sheets':[{'sheet_id':'A101.pdf','units_per_px':.025,'scale_origin':{'confirmed':True}}], 'conditions':conds,'shapes':shapes}


def test_publish_refreshes_link_and_wall_in_one_revision(client):
    c, _ = client
    ann = fixture()
    assert put_ann(c,ann).status_code == 200
    before = c.get('/api/projects/p1/canvas/annotations').json()
    response = c.post('/api/projects/p1/canvas/commit')
    assert response.status_code == 200, response.text
    after = c.get('/api/projects/p1/canvas/annotations').json()
    assert after['rev'] == before['rev'] + 1
    by = {row['id']:row for row in after['shapes']}
    assert by['transition']['gid'] == 'retained'
    assert by['transition']['computed']['perimeter_lf'] == 10
    assert by['tile-wall']['computed']['area_sf'] == 139
    assert by['tile-wall']['computed']['deduction_sf'] == 21
    scopes = {row.finish_tag:row for row in pipeline.load_model('p1').scope_items}
    assert scopes['TRANS'].measure.perimeter_lf == 10
    assert scopes['TILE'].measure.area_sf == scopes['TILE'].measure.wall_sf == 139
    assert c.post('/api/projects/p1/canvas/commit').status_code == 200
    again = c.get('/api/projects/p1/canvas/annotations').json()
    assert again['shapes'] == after['shapes'] and again['rev'] == after['rev']


def test_boundary_edit_and_delete_refresh_same_link(client):
    c, _ = client
    ann = fixture()
    ann['shapes'][1]['verts_norm'][2][1] = ann['shapes'][1]['verts_norm'][3][1] = 340/1584
    assert put_ann(c,ann).status_code == 200
    r = c.post('/api/projects/p1/canvas/commit')
    assert r.status_code == 200, r.text
    saved = c.get('/api/projects/p1/canvas/annotations').json()
    assert next(s for s in saved['shapes'] if s['id']=='transition')['computed']['perimeter_lf'] == 6
    saved['shapes'] = [s for s in saved['shapes'] if s['id']!='right']
    assert put_ann(c,saved).status_code == 200
    r = c.post('/api/projects/p1/canvas/commit')
    assert r.status_code == 200, r.text
    assert not any(s['id']=='transition' for s in c.get('/api/projects/p1/canvas/annotations').json()['shapes'])
    scope = next(s for s in pipeline.load_model('p1').scope_items if s.finish_tag=='TRANS')
    assert not scope.measure.perimeter_lf


def test_mixed_authored_drywall_tile_and_link_refresh_once(client):
    from test_assisted_drywall import authored
    c, _ = client
    # authored() installs a fresh, owned source and its revision-bound wall.
    wall = authored(c)
    manual = fixture(create_source=False)
    project_path = store.PROJECTS_DIR / 'p1' / 'project.json'
    project = json.loads(project_path.read_text())
    project['work_packages'].append({'id':'floors','label':'Flooring','trade':'flooring','suite_id':'flooring'})
    project_path.write_text(json.dumps(project))
    for condition in manual['conditions']:
        condition['work_package_id'] = 'floors'
    mixed = {**wall, 'conditions':wall['conditions']+manual['conditions'], 'shapes':wall['shapes']+manual['shapes']}
    assert put_ann(c,mixed).status_code == 200
    before = c.get('/api/projects/p1/canvas/annotations').json()
    r = c.post('/api/projects/p1/canvas/commit')
    assert r.status_code == 200, r.text
    after = c.get('/api/projects/p1/canvas/annotations').json()
    assert after['rev'] == before['rev'] + 1
    computed = {s['id']:s['computed'] for s in after['shapes']}
    assert computed['owned-run']['area_sf'] == computed['tile-wall']['area_sf'] == 139
    assert computed['transition']['perimeter_lf'] == 10
