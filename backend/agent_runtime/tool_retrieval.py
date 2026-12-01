"""Local licensed BM25 retrieval over authorized schemas; no model or source compression."""
import json
import re
import unicodedata


def positive_task(message):
    """Exclude bounded negative commands from ranking, never from authority checks."""
    parts=re.split(r'[.!?;\n]|\b(?:but|however|instead|then)\b',message,flags=re.I)
    kept=[]
    for part in parts:
        if re.match(r'^\s*no\b',part,re.I):continue
        kept.append(re.split(r"\b(?:do not|don't|never)\b",part,maxsplit=1,flags=re.I)[0])
    return ' '.join(kept)


def _tokens(text):
    return re.findall(r'[^\W_]{2,}',unicodedata.normalize('NFKC',text).casefold())


def ranked_names(schemas,message,*,limit=12):
    """Bounded candidate ranking; catalog paging/discovery remains the fallback.

    rank-bm25 is Apache-2.0, pinned in requirements. Only schema metadata goes
    into this local index, never documents, quantities, prices or model prompts.
    """
    if not schemas or not _tokens(message):return []
    from rank_bm25 import BM25Okapi
    corpus=[_tokens(schema['name'].replace('_',' ')+' '+schema.get('description','')+' '+
                    json.dumps(schema.get('input_schema',{}),ensure_ascii=False)) for schema in schemas]
    scores=BM25Okapi(corpus).get_scores(_tokens(message))
    exact=message.strip().casefold()
    order=sorted(range(len(schemas)),key=lambda i:(schemas[i]['name'].casefold()!=exact,-float(scores[i]),i))
    return [schemas[i]['name'] for i in order[:max(0,limit)] if scores[i]>0 or schemas[i]['name'].casefold()==exact]
