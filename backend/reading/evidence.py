"""Content-addressed drawing observations, not semantic/OCR certification."""
import hashlib
import json
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def identity(source_dir, sheet):
    from sheet_image import _parse_key
    filename, page = _parse_key(sheet)
    path=Path(source_dir)/Path(filename).name
    if not path.is_file():
        return None
    before=path.stat()
    signature=lambda s:(s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    key=(str(path),signature(before))
    digest_hex=_HASHES.get(key)
    if digest_hex is None:
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
        after=path.stat()
        if signature(before)!=signature(after):raise ValueError('Source changed while reading; retry against the current document')
        digest_hex=h.hexdigest()
        if len(_HASHES)>4096:
            _HASHES.clear()
        _HASHES[key]=digest_hex
    return {'source_sha256':digest_hex,'filename':Path(filename).name,'page_ordinal':page+1,
            'stat_signature':signature(before)}


# The bytes' hash by path and full stat signature (inode, size, mtime, ctime: any write changes ctime): every read tool
# re-hashed the whole source PDF, several times a call (benchmark 2026-10-26)
_HASHES: dict = {}


def stamp(result, source):
    if source is None:
        result['source_identity']={'status':'unavailable','verified_original':False}
        return result
    result['source_identity']={k:v for k,v in source.items()if k!='stat_signature'}
    result['source_identity'].update(status='current_original',verified_original=True,
        meaning='Identity of original bytes only; does not certify OCR, interpretation or complete source coverage.')
    for line in result.get('lines',[]):
        line['evidence_id']='line_'+digest([source['source_sha256'],source['page_ordinal'],line.get('text'),line.get('bbox')])
    return result
