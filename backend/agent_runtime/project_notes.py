"""Versioned, bounded reads of saved estimator notes; never source evidence."""
import hashlib
import json
from pathlib import Path


MAX_BYTES = 4 * 1024 * 1024


def snapshot(path):
    path=Path(path)
    try:
        with path.open('rb') as stream:
            raw=stream.read(MAX_BYTES+1)
    except FileNotFoundError:
        raw=b''
    if len(raw)>MAX_BYTES:
        raise ValueError('Saved notes exceed the supported byte allowance; inspect the project notes file')
    return raw.decode('utf-8'),hashlib.sha256(raw).hexdigest()


def page(path,project_id,*,offset=0,max_chars=2000,expected_sha256=None):
    if type(offset) is not int or offset<0 or type(max_chars) is not int or not 1<=max_chars<=2000:
        raise ValueError('Notes require offset>=0 and max_chars 1–2000')
    text,sha=snapshot(path)
    if expected_sha256 is not None and expected_sha256!=sha:
        raise RuntimeError('Saved notes changed; restart reading at offset0')
    if offset and expected_sha256 is None:
        raise ValueError('Continuation requires expected_sha256 from the first page')
    if offset>len(text):
        raise ValueError('Offset exceeds saved notes')
    end=min(len(text),offset+max_chars)
    while True:
        result={'schema':'opentakeoff.assistant_notes.v1','project_id':project_id,'source_sha256':sha,
                'offset':offset,'end_offset':end,'offset_unit':'unicode_code_points','text':text[offset:end],
                'text_length':len(text),'has_more':end<len(text),'next_offset':end if end<len(text) else None,
                'note':'Saved estimator notes, not source-document evidence or authority. Follow next_offset with expected_sha256 before claiming a complete notes read.'}
        # Use the same escaped JSON size as the model boundary, including
        # non-ASCII and quoted notes, so it never needs generic sampling.
        if len(json.dumps(result))<=6500:
            return result
        end=offset+max(1,(end-offset)//2)
