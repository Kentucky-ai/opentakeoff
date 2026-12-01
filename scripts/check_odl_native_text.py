"""Compare native reader output with PDFium without printing source document text.

Run with the isolated specification interpreter (pypdfium2 required).
This checks token recovery and page-relative citation bounds, not table semantics.
"""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from specifications.adapters.opendataloader import adapt
from specifications.contracts import Page


def check(source,raw_path,pages,minimum=.99):
    import pypdfium2 as pdfium
    source=Path(source)
    sha=hashlib.sha256(source.read_bytes()).hexdigest()
    raw=json.loads(Path(raw_path).read_text())
    frames=[];references={}
    with pdfium.PdfDocument(str(source)) as document:
        for ordinal in pages:
            page=document[ordinal-1]
            try:
                width,height=page.get_size()
                text=page.get_textpage()
                try:references[ordinal]=text.get_text_range()
                finally:text.close()
                frames.append(Page(ordinal=ordinal,width_points=width,height_points=height,
                                   route='native',route_reasons=('native_regression_check',),status='pending'))
            finally:page.close()
    blocks,errors=adapt(raw,sha,frames)
    assert not errors,errors
    observed=defaultdict(list)
    for block in blocks:
        assert all(citation.reader=='opendataloader' for citation in block.citations)
        observed[block.citations[0].page_ordinal].append(block.text_raw)
    tokens=lambda text:Counter(re.findall(r'\w+',text.casefold()))
    results=[]
    for page in pages:
        reference=tokens(references[page]);actual=tokens(' '.join(observed[page]))
        count=sum(reference.values());recovered=sum((reference&actual).values())
        assert count>=10,{'page':page,'reason':'insufficient independent native text'}
        recall=recovered/count
        assert recall>=minimum,{'page':page,'token_recall':recall}
        results.append(dict(page=page,reference_tokens=count,recovered_tokens=recovered,token_recall=recall))
    return dict(source_sha256=sha,pages=results,blocks=len(blocks),adapter_errors=0,
                limitation='Token recovery and validated citation bounds; table semantics ungraded')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--raw',type=Path,required=True)
    parser.add_argument('--pages',type=int,nargs='+',required=True)
    args=parser.parse_args()
    print(json.dumps(check(args.source,args.raw,args.pages),sort_keys=True))
