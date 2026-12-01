#!/usr/bin/env python3
"""Pool judged retrieval receipts across books and compare two configurations question by question.

Each --a/--b argument is one receipt written by specification_judged_retrieval_eval.py for one book; pass the books in
the same order for both sides. The comparison is paired (the same question under both configurations), so a book's
difficulty cancels out. The 95% interval on the MRR@10 difference comes from a seeded paired bootstrap over questions;
an interval that includes zero means the judged set cannot tell the two configurations apart.
"""
from pathlib import Path
import argparse, json, random


def reciprocal(rank):
    return 1 / rank if rank else 0.0


def load(paths):
    rows = []
    for path in paths:
        receipt = json.loads(Path(path).read_text())
        rows.extend((Path(path).stem, row) for row in receipt['rows'])
    return rows


def summary(rows):
    n = len(rows)
    ranks = [row['first_answer_rank'] for _, row in rows]
    return {'queries': n, **{f'hit@{k}': sum(1 for r in ranks if r and r <= k) for k in (1, 3, 5, 10)},
            'mrr@10': round(sum(map(reciprocal, ranks)) / n, 3),
            'answer_recall@10': round(sum(row['answers_in_top10'] for _, row in rows) /
                                      sum(len(row['answer_clauses']) for _, row in rows), 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--a', nargs='+', required=True, help='receipts for configuration A, one per book')
    parser.add_argument('--b', nargs='+', required=True, help='receipts for configuration B, same books and order')
    parser.add_argument('--label-a', default='A')
    parser.add_argument('--label-b', default='B')
    parser.add_argument('--samples', type=int, default=10000)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    a, b = load(args.a), load(args.b)
    if [row['id'] for _, row in a] != [row['id'] for _, row in b]:
        parser.error('receipts must cover the same questions in the same order')
    deltas = [reciprocal(y['first_answer_rank']) - reciprocal(x['first_answer_rank']) for (_, x), (_, y) in zip(a, b)]
    generator = random.Random(20261024)
    means = sorted(sum(generator.choice(deltas) for _ in deltas) / len(deltas) for _ in range(args.samples))
    low, high = means[int(0.025 * args.samples)], means[int(0.975 * args.samples) - 1]
    result = {args.label_a: summary(a), args.label_b: summary(b),
              'paired': {'mrr@10_difference': round(sum(deltas) / len(deltas), 3),
                         'bootstrap_95ci': [round(low, 3), round(high, 3)],
                         'questions_better': sum(1 for d in deltas if d > 0),
                         'questions_worse': sum(1 for d in deltas if d < 0),
                         'questions_tied': sum(1 for d in deltas if d == 0),
                         'distinguishable': not low <= 0 <= high}}
    text = json.dumps(result, indent=1)
    if args.output:
        args.output.write_text(text)
    print(text)


if __name__ == '__main__':
    main()
