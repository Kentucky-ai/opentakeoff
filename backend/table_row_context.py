"""Preserve source subrows covered by a vertically merged schedule identity."""
import json
import re

_IDENTITY_HEADERS = {'MARK','KEYNAME','TAG','ID','CODE','NUMBER','ROOMNUMBER','ROOMNO','SYMBOL'}


def attach_source_subrows(result, pages, *, budget=9000):
    if not isinstance(result, dict) or not result.get('matches'):
        return result
    remaining = min(budget, max(0, 48000-len(json.dumps(result,ensure_ascii=False).encode())))
    by_sheet = {p['key']:p['page'] for p in pages}
    matches = []
    for match in result['matches']:
        row = match.get('row', {})
        original = row.get('all_cells', row.get('cells', {}))
        page = by_sheet.get(match.get('sheet'), {})
        width, height = page.get('w', 0), page.get('h', 0)
        region = match.get('region')
        if not width or not height or not isinstance(region,list) or len(region)!=4:
            matches.append(match); continue
        normalized = lambda box:[v/(width if i%2==0 else height) for i,v in enumerate(box)]
        same_box = lambda a,b: len(a)==len(b)==4 and all(abs(x-y)<.001 for x,y in zip(a,b))
        grids = [g for g in page.get('grid_reply',{}).get('tables',[])
                 if not g.get('ocr') and not g.get('raster') and same_box(normalized(g.get('bbox',[])),region)]
        if len(grids)!=1:
            matches.append(match); continue
        grid = grids[0]
        anchors = []
        identity = row.get('identity') or {}
        for header, value in original.items():
            if header!=identity.get('header') and re.sub(r'[^A-Z0-9]','',header.upper()) not in _IDENTITY_HEADERS:
                continue
            anchors.extend(c for c in grid.get('cells',[]) if c.get('rowSpan',1)>1 and c.get('colSpan',1)==1
                           and not c.get('turn') and not c.get('slant') and c.get('text','').strip()==value.get('text','').strip()
                           and same_box(normalized(c.get('bbox',[])),value.get('bbox',[])))
        if len(anchors)!=1:
            matches.append(match); continue
        anchor = anchors[0]
        source_rows = sorted({c['row'] for c in grid['cells'] if anchor['row']<c['row']<anchor['row']+anchor['rowSpan']})
        subrows = []
        for source_row in source_rows:
            cells = {}
            for cell in grid['cells']:
                if cell['row']!=source_row: continue
                box = normalized(cell['bbox'])
                headers = [h for h,v in original.items() if len(v.get('bbox',[]))==4
                           and abs(v['bbox'][0]-box[0])<.001 and abs(v['bbox'][2]-box[2])<.001]
                label = headers[0] if len(headers)==1 else 'SOURCE COLUMN '+str(cell['col'])
                cells[label] = {'text':cell.get('text',''),'bbox':box,'sheet':match['sheet'],
                                'row':source_row,'column':cell['col'],'row_span':cell.get('rowSpan',1),'column_span':cell.get('colSpan',1)}
            candidate = {'source_row':source_row,'cells':cells}
            size = len(json.dumps(candidate,ensure_ascii=False).encode())
            if size>remaining: break
            subrows.append(candidate);remaining-=size
        matches.append({**match,'row':{**row,'source_subrows':subrows,
            'source_subrows_has_more':len(subrows)<len(source_rows),
            'source_subrows_total':len(source_rows),
            'source_subrows_region':[region[0],normalized(anchor['bbox'])[1],region[2],normalized(anchor['bbox'])[3]],
            'source_subrows_notice':'These are separate original rows under this merged identity cell, not installed counts. '
                'Keep each manufacturer/model pair and source row distinct. If more rows remain, read the source_subrows_region crop; do not claim the omitted product is absent.'}})
    return {**result,'matches':matches}
