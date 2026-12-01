#!/usr/bin/env python3
"""Prefetch selected-page checkpoints using the real bounded specification parser.

This is external-corpus benchmark tooling, not the application's job scheduler.
The full-book parser can resume the verified checkpoints. Prefetch receipts must
be included when reporting work; a resumed run is not a cold latency measurement.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from specifications.pipeline import parse,file_hash


@contextmanager
def worker_slot(directory):
    if directory is None:
        yield
        return
    directory.mkdir(parents=True,exist_ok=True)
    held=None
    try:
        while held is None:
            for i in range(4):
                stream=(directory/f'{i}.lock').open('a')
                try:
                    fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    held=stream
                    break
                except BlockingIOError:stream.close()
            if held is None:time.sleep(.2)
        yield
    finally:
        if held:
            fcntl.flock(held,fcntl.LOCK_UN)
            held.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('--groups',type=Path,required=True,help='JSON list of explicit original page lists')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cache',type=Path,required=True)
    parser.add_argument('--models',type=Path,required=True)
    parser.add_argument('--python',required=True)
    parser.add_argument('--workers',type=int,choices=(1,2,3),default=1)
    parser.add_argument('--worker-slots',type=Path,help='Optional shared four-slot benchmark semaphore')
    parser.add_argument('--timeout',type=float,default=240)
    args=parser.parse_args()
    for path in (args.source,args.output,args.cache,args.worker_slots):
        if path is not None and path.resolve().is_relative_to(ROOT):
            parser.error('Raw corpus and benchmark artifacts must stay outside the checkout')
    if file_hash(args.source)!=args.sha256:parser.error('original source SHA-256 mismatch')
    groups=json.loads(args.groups.read_text())
    if (not isinstance(groups,list) or not groups
            or any(not isinstance(g,list) or not 1<=len(g)<=8
                or any(type(n) is not int or n<1 for n in g) or g!=sorted(set(g)) for g in groups)):
        parser.error('each group must contain one to eight sorted unique positive original pages')
    flattened=[n for group in groups for n in group]
    if len(flattened)!=len(set(flattened)):parser.error('page groups must not overlap')
    args.output.mkdir(parents=True,exist_ok=True)
    def run(item):
        index,group=item
        with worker_slot(args.worker_slots):
            start=time.monotonic()
            generation,report=parse(args.source,args.cache,python=args.python,models=args.models,
                selected_pages=group,batch_size=32,timeout=args.timeout)
            if generation.source_sha256!=args.sha256:raise ValueError('source changed during prefetch')
            result={'scope':'selected-page checkpoint prefetch, not a full-book run',
                'source_sha256':args.sha256,'selected_original_pages':group,
                'elapsed_seconds':time.monotonic()-start,'calls':report['calls'],
                'selected_page_states':{str(p.ordinal):p.status for p in generation.pages if p.ordinal in group},
                'ocr_batch_limit':report['ocr_batch_limit'],'generative_provider_calls':0}
            (args.output/f'{index:04d}.json').write_text(json.dumps(result,indent=2)+'\n')
            print(json.dumps({'group':index,'pages':group,'seconds':round(result['elapsed_seconds'],3)}),flush=True)
            return result
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results=list(pool.map(run,enumerate(groups)))
    (args.output/'receipt.json').write_text(json.dumps({'scope':'checkpoint prefetch campaign',
        'source_sha256':args.sha256,'groups':len(results),
        'selected_pages':len(flattened),'workers':args.workers,
        'shared_worker_slots':args.worker_slots is not None,
        'generative_provider_calls':0},indent=2)+'\n')


if __name__=='__main__':main()
