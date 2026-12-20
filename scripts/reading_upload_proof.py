#!/usr/bin/env python3
"""Exercise all reading engines through a running app's authenticated upload API.

Creates and deletes one isolated fictional project. Reads its token from the
process environment; prints numerical evidence only. Requires all modes on.
"""
import argparse
import io
import json
import os
import secrets
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'backend/tests')]


def fixtures(folder):
    from pdf_fixtures import Document
    from PIL import Image,ImageDraw,ImageFont
    from reading.launch import run_json
    from reading.settings import SETTINGS
    schedule=Document();page=schedule.new_page()
    page.insert_text((40,80),'ROOM FINISH SCHEDULE',fontsize=12)
    for x in (40,170,300,430,560):page.draw_line((x,100),(x,240),width=.5)
    for y in (100,135,170,205,240):page.draw_line((40,y),(560,y),width=.5)
    for r,row in enumerate([['ROOM','NAME','FLOOR','BASE'],['101','OFFICE','CPT-1','RB-1'],
                            ['102','LOBBY','TILE-1','RB-2'],['103','STORE','VCT-1','RB-1']]):
        for c,text in enumerate(row):page.insert_text((46+c*130,123+r*35),text,fontsize=10)
    page.insert_text((500,730),'A-601',fontsize=12);schedule.save(folder/'ruled.pdf')
    outlines=Document();outlines.text_as_paths=True;page=outlines.new_page()
    page.insert_text((60,80),'ROOM FINISH SCHEDULE',fontsize=12)
    page.insert_text((60,130),'101 OFFICE',fontsize=12);outlines.save(folder/'outlines.pdf')
    masked=Document();page=masked.new_page(300,200)
    page.insert_text((40,50),'OLD',fontsize=12)
    page.draw_rect((30,30,90,60),color=None,fill=(1,1,1))
    page.insert_text((40,50),'NEW',fontsize=12);masked.save(folder/'masked.pdf')
    image=Image.new('RGB',(1200,800),'white');draw=ImageDraw.Draw(image)
    font_path = Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')
    if sys.platform == 'darwin' and not font_path.is_file():
        font_path = Path('/System/Library/Fonts/Supplemental/Arial.ttf')
    font=ImageFont.truetype(str(font_path),44)
    draw.text((80,100),'ROOM FINISH SCHEDULE',font=font,fill='black')
    draw.text((80,240),'101 OFFICE CPT-1',font=font,fill='black')
    pixels=io.BytesIO();image.save(pixels,format='PNG')
    scan=Document();page=scan.new_page(600,400)
    page.insert_image((0,0,600,400),stream=pixels.getvalue());scan.save(folder/'scan.pdf')
    geometry=Document();page=geometry.new_page(200,240)
    # A six-pixel opening in a drawn room, repeated line dashes and a legend.
    for a,b in [((20,20),(120,20)),((120,20),(120,120)),((120,120),(71.5,120)),
                ((68.5,120),(20,120)),((20,120),(20,20))]:
        page.draw_line(a,b,width=.5)
    for x in (130,145,160,175):page.draw_line((x,30),(x+10,30),width=.5)
    page.insert_text((20,141),'SYMBOL LEGEND',fontsize=7)
    for y,caption in zip((150,167,184,201,218),('LIGHT FIXTURE','FLOOR DRAIN','EXIT SIGN','RECEPTACLE','SWITCH')):
        page.draw_rect((20,y,30,y+10),width=.5)
        page.draw_line((20,y),(30,y+10),width=.5)
        page.draw_line((30,y),(20,y+10),width=.5)
        page.insert_text((40,y+7),caption,fontsize=5)
    geometry.save(folder/'geometry.pdf')
    equipment=Document();page=equipment.new_page(300,240)
    page.insert_text((20,20),'EQUIPMENT SCHEDULE',fontsize=10)
    for x in (20,75,120,190,280):page.draw_line((x,35),(x,175),width=.5)
    for y in (35,70,105,140,175):page.draw_line((20,y),(280,y),width=.5)
    for r,row in enumerate([['MARK','QTY','TYPE','DESCRIPTION'],['EF-1','2','FAN','SUPPLY'],
                            ['EF-2','1','FAN','RETURN'],['EF-3','0','FAN','EXHAUST']]):
        for c,text in enumerate(row):page.insert_text(((27,82,127,197)[c],58+r*35),text,fontsize=9)
    page.insert_text((230,225),'M-601',fontsize=10);equipment.save(folder/'equipment-schedule.pdf')
    equipment_plan=Document();page=equipment_plan.new_page(200,240)
    page.insert_text((20,20),'EQUIPMENT PLAN',fontsize=10)
    for x in (30,140):
        page.draw_rect((x,45,x+20,58),width=.5)
        page.draw_line((x,45),(x+20,58),width=.5)
        page.draw_line((x+20,45),(x,58),width=.5)
        page.insert_text((x+3,55),'EF-1',fontsize=7)
    page.insert_text((90,180),'EF-2',fontsize=7)
    page.insert_text((150,225),'M-101',fontsize=10);equipment_plan.save(folder/'equipment-plan.pdf')
    run_json('dwg-fixture','',('--fixture',str(folder/'native.dwg')),executable=SETTINGS.dwg2dxf,timeout_kind='cad')
    return [folder/name for name in ('ruled.pdf','scan.pdf','outlines.pdf','masked.pdf','native.dwg','geometry.pdf',
                                    'equipment-schedule.pdf','equipment-plan.pdf')]


def run_proof(base,request,paths,timeout=180):
    health=request('GET','/api/reading/health')
    assert all(mode=='on' for mode in health['modes'].values()),'all reading modes must be on'
    assert all(engine['installed'] for engine in health['engines'].values()),'reader missing'
    assert health['ocr_models']['status']=='ready',health['ocr_models']
    assert health['dwg2dxf'].get('engine'),'DWG converter probe failed'
    project=request('POST','/api/projects',json_body={'name':'Fictional reading upload proof'})
    pid=project['id'];prefix='/api/projects/'+urllib.parse.quote(pid,safe='')
    started=time.monotonic()
    try:
        boundary='otp-'+secrets.token_hex(16);chunks=[]
        for path in paths:
            chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{path.name}"\r\n'
                           'Content-Type: application/octet-stream\r\n\r\n').encode()+path.read_bytes()+b'\r\n')
        uploaded=request('POST',prefix+'/upload',body=b''.join(chunks)+f'--{boundary}--\r\n'.encode(),
                         content_type='multipart/form-data; boundary='+boundary)
        assert uploaded['added']==8,{'added':uploaded['added'],'skipped':uploaded.get('skipped')}
        deadline=time.monotonic()+timeout
        while True:
            index=request('GET',prefix+'/plan-index')
            if index['state']=='ready':break
            assert index['state']!='error','index failed'
            if time.monotonic()>deadline:raise TimeoutError('upload index proof timed out')
            time.sleep(.25)
        assert index['pages_indexed']==8,index['pages_indexed']
        assert not index.get('unread_pages'),index.get('unread_pages')
        sheets={item['file']:item for item in index['sheets']}
        assert all(item['reading']['engines'] for item in sheets.values())
        for item in sheets.values():
            assert all(engine.get('version') for engine in item['reading']['engines'])
            assert next(engine for engine in item['reading']['engines'] if engine['engine']=='visible')['status']=='read'
        graph=request('GET',prefix+'/sheet-graph?part=tables')
        table=next(item for item in graph['items'] if item['sheet']=='ruled.pdf' and item.get('provenance')=='vectorgrid')
        assert any(cell['text']=='CPT-1' for row in table['rows'] for cell in row['cells'].values())
        cited=request('GET',prefix+'/reading/query-table?row_key=101&column=FLOOR')
        assert cited['matches'][0]['row']['cells']['FLOOR']['bbox']
        for name,source in [('scan.pdf','ocr'),('outlines.pdf','ink')]:
            words=request('GET',prefix+'/canvas/sheet-lines?'+urllib.parse.urlencode({'sheet':name,'ocr':'auto'}))['words']
            assert 'OFFICE' in {word['text'] for word in words if word['source']==source},source+' did not run'
        masked=request('GET',prefix+'/canvas/sheet-lines?sheet=masked.pdf&ocr=off')
        assert 'OLD' not in ' '.join(line['text'] for line in masked['lines'])
        removal=next(engine for engine in sheets['masked.pdf']['reading']['engines'] if engine['engine']=='visible')
        assert removal['removed_items']>=1
        dwg=next(item for item in uploaded['source_files'] if item.get('converted_from')=='dwg')
        converted_engine=next(engine for engine in sheets[dwg['name']]['reading']['engines'] if engine['engine']=='dwg')
        assert converted_engine['status']=='read' and converted_engine['version']=='otp-dwg2dxf/1 ACadSharp/3.8.0'
        converted=request('GET',prefix+'/canvas/sheet-lines?'+urllib.parse.urlencode({'sheet':dwg['name'],'ocr':'off'}))
        assert 'ROOM 101' in ' '.join(line['text'] for line in converted['lines'])
        annotations=request('GET',prefix+'/canvas/annotations')
        room=request('POST',prefix+'/canvas/agent-trace-room',json_body={
            'sheet_id':'geometry.pdf','seed_norm':[.35,70/240]})
        assert room['status']=='ok' and room.get('reading_engine') and room.get('proposal'),room
        line=request('POST',prefix+'/canvas/trace-line',json_body={
            'sheet_id':'geometry.pdf','point':[135/200,30/240],'exemplar':True})
        assert line.get('reading_proposal',{}).get('proposal'),line
        assert abs(line['length_px']-20)<.01 and abs(line['reading_proposal']['length_px']-110)<.01,line
        symbols=request('POST',prefix+'/canvas/symbol-sweep',json_body={
            'sheet_id':'geometry.pdf','seed':{'rect':[19/200,149/240,31/200,161/240]}})
        assert symbols['legend']['status']=='ok' and len(symbols['legend']['glyphs'])==5,symbols
        assert symbols['legend']['counted'] is False
        matches=request('GET',prefix+'/reading/schedule-plan-match?table=EQUIPMENT')
        rows={row['tag']:row for row in matches['rows']}
        assert rows['EF-1']['scheduled_count']==2 and rows['EF-1']['found_count']==2,matches
        assert rows['EF-1']['observed_instances']==2,matches
        assert rows['EF-2']['found_count']==0 and rows['EF-2']['text_only'],matches
        assert matches['coverage']['absence_claimed'] is False
        assert request('GET',prefix+'/canvas/annotations')==annotations,'read-only proposals changed accepted state'
        return {'passed':True,'uploaded_files':8,'indexed_pages':8,'vectorgrid_cells':sum(len(row['cells']) for row in table['rows']),
                'rooms_candidate':room['reading_engine'],'primary_line_px':line['length_px'],
                'candidate_line_px':line['reading_proposal']['length_px'],'legend_rows':len(symbols['legend']['glyphs']),
                'schedule_plan_grounded_count':rows['EF-1']['found_count'],'text_only_label_counted':False,
                'accepted_state_unchanged':True,
                'seconds':round(time.monotonic()-started,3),'modes':health['modes'],'fixture_kind':'fictional_generated'}
    finally:
        request('DELETE',prefix)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',default='http://127.0.0.1:8000');parser.add_argument('--json',type=Path)
    args=parser.parse_args();token=os.environ.get('SPLINE_AGENT_TOKEN')
    if not token:parser.error('SPLINE_AGENT_TOKEN must identify the isolated test operator')
    def request(method,path,*,json_body=None,body=None,content_type='application/json'):
        payload=json.dumps(json_body).encode() if json_body is not None else body
        req=urllib.request.Request(args.base.rstrip('/')+path,data=payload,method=method,
            headers={'X-Spline-Agent-Token':token,'Content-Type':content_type})
        with urllib.request.urlopen(req,timeout=130) as response:return json.load(response)
    with tempfile.TemporaryDirectory(prefix='otp-upload-proof-') as work:
        result=run_proof(args.base,request,fixtures(Path(work)))
    if args.json:args.json.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))


if __name__=='__main__':main()
