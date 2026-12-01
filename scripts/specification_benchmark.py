#!/usr/bin/env python3
"""Real-document local parser replay. Sources and raw text stay outside git.

Outputs a private canonical generation and a separate sanitized metrics report.
This measures source reading, not independently verified whole-project recall.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from specifications.pipeline import parse


def pages(value):
    out=[]
    for part in value.split(','):
        if '-' in part:
            a,b=map(int,part.split('-',1));out.extend(range(a,b+1))
        else:out.append(int(part))
    if not out or any(n<1 for n in out):raise argparse.ArgumentTypeError('positive page ranges required')
    return sorted(set(out))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source',type=Path,required=True)
    ap.add_argument('--pages',type=pages)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--cache',type=Path,required=True)
    ap.add_argument('--python',required=True)
    ap.add_argument('--models',type=Path)
    ap.add_argument('--timeout',type=float,default=180)
    ap.add_argument('--batch-size',type=int,default=32)
    args=ap.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    started=time.monotonic()
    events=[]
    doc,report=parse(args.source,args.cache,python=args.python,models=args.models,
        selected_pages=args.pages,timeout=args.timeout,batch_size=args.batch_size,progress=events.append)
    (args.output/'generation.json').write_text(doc.model_dump_json(indent=2))
    selected=args.pages or list(range(1,doc.page_count+1))
    summary={'schema':'opentakeoff.spec_benchmark.v1','source_sha256':doc.source_sha256,
        'source_bytes':doc.source_bytes,'generation_id':doc.id,'original_pages':doc.page_count,
        'requested_pages':selected,'requested_page_states':{str(p.ordinal):{'route':p.route,'status':p.status,
            'errors':p.errors,'quality_flags':p.quality_flags} for p in doc.pages if p.ordinal in selected},
        'blocks':len(doc.blocks),'characters':sum(len(b.text_raw) for b in doc.blocks),
        'tables':sum(bool(b.table_cells) for b in doc.blocks),'elapsed_seconds':round(time.monotonic()-started,3),
        'parser_calls':report['calls'],'checkpoint_hits':sum(e.get('cached',False) for e in events),
        'versions':doc.parser_manifest['versions'],'coverage':doc.coverage(),
        'interpretation_evaluated':False,'independent_accuracy_evaluated':False}
    (args.output/'metrics.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps({k:summary[k] for k in ('generation_id','blocks','characters','elapsed_seconds','checkpoint_hits','requested_page_states')},indent=2))


if __name__=='__main__':main()
