"""Run the evaluation: ``python -m agent_eval.run --agents v1,v2,core --models deepseek-flash [--tasks id,id]``.

Writes one JSON line per (agent, model, task) to ``agent_eval/results/<label>.jsonl`` and prints a summary table.
Spending stops at the ledger's cap (gateway.CAP_USD, $10 by default) across every run.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from agent_eval import gateway, runners, tasks as T

RESULTS = Path(__file__).with_name("results")


def summarize(rows: list[dict]) -> str:
    by = defaultdict(list)
    for r in rows:
        by[(r["agent"], r["model"])].append(r)
    lines = ["| agent | model | tasks | pass | score | tool-call errors | $ | $/task | s/task | model calls/task |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for (agent, model), rs in sorted(by.items()):
        n = len(rs)
        lines.append(f"| {agent} | {model} | {n} | {sum(r['passed'] for r in rs)}/{n} "
                     f"| {sum(r['score'] for r in rs) / n:.2f} | {sum(1 for r in rs if r.get('error'))} "
                     f"| {sum(r['usd'] for r in rs):.3f} | {sum(r['usd'] for r in rs) / n:.4f} "
                     f"| {sum(r['latency_s'] for r in rs) / n:.1f} | {sum(r['model_calls'] for r in rs) / n:.1f} |")
    return "\n".join(lines)


def by_kind(rows: list[dict]) -> str:
    agents = sorted({(r["agent"], r["model"]) for r in rows})
    kinds = sorted({r["kind"] for r in rows})
    head = "| kind | " + " | ".join(f"{a}/{m}" for a, m in agents) + " |"
    lines = [head, "|" + "---|" * (len(agents) + 1)]
    for k in kinds:
        cells = []
        for a, m in agents:
            rs = [r for r in rows if r["kind"] == k and r["agent"] == a and r["model"] == m]
            cells.append(f"{sum(r['passed'] for r in rs)}/{len(rs)}" if rs else "-")
        lines.append(f"| {k} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def run_job(job):
    """One (agent, task, model) run -> its row, or None past the cap. Module level so a worker process can import it."""
    ag, t, m = job
    if gateway.spent() >= gateway.CAP_USD:
        return None
    try:
        r = runners.run_task(ag, t, m)
    except gateway.BudgetExceeded:
        return None
    print(f"{ag:5} {m:14} {t.id:20} {'PASS' if r['passed'] else 'fail'} {r['score']:.2f} ${r['usd']:.4f} "
          f"{r['latency_s']}s {r.get('error') or ''}", file=sys.stderr, flush=True)
    return r


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--agents", default="core")
    ap.add_argument("--models", default="deepseek-flash")
    ap.add_argument("--tasks", default="all")
    ap.add_argument("--label", default="run")
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args(argv)
    chosen = []
    for t in (a.tasks.split(",") if a.tasks != "all" else ["all"]):
        if t == "all":
            chosen += T.TASKS
        elif t.startswith("indexed:"):
            from agent_eval import indexed
            chosen += indexed.fixture_tasks(t.split(":", 1)[1])
        elif t.startswith("kind:"):
            chosen += [x for x in T.TASKS if x.kind == t[5:]]
        else:
            chosen.append(T.BY_ID[t])
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{a.label}.jsonl"
    rows = []
    print(f"spent so far ${gateway.spent():.3f} of ${gateway.CAP_USD:.2f}", file=sys.stderr)
    jobs = [(ag, t, m) for m in a.models.split(",") for ag in a.agents.split(",") for t in chosen]

    # A run patches the app's own modules (the model client, the account, the tools), which are process-wide: parallel
    # runs are therefore separate processes, one fresh interpreter per task, never threads sharing those patches.
    if a.workers > 1:
        import multiprocessing
        pool = ProcessPoolExecutor(max_workers=a.workers, mp_context=multiprocessing.get_context("spawn"),
                                   max_tasks_per_child=1)
    else:
        pool = ThreadPoolExecutor(max_workers=1)
    with pool, out.open("a") as f:
        for r in pool.map(run_job, jobs):
            if r is None:
                continue
            rows.append(r)
            f.write(json.dumps(r) + "\n")
            f.flush()
    print(summarize(rows))
    print()
    print(by_kind(rows))
    print(f"\nspent so far ${gateway.spent():.3f} of ${gateway.CAP_USD:.2f}", file=sys.stderr)


if __name__ == "__main__":
    main()
