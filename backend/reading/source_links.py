"""Source-bound relationships over Premium's FINAL tables and indexed words.

No second PDF reader, model call, quantity, pricing or applicability inference.
Every candidate, including an unresolved or ambiguous reference, remains inspectable.
"""
from collections import defaultdict, deque
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import re

VERSION = 1
_TAG = re.compile(r'(?<![A-Z0-9])(?:[A-Z][A-Z0-9]{0,15}(?:[-./][A-Z0-9]+)+|[A-Z]{1,8}\d{1,5}[A-Z]?)(?![A-Z0-9])')
_MARKER = re.compile(r'^\s*(?:\(?([0-9]{1,3}|[A-Z])[.)]\s*|([0-9]{1,3})\s+|([*†‡]+)\s*)')
_REF = re.compile(r'\b(?:KEY(?:ED)?\s*)?NOTES?\b\s*[:#]?\s*((?:\d{1,3}|[A-Z])(?:\s*(?:,|;|&|AND|THRU|THROUGH|[-–])\s*(?:\d{1,3}|[A-Z]))*)\b', re.I)
_NOTE_COLUMN = re.compile(r'^\s*(?:GENERAL\s+)?(?:NOTES?|REMARKS?|COMMENTS?|KEYNOTES?)(?:\s*[/&]\s*(?:NOTES?|REMARKS?|COMMENTS?|KEYNOTES?))?(?:\s*\([^)]*\))?\s*:?\s*$', re.I)
_SHEET_NUMBER = r'[A-Z]{1,4}[ -]?\d{1,4}(?:\.\d+)*'
# A printed specification citation: "REFERENCE SPEC SECTION 223100", "(SPECIFICATION SECTION 23 21 23)",
# "SECTIONS 09 30 00 AND 09 65 13", "SPEC 09300". The keyword is required: a bare spaced number on a drawing is a
# keynote or tag grid ("03 01 04 10 13", SET04-03 sheets 8/11/12), never a section.
_SPEC_KEYWORD = re.compile(r'\b(?:SPEC(?:IFICATION)?S?\.?(?:\s+SECT(?:ION)?S?\.?)?|SECT(?:ION)?S?\.?|CSI)\s*'
                           r'(?:NO\.?\s*|#\s*)?(?=\d)', re.I)
_SPEC_NUMBER = re.compile(r'\d{2}[ -]?\d{2}[ -]?\d{2}(?:\.\d{2})?(?![\d.]*\d)|\d{5}(?![\d.]*\d)')
_SPEC_JOIN = re.compile(r'\s*(?:,|;|&|/|\bAND\b|\bOR\b)\s*', re.I)
# Model-code and standard sections are not specification sections: "SECTION 1026.4 OF THE IBC", "SECTION 310 OF
# THE NATIONAL ELECTRICAL CODE", "SECTION 4 OF ACI 301-20" (SET04-03 sheets 3/7/41). Their numbers are rarely
# five or six digits; a code named beside the number rules it out regardless.
_CODES = (r'IBC|IEBC|IRC|IFC|IMC|IPC|IECC|NEC|NFPA|ACI|ASHRAE|ASME|ANSI|ADA|ICC|UL|SMACNA|OSHA|NATIONAL|INTERNATIONAL|'
          r'UNIFORM|CODE|STANDARD')
_CODE_AFTER = re.compile(r'\s*(?:OF|IN)\s+(?:THE\s+)?(?:\d{4}\s+)?(?:' + _CODES + r')\b', re.I)
_CODE_BEFORE = re.compile(r'\b(?:' + _CODES + r')(?:\s*\d{1,4}(?:-\d{2})?)?\s*,?\s*$', re.I)
_DIVISION = re.compile(r'\bDIV(?:ISION|\.)?S?\s+(\d{1,2}(?!\d)(?:\s*(?:,|&|/|\bAND\b)\s*\d{1,2}(?!\d))*)(?![.]?\d)', re.I)
# MasterFormat 2004+ divisions. A five-digit number is the 1995 edition, whose divisions are 01-16.
_DIVISIONS = {*range(0, 15), 21, 22, 23, 25, 26, 27, 28, 31, 32, 33, 34, 35, *range(40, 47), 48}
_NOTE_LIST_TITLE = re.compile(r'\bKEY(?:ED)?[\s-]*NOTES?\b|\b(?:GENERAL|SHEET|PLAN|CONSTRUCTION|DEMOLITION)\s+NOTES?\b', re.I)
# Divisions that exist only in the 1995 edition, with their 2004 successors: 15 Mechanical, 16 Electrical.
_LEGACY_DIVISIONS = {15: ['21', '22', '23'], 16: ['26', '27', '28']}
_SPEC_COLUMN = re.compile(r'\bSPEC(?:IFICATION)?S?\b|\bCSI\b', re.I)


def spec_number(value):
    """Canonical printed section number: "22 14 29", "09 65 13.13", or the 1995 five-digit "09300"."""
    compact = re.sub(r'[^0-9.]', '', str(value or ''))
    digits, _, level = compact.partition('.')
    if len(digits) == 5 and 1 <= int(digits[:2]) <= 16 and not level:
        return digits
    if len(digits) == 6 and int(digits[:2]) in _DIVISIONS and (not level or len(level) == 2):
        return ' '.join((digits[:2], digits[2:4], digits[4:])) + ('.' + level if level else '')
    return None


def spec_citations(text, *, column=''):
    """Printed specification-section citations, in order. A keyword (SECTION, SPEC, SPECIFICATION, CSI) must print the
    number, unless the text is a whole cell in a column headed SPEC/SPECIFICATION/CSI. Lists keep every number."""
    text = str(text or '')
    found = []
    for keyword in _SPEC_KEYWORD.finditer(text):
        if _CODE_BEFORE.search(text[:keyword.start()]):
            continue
        position = keyword.end()
        while (number := _SPEC_NUMBER.match(text, position)):
            if _CODE_AFTER.match(text, number.end()):
                break
            if (canonical := spec_number(number.group())):
                found.append({'number': canonical, 'printed': text[keyword.start():number.end()].strip(),
                              'start': keyword.start(), 'end': number.end()})
            joined = _SPEC_JOIN.match(text, number.end())
            if not joined or not _SPEC_NUMBER.match(text, joined.end()):
                break
            position = joined.end()
    if column and _SPEC_COLUMN.search(column) and not found:
        for part in _SPEC_JOIN.split(text.strip()):
            if _SPEC_NUMBER.fullmatch(part.strip()) and (canonical := spec_number(part)):
                found.append({'number': canonical, 'printed': part.strip(), 'start': 0, 'end': len(text),
                              'reference_location': 'spec_column'})
    unique = {}
    for item in found:
        unique.setdefault(item['number'], item)
    return list(unique.values())


def division_citations(text):
    """Printed MasterFormat division references ("FURNISHED BY DIVISION 8", "DIVISION 26, 27 AND 28")."""
    text = str(text or '')
    found = {}
    for match in _DIVISION.finditer(text):
        if _CODE_AFTER.match(text, match.end()):
            continue
        for part in re.findall(r'\d{1,2}', match.group(1)):
            if int(part) in _DIVISIONS:
                found.setdefault('%02d' % int(part), {'division': '%02d' % int(part), 'printed': match.group().strip()})
            elif int(part) in _LEGACY_DIVISIONS:
                # 1995 MasterFormat (T2147-01 sheet 74: "ACCESS DOOR AS SPECIFIED IN DIVISION 15").
                found.setdefault(part, {'division': part, 'printed': match.group().strip(), 'edition': '1995',
                                        'equivalent_divisions': _LEGACY_DIVISIONS[int(part)]})
    return list(found.values())


def canonical(text):
    return re.sub(r'[^A-Z0-9]', '', str(text or '').upper())


def _box(value):
    import math
    return (isinstance(value, (list, tuple)) and len(value) == 4
            and all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in value)
            and value[0] < value[2] and value[1] < value[3])


def _union(boxes):
    boxes = [b for b in boxes if _box(b)]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None


def _inside(box, region):
    return _box(box) and _box(region) and all(region[i] - .001 <= box[i] if i < 2
                                            else box[i] <= region[i] + .001 for i in range(4))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def note_key(text):
    match = _MARKER.match(str(text or ''))
    value = next((g for g in match.groups() if g), '') if match else ''
    return str(int(value)) if value.isdigit() else value.upper()


def note_references(text, *, note_column=False):
    """Explicit citations only; a voltage, size or quantity is never a note ID."""
    text = str(text or '').upper().strip()
    values = [m.group(1) for m in _REF.finditer(text)
              if not re.match(r'''['"′″°%]|[./]\d''', text[m.end():])]
    if note_column and re.fullmatch(r'[\dA-Z\s,;&()\[\].*†‡–-]+', text):
        values.append(text)
    keys = []
    for value in values:
        for part in re.split(r'\s*(?:,|;|&|\bAND\b)\s*', value):
            part = part.strip(' ()[].')
            span = re.fullmatch(r'(\d{1,3})\s*(?:-|–|THRU|THROUGH)\s*(\d{1,3})', part)
            if span and 0 <= int(span[2]) - int(span[1]) <= 998:
                keys.extend(str(i) for i in range(int(span[1]), int(span[2]) + 1))
            elif (letters := re.fullmatch(r'([A-Z])\s*(?:-|–|THRU|THROUGH)\s*([A-Z])', part)) and letters[1] <= letters[2]:
                keys.extend(chr(i) for i in range(ord(letters[1]), ord(letters[2]) + 1))
            elif re.fullmatch(r'\d{1,3}|[A-Z]|[*†‡]+', part):
                keys.append(str(int(part)) if part.isdigit() else part)
    # A finish code's asterisk is a reference, even outside a NOTES column.
    keys.extend(re.findall(r'(?<=[A-Z0-9)\]])[*†‡]+', text))
    for match in re.finditer('[¹²³⁴⁵⁶⁷⁸⁹]', text):
        # Native Reid S1.1 prints "EFFECTIVE AREA (ft.²)". The exponent
        # otherwise falsely resolves to the unrelated printed wind note 2.
        if match.group() in '²³' and re.search(r'(?<![A-Z0-9])(?:FT|IN|YD|MM|CM|KM|M)\.?\s*$', text[:match.start()]):
            continue
        keys.append(str('¹²³⁴⁵⁶⁷⁸⁹'.index(match.group()) + 1))
    return list(dict.fromkeys(keys))


def qualified_note_sheets(text):
    """Only an adjacent printed sheet qualifier changes a note's scope."""
    found = defaultdict(list)
    text = str(text or '').upper()
    number = '('+_SHEET_NUMBER+')'
    for match in _REF.finditer(text):
        suffix = re.match(r'\s*(?:[,;]?\s*(?:ON|OF|FROM))?\s*(?:THE\s+)?(?:SHEET|DRAWING)\s+' + number,
                          text[match.end():])
        prefix = re.search(r'(?:SHEET|DRAWING)\s+' + number + r'\s*[,;:]?\s*(?:SEE\s+)?$', text[:match.start()])
        if suffix or prefix:
            for key in note_references(match.group()):
                found[key].append(canonical((suffix or prefix)[1]))
    return found


def _sheet_local(tag, targets):
    """A keynote/legend defined once on the tag's own sheet is that tag's definition. A set whose every sheet prints
    the same KEYNOTE LEGEND (T2147-01: 435 of 523 bubbles matched every sheet's copy) otherwise leaves each bubble
    ambiguous. The other sheets' copies stay inspectable as candidate_ids."""
    if len(targets) < 2:
        return targets, {}
    local = [t for t in targets if t['sheet'] == tag['sheet']]
    # A legend row and its source-row copy are one definition; rows of two tables on the sheet are not.
    if not local or len({t.get('table_id', t['id']) for t in local}) != 1:
        return targets, {}
    return local[:1], {'resolution_basis': 'same_sheet_definition',
                       'candidate_ids': [t['id'] for t in targets if t is not local[0]]}


# A CSI-numbered keynote ("024119.01" = item 01 of section 02 41 19) names its specification section in its number.
_CSI_KEYNOTE = re.compile(r'^\s*(\d{2})\s?(\d{2})\s?(\d{2})?\.(\w{1,3})\s*$')   # 024119.01, or 0753.02 = group 07 53
_KEYNOTE_TITLE = re.compile(r'\bKEY\s*NOTES?\b|\bKEYNOTES?\b', re.I)


def build(graph, pages):
    """`pages` are existing index records with key/page/source_sha256, never PDFs."""
    from drawing_read_context import note_context, lettered_table_footers
    from reading.tools import indexed_sheet_text
    from reading.legend_entries import CODE, legend_entries
    nodes, links, source_lines = {}, [], []
    hashes = {p['key']: p.get('source_sha256', '') for p in pages}
    tables_by_sheet, definitions, note_keys = defaultdict(list), defaultdict(list), defaultdict(list)
    table_notes = defaultdict(list)
    table_data_bottom = {}
    table_header_refs = {}
    deferred_notes = []
    data_regions = defaultdict(list)
    header_regions = defaultdict(list)
    sheet_numbers = defaultdict(list)
    note_lists = set()
    issues = []
    for sheet in graph.get('sheets') or []:
        if sheet.get('sheet_no') or sheet.get('sheet_number'):
            sheet_numbers[canonical(sheet.get('sheet_no') or sheet.get('sheet_number'))].append(sheet['key'])

    def node(kind, sheet, text, bbox=None, **metadata):
        value = {'kind': kind, 'sheet': sheet, 'text': str(text), 'source_sha256': hashes.get(sheet, ''), **metadata}
        if _box(bbox):
            value['bbox'] = list(bbox)
        value['id'] = 'src_' + _digest(value)
        nodes[value['id']] = value
        return value

    def edge(source, targets, kind, basis, **extra):
        ids = list(dict.fromkeys(t['id'] if isinstance(t, dict) else t for t in targets))
        value = {'source': source['id'], 'targets': ids, 'kind': kind, 'basis': basis,
                 'status': 'resolved' if len(ids) == 1 else 'ambiguous' if ids else 'unresolved', **extra}
        value['id'] = 'link_' + _digest(value)
        links.append(value)

    def add_note(sheet, text, bbox, key='', table_id=None, heading='', printed_heading=None, observation=None, basis='schedule_note_reader'):
        key = str(int(key)) if str(key).isdigit() else str(key).upper()
        # A release's table-note reader and the sheet paragraph reader may observe
        # the same text. Keep one literal paragraph, with every proven table owner.
        compact = re.sub(r'\s+', ' ', text).strip()
        prior = next((n for n in note_keys[(sheet, key)] if re.sub(r'\s+', ' ', n['text']).strip() == compact
                      and _inside(n.get('bbox'), bbox) and _inside(bbox, n.get('bbox'))), None)
        if prior is None:
            fallback = {'table_id': table_id, 'source_table_region': nodes[table_id].get('bbox'),
                        'box_precision': 'table_context_only'} if table_id and not _box(bbox) else {}
            prior = node('note', sheet, text, bbox, note_key=key, heading=heading, **fallback)
            note_keys[(sheet, key)].append(prior)
        # A table footer and a sheet block can observe the same paragraph.
        # Keep the printed heading as supplemental source provenance even when
        # the first observer supplied a table title. Otherwise KEY NOTES loses
        # its classification merely because the table reader ran first.
        if printed_heading:
            value={k:deepcopy(printed_heading[k]) for k in ('text','bbox') if k in printed_heading}
            if value not in prior.setdefault('source_headings',[]):prior['source_headings'].append(value)
        if observation:
            # Paragraphs already carry the indexed reader's provenance. Keep
            # it across table/sheet deduplication and tool delivery; an OCR
            # paragraph must not become indistinguishable from native text.
            labels=list(dict.fromkeys([*prior.get('text_sources',[]),*observation.get('sources',[])]))
            if labels:prior['text_sources']=labels
            confidence=observation.get('confidence_min')
            if type(confidence) in (int,float):
                prior['confidence_min']=min(prior.get('confidence_min',confidence),confidence)
            if 'ocr' in labels:prior['recognition_status']='ocr_unverified'
        if table_id and prior['id'] not in table_notes[table_id]:
            table_notes[table_id].append(prior['id'])
            edge(nodes[table_id], [prior], 'table_note', basis)
        return prior

    for table in graph.get('tables') or []:
        title = table.get('title') or {}
        title = title.get('text', '') if isinstance(title, dict) else str(title)
        t = node('table', table['sheet'], title, table.get('region'), table_kind=table.get('kind'))
        tables_by_sheet[t['sheet']].append(t)
        # A reader may grid a printed notes list (SET04 A-102 "FIRST FLOOR KEYED NOTES #": 27 number/text rows,
        # kind "reference"). Its rows stay queryable, but it is still a notes list: its paragraphs are read as notes
        # owned by this table, so a plan's keynote bubble reaches the instruction it cites.
        if _NOTE_LIST_TITLE.search(title) and table.get('kind') in (None, 'reference', 'unknown'):
            note_lists.add(t['id'])
        row_regions=defaultdict(list)
        for row in table.get('rows') or []:
            region=_union([c.get('bbox') for c in (row.get('cells') or {}).values() if isinstance(c,dict)])
            if region:row_regions[row.get('sheet') or t['sheet']].append(region)
        if t['id'] not in note_lists:
            for sheet, regions in row_regions.items():data_regions[sheet].extend(regions)
        row_boxes=[c.get('bbox') for row in table.get('rows') or [] if (row.get('sheet') or t['sheet'])==t['sheet']
                   for c in (row.get('cells') or {}).values()
                   if isinstance(c,dict) and _box(c.get('bbox'))]
        if row_boxes:table_data_bottom[t['id']]=max(b[3] for b in row_boxes)
        table_header_refs[t['id']]=[h for h in (table.get('header_cells') or {}).values()
            if isinstance(h,dict) and _REF.search(str(h.get('text','')))]
        if t['id'] not in note_lists:
            header_regions[t['sheet']].extend(c['bbox'] for c in (table.get('header_cells') or {}).values()
                                               if isinstance(c,dict) and _box(c.get('bbox')))
        for row in [*(table.get('rows') or []), *(table.get('source_rows') or [])]:
            sheet = row.get('sheet') or table['sheet']
            cells = row.get('cells') or {}
            r = node('row', sheet, row.get('key', ''), _union([c.get('bbox') for c in cells.values() if isinstance(c, dict)]),
                     table_id=t['id'], row_key=row.get('key', ''), section=row.get('section') or '', table_title=title,
                     table_kind=table.get('kind'), aliases=list(dict.fromkeys(canonical(key) for key in row.get('source_keys', [row.get('key','')]))))
            edge(t, [r], 'table_row', 'printed_table')
            for key in r['aliases']:
                if key:
                    definitions[key].append(r)
            for column, cell in cells.items():
                if not isinstance(cell, dict) or not isinstance(cell.get('text'), str):
                    continue
                c = node('cell', cell.get('sheet') or sheet, cell['text'], cell.get('bbox'),
                         column=column, row_id=r['id'], table_id=t['id'], row_key=row.get('key', ''), section=r['section'])
                edge(r, [c], 'row_cell', 'printed_cell')
        blocked_texts=set()
        for note in table.get('source_notes') or []:
            # A number/manufacturer inside a final data row is not a global
            # footnote definition (VA sterile M-601: "80 ARMSTRONG ...").
            # The literal cell remains available; suppress the false note root
            # and its unboxed fallback copy.
            note_sheet=note.get('sheet') or t['sheet']
            blocked=any(_inside(note.get('bbox'),b) for b in row_regions[note_sheet])
            blocked=blocked or any(_inside(note.get('bbox'),h) for h in header_regions[note_sheet])
            if blocked:
                blocked_texts.update(re.sub(r'\s+',' ',str(note.get(k,''))).strip() for k in ('text','text_original'))
                continue
            add_note(note.get('sheet') or table['sheet'], note.get('text_original') or note.get('text', ''),
                     note.get('bbox'), note.get('id', ''), t['id'], title)
        # A table's stored footer remains available even if no paragraph reader
        # recovered it. Its table region is disclosed, never called an exact line box.
        for text in table.get('notes') or []:
            if isinstance(text,str) and re.sub(r'\s+',' ',text).strip() in blocked_texts:continue
            if isinstance(text, str) and text.strip() and not any(
                    re.sub(r'\s+', ' ', text).strip() in re.sub(r'\s+', ' ', nodes[n]['text']) for n in table_notes[t['id']]):
                deferred_notes.append((t,text))

    for entry in pages:
        sheet, page = entry['key'], entry['page']
        coverage = {'complete': bool(page.get('has_text')), 'failed': [], 'not_searched': []}
        for engine in page.get('reading', {}).get('engines', []):
            if engine.get('status') in {'failed', 'partial'}:
                issue = {'sheet': sheet, 'engine': engine.get('engine'), 'reason': engine.get('reason') or engine['status']}
                issues.append(issue)
                coverage['failed'].append(issue)
                coverage['complete'] = False
        if not page.get('has_text'):
            issues.append({'sheet': sheet, 'reason': 'no_read_text'})
        context = {'pages': [{'key': sheet, 'page': page, 'file_pages': page['page']}], 'coverage': coverage}
        source = indexed_sheet_text(context, sheet, max_lines=len(page.get('items', [])) + len(page.get('lines', [])) + 1)
        for table in tables_by_sheet[sheet]:
            for note in lettered_table_footers(source or {},table.get('bbox'),table_data_bottom.get(table['id'])):
                add_note(sheet,note['text'],note['bbox'],note['note_key'],table['id'],table['text'],
                    observation=note,basis='bounded_lettered_table_footer')
        # Reuse Premium's bounded legend reader: definitions printed as prose
        # (finish basis of design, paint/base products) are not table rows.
        codes = {re.sub(r'\s+', '', m.group()).upper() for line in (source or {}).get('lines', [])
                 if (m := CODE.match(line['text'].strip()))}
        for code in sorted(codes):
            for entry in legend_entries(source, code).get('entries', []):
                definition = node('legend', sheet, '\n'.join(line['text'] for line in entry['lines']),
                                  entry['bbox'], key=canonical(code), code=code, lines=entry['lines'],
                                  association=entry['association'])
                definitions[canonical(code)].append(definition)
        notes = note_context(source, regions=[t['bbox'] for t in tables_by_sheet[sheet] if t.get('bbox') and t['id'] not in note_lists],
                             header_regions=header_regions[sheet], budget=2**31)
        for note in (notes or {}).get('notes', []):
            # The paragraph observer can rediscover the same data-row text
            # independently of source_notes. Apply the final row fence here too.
            if any(_inside(note['bbox'],b) for b in data_regions[sheet]):continue
            heading = notes['headings'][note['heading_index']]
            owners = [t for t in tables_by_sheet[sheet] if _inside(note['bbox'], t.get('bbox'))]
            add_note(sheet, note['text'], note['bbox'], note_key(note['text']),
                     owners[0]['id'] if len(owners) == 1 else None, heading['text'], printed_heading=heading,
                     observation=note)
        source_lines.extend((sheet, line) for line in (source or {}).get('lines', []))
        for line in (source or {}).get('lines', []):
            # Explicit plan note callouts and schedule references survive even if
            # no complete note section was recoverable on that sheet.
            if (_REF.search(line['text']) or re.search(r'\bSCHEDULE\b', line['text'], re.I)
                    or spec_citations(line['text']) or division_citations(line['text'])):
                owners = [t for t in tables_by_sheet[sheet] if _inside(line['bbox'], t.get('bbox'))]
                node('reference', sheet, line['text'], line['bbox'],
                     **({'table_id':owners[0]['id']} if len(owners)==1 else {}))

    # Prefer recovered paragraphs over an unboxed whole-footer fallback. A
    # source A–E list must not create both five exact notes and another giant
    # note A containing the entire list.
    for table,text in deferred_notes:
        compact=re.sub(r'\s+',' ',text).strip()
        paragraphs=[re.sub(r'\s+',' ',nodes[n]['text']).strip() for n in table_notes[table['id']]]
        if any(compact in paragraph for paragraph in paragraphs) or compact in ' '.join(paragraphs):continue
        add_note(table['sheet'],text,None,note_key(text),table['id'],table['text'])

    # Start with the actual shared drawn-tag census (joined/stacked marks and
    # multipliers included), plus room identities. These are observations, not counts.
    for tag in [*(graph.get('tags') or []), *(graph.get('rooms') or [])]:
        text = tag.get('text') or tag.get('tag') or ''
        if not text or tag.get('sheet_callout'):
            continue
        n = node('tag', tag['sheet'], text, tag.get('bbox'), key=canonical(text),
                 location='table' if tag.get('in_table') else 'plan',
                 recognition=tag.get('source') or 'room_index', multiplier=tag.get('multiplier', 1))
        targets = definitions.get(n['key'], [])
        # Bare room/instance numbers are file-local unless the drawing itself
        # supplies a qualified identifier. A room 101 in another PDF is not proof.
        if n['key'].isdigit():
            targets = [r for r in targets if r['sheet'].split('#')[0] == n['sheet'].split('#')[0]]
        local, extra = _sheet_local(n, targets)
        edge(n, local, 'tag_definition', 'shared_tag_census', **extra)

    known = sorted((k for k in definitions if not k.isdigit() and len(k) >= 2), key=len, reverse=True)
    # Exact word boundaries for digitless schedule keys (VCT, RB). Do not turn
    # ordinary prose into a tag simply because a short key appears within a word.
    word_keys = re.compile(r'(?<![A-Z0-9])(?:' + '|'.join(map(re.escape, known)) + r')(?![A-Z0-9])') if known else None
    spaced_keys = re.compile(r'(?<![A-Z0-9])(?:' + '|'.join(
        r'[ \t–—−./-]*'.join(re.findall(r'[A-Z]+|[0-9]+', key)) for key in known
        if 2<=len(key)<=24 and re.search(r'[A-Z]',key) and re.search(r'\d',key)) + r')(?![A-Z0-9])') if any(
            2<=len(key)<=24 and re.search(r'[A-Z]',key) and re.search(r'\d',key) for key in known) else None
    # Supplement the shared alphanumeric census with literal schedule-defined
    # keys (e.g. VCT, RB) wherever they occur in indexed source words. These
    # observations never become counted takeoff instances.
    tag_boxes = defaultdict(list)
    for n in nodes.values():
        if n['kind'] == 'tag':
            tag_boxes[(n['sheet'], n['key'])].append(n.get('bbox'))
    for sheet, line in source_lines:
        for word in line.get('words', []):
            key = canonical(word.get('text'))
            if key not in definitions or (key.isdigit() and len(key) < 2):
                continue
            bbox = word.get('bbox')
            if any(_inside(bbox, b) for b in tag_boxes[(sheet, key)]):
                continue
            n = node('tag', sheet, word['text'], bbox, key=key,
                     location='table' if any(_inside(bbox, t.get('bbox')) for t in tables_by_sheet[sheet]) else 'plan',
                     recognition='literal_schedule_key', multiplier=1)
            tag_boxes[(sheet, key)].append(bbox)
            targets = definitions[key]
            if key.isdigit():
                targets = [r for r in targets if r['sheet'].split('#')[0] == sheet.split('#')[0]]
            local, extra = _sheet_local(n, targets)
            edge(n, local, 'tag_definition', 'literal_schedule_key', **extra)
    # Bare keyed-note marks are excluded by the alphanumeric tag census.
    # Preserve literal candidates outside the note blocks without pretending
    # that a matching numeral proves an enclosing bubble or applicability.
    keyed = defaultdict(list)
    note_boxes = defaultdict(list)
    def is_keyed_note(n):
        return any(re.search(r'\bKEY(?:ED)?[\s-]*NOTES?\b', text, re.I)
            for text in [n.get('heading',''),*(h.get('text','') for h in n.get('source_headings',[]))])
    for n in nodes.values():
        if n['kind'] == 'note':
            note_boxes[n['sheet']].append(n.get('bbox'))
            if n.get('note_key') and is_keyed_note(n):
                keyed[(n['sheet'], n['note_key'])].append(n)
    for sheet, line in source_lines:
        for word in line.get('words', []):
            raw = word.get('text', '').strip('()[]')
            key = str(int(raw)) if re.fullmatch(r'\d{1,3}', raw) else raw.upper()
            targets = keyed.get((sheet, key))
            bbox = word.get('bbox')
            if not targets or any(_inside(bbox, b) for b in note_boxes[sheet]):
                continue
            if any(_inside(bbox, t.get('bbox')) for t in tables_by_sheet[sheet]):
                continue
            n = node('tag', sheet, word['text'], bbox, key=canonical(word['text']), note_key=key,
                     location='plan', recognition='literal_keynote_candidate', marker_geometry_verified=False)
            edge(n, targets, 'note_reference', 'literal_keynote_candidate', label=key, applicability='unverified')
    for n in list(nodes.values()):
        if n['kind'] == 'row' and _KEYNOTE_TITLE.search(str(n.get('table_title') or '')) and (m := _CSI_KEYNOTE.match(n['row_key'])):
            if (number := spec_number(m.group(1) + m.group(2) + (m.group(3) or '00'))):
                edge(n, [], 'spec_reference', 'csi_keynote_number', label=number, status='unresolved',
                     reference_text=n['row_key'], resolution='pending_specification_lookup', applicability='unverified')
    # Printed specification citations stay open until read: the drawing index never sees the specification book,
    # which may be uploaded, revised or reindexed later. specifications.crossref resolves them against the
    # current generations whenever these links are read.
    for n in list(nodes.values()):
        if n['kind'] not in {'cell', 'note', 'reference', 'table'}:
            continue
        for citation in spec_citations(n['text'], column=n.get('column', '') if n['kind'] == 'cell' else ''):
            edge(n, [], 'spec_reference', 'printed_spec_section', label=citation['number'], status='unresolved',
                 reference_text=citation['printed'], resolution='pending_specification_lookup', applicability='unverified',
                 **({'reference_location': citation['reference_location']} if 'reference_location' in citation else {}))
        if n['kind'] != 'cell':
            for citation in division_citations(n['text']):
                edge(n, [], 'spec_division_reference', 'printed_spec_division', label='DIVISION ' + citation['division'],
                     division=citation['division'], status='unresolved', reference_text=citation['printed'],
                     resolution='pending_specification_lookup', applicability='unverified',
                     **{k: citation[k] for k in ('edition', 'equivalent_divisions') if k in citation})
    all_tables = [t for ts in tables_by_sheet.values() for t in ts]
    note_owners=defaultdict(set)
    for owner,note_ids in table_notes.items():
        for note_id in note_ids:note_owners[note_id].add(owner)
    for n in list(nodes.values()):
        if n['kind'] not in {'cell', 'note', 'reference'}:
            continue
        text = n['text'].upper()
        found = list(dict.fromkeys([m.group() for m in _TAG.finditer(text)]
                                  + ([m.group() for m in word_keys.finditer(text)] if word_keys else [])
                                  + ([m.group() for m in spaced_keys.finditer(text)] if spaced_keys else [])))
        for raw in found:
            if not any(ch.isdigit() for ch in raw) and canonical(raw) not in definitions:
                continue
            if (n['kind'] == 'cell' and canonical(raw) == canonical(n.get('row_key'))
                    and re.search(r'\b(?:MARK|TAG|CODE|SYMBOL|ROOM|NO|NUMBER|TYPE|ID)\b', n.get('column', ''), re.I)):
                continue  # A row's identity cell is a definition, not a cross-reference to another identical mark.
            candidates = definitions.get(canonical(raw), [])
            edge(n, candidates, 'tag_reference', 'literal_code', label=raw)
        definition = _MARKER.match(text) if n['kind'] == 'note' else None
        reference_text = text[definition.end():] if definition else text
        refs = note_references(reference_text, note_column=n['kind'] == 'cell' and bool(_NOTE_COLUMN.search(n.get('column', ''))))
        groups=[(reference_text,refs,{})]
        if n['kind']=='cell' and (header_refs:=note_references(n.get('column',''))):
            groups.append((n['column'].upper(),header_refs,{'reference_location':'column_header','reference_text':n['column']}))
        owners=({n['table_id']} if n.get('table_id') else note_owners.get(n['id'],set()))
        for printed,keys,provenance in groups:
            qualified=qualified_note_sheets(printed)
            for key in keys:
                remote_sheets = [sheet for number in qualified.get(key, []) for sheet in sheet_numbers.get(number, [])]
                local = ([note for sheet in remote_sheets for note in note_keys.get((sheet, key), [])]
                         if key in qualified else note_keys.get((n['sheet'], key), []))
                scoped=[note for note in local if owners & note_owners.get(note['id'],set())]
                # A sole same-letter note in another schedule is not proof of
                # this schedule's reference. Keep its ID for inspection, but
                # do not install it as a resolved target or recipe dependency.
                eligible=(local if key in qualified or not owners else
                          scoped or [note for note in local if not note_owners.get(note['id'])])
                targets=[note for note in eligible if note['id']!=n['id']]
                excluded=[note['id'] for note in local if note not in eligible and note['id']!=n['id']]
                metadata=dict(provenance)
                if provenance:
                    boxes=[h['bbox'] for h in table_header_refs.get(n.get('table_id'),[])
                        if key in note_references(str(h.get('text',''))) and _box(h.get('bbox'))]
                    if boxes:metadata['reference_bbox']=_union(boxes)
                if not targets and excluded:
                    metadata.update(candidate_ids=excluded,unresolved_reason='notes_owned_by_other_tables')
                edge(n,targets,'note_reference','printed_sheet_qualified_marker' if key in qualified else
                     'table_local_marker' if scoped else 'sheet_local_marker',label=key,applicability='unverified',**metadata)
        if (re.search(r'\b(?:SEE\s+(?:ALL\s+)?(?:SCHEDULE\s+)?|PER\s+|REFER\s+TO\s+)NOTES\b', text) or
                (n['kind'] == 'cell' and _NOTE_COLUMN.search(n.get('column', '')) and re.fullmatch(r'ALL(?:\s+NOTES)?', text.strip()))) and not refs:
            targets = table_notes.get(n.get('table_id'), [])
            edge(n, targets, 'note_reference', 'explicit_all_notes', label='ALL',
                 status='resolved' if targets else 'unresolved', target_semantics='all', applicability='unverified')
        # A named drawing number is a reference to a source sheet, not a device.
        for match in re.finditer(r'\b(?:SHEET|DRAWING)\s+('+_SHEET_NUMBER+r')\b', text):
            targets = [node('sheet', sheet, match[1]) for sheet in sheet_numbers.get(canonical(match[1]), [])]
            edge(n, targets, 'sheet_reference', 'printed_sheet_number', label=match[1])
        # Preserve schedule-family references, with every candidate shown.
        for match in re.finditer(r'\b((?:[A-Z]+\s+){0,4}SCHEDULE)\b', text):
            words = [w for w in match[1].split() if w not in {'SEE', 'THE', 'PER', 'AND', 'TO', 'FROM', 'IN', 'ON', 'A'}]
            if len(words) < 2:
                continue
            # A prose prefix ("INSTALL BASE PER FINISH SCHEDULE") is not
            # part of the printed title. Keep the longest matching suffix.
            targets = []
            for start in range(len(words) - 1):
                needles = set(words[start:]) - {'SCHEDULE', 'ROOM'}
                targets = [t for t in all_tables if needles and needles <= set(t['text'].upper().split())]
                if targets:
                    break
            edge(n, targets, 'schedule_reference', 'printed_schedule_words', label=match[1])
    # Preserve the cell that establishes a row's dependency. This keeps the
    # common room -> FLOOR code -> finish row -> note chain in a bounded read.
    for link in list(links):
        source = nodes[link['source']]
        if source['kind'] == 'cell' and link['kind'] in {'note_reference', 'tag_reference', 'schedule_reference', 'sheet_reference',
                                                         'spec_reference'}:
            edge(nodes[source['row_id']], link['targets'], link['kind'], link['basis'],
                 label=link.get('label', ''), source_cell=source['id'], column=source['column'],
                 **{key:link[key] for key in ('status','target_semantics','applicability','reference_location',
                     'reference_text','reference_bbox','candidate_ids','unresolved_reason','resolution') if key in link})
    owned_notes = {note for ids in table_notes.values() for note in ids}
    sheet_notes = defaultdict(list)
    for n in nodes.values():
        if n['kind'] == 'note' and n['id'] not in owned_notes and not is_keyed_note(n):
            sheet_notes[n['sheet']].append(n)
    for n in list(nodes.values()):
        if n['kind'] in {'row', 'tag'} and sheet_notes[n['sheet']]:
            edge(n, sheet_notes[n['sheet']], 'sheet_note_context', 'same_source_sheet', applicability='unverified')
        if n['kind'] == 'row' and table_notes.get(n['table_id']):
            edge(n, table_notes[n['table_id']], 'schedule_note_context', 'printed_with_table',
                 applicability='unverified')
    links = list({e['id']: e for e in links}.values())
    return {'version': VERSION, 'nodes': list(nodes.values()), 'links': links,
            'sources': hashes, 'coverage': {'complete': False, 'indexed_sheets': len(pages), 'issues': issues,
                'absence_claimed': False, 'meaning': 'Indexed observations and explicit reference candidates; tag recall and note applicability are not certified.'},
            'counts': {**dict((kind, sum(n['kind'] == kind for n in nodes.values()))
                           for kind in ('table', 'row', 'cell', 'note', 'tag', 'legend', 'reference')),
                       'spec_references': sum(e['kind'] == 'spec_reference' for e in links)}}


def query(index, *, tag='', sheet_id='', table_title='', kind='', node_id='', offset=0, limit=30, relationship_offset=0, relationship_limit=40, target_offset=0, target_limit=40, coverage=None, _lookup=None):
    """Page roots, retaining their outgoing relationships and cited target nodes."""
    coverage = deepcopy(coverage or {'complete': False, 'searched': [], 'not_searched': [], 'failed': []})
    coverage['absence_claimed'] = False
    if not index or index.get('version') != VERSION:
        coverage['complete'] = False
        coverage.setdefault('failed', []).append({'reason': 'source_links_unavailable'})
        return {'schema': 'opentakeoff.drawing_links.v1', 'entries': [], 'count': 0, 'offset': offset, 'has_more': False, 'coverage': coverage,
                'next': 'Rebuild the current source index; missing relationships do not establish absence.'}
    nodes, by_source = _lookup or _query_lookup(index)
    roots = list(nodes.values())
    if node_id:
        roots = [n for n in roots if n['id'] == node_id]
    elif tag:
        key = canonical(tag)
        note = str(int(key)) if key.isdigit() else key
        roots = [n for n in roots if (n.get('key') == key or n.get('note_key') == note or key in n.get('aliases', []) or canonical(n.get('row_key')) == key
                 or any(canonical(e.get('label')) == key for e in by_source[n['id']]))]
    if sheet_id:
        roots = [n for n in roots if n['sheet'] == sheet_id]
    if table_title:
        roots = [n for n in roots if table_title.casefold() in str(n.get('table_title') or
                 nodes.get(n.get('table_id'), {}).get('text') or (n['text'] if n['kind'] == 'table' else '')).casefold()]
    if kind:
        roots = [n for n in roots if n['kind'] == kind]
    elif not node_id:
        roots = [n for n in roots if n['kind'] in {'note', 'tag', 'row', 'legend', 'reference'}]
    entries = []
    for root in roots[offset:offset + limit]:
        # Three hops include tag -> schedule row -> any cell -> referenced note.
        # The returned IDs remain queryable when a large branch is paged separately.
        related, seen, queue = [], {root['id']}, deque([(root['id'], 0)])
        while queue:
            current, depth = queue.popleft()
            for link in by_source[current]:
                targets = [nodes[t] for t in link['targets'] if t in nodes]
                position = len(related)
                more = target_offset + target_limit < len(targets)
                related.append({**link, 'targets': targets[target_offset:target_offset + target_limit],
                    'target_count': len(targets), 'target_offset': target_offset, 'targets_has_more': more,
                    'next_target_offset': target_offset + target_limit if more else None,
                    **({'next_tool': {'name': 'read_drawing_links', 'arguments': {
                        'node_id': root['id'], 'limit': 1, 'relationship_offset': position,
                        'relationship_limit': 1, 'target_offset': target_offset + target_limit,
                        'target_limit': target_limit}}} if more else {})})
                if depth < 2:
                    for target in link['targets']:
                        if target not in seen:
                            seen.add(target)
                            queue.append((target, depth + 1))
        entries.append({**root, 'relationships': related[relationship_offset:relationship_offset + relationship_limit],
                        'target_offset': target_offset, 'target_limit': target_limit,
                        'relationship_count': len(related), 'relationship_offset': relationship_offset,
                        'relationships_has_more': relationship_offset + relationship_limit < len(related),
                        'next_relationship_offset': relationship_offset + relationship_limit
                            if relationship_offset + relationship_limit < len(related) else None})
    return {'schema': 'opentakeoff.drawing_links.v1', 'entries': entries, 'count': len(roots), 'offset': offset, 'limit': limit,
            'has_more': offset + len(entries) < len(roots),
            'next_offset': offset + len(entries) if offset + len(entries) < len(roots) else None,
            'coverage': {**coverage, 'relationships': index['coverage']},
            'interpretation_complete': False, 'note': 'Links describe source references, not accepted quantities or proof of applicability. Follow target IDs with node_id for deeper context.'}


def _query_lookup(index):
    nodes = {n['id']: n for n in index['nodes']}
    by_source = defaultdict(list)
    for link in index['links']:
        by_source[link['source']].append(link)
    return nodes, by_source


def attach_rows(result, index, *, budget=16000):
    """Enrich the existing schedule query consumed by chat, MCP and estimates."""
    if not index or index.get('version') != VERSION or not result.get('matches'):
        return result
    out = deepcopy(result)
    lookup = _query_lookup(index)
    rows = [n for n in index['nodes'] if n['kind'] == 'row']
    tables = {n['id']: n for n in index['nodes'] if n['kind'] == 'table'}
    for match in out['matches']:
        row = match.get('row') or {}
        title = match.get('title') or {}
        title = title.get('text', '') if isinstance(title, dict) else str(title)
        found = [n for n in rows if n['sheet'] == match.get('sheet') and n['row_key'] == row.get('key')
                 and n.get('section', '') == (row.get('section') or '') and n.get('table_title') == title]
        if match.get('region'):
            found = [n for n in found if tables.get(n.get('table_id'), {}).get('bbox') == match['region']]
        if len(found) != 1:
            row['source_links_status'] = 'ambiguous' if found else 'unavailable'
            continue
        linked = query(index, node_id=found[0]['id'], limit=1, _lookup=lookup)
        encoded = json.dumps(linked['entries'], ensure_ascii=False)
        row['source_links_id'] = found[0]['id']
        row['source_links_status'] = 'available'
        row['source_links_omitted'] = len(encoded.encode()) > budget
        row['source_links_next_tool'] = {'name':'read_drawing_links','arguments':{'node_id':found[0]['id'],'limit':1}}
        if not row['source_links_omitted']:
            row['source_links'] = linked['entries'][0]['relationships']
            row['source_links_has_more'] = linked['entries'][0]['relationships_has_more']
            row['source_links_next_offset'] = linked['entries'][0]['next_relationship_offset']
            budget -= len(encoded.encode())
    return out


def notes_for_sheets(index, sheets):
    """Full literal note paragraphs for the existing flooring build-up engine."""
    if not index or index.get('version') != VERSION:
        return None
    wanted = set(sheets)
    # Explicit drawing references may lead to a general-note sheet elsewhere.
    nodes = {n['id']: n for n in index['nodes']}
    previous = None
    while previous != wanted:
        previous = set(wanted)
        for link in index['links']:
            if link['kind'] == 'sheet_reference' and link['status'] == 'resolved' and nodes[link['source']]['sheet'] in wanted:
                wanted.update(nodes[t]['sheet'] for t in link['targets'])
    return [n for n in index['nodes'] if n['kind'] == 'note' and n['sheet'] in wanted]


def _source_hash(source_dir, sheet):
    """Hash original bytes once per file signature, without decoding the PDF."""
    from pathlib import Path
    name, separator, ordinal = sheet.rpartition('#')
    path = Path(source_dir) / Path(name if separator and ordinal.isdigit() else sheet).name
    stat = path.stat()
    signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return _hash_at_signature(str(path), signature)


@lru_cache(maxsize=128)
def _hash_at_signature(path, signature):
    from pathlib import Path
    from reading.evidence import identity
    value = identity(Path(path).parent, Path(path).name)
    if not value or tuple(value['stat_signature']) != signature:
        raise ValueError('Source changed while checking linked evidence')
    return value['source_sha256']


def guard_sources(reply, source_dir):
    """Withhold stale cross-file text as well as the row's own source evidence."""
    out = deepcopy(reply)
    groups = []
    for entry in out.get('entries', []):
        groups.append((entry, entry.get('relationships', [])))
    for match in out.get('matches', []):
        row = match.get('row') or {}
        if row.get('source_links_id'):
            groups.append(({'id':row['source_links_id'], 'sheet':match.get('sheet'),
                            'source_sha256':match.get('source_identity', {}).get('source_sha256')}, row.get('source_links', [])))
    observed = {n['id']:n for root, edges in groups for n in [root, *(t for e in edges for t in e['targets'])]}
    valid, failures, hashes = set(), {}, {}
    for ident, node in observed.items():
        sheet = node.get('sheet') or ''
        filename = sheet.rsplit('#', 1)[0] if sheet.rsplit('#', 1)[-1].isdigit() else sheet
        if filename not in hashes:
            try:
                hashes[filename] = _source_hash(source_dir, sheet)
            except (OSError, ValueError):
                hashes[filename] = None
        if hashes[filename] and hashes[filename] == node.get('source_sha256'):
            valid.add(ident)
        else:
            failures[sheet] = {'sheet':sheet, 'reason':'linked_source_mismatch_or_unavailable'}
    if not failures:
        return reply
    for root, edges in groups:
        for edge in edges:
            if edge['source'] not in valid:
                edge.update(targets=[], status='unresolved', source_unverified=True)
                continue
            targets = [t for t in edge['targets'] if t['id'] in valid]
            if len(targets) != len(edge['targets']):
                edge.update(targets=targets, status='unresolved', targets_withheld=True)
    if 'entries' in out:
        out['source_entries_withheld'] = [e['id'] for e in out['entries'] if e['id'] not in valid]
        out['entries'] = [e for e in out['entries'] if e['id'] in valid]
    coverage = out.get('coverage') or {}
    out.update(linked_source_mismatch=True, coverage={**coverage, 'complete':False, 'absence_claimed':False,
        'failed':[*coverage.get('failed', []), *failures.values()]})
    return out
