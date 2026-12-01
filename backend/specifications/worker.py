"""Isolated read-only worker shell: stdin request, JSON reply on a private channel.

Only invoked with server-owned paths. The supervising runtime strips credentials and applies process-tree limits.
"""
from __future__ import annotations

import json
import math
import sys
import os


def json_safe(value):
    """Absent/unimplemented confidence is unknown, never NaN or fabricated zero."""
    if isinstance(value,float) and not math.isfinite(value):return None
    if isinstance(value,dict):return {k:json_safe(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [json_safe(v) for v in value]
    return value


def run(request):
    """Replaced by each caller (analysis_rooms, analysis_operations, wall_diagnostics) with its own read-only engine.
    The specification readers this worker once ran (OpenDataLoader, Docling, OCR, embeddings) are the Plan Indexer, a
    paid Kentucky AI feature; this build ships none of them."""
    raise ValueError("unknown worker engine")


def main():
    # Reserve a private JSON channel before redirecting fd 1. Python prints,
    # buffered native diagnostics and late worker-thread logs then all go to
    # stderr; only this function can write to the protocol descriptor.
    protocol=os.fdopen(os.dup(1),'w',buffering=1)
    os.dup2(2,1)
    sys.stdout=sys.stderr
    try:
        request=json.load(sys.stdin)
        reply=run(request)
        protocol.write(json.dumps(reply,ensure_ascii=False,allow_nan=False)+'\n')
    finally:protocol.close()


if __name__ == "__main__": main()
