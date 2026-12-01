"""Exact, version-bound JSON fragments for a single oversized saved record."""
import hashlib
import json
import re


def serialize(record):
    text = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return text, hashlib.sha256(text.encode('utf-8')).hexdigest()


def validate(offset, max_chars, expected_sha256):
    if offset is not None and (type(offset) is not int or offset < 0):
        raise ValueError('record_text_offset must be a nonnegative integer')
    if type(max_chars) is not int or not 1 <= max_chars <= 2000:
        raise ValueError('record_text_chars must be between 1 and 2000')
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or
                                       not re.fullmatch(r'[a-f0-9]{64}', expected_sha256)):
        raise ValueError('expected_record_sha256 must be a SHA256 digest')
    if expected_sha256 is not None and offset is None:
        raise ValueError('expected_record_sha256 requires record_text_offset')
    if offset and expected_sha256 is None:
        raise ValueError('Record text continuation requires expected_record_sha256')


def recovery(tool, arguments, record):
    _, sha = serialize(record)
    return {'name': tool, 'arguments': {**arguments, 'record_text_offset': 0,
                                       'expected_record_sha256': sha}}


def page(record, envelope, tool, arguments, *, offset, max_chars=2000,
         expected_sha256=None, budget=7000, offset_argument='offset'):
    validate(offset, max_chars, expected_sha256)
    text, sha = serialize(record)
    if expected_sha256 is not None and sha != expected_sha256:
        raise RuntimeError('Saved record changed; reread the current record before continuing')
    if offset is None or offset >= len(text):
        raise ValueError('Record text offset is outside the serialized record')
    end = min(len(text), offset + max_chars)
    while True:
        more_text = end < len(text)
        next_record = envelope['offset'] + 1
        more_records = next_record < envelope['total']
        result = {**envelope, 'records': [],
                  'record_text': {'encoding': 'json', 'sha256': sha, 'text': text[offset:end],
                                  'offset_unit': 'unicode_code_points', 'offset': offset,
                                  'end_offset': end, 'total_chars': len(text), 'has_more': more_text},
                  'has_more': more_text or more_records,
                  'next_offset': envelope['offset'] if more_text else next_record if more_records else None,
                  'coverage': {**envelope.get('coverage', {}), 'complete': False},
                  'record_text_notice': 'This is an exact JSON fragment of one saved record, not a complete record or independent source verification. '
                      'Read fragments in offset order and follow next_tool, which binds continuation to the same record hash. '
                      'Interpret the whole record only after all fragments arrive; unfinished fragments do not establish absence or complete scope.'}
        if more_text:
            result['next_tool'] = {'name': tool, 'arguments': {**arguments, 'record_text_offset': end,
                'record_text_chars': max_chars, 'expected_record_sha256': sha}}
        elif more_records:
            result['next_tool'] = {'name': tool, 'arguments': {**arguments, offset_argument: next_record}}
        if len(json.dumps(result, ensure_ascii=True, separators=(',', ':'))) + 256 <= budget:
            return result
        if end - offset <= 1:
            raise ValueError('Record metadata exceeds the response allowance; inspect it in the UI')
        end = offset + max(1, (end - offset) // 2)
