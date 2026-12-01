#!/usr/bin/env python3
"""Export source-pinned scan observations without committing PDFs or OCR text."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

from check_drawing_links_corpus import summarize


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('manifest','controls','before','after','work-root','sources','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args()
    manifest=json.loads(args.manifest.read_text());controls=json.loads(args.controls.read_text())
    before=summarize(args.before,manifest,controls);after=summarize(args.after,manifest,controls)
    failures=list(after['structural_failures']);pages=[]
    for entry in manifest['sources']:
        sha=entry['sha256'];folder=args.after/sha
        report=json.loads((folder/'report.json').read_text())
        if report['state']!='checked':raise ValueError('Source audit incomplete: '+entry['filename'])
        if report.get('engines',{}).get('ocr')!='on':raise ValueError('After snapshot is not OCR-enabled')
        if report.get('reader_timeouts_s',{}).get('ocr')!=180:raise ValueError('OCR validation budget differs')
        source=args.sources/entry['filename']
        if hashlib.sha256(source.read_bytes()).hexdigest()!=sha:raise ValueError('Original source changed')
        matches=list((args.work_root/'projects'/report['project_id']/'index/pages').glob(sha+'.v*'+report['reader_fingerprint']+'.json.gz'))
        if len(matches)!=1:raise ValueError('Current observation cache is missing or ambiguous')
        cache=matches[0];observations=json.loads(gzip.decompress(cache.read_bytes()))['pages']
        if [p['page']for p in observations]!=list(range(1,entry['pages']+1)):raise ValueError('Page inventory changed')
        graph=json.loads(gzip.decompress((folder/'graph.json.gz').read_bytes()))
        nodes=graph['source_links']['nodes']
        baseline=json.loads((args.before/sha/'report.json').read_text())
        if baseline.get('engines',{}).get('ocr')!='off':raise ValueError('Baseline is not the native-only campaign')
        for gap in baseline['source_issues']:
            if gap['reason']!='no_read_text':continue
            sheet=gap['sheet'];ordinal=int(sheet.rsplit('#',1)[1]) if '#' in sheet else 1
            page=observations[ordinal-1]
            labels=page.get('item_sources',[]);counts=Counter(labels)
            notes=[n for n in nodes if n['kind']=='note' and n['sheet']==sheet]
            engines=[{k:e[k] for k in ('engine','mode','status','reason','eligible','eligibility','words','tables','cells') if k in e}
                for e in page.get('reading',{}).get('engines',[])]
            pages.append({'filename':entry['filename'],'source_sha256':sha,'page':ordinal,
                'original_native_gap':True,'has_read_text':page.get('has_text',False),
                'word_observations':len(page.get('items',[])),'word_sources':dict(counts),
                'note_observations':len(notes),
                'ocr_notes_with_provenance':sum(n.get('recognition_status')=='ocr_unverified' for n in notes),
                'engines':engines,'compressed_observation_sha256':hashlib.sha256(cache.read_bytes()).hexdigest()})
    if after['checked_documents']!=len(manifest['sources']):failures.append({'kind':'missing_source_report'})
    if after['api_failed']:failures.append({'kind':'authenticated_delivery_failed'})
    if after['controls_passed']!=len(controls['checks']):failures.append({'kind':'selected_source_control_failed'})
    receipt={'schema':'opentakeoff.original_scan_audit.v1',
        'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        'controls_sha256':hashlib.sha256(args.controls.read_bytes()).hexdigest(),
        'before':before,'after':after,'original_native_gap_pages':pages,
        'original_gap_pages_with_read_text':sum(p['has_read_text']for p in pages),
        'original_gap_pages_total':len(pages),'validation_failures':failures,
        'paid_provider_calls':0,'recall_certified':False,'interpretation_complete':False,
        'limitations':['OCR-enabled validation uses a 180-second OCR budget; production default remains 30 seconds.',
            'Read text does not establish complete or accurate recognition, schedule reconstruction or tag applicability.',
            'Selected original-image controls and model projection checks do not establish live-model interpretation.',
            'Failed reader stages remain in source_issue_locations; no quantity or pricing writes.']}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({'documents':after['checked_documents'],'pages':after['pages'],
        'original_gap_pages_with_read_text':receipt['original_gap_pages_with_read_text'],
        'original_gap_pages_total':len(pages),'controls_passed':after['controls_passed'],
        'api_checks':after['api_checks'],'api_failed':after['api_failed'],'validation_failures':failures,
        'source_issues':after['source_issues']}))
    if failures:raise SystemExit(1)


if __name__=='__main__':main()
