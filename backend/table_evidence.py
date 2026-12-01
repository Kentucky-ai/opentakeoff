"""Version-bound identities for returned named table records, not interpretation."""
import copy
from reading.evidence import identity,digest
from sheet_image import _parse_key
from pathlib import Path


def stamp_tables(result,source_dir,expected_sources):
    result=copy.deepcopy(result);cache={}
    for match in result.get('matches') or []:
        sheet=match.get('sheet','');filename,page=_parse_key(sheet);filename=Path(filename).name
        if filename not in cache:cache[filename]=(sheet,identity(source_dir,sheet))
        source=cache[filename][1]
        if source is None:raise RuntimeError('Original table source is unavailable; indexed cells cannot be verified')
        if expected_sources.get(filename)!=source['source_sha256']:
            raise RuntimeError('Table source bytes no longer match the index; rebuild before using its cells')
        public={k:v for k,v in source.items()if k!='stat_signature'};public['page_ordinal']=page+1
        match['source_identity']=public
        row=match.get('row',{})
        payload=[public,match.get('title'),match.get('region'),match.get('kind'),row.get('key'),row.get('section'),row.get('all_cells',row.get('cells'))]
        row['evidence_id']='row_'+digest(payload)
        row['evidence_scope']='Returned named-cell observation; not OCR, column ownership or semantic certification'
    for sheet,source in cache.values():
        if source is not None and identity(source_dir,sheet)!=source:
            raise RuntimeError('Table source changed during reading; retry the current document')
    return result
