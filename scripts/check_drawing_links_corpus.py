#!/usr/bin/env python3
"""Check manually inspected original-page controls and export metadata-only receipts.

Lexical discovery counts never become ground truth. Controls name their original
source/page and small exact expectations; full PDFs and full graphs remain local.
"""
from __future__ import annotations
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path


def selected(node, selector, filename):
    sheet=filename if selector.get('page')==1 else filename+'#'+str(selector.get('page'))
    if selector.get('page') and node.get('sheet') != sheet:
        return False
    for key, value in selector.items():
        if key == 'page': continue
        if key == 'source_heading':
            if not any(h.get('text')==value for h in node.get('source_headings',[])):return False
        elif key == 'text_contains':
            if value not in node['text']: return False
        elif key == 'text_endswith':
            if not node['text'].endswith(value): return False
        elif node.get(key) != value: return False
    return True


def evaluate(index, controls, filename):
    nodes = {n['id']: n for n in index['nodes']}
    results = []
    for control in controls:
        matches = [n for n in nodes.values() if selected(n, control['selector'], filename)]
        count = len(matches)
        ok = count == control['count'] if 'count' in control else count >= control.get('minimum', 1)
        if control.get('edge'):
            spec = control['edge']; found = []
            for edge in index['links']:
                if edge['source'] not in {n['id'] for n in matches}: continue
                if any(edge.get(k) != v for k,v in spec.items() if k != 'target'): continue
                if 'target' in spec and not any(selected(nodes[t], spec['target'], filename) for t in edge['targets']): continue
                found.append(edge)
            ok = ok and (len(found) == control['edges_count'] if 'edges_count' in control
                         else len(found) >= control.get('edges_minimum', 1))
            if control.get('all_sources_have_edge'):
                ok = ok and {n['id'] for n in matches} <= {e['source'] for e in found}
        results.append({'id': control['id'], 'passed': ok, 'matching_nodes': count})
    return results


def summarize(root, manifest, controls):
    documents=[];observations=Counter();issues=Counter();failures=[]
    for source in manifest['sources']:
        directory=root/source['sha256']; path=directory/'report.json'
        if not path.exists():
            failures.append({'sha256':source['sha256'],'reason':'missing_report'});continue
        report=json.loads(path.read_text())
        if report['state'] != 'checked':
            failures.append({'sha256':source['sha256'],'reason':'worker_failed'});continue
        if report['sha256'] != source['sha256'] or report['pages'] != source['pages']:
            failures.append({'sha256':source['sha256'],'reason':'source_inventory_mismatch'})
        graph=json.loads(gzip.decompress((directory/'graph.json.gz').read_bytes()))
        applicable=[c for c in controls['checks'] if c['sha256']==source['sha256']]
        results=evaluate(graph['source_links'],applicable,source['filename'])
        observations.update(report['counts'])
        for issue in report['source_issues']:issues[issue.get('engine','native')+':'+issue.get('reason','unknown')]+=1
        failures.extend({'sha256':source['sha256'],**f} for f in report['structural_failures'])
        documents.append({k:report[k] for k in ['filename','sha256','pages','counts','relationships','note_reference_status',
            'model_paragraphs_delivered','model_paragraphs_explicitly_omitted','api_checks','reader_fingerprint','relationship_fingerprint']} |
            {'source_issue_count':len(report['source_issues']), 'source_issue_locations':report['source_issues'],
             'large_target_model_checks':report.get('large_target_model_checks',0),
             'large_target_explicit_omissions':report.get('large_target_explicit_omissions',0),
             'large_root_explicit_omissions':report.get('large_root_explicit_omissions',0),
             'target_pagination_supported':report.get('target_pagination_supported',False),
             'large_target_api_checked':report.get('large_target_api_checked',False),
             'engine_commit':report.get('engine_commit'), 'observation_cache':report.get('observation_cache'),
             'engines':report.get('engines'), 'ocr_notes_with_provenance':report.get('ocr_notes_with_provenance',0),
             'reader_timeouts_s':report.get('reader_timeouts_s'),
             'graph_forced_rebuild':report.get('graph_forced_rebuild',False), 'controls':results})
    return {'documents':documents,'checked_documents':len(documents),'pages':sum(d['pages'] for d in documents),
        'observations':dict(observations),'source_issues':dict(issues),'structural_failures':failures,
        'api_checks':sum(len(d['api_checks']) for d in documents),
        'api_failed':sum(not c['ok'] for d in documents for c in d['api_checks']),
        'model_paragraphs_delivered':sum(d['model_paragraphs_delivered'] for d in documents),
        'model_paragraphs_explicitly_omitted':sum(d['model_paragraphs_explicitly_omitted'] for d in documents),
        'ocr_notes_with_provenance':sum(d['ocr_notes_with_provenance'] for d in documents),
        'large_target_model_checks':sum(d['large_target_model_checks'] for d in documents),
        'large_target_explicit_omissions':sum(d['large_target_explicit_omissions'] for d in documents),
        'large_root_explicit_omissions':sum(d['large_root_explicit_omissions'] for d in documents),
        'observation_cache_modes':dict(Counter((d.get('observation_cache') or {}).get('mode','initial_reader_run') for d in documents)),
        'controls_passed':sum(c['passed'] for d in documents for c in d['controls']),
        'controls_total':sum(len(d['controls']) for d in documents)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--controls',type=Path,required=True)
    parser.add_argument('--before',type=Path,required=True)
    parser.add_argument('--after',type=Path,required=True)
    parser.add_argument('--observation-import-snapshot',type=Path,
        help='Optional earlier replay recording original cache imports; verify byte-identical cache lineage')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();manifest=json.loads(args.manifest.read_text());controls=json.loads(args.controls.read_text())
    before=summarize(args.before,manifest,controls);after=summarize(args.after,manifest,controls)
    if args.observation_import_snapshot:
        origins=Counter()
        for document in after['documents']:
            imported=json.loads((args.observation_import_snapshot/document['sha256']/'report.json').read_text())['observation_cache']
            current=document.get('observation_cache') or {}
            if any(imported.get(k)!=current.get(k) for k in (
                    'compressed_observation_sha256','extraction_inputs_sha256','source_sha256')):
                after['structural_failures'].append({'kind':'observation_lineage_mismatch','sha256':document['sha256']})
            current['original_cache_mode']=imported['mode'];origins[imported['mode']]+=1
        after['observation_origin_modes']=dict(origins)
    receipt={'schema':'opentakeoff.notes_tags_corpus_comparison.v1',
        'manifest_sha256':hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        'controls_sha256':hashlib.sha256(args.controls.read_bytes()).hexdigest(),
        'before':before,'after':after,'paid_provider_calls':0,'recall_certified':False,'interpretation_complete':False,
        'limitations':['Original-page controls are selected examples, not a census of every tag or note.',
            'Reader modes are recorded per document; source reading failures remain visible.',
            'API and model-visible projection checks do not prove live LLM interpretation.',
            'Resolved identity is not verified applicability or a counted takeoff instance.']}
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({name:{k:v for k,v in summary.items() if k!='documents'} for name,summary in [('before',before),('after',after)]}))
    if (after['structural_failures'] or after['api_failed'] or after['controls_passed']!=len(controls['checks'])
            or not all(d['target_pagination_supported'] for d in after['documents'])):raise SystemExit(1)


if __name__=='__main__':main()
