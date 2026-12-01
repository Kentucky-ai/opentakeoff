#!/usr/bin/env python3
"""Profile whole original specification books with reproducible, hash-pinned inputs.

PDFs, raw generations, progress and profiles must stay outside the checkout.
Run the same manifest, reader environment and worker count for each code version.
Poppler comparisons are extraction diagnostics, not independent accuracy labels.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import cProfile
import hashlib
import io
import json
from pathlib import Path
import pstats
import re
import subprocess
import sys
import time
import traceback
import unicodedata

ROOT=Path(__file__).resolve().parents[1]


def write_json(path, value):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n')


def compare_text(generation, reference):
    """Count matched word occurrences per page; never let duplicates inflate recall."""
    tokenize=lambda text:Counter(re.findall(r"\w+(?:[.,]\d+)*",text.casefold()))
    extracted=defaultdict(Counter)
    for block in generation.blocks:
        # Reconciled blocks may retain multiple citations for the same page.
        for page in {c.page_ordinal for c in block.citations}:
            extracted[page].update(tokenize(block.text_raw))
    chunks=reference.read_text().split('\f')
    if chunks and not chunks[-1].strip():chunks.pop()
    if len(chunks)!=generation.page_count:raise ValueError('reference must account for every original page')
    pages=[]
    for ordinal,text in enumerate(chunks,1):
        expected=tokenize(text);total=expected.total()
        corrupt=text.count('\ufffd')+sum(unicodedata.category(c) in {'Cc','Cs'}
            and c not in '\t\r\n' for c in text)
        pages.append({'page':ordinal,'reference_words':total,
                      'matched_words':(expected & extracted[ordinal]).total(),
                      'extracted_words':extracted[ordinal].total(),
                      'reference_available':bool(total),
                      'reference_character_mapping_unreliable':corrupt/max(1,len(text))>.01})
    total=sum(p['reference_words'] for p in pages)
    matched=sum(p['matched_words'] for p in pages)
    comparable=[p for p in pages if p['reference_available'] and not p['reference_character_mapping_unreliable']]
    comparable_total=sum(p['reference_words'] for p in comparable)
    comparable_matched=sum(p['matched_words'] for p in comparable)
    return {'method':'Poppler layout word-occurrence overlap by original page',
            'independent_accuracy_evaluated':False,'reference_words':total,
            'matched_words':matched,'word_overlap':matched/total if total else None,
            'comparable_pages':len(comparable),'comparable_reference_words':comparable_total,
            'comparable_matched_words':comparable_matched,
            'comparable_word_overlap':comparable_matched/comparable_total if comparable_total else None,
            'pages':pages}


def compare_headings(generation, controls):
    """Check visually reviewed titles on their original pages without storing text."""
    checks=[]
    for control in controls:
        ordinal=control['page'];expected=control['expected_title_sha256']
        if (type(ordinal) is not int or not 1<=ordinal<=generation.page_count
                or not re.fullmatch(r'[a-f0-9]{64}',expected)):
            raise ValueError('invalid original-page heading control')
        page_ids=set(generation.pages[ordinal-1].block_ids)
        candidates=[section for section in generation.sections
            if re.sub(r'\s|-','',section.number or '')==control['number']
            and page_ids.intersection(section.block_ids)]
        observed=[hashlib.sha256(re.sub(r'[^A-Z0-9]+',' ',section.title.upper()).strip().encode()).hexdigest()
                  for section in candidates]
        checks.append({'page':ordinal,'number':control['number'],
                       'expected_title_sha256':expected,'candidate_title_sha256':observed,
                       'matched':expected in observed})
    return {'scope':'assistant visual heading controls; not independent whole-document accuracy',
            'controls':len(checks),'matched':sum(check['matched'] for check in checks),'checks':checks}


def run_book(args, row):
    sys.path.insert(0,str(args.checkout/'backend'))
    from specifications.pipeline import parse, file_hash

    source=args.sources/(row['id']+'.pdf')
    if file_hash(source)!=row['sha256']:raise ValueError('original source hash mismatch')
    output=args.output/row['id'];output.mkdir(parents=True,exist_ok=True)
    events=[];started=time.monotonic();profile=cProfile.Profile()
    def progress(event):
        events.append({**event,'elapsed_seconds':round(time.monotonic()-started,3)})
        write_json(output/'progress.json',events)
    try:
        profile.enable()
        generation,report=parse(source,args.cache,python=args.python,models=args.models,
            timeout=args.timeout,batch_size=args.batch_size,progress=progress)
        profile.disable();elapsed=time.monotonic()-started
        if generation.page_count!=row['pages']:raise ValueError('original page count differs from manifest')
        (output/'generation.json').write_text(generation.model_dump_json())
        engine_seconds=defaultdict(float)
        for call in report['calls']:engine_seconds[call['engine']]+=call['seconds']
        metrics={'schema':'opentakeoff.spec_corpus_book.v1','id':row['id'],
            'source_sha256':row['sha256'],'source_bytes':generation.source_bytes,
            'generation_id':generation.id,'elapsed_seconds':elapsed,
            'engine_seconds':dict(engine_seconds),'batch_size':args.batch_size,
            'ocr_batch_limit':report.get('ocr_batch_limit',min(args.batch_size,8)),
            'pages':generation.page_count,'blocks':len(generation.blocks),
            'characters':sum(len(b.text_raw) for b in generation.blocks),
            'sections':len(generation.sections),'clauses':len(generation.clauses),
            'page_states':dict(Counter(p.status for p in generation.pages)),
            'coverage':generation.coverage(),'parser_manifest':generation.parser_manifest,
            'report':report,'generative_provider_calls':0,'independent_accuracy_evaluated':False}
        if args.reference_text_dir:
            metrics['text_comparison']=compare_text(generation,args.reference_text_dir/(row['id']+'.txt'))
        if args.heading_controls:
            controls=[control for control in json.loads(args.heading_controls.read_text()) if control['id']==row['id']]
            if not controls:raise ValueError('no heading controls for corpus source')
            metrics['heading_controls']=compare_headings(generation,controls)
        write_json(output/'metrics.json',metrics)
    except Exception:
        profile.disable();(output/'error.txt').write_text(traceback.format_exc())
        raise
    finally:
        profile.dump_stats(str(output/'profile.pstats'))
        stream=io.StringIO()
        pstats.Stats(profile,stream=stream).strip_dirs().sort_stats('cumulative').print_stats(80)
        (output/'profile.txt').write_text(stream.getvalue())


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--sources',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--cache',type=Path)
    parser.add_argument('--checkout',type=Path,default=ROOT)
    parser.add_argument('--python',required=True)
    parser.add_argument('--models',type=Path,required=True)
    parser.add_argument('--batch-size',type=int,default=32)
    parser.add_argument('--timeout',type=float,default=240)
    parser.add_argument('--workers',type=int,choices=(1,2,3,4),default=1)
    parser.add_argument('--expected-projects',type=int,default=30)
    parser.add_argument('--reference-text-dir',type=Path)
    parser.add_argument('--heading-controls',type=Path,help='Hash-only original-page visual controls')
    parser.add_argument('--book',help=argparse.SUPPRESS)
    args=parser.parse_args()
    args.checkout=args.checkout.resolve();args.output=args.output.resolve()
    args.cache=(args.cache or args.output/'cache').resolve()
    for path in (args.sources,args.output,args.cache):
        if path.resolve().is_relative_to(ROOT) or path.resolve().is_relative_to(args.checkout):
            parser.error('Original PDFs and raw artifacts must remain outside both checkouts')
    rows=json.loads(args.manifest.read_text())
    if (len(rows)!=args.expected_projects or len({r['id'] for r in rows})!=len(rows)
            or len({r['sha256'] for r in rows})!=len(rows)):
        parser.error('Manifest must contain the expected number of distinct projects and sources')
    if any(not re.fullmatch(r'[A-Za-z0-9_-]+',r['id']) for r in rows):
        parser.error('Invalid corpus project ID')
    args.output.mkdir(parents=True,exist_ok=True)
    if args.book:
        run_book(args,next(row for row in rows if row['id']==args.book))
        return
    # A fresh output/cache is intentional: reruns cannot silently mix measurements
    # or reuse raw checkpoints while being reported as cold performance.
    if any((args.output/row['id']/'metrics.json').exists() for row in rows) or args.cache.exists():
        parser.error('Use a fresh output and cache for a cold corpus measurement')
    started=time.monotonic()
    def invoke(row):
        output=args.output/row['id'];output.mkdir(exist_ok=True)
        with (output/'run.log').open('w') as log:
            result=subprocess.run([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:],
                                   '--book',row['id']],stdout=log,stderr=subprocess.STDOUT)
        print(json.dumps({'id':row['id'],'exit_code':result.returncode}),flush=True)
        return {'id':row['id'],'exit_code':result.returncode}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results=list(pool.map(invoke,sorted(rows,key=lambda row:-row['bytes'])))
    write_json(args.output/'corpus.json',{'schema':'opentakeoff.spec_corpus_run.v1',
        'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        'workers':args.workers,'batch_size':args.batch_size,
        'schedule':'descending_source_bytes',
        'elapsed_seconds':time.monotonic()-started,'results':results})
    if any(result['exit_code'] for result in results):raise SystemExit(1)


if __name__=='__main__':main()
