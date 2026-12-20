"""Bounded lexical evidence retrieval. No model call, no trade exclusion."""
from __future__ import annotations

import durable
from collections import Counter,defaultdict
from contextlib import closing
import json
import re
import sqlite3
from pathlib import Path
import tempfile

from .contracts import Generation,digest
from .reads import clause_item


def text_tokens(text):return re.findall(r"[\w]+",text.casefold())


# Question words carry no evidence. OR-ing them into BM25 let "What bid security must accompany the bid?" rank the Site
# Security section's "must" clauses first (SET04-03). Literal identifiers keep their protected path.
STOPWORDS=frozenset('a an the of to in on for and or is are be was were by with at as from that this these those it its '
    'what which who whom whose when where why how must shall will can do does did should would could may might any each '
    'there their than then into about much many'.split())


# Trade abbreviations a person types and a specification spells out: "what does the spec say about LVT" matched only the
# transition strips that use the letters, never 09 65 19 "RF-1 LUXURY VINYL TILE" (held-out set 44: 12 rounds of section
# reads to find it). Written in capitals in the question only, so the words "act" or "ct" are left alone.
ABBREVIATIONS={'LVT':'luxury vinyl tile','VCT':'vinyl composition tile','ACT':'acoustical ceiling tile panel',
    'ACP':'acoustical ceiling panel','GWB':'gypsum wallboard board','GYP':'gypsum board','FRP':'fiberglass reinforced plastic',
    'CMU':'concrete masonry unit','HM':'hollow metal','RTU':'rooftop unit','AHU':'air handling unit',
    'VAV':'variable air volume','ERV':'energy recovery ventilator','FCU':'fan coil unit','EWC':'electric water cooler',
    'GFCI':'ground fault','EIFS':'exterior insulation finish system','TPO':'thermoplastic polyolefin membrane',
    'EPDM':'ethylene propylene membrane','CPT':'carpet','SSM':'solid surface','QT':'quarry tile','CT':'ceramic tile'}


def query_words(query):
    words=list(dict.fromkeys(text_tokens(query)))
    kept=[w for w in words if w not in STOPWORDS]
    extra=[w for a in re.findall(r"\b[A-Z]{2,5}\b",query) if a in ABBREVIATIONS for w in ABBREVIATIONS[a].split()]
    return list(dict.fromkeys((kept or words)+extra))[:32]


# A bare heading ("2.4 MATERIALS", "PART 2 - PRODUCTS"), a fill-in form line ("Bond No.____") or a one-word label is
# short and generic, so it sits near almost any question in both lanes while answering none. It is ranked after the
# requirement clauses, never removed: its family still arrives as context for any hit beneath it.
_FRAGMENT=re.compile(r"^\s*(?:(?:PART\s+\d|ARTICLE\s+[\d.]+|\d+(?:\.\d+)*|[A-Z]|\d+)[.)]?\s*[-–—:]?\s*)?"
                     r"[A-Z0-9 ,&/()'\"’-]{0,60}:?\s*$")
_MEASURE=re.compile(r"\d+\s*(?:%|percent|inch|in\.|mm|deg|psi|days|years|hours|feet|ft)\b",re.I)


_LABEL=re.compile(r"^\s*(?:(?:\d+(?:\.\d+)*|[A-Za-z])[.)]\s+)?(?:[A-Za-z][\w&/'’-]*\s*){1,4}:?\s*$")


_LIST_MARK=re.compile(r'^\s*(?:\(?\d+(?:\.\d+)*[.)]|\(?[A-Za-z][.)])\s')
_STANDARD=re.compile(r'\b(?:ASTM|ANSI|NFPA|UL|ISO|ACI|AISC|AWS|ASME|ASHRAE|IEEE|AWWA|NSF|SSPC|AAMA|BHMA|SMACNA)\b')


def structural_fragment(text):
    text=' '.join(str(text).split())
    if '___' in text and len(re.findall(r'[A-Za-z]',text))<=25:return True       # a fill-in form line
    if _MEASURE.search(text):return False
    # Page furniture and drawing debris: "FMDC NO. SET32-01", "Page 4 of 10", "CLASSRM.", "V4°5'-6". A list item
    # ("a. Kohler Co.") or a standard ("ASTM B117.") is a short answer, not debris.
    if (len(text)<=30 and len(re.findall(r'[A-Za-z]{3,}',text))<2 and not _LIST_MARK.match(text)
            and not _STANDARD.search(text)):return True
    # An upper-case heading, or a short label ending in a colon or nothing ("4. Clearances:", "G. Glass"). A short
    # item ending in a full stop ("1. Weather allowances.") is a statement and stays a requirement.
    return (len(text)<=70 and bool(_FRAGMENT.match(text))) or (len(text)<=40 and bool(_LABEL.match(text)))


_FRAGMENTS={}


def page_furniture(generation):
    """Running headers and footers kept as clauses: reader-labelled furniture, or an unnumbered line printed five or
    more times in the book ("R2507-01 HIGHWAY PATROL TROOP F" 317 times, "FMDC NO. SET32-01" 103). They stay
    readable; numbered items ("1. Manufacturers: ... one of the following:") are requirements however often they repeat."""
    norm=lambda text:' '.join(text.split()).lower()
    counts=Counter(norm(c.text_raw) for c in generation.clauses if c.text_raw.strip())
    return {c.id for c in generation.clauses if c.path==('Source furniture',) or
            (c.text_raw.strip() and counts[norm(c.text_raw)]>=5 and not _LIST_MARK.match(c.text_raw))}


def demote_fragments(generation,ranked):
    """Requirement clauses first, structural fragments and page furniture after them, each group in original order."""
    key=(generation.id,hash(tuple(c.id for c in generation.clauses)))
    if key not in _FRAGMENTS:
        while len(_FRAGMENTS)>=4:_FRAGMENTS.pop(next(iter(_FRAGMENTS)))
        _FRAGMENTS[key]=frozenset({c.id for c in generation.clauses if structural_fragment(c.text_raw)}|
                                  page_furniture(generation))
    fragments=_FRAGMENTS[key]
    return [c for c in ranked if c not in fragments]+[c for c in ranked if c in fragments]


def exact_identifiers(generation,query):
    """Protect literal standard matches and pure section-ID lookups from reranking."""
    from .structure import STANDARD_REFERENCE,SECTION_REFERENCE,section_number
    standards={match.group(1).upper()+' '+re.sub(r'\s','',match.group(2)).upper()
               for match in STANDARD_REFERENCE.finditer(query)}
    compact=re.sub(r'[\s-]','',query).upper()
    if compact.startswith('SECTION'):compact=compact[7:]
    section_ids={s.id for s in generation.sections if s.number and re.sub(r'[\s-]','',s.number).upper()==compact}
    return [c.id for c in generation.clauses if c.section_id in section_ids or
            any(r.kind=='standard' and r.identifier in standards for r in c.references)][:80]


def build_index(generation:Generation,path:Path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as file:temporary=Path(file.name)
    try:
        # closed before the rename: Windows will not replace a file this process still has open
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute('CREATE TABLE metadata(generation TEXT NOT NULL)')
            db.execute('INSERT INTO metadata VALUES(?)',(generation.id,))
            db.execute("CREATE VIRTUAL TABLE clauses USING fts5(clause_id UNINDEXED,section,path,text, tokenize='unicode61')")
            sections={s.id:s for s in generation.sections}
            for clause in generation.clauses:
                section=sections.get(clause.section_id)
                db.execute('INSERT INTO clauses VALUES(?,?,?,?)',(clause.id,
                    ' '.join(filter(None,[section.number,section.title])) if section else '',
                    ' '.join(clause.path),clause.text_raw))
        temporary.chmod(0o600);durable.os_replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)


def ensure_index(generation,path):
    try:
        with sqlite3.connect(f'file:{Path(path).resolve()}?mode=ro',uri=True) as db:
            row=db.execute('SELECT generation FROM metadata').fetchone()
            if row and row[0]==generation.id:return
    except sqlite3.Error:pass
    build_index(generation,path)


def candidates(generation,index_path,query,*,limit=80,section_id=None,clause_ids=None):
    if not query.strip() or len(query)>1000:raise ValueError('query must be 1–1000 characters')
    if not 1<=limit<=100:raise ValueError('candidate bound must be 1–100')
    if section_id is not None and section_id!='unclassified' and not any(s.id==section_id for s in generation.sections):
        raise ValueError('Section does not belong to the current source generation')
    words=query_words(query)
    if not words:return []
    ensure_index(generation,index_path)
    # Quote tokenizer output; users cannot inject FTS operators or SQL.
    match=' OR '.join('"'+w.replace('"','""')+'"' for w in words)
    scope='';params=[match]
    if section_id is not None or clause_ids is not None:
        ids=[c.id for c in generation.clauses if (section_id is None or c.section_id==(None if section_id=='unclassified' else section_id))
             and (clause_ids is None or c.id in clause_ids)]
        scope=' AND clause_id IN (SELECT value FROM json_each(?))'
        params.append(json.dumps(ids))
    params.append(limit)
    with sqlite3.connect(f'file:{Path(index_path).resolve()}?mode=ro',uri=True) as db:
        rows=db.execute('SELECT clause_id,bm25(clauses,0,3,2,1) FROM clauses WHERE clauses MATCH ?'+scope+' ORDER BY 2,clause_id LIMIT ?',params).fetchall()
    return demote_fragments(generation,[r[0] for r in rows])


def evidence(generation,index_path,query,*,budget=8000,offset=0,limit=10,
             ranked_ids=None,retrieval_mode='lexical',retrieval_diagnostics=None,section_id=None):
    """JSON UTF-8 byte bound is a conservative token upper bound, not an exact tokenizer count.

    The entire serialized packet must fit. No silent clause truncation, inferred
    absence, model generation, or private raw artifact paths are returned.
    """
    if not 1024<=budget<=12000 or not 0<=offset<=100 or not 1<=limit<=20:
        raise ValueError('invalid evidence bounds')
    ranked=candidates(generation,index_path,query,section_id=section_id) if ranked_ids is None else list(dict.fromkeys(ranked_ids))[:80]
    clauses={c.id:c for c in generation.clauses};blocks={b.id:b for b in generation.blocks}
    if not set(ranked)<=clauses.keys():raise ValueError('retrieval candidate belongs to another source')
    if section_id is not None and any(clauses[i].section_id!=(None if section_id=='unclassified' else section_id) for i in ranked):
        raise ValueError('retrieval candidate is outside the requested section')
    sections={s.id:s for s in generation.sections};children=defaultdict(list)
    for clause in generation.clauses:
        if clause.parent_id:children[clause.parent_id].append(clause.id)
    packet={'schema':'opentakeoff.spec_evidence.v1','generation_id':generation.id,
        'source_sha256':generation.source_sha256,'query':query,'retrieval_mode':retrieval_mode,
        'retrieval_diagnostics':retrieval_diagnostics or {},
        'evidence':[],'coverage':generation.coverage_summary(),'matched_candidates':len(ranked),
        'candidate_pool_limit':80,'candidate_pool_may_be_truncated':len(ranked)>=80,
        'next_offset':None,'omitted_due_to_budget':False,'required_context_omitted':False,
        'referenced_sections_not_fully_read':False,
        'token_count_method':'utf8_bytes_upper_bound','token_count_upper_bound':budget}
    if section_id is not None:
        packet['search_scope']={'section_id':section_id,
            'notice':'Candidates restricted to this section. Referenced/governing context can cite other sections; this is not whole-source coverage.'}
    included=set();processed=offset
    def size(value):
        # Reserve the final count's full numeric width in addition to JSON bytes.
        return len(json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())+16
    def item(clause_id):
        return clause_item(generation,clauses[clause_id])
    for hit in ranked[offset:offset+limit]:
        family=[];current=hit;seen=set()
        while current and current not in seen:
            seen.add(current);family.insert(0,current);current=clauses[current].parent_id
        # Qualifying descendants are part of the evidence, even if their words
        # scored less well than the main clause. Bound traversal and disclose gaps.
        pending=[hit]
        while pending:
            parent=pending.pop(0)
            for child in children[parent]:
                if child not in seen:
                    seen.add(child);family.append(child);pending.append(child)
        family.extend(x for x in clauses[hit].related_clause_ids if x not in seen)
        # Mark which clause matched and which only frame it, so the reader can tell the requirement found from the
        # headings and qualifiers returned around it.
        additions=[{**item(x),**({'match_rank':processed+1} if x==hit else {'context_for':hit})}
                   for x in family if x not in included]
        # A hit already returned as another hit's context gains its rank too, but only in a packet that still fits: an
        # in-place mark survived a later budget stop and pushed the final packet over budget (T2147-01: 422).
        marked=[{**row,'match_rank':processed+1} if row['clause_id']==hit and 'match_rank' not in row else row
                for row in packet['evidence']]
        attempt={**packet,'evidence':marked+additions}
        if size(attempt)>budget:
            # An oversized qualifier family is deferred, never trimmed: its hit is named for the clause reader with
            # its context warning, and the remaining hits still get their place (SET04-03: 15 of 21 judged questions
            # used to stop at the first family that did not fit, after about 7 of 10 hits).
            deferred={**packet,'omitted_due_to_budget':True,'required_context_omitted':True,
                      'deferred_clause_ids':[*packet.get('deferred_clause_ids',[]),hit]}
            deferred.setdefault('blocked_clause_id',hit)
            if size(deferred)>budget:
                packet.update(omitted_due_to_budget=True,required_context_omitted=True)
                break
            packet=deferred
            next_step=('Read blocked_clause_id and every deferred_clause_ids entry with read_spec_clause; their '
                       'governing context was not returned here.')
            if size({**packet,'next':next_step})<=budget:packet['next']=next_step
            processed+=1
            continue
        packet['evidence']=marked+additions;included.update(family);processed+=1
    if processed<len(ranked):packet['next_offset']=processed
    # A non-fitting family produces an actionable disclosure, not an empty
    # "no requirements" answer. It can be read through explicit clause paging.
    packet['token_count_upper_bound']=size(packet)
    for row in packet['evidence']:
        if any(r['kind']=='section' and r.get('target_section_ids') and r['identifier']!=row['section_number']
               for r in row.get('references',[])):
            packet['referenced_sections_not_fully_read']=True
    packet['token_count_upper_bound']=size(packet)
    if packet['token_count_upper_bound']>budget:raise ValueError('coverage metadata exceeds evidence budget')
    return packet
