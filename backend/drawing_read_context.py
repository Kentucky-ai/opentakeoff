"""Bounded, cited sheet-note context for local drawing reads; no applicability inference."""
from copy import deepcopy
import json
import math
import re

_HEADER = re.compile(r'\b(?:(?:KEY)?NOTES?|REMARKS|LEGEND|SCHEDULE|SYMBOLS|MANUFACTURERS?)\s*:?$|^ALTERNATE\s+[A-Z0-9 /-]+\s*:?$', re.I)
# Source-observed qualifier headings: USDA A-001 prints both of these
# forms above separate columns ("GENERAL NOTES: ARCHITECTURAL" / "... - CONTINUED").
_NOTE_HEADER = re.compile(r'\b(?:(?:KEY[\s-]*)?NOTES?|REMARKS)(?:\s*[:–-]\s*(?:ARCHITECTURAL|STRUCTURAL|MECHANICAL|PLUMBING|ELECTRICAL|HVAC|FLOORING|FINISH|PAINT|CEILING|DEMOLITION|CONSTRUCTION|CONTINUED|CONT\.?)(?:\s+NOTES?)?|\s+FOR\s+[^:]{1,70})?\s*:?$', re.I)
# Native PDFs may place a numbered marker in its own text object, or use
# unpunctuated keyed numbers ("05 INSTALL ..."). Both begin a paragraph, not
# a heading merely because its last word happens to be "MANUFACTURER".
_MARKER = re.compile(r'^\s*(?:\d{1,3}(?:[.)](?:\s|$)|\s+|$)|[A-Z][.)](?:\s|$)|[*†‡]+(?:\s|$))')
_STRONG_MARKER = re.compile(r'^\s*(?:(?:\d{1,3}|[A-Z])[.)]|[*†‡]+)(?:\s|$)')
_DETACHED_MARKER = re.compile(r'^\s*(?:(?:\d{1,3}|[A-Z])[.)]|[*†‡]+)\s*$')
_INDEX_HEADER = re.compile(r'^(?:(?:DRAWING|SHEET)\s+(?:INDEX|LIST)|(?:INDEX|LIST)\s+OF\s+(?:DRAWINGS|SHEETS))\s*:?$',re.I)
_BLOCK_HEADER = re.compile(r'^(?:DESIGN\s+CRITERIA|(?:DRAWING|SHEET)\s+(?:INDEX|LIST)|(?:INDEX|LIST)\s+OF\s+(?:DRAWINGS|SHEETS)|(?:SITE|VICINITY)\s+(?:PLAN|MAP))\s*:?$',re.I)


def _box(line):
    box = line.get('bbox')
    return (isinstance(box, list) and len(box) == 4
            and all(type(n) in (int, float) and math.isfinite(n) and 0 <= n <= 1 for n in box)
            and box[0] < box[2] and box[1] < box[3])


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _contains(region,box):
    return all(region[i]-.002 <= box[i] if i<2 else box[i] <= region[i]+.002 for i in range(4))


def _numbered_columns(lines):
    """Separate native lines joined across numbered note columns using word boxes."""
    result=[]
    for line in lines:
        words=line.get('words') or []
        if not words or any(not isinstance(w,dict) or not _box(w) or not isinstance(w.get('text'),str) for w in words):
            result.append(line);continue
        cuts=[i for i,w in enumerate(words) if i and re.fullmatch(r'\d{1,3}[.)]',w['text'])
              and words[i-1]['text'].endswith(('.', ';')) and w['bbox'][0]-line['bbox'][0]>.05]
        if not cuts:result.append(line);continue
        for start,end in zip([0,*cuts],[*cuts,len(words)]):
            selected=words[start:end]
            result.append({**line,'text':' '.join(w['text'] for w in selected),
                           'bbox':_union([w['bbox'] for w in selected]),'words':selected})
    return result


def _attach_note_markers(lines, page_pt):
    """Join detached labels only to nearby text on the same visual baseline.

    PDF text-object order and small baseline differences are not reading order.
    This temporary view retains the original strings, boxes and source words;
    it never changes stored observations or their evidence IDs.
    """
    aspect = page_pt[1] / page_pt[0] if (isinstance(page_pt,(list,tuple)) and len(page_pt)==2
        and all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in page_pt)) else 1.
    joined={};consumed=set()
    for i,marker in enumerate(lines):
        if not _DETACHED_MARKER.fullmatch(marker['text']):continue
        box=marker['bbox'];height=box[3]-box[1]
        max_gap=max(.004,min(.025,4*height*aspect))
        candidates=[]
        for j,line in enumerate(lines):
            if i==j or j in consumed or _DETACHED_MARKER.fullmatch(line['text']):continue
            other=line['bbox'];gap=other[0]-box[2]
            overlap=min(box[3],other[3])-max(box[1],other[1])
            if 0<=gap<=max_gap and overlap>=.5*min(height,other[3]-other[1]):
                candidates.append((gap,abs((box[1]+box[3])-(other[1]+other[3])),j))
        if not candidates:continue
        _,_,j=min(candidates);line=lines[j];consumed.add(j)
        joined[i]={**line,'text':marker['text'].strip()+'\n'+line['text'],
                   'bbox':_union([box,line['bbox']]),
                   'sources':list(dict.fromkeys([*(marker.get('sources') or []),*(line.get('sources') or [])]))}
        joined[i].pop('evidence_id',None)  # Composite text is not that single observation.
        words=[*(marker.get('words') or []),*(line.get('words') or [])]
        if words:joined[i]['words']=words
    return [joined.get(i,line) for i,line in enumerate(lines) if i not in consumed]


def lettered_table_footers(source, region, data_bottom):
    """Consecutive A./B. paragraphs below final data rows, inside one table.

    Some released schedules print no NOTES heading. Their border and final
    row provide the scope; a neighboring table's letter list provides none.
    Require at least A and B, so an isolated letter/data label is not a list.
    """
    if not _box({'bbox':region}) or not isinstance(data_bottom,(int,float)):
        return []
    lines=[]
    for line in source.get('lines',[]):
        words=[w for w in line.get('words',[]) if _box(w) and _contains(region,w['bbox'])
               and w['bbox'][1]>=data_bottom-.001]
        if words:
            lines.append({**line,'text':' '.join(w['text'] for w in words),
                'bbox':_union([w['bbox'] for w in words]),'words':words,
                'sources':list(dict.fromkeys(w.get('source','text') for w in words))})
        elif not line.get('words') and _box(line) and _contains(region,line['bbox']) and line['bbox'][1]>=data_bottom-.001:
            lines.append(line)
    lines=_attach_note_markers(lines,source.get('page_pt'))
    marker=re.compile(r'^\s*([A-Z])[.)]\s+\S')
    starts=[(line,marker.match(line['text'])) for line in lines if marker.match(line['text'])]
    starts.sort(key=lambda item:(item[0]['bbox'][1],item[0]['bbox'][0]))
    if len(starts)<2 or [m[1] for _,m in starts]!=[chr(65+i) for i in range(len(starts))]:return []
    first=starts[0][0]['bbox']
    if first[1]>data_bottom+.04 or any(abs(line['bbox'][0]-first[0])>.015 for line,_ in starts):return []
    out=[]
    for i,(line,match) in enumerate(starts):
        stop=starts[i+1][0]['bbox'][1] if i+1<len(starts) else region[3]
        group=sorted((v for v in lines if line['bbox'][1]-.001<=v['bbox'][1]<stop-.001
            and first[0]-.002<=v['bbox'][0]<=first[0]+.06),key=lambda v:(v['bbox'][1],v['bbox'][0]))
        if not group:continue
        words=[w for v in group for w in v.get('words',[])]
        confidence=[w['confidence'] for w in words if type(w.get('confidence')) in (int,float)]
        out.append({'note_key':match[1],'text':'\n'.join(v['text'] for v in group),
            'bbox':_union([v['bbox'] for v in group]),
            'sources':list(dict.fromkeys(label for v in group for label in v.get('sources',[]))),
            **({'confidence_min':min(confidence)} if confidence else {})})
    return out


def note_context(source, *, regions=(), preferred_regions=(), header_regions=(), budget=7000):
    """Keep original note paragraphs/qualifiers, separate from the requested crop.

    Source table borders bound centered headings and multi-column notes. Other
    note blocks use local heading/column discovery. Neither proves applicability
    or that every relevant note was found. Original sheet lines remain available.
    """
    if not isinstance(source, dict):
        return None
    lines = [line for line in source.get('lines', [])
             if isinstance(line, dict) and isinstance(line.get('text'), str) and _box(line)]
    lines = _attach_note_markers(_numbered_columns(lines), source.get('page_pt'))
    headings = [line for line in lines if (_HEADER.search(line['text'].strip()) or _NOTE_HEADER.search(line['text'].strip()) or _BLOCK_HEADER.fullmatch(line['text'].strip()))
                and not _MARKER.match(line['text'])
                and not re.match(r'\s*(?:SEE\b|REFER\b|ALL\b)', line['text'], re.I)
                # Wrapped prose such as "... NOTED. PROVIDE MANUFACTURER"
                # is not a heading and must not cut off its own paragraph.
                and not re.search(r'[.!?;]\s', line['text'])
                and (len(line['text'].split()) >= 2 or re.fullmatch(r'(?:NOTES?|KEYNOTES|REMARKS)\s*:?', line['text'].strip(), re.I))]
    header_regions = [r for r in header_regions if _box({'bbox':r})]
    def index_description(line):
        # A sheet index lists titles ending in NOTES/SCHEDULE. These are
        # descriptions of other drawings, not paragraph sections on this sheet.
        box=line['bbox']
        for title in headings:
            tb=title['bbox']
            if not _INDEX_HEADER.fullmatch(title['text'].strip()) or tb[3]>box[1] or abs(tb[0]-box[0])>.04:continue
            boundaries=[h for h in headings if h is not title and tb[3]<=h['bbox'][1]<=box[1]
                and abs(h['bbox'][0]-tb[0])<=.04
                and (h['bbox'][3]-h['bbox'][1])>=.85*(tb[3]-tb[1])
                and not re.match(r'^\s*[A-Z]{1,4}[ -]?\d',h['text'])]
            if not boundaries:return True
        return False
    notes = [h for h in headings if _NOTE_HEADER.search(h['text'].strip())
             and not index_description(h)
             and not any(_contains(region,h['bbox']) for region in header_regions)]
    regions = [r for r in regions if _box({'bbox':r})]
    preferred_regions = [r for r in preferred_regions if _box({'bbox':r})]
    def containing(heading):
        found=[r for r in regions if _contains(r,heading['bbox'])]
        return min(found,key=lambda r:(r[2]-r[0])*(r[3]-r[1])) if found else None
    def preferred(heading):
        region=containing(heading)
        return any(region and len(p)==4 and all(abs(a-b)<.003 for a,b in zip(region,p)) for p in preferred_regions)
    notes.sort(key=lambda h:(not preferred(h),h['bbox'][1],h['bbox'][0]))
    records,section_headings,seen = [],[],set()
    def section_index(heading,region):
        item={'text':heading['text'],'bbox':deepcopy(heading['bbox'])}
        if region:item['source_table_region']=deepcopy(region)
        if item not in section_headings:section_headings.append(item)
        return section_headings.index(item)
    for heading in notes:
        box=heading['bbox'];region=containing(heading)
        # A centered heading is not the left edge of its note column. Infer
        # that edge only from a nearby numbered paragraph crossing the heading,
        # or beginning alongside it. Unnumbered blocks keep the legacy scope.
        anchors=[line for line in lines if _STRONG_MARKER.match(line['text'])
                 and box[3]-.001<=line['bbox'][1]<=box[3]+.04
                 and (min(box[2],line['bbox'][2])>max(box[0],line['bbox'][0])
                      or abs(line['bbox'][0]-box[0])<=.02)]
        anchor=min(anchors,key=lambda l:(l['bbox'][1],abs(l['bbox'][0]-box[0]))) if anchors and not region else None
        if anchor and any(box[3]-.001<=line['bbox'][1]<anchor['bbox'][1]-.001
                          and (min(box[2],line['bbox'][2])>max(box[0],line['bbox'][0])
                               or abs(line['bbox'][0]-box[0])<=.02) for line in lines):
            # A later numbered substep cannot replace an earlier unnumbered
            # instruction's left edge or remove it from the note block.
            anchor=None
        left=anchor['bbox'][0] if anchor else box[0]
        span_right=max(box[2],anchor['bbox'][2]) if anchor else box[2]
        stop=min((h['bbox'][1] for h in headings if h is not heading
                  and (left-.02<=(h['bbox'][0]+h['bbox'][2])/2<=span_right+.02 if anchor
                       else abs(h['bbox'][0]-box[0])<=.025) and h['bbox'][1]>box[3]),
                 default=region[3] if region else 1.)
        if region:
            # A notes block above the table's data headers ends at that band.
            stop=min(stop,region[3],*(r[1] for r in header_regions
                if _contains(region,r) and r[1]>=box[3]-.001))
        # A heading elsewhere on the sheet (above or far below this block)
        # cannot form its right column boundary.
        right=min((h['bbox'][0] for h in headings if h['bbox'][0]>span_right+.025
                   and abs(h['bbox'][1]-box[1])<=max(.025,2*(box[3]-box[1]))),default=1.)
        # Header-row symbols (the A-102 keyed-note '#' legend, for example)
        # are not body notes. Start below the heading, not at its top edge.
        body=[line for line in lines if line is not heading and box[3]-.001<=line['bbox'][1]<stop
              and (region[0]-.002<=line['bbox'][0] and line['bbox'][2]<=region[2]+.002 if region
                   else left-(.002 if anchor else .02)<=line['bbox'][0]<=left+.04
                   and line['bbox'][2]<=right+.002)]
        # Keep source columns separate before joining wrapped note lines.
        columns=[]
        for line in sorted(body,key=lambda l:l['bbox'][0]):
            if not columns or line['bbox'][0]-columns[-1][0]['bbox'][0]>.06:columns.append([])
            columns[-1].append(line)
        for column in columns:
            column.sort(key=lambda l:(l['bbox'][1],l['bbox'][0]))
            left=column[0]['bbox'][0]
            local=[h for h in headings if h is not heading and abs(h['bbox'][0]-left)<.025
                   and box[1]-.015<=h['bbox'][1]<=column[0]['bbox'][1]+.01]
            parent=max(local,key=lambda h:h['bbox'][1]) if local else heading
            index=section_index(parent,region)
            groups=[];previous_bottom=parent['bbox'][3]
            for line in column:
                if line in headings:continue
                if line['bbox'][1]-previous_bottom>.04:break
                previous_bottom=max(previous_bottom,line['bbox'][3])
                key=(line['text'],tuple(line['bbox']))
                if key in seen:continue
                seen.add(key)
                if not groups or _MARKER.match(line['text']):groups.append([])
                groups[-1].append(line)
            for group in groups:
                record={'heading_index':index,'text':'\n'.join(line['text'] for line in group),
                        'bbox':_union([line['bbox'] for line in group]),
                        'sources':list(dict.fromkeys(label for line in group for label in line.get('sources',[])))}
                confidence=[w['confidence'] for line in group for w in line.get('words',[])
                            if isinstance(w,dict) and type(w.get('confidence')) in (int,float)]
                if confidence:record['confidence_min']=min(confidence)
                records.append(record)
    if not records:return None
    for index,heading in enumerate(section_headings):
        heading.update(notes_total=sum(record['heading_index']==index for record in records),notes_shown=0,notes_omitted=0)
    coverage=source.get('coverage') or {}
    result={'scope':'supplemental_full_sheet_notes','sheet':source.get('sheet'),
            'headings':section_headings,'notes':[],'notes_total':len(records),'notes_omitted':len(records),
            'sheet_read_complete':False,'absence_claimed':False,
            'source_coverage_complete':coverage.get('complete') is True,
            'source_failed_regions':len(coverage.get('failed') or []),
            'source_not_searched_regions':len(coverage.get('not_searched') or []),
            'notice':'Separate source context outside the local crop/query. Preserve conditions and exceptions. '
                     'Heading/column discovery does not establish applicability or complete sheet coverage. '
                     'For omitted notes read the recovery_region without q; other source notes may also require review.'}
    for record in records:
        candidate={**result,'notes':[*result['notes'],record]}
        if len(json.dumps(candidate,ensure_ascii=False,separators=(',',':')).encode())>max(0,budget-180):break
        result['notes'].append(record)
    omitted=records[len(result['notes']):];result['notes_omitted']=len(omitted)
    for index,heading in enumerate(result['headings']):
        heading['notes_shown']=sum(record['heading_index']==index for record in result['notes'])
        heading['notes_omitted']=heading['notes_total']-heading['notes_shown']
    if omitted:result['recovery_region']=_union([record['bbox'] for record in omitted])
    return result
