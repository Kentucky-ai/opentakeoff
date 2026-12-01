"""Bounded grouped-mark identities; shared grammar with the canvas matcher."""
import json
from pathlib import Path
import re

GRAMMAR=json.loads((Path(__file__).resolve().parents[1]/'frontend/src/lib/groupedMarkGrammar.json').read_text())
FIRST=re.compile(GRAMMAR['first'])
SEPARATOR=re.compile(GRAMMAR['separator'])
CANDIDATE=re.compile(GRAMMAR['candidate'])


def key(text):
    return re.sub(r'[\s-]+','',str(text or '').strip().upper())


def expand(text):
    raw=re.sub('[\u2010-\u2015\u2212]','-',str(text or '').strip().upper())
    fallback=[key(raw)] if key(raw) else []
    if len(raw)>GRAMMAR['maximum_text_length']:return fallback
    match=FIRST.fullmatch(raw)
    if not match:return fallback
    prefix=key(match[1]);first=match[2];width=len(first) if first.startswith('0') else 0
    previous=int(first);out=[prefix+first];parts=SEPARATOR.split(match[3])
    if previous>2**53-1:return fallback
    if parts[0] or len(parts)%2!=1:return fallback
    for i in range(1,len(parts),2):
        separator=parts[i];token=key(parts[i+1])
        suffix=token[len(prefix):] if token.startswith(prefix) else token
        if not re.fullmatch('[0-9]+',suffix):return fallback
        number=int(suffix)
        if number>2**53-1:return fallback
        interval=separator in ('THROUGH','THRU','TO')
        if interval and (number<previous or number-previous>=GRAMMAR['maximum_members']):return fallback
        start=previous+1 if interval else number
        for n in range(start,number+1):
            out.append(prefix+str(n).zfill(width))
            if len(out)>GRAMMAR['maximum_members']:return fallback
        previous=number
    return list(dict.fromkeys(out))


def matches(text,needle):
    wanted=key(needle)
    # every member of a grouped mark carries digits ("W1 THRU W5"): a needle without one is never a member, and plan
    # search called this on every line of every page (benchmark 2026-10-26: 92k calls, 0.7 s of a question's prefetch)
    if not any(c.isdigit() for c in wanted):
        return
    for match in CANDIDATE.finditer(text.upper()):
        start,end=match.span()
        if (start and text[start-1].isalnum()) or (end<len(text) and text[end].isalnum()):continue
        if re.match(r'\.\d',text[end:]):continue
        members=expand(match[0])
        if len(members)>1 and wanted in members:yield start,end
