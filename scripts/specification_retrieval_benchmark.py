#!/usr/bin/env python3
"""Replay local retrieval over a private real-document generation, without an LLM.

Inputs are retained parser generations with exact version/code manifests. Raw
source excerpts/indexes must remain outside this checkout; metrics are sanitized.
This measures mechanics/latency, not independently judged construction accuracy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

CHECKOUT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CHECKOUT/'backend'))
from specifications.contracts import Generation
from specifications.pipeline import file_hash
from specifications import semantic, warm_runtime
from specifications.retrieval import candidates, evidence
from specifications.quotes import verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--generation', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--reranker', type=Path)
    parser.add_argument('--python', required=True)
    parser.add_argument('--query', action='append', required=True)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(CHECKOUT):
        parser.error('Private retrieval artifacts must be stored outside the repository')
    if not 1 <= len(args.query) <= 20 or any(not 1 <= len(q) <= 1000 for q in args.query):
        parser.error('Provide 1–20 queries of 1–1000 characters')
    generation = Generation.model_validate_json(args.generation.read_text())
    if file_hash(args.source) != generation.source_sha256:
        parser.error('Source bytes do not match the retained generation')
    args.output.mkdir(parents=True, exist_ok=True)
    report = {'schema': 'opentakeoff.spec_retrieval_benchmark.v1', 'source_sha256': generation.source_sha256,
              'generation_id': generation.id, 'original_pages': generation.page_count,
              'parser_code_snapshot': generation.parser_manifest.get('adapter_hashes'),
              'queries': [], 'generative_provider_calls': 0, 'independent_accuracy_evaluated': False}
    try:
        start = time.monotonic()
        manifest, calls = semantic.build(generation, args.output/'semantic', args.models, python=args.python)
        report.update(index_seconds=round(time.monotonic()-start, 3), inference_batches=len(calls),
                      index_reused_without_inference=not calls, windows=manifest['windows'],
                      missing_nonempty_clauses=manifest['clauses_without_windows_total'],
                      semantic_bundle_id=manifest['bundle_id'])
        for query in args.query:
            start = time.monotonic()
            lexical = candidates(generation, args.output/'lexical.sqlite', query)
            dense, state = semantic.dense(generation, args.output/'semantic', args.models, query, python=args.python)
            ranked = semantic.fuse(lexical, dense)
            if args.reranker:
                ranked = semantic.rerank(generation, ranked, args.reranker, query, python=args.python)
            packet = evidence(generation, args.output/'lexical.sqlite', query, ranked_ids=ranked, budget=8000)
            verified = 0
            for row in packet['evidence']:
                if 0 < len(row['text']) <= 4000:
                    verify(generation, row['clause_id'], row['text'], start_offset=0); verified += 1
            report['queries'].append({'query_sha256': hashlib.sha256(query.encode()).hexdigest(),
                'seconds': round(time.monotonic()-start, 3), 'semantic_state': state,
                'evidence': len(packet['evidence']), 'exact_quotes_verified': verified,
                'packet_utf8_bytes': len(json.dumps(packet, ensure_ascii=False, separators=(',', ':')).encode()),
                'required_context_omitted': packet['required_context_omitted']})
        if file_hash(args.source) != generation.source_sha256:
            raise ValueError('Source changed during replay')
        (args.output/'metrics.json').write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps(report, indent=2))
    finally:
        warm_runtime.close()


if __name__ == '__main__':
    main()
