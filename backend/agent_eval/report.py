"""Markdown report from result files: ``python -m agent_eval.report results/a.jsonl results/b.jsonl ...``."""
from __future__ import annotations

import json
import sys

from agent_eval.run import by_kind, summarize


def load(paths):
    rows = {}
    for p in paths:
        for line in open(p):
            r = json.loads(line)
            rows[(r["agent"], r["model"], r["task"])] = r      # a later file's run of the same task replaces an earlier
    return list(rows.values())


def by_env(rows):
    agents = sorted({(r["agent"], r["model"]) for r in rows})
    envs = sorted({r["env"] for r in rows})
    lines = ["| environment | " + " | ".join(f"{a}/{m}" for a, m in agents) + " |", "|" + "---|" * (len(agents) + 1)]
    for e in envs:
        cells = []
        for a, m in agents:
            rs = [r for r in rows if r["env"] == e and r["agent"] == a and r["model"] == m]
            cells.append(f"{sum(r['passed'] for r in rs)}/{len(rs)}" if rs else "-")
        lines.append(f"| {e} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def failures(rows):
    out = []
    for r in sorted(rows, key=lambda r: (r["agent"], r["model"], r["task"])):
        if r["passed"]:
            continue
        missed = [k for k, v in r["checks"].items() if not v]
        out.append(f"- **{r['agent']}/{r['model']} {r['task']}**: missed {', '.join(missed) or 'all'}"
                   + (f"; error `{r['error']}`" if r.get("error") else "")
                   + f" — \"{r['reply'][:180].strip()}\"".replace("\n", " "))
    return "\n".join(out)


def main(paths):
    rows = load(paths)
    print("## Summary\n\n" + summarize(rows) + "\n\n## By kind\n\n" + by_kind(rows) + "\n\n## By environment\n\n"
          + by_env(rows) + "\n\n## Failures\n\n" + failures(rows))


if __name__ == "__main__":
    main(sys.argv[1:])
