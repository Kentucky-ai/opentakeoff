"""The systems the evaluation compares, by name."""
from __future__ import annotations


def run(name: str, examples: list[dict]) -> dict:
    if name == "baseline":
        from . import baseline
        return baseline.run(examples)
    from . import newsys
    if name in ("rules", "ml", "rules+ml"):
        return newsys.run(examples, mode=name)
    if name in ("llm", "rules+ml+llm", "rules+llm"):
        from . import llm_eval
        import re as _re
        def complete(system, user):
            return llm_eval.chat(system, user, purpose=f"{name}", max_tokens=700)[0]
        mode = "rules+ml" if "ml" in name else "rules"
        return newsys.run_parallel(examples, mode=mode, llm=complete, llm_when="always" if name == "llm" else "ask")
    raise SystemExit(f"unknown system {name}")
