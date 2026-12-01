#!/usr/bin/env python3
"""Judged lexical vs hybrid retrieval over an indexed project specification, through the production search path.

The answer key stays outside the checkout: a JSON object {query_id: {"question": str, "answers": [[section_number,
clause_text_prefix], ...]}} written by a person who read the book. Prefixes are matched with whitespace normalised.
The receipt holds questions, clause IDs, ranks and timings only, never source wording. No model providers are called;
the embedding model runs locally in the specification reader interpreter.
"""
from pathlib import Path
import argparse, json, os, statistics, sys, time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True, help='WORKSPACE_DIR holding projects/<id>')
    parser.add_argument('--project', required=True)
    parser.add_argument('--source-sha256', required=True)
    parser.add_argument('--answers', type=Path, required=True)
    parser.add_argument('--mode', choices=('lexical', 'hybrid'), required=True)
    parser.add_argument('--models', type=Path, help='local embedding model directory (hybrid)')
    parser.add_argument('--python', help='specification reader interpreter (hybrid)')
    parser.add_argument('--reranker', type=Path, help='local cross-encoder directory (hybrid, optional)')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    for path in (args.answers, args.output):
        if path.resolve().is_relative_to(ROOT):
            parser.error('Keep answer keys and receipts outside the checkout')
    os.environ.update(OTP_COLLAB_STORE='files', OTP_MULTI_REPLICA='0')
    os.environ.pop('DATABASE_URL', None)
    if args.mode == 'hybrid':
        if not (args.models and args.python):
            parser.error('hybrid needs --models and --python')
        os.environ.update(OTP_SPEC_EMBEDDING_MODEL_DIR=str(args.models), OTP_SPEC_PYTHON=args.python)
        if args.reranker:
            os.environ['OTP_SPEC_RERANKER_MODEL_DIR'] = str(args.reranker)
        else:
            os.environ.pop('OTP_SPEC_RERANKER_MODEL_DIR', None)
    else:
        os.environ.pop('OTP_SPEC_EMBEDDING_MODEL_DIR', None)
        os.environ.pop('OTP_SPEC_RERANKER_MODEL_DIR', None)
    sys.path.insert(0, str(ROOT / 'backend'))
    import config, store
    from specifications import service, storage
    config.WORKSPACE_DIR = args.workspace
    store.PROJECTS_DIR = args.workspace / 'projects'
    generation = storage.load(args.project, args.source_sha256)
    numbers = {s.id: s.number for s in generation.sections}
    norm = lambda text: ' '.join(str(text).split())
    key = json.loads(args.answers.read_text())
    rows = []
    for query_id, item in key.items():
        answers = set()
        for number, prefix in item['answers']:
            found = [c.id for c in generation.clauses
                     if numbers.get(c.section_id) == number and norm(c.text_raw).startswith(norm(prefix))]
            if not found:
                parser.error(f'{query_id}: no clause in {number} starts with the recorded prefix')
            answers.update(found)
        started = time.monotonic()
        reply = service.search(args.project, args.source_sha256, item['question'], budget=12000, limit=10)
        seconds = time.monotonic() - started
        # Rank = the matched hit (match_rank) whose returned family holds an answer clause.
        owner = {}
        for row in reply['evidence']:
            if 'match_rank' in row:
                owner[row['clause_id']] = row['match_rank']
        for row in reply['evidence']:
            if 'context_for' in row and row['context_for'] in owner:
                owner.setdefault(row['clause_id'], owner[row['context_for']])
        delivered = [c for c in answers if c in owner and owner[c] <= 10]
        ranks = sorted({owner[c] for c in delivered})
        rows.append({'id': query_id, 'question': item['question'], 'retrieval_mode': reply.get('retrieval_mode'),
                     'ranked_hits_delivered': min(reply['next_offset'] if reply['next_offset'] is not None
                                                  else reply['matched_candidates'], 10),
                     'deferred_hits': len(reply.get('deferred_clause_ids', [])),
                     'first_answer_rank': ranks[0] if ranks else None, 'answers_in_top10': len(delivered),
                     'answer_clauses': sorted(answers), 'seconds': round(seconds, 3)})
    hit = lambda k: sum(1 for r in rows if r['first_answer_rank'] and r['first_answer_rank'] <= k)
    summary = {'mode': args.mode + ('+rerank' if args.mode == 'hybrid' and args.reranker else ''), 'queries': len(rows), **{f'hit@{k}': hit(k) for k in (1, 3, 5, 10)},
               'mrr@10': round(sum(1 / r['first_answer_rank'] for r in rows if r['first_answer_rank']) / len(rows), 3),
               'answer_recall@10': round(sum(r['answers_in_top10'] for r in rows) / sum(len(r['answer_clauses']) for r in rows), 3),
               'median_seconds': statistics.median(r['seconds'] for r in rows),
               'mean_ranked_hits_delivered': round(statistics.mean(r['ranked_hits_delivered'] for r in rows), 2),
               'first_query_seconds': rows[0]['seconds'] if rows else None}
    args.output.write_text(json.dumps({'summary': summary, 'rows': rows}, indent=1))
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
