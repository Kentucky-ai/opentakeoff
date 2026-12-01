"""Out-of-process pypdf operations — a pathological PDF must never wedge the server.

Incident 2026-07-09: a broken-xref planset put pypdf into an object-stream
reconstruction grind inside a parse thread. CPU-bound pypdf holds the GIL, the
uvicorn event loop starved, and every request buffered until a manual restart.
This module is the fix: every pypdf touch (page count, Div-9 triage, size
split, sanity text blob) runs in a short-lived child process under a wall-clock
cap. A grinder burns a core in a process the timeout kills; the API keeps
serving, and the parse job fails with a message instead of hanging the app.

Two faces:
  • Parent side — ``run_op(op, payload, timeout_s)`` spawns ``sys.executable
    <this file>``, writes one JSON job to stdin, reads one JSON result from
    stdout. ``subprocess.run(timeout=…)`` kills the child on expiry.
  • Child side — ``__main__`` dispatches to the ``op_*`` functions below. The
    script imports the PDF boundary, with no app context.

Callers keep their old fallback semantics on any failure (timeout, crash, bad
PDF): page count → 0 (pages_known=False), triage → keep the whole file, split →
send unsplit (the API call then errors the job cleanly), sanity blob → skip the
file. Best-effort everywhere; the only invariant is the server stays up.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The isolated worker imports the PDF boundary, without importing app state.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# Wall-clock caps (seconds), env-overridable on the host. Generous on purpose:
# a legitimate 1,000-page planset takes real CPU to triage — the cap is for the
# grinder that never finishes, not for trimming slow-but-honest work.
PAGE_COUNT_TIMEOUT_S = int(os.getenv("SPLINE_PDF_PAGECOUNT_TIMEOUT_S", "60"))
OP_TIMEOUT_S = int(os.getenv("SPLINE_PDF_OP_TIMEOUT_S", "600"))


class PdfOpError(RuntimeError):
    """The child process failed or returned garbage (not a timeout)."""


def run_op(op: str, payload: dict, timeout_s: int) -> dict:
    """Run one pypdf operation in a child process; return its result dict.

    Raises subprocess.TimeoutExpired when the cap kills a grinder, PdfOpError on
    a crash/garbage reply. Callers translate either into their local fallback.
    """
    proc = subprocess.run(
        [sys.executable, os.path.abspath(__file__)],
        input=json.dumps({"op": op, **payload}),
        capture_output=True, text=True, timeout=timeout_s,
    )
    if proc.returncode != 0:
        raise PdfOpError(f"pdf op {op!r} exited {proc.returncode}: {proc.stderr.strip()[-300:]}")
    try:
        res = json.loads(proc.stdout)
    except ValueError as e:
        raise PdfOpError(f"pdf op {op!r} wrote non-JSON: {proc.stdout[:200]!r}") from e
    if not res.get("ok"):
        raise PdfOpError(f"pdf op {op!r} failed: {res.get('error', 'unknown')}")
    return res


# ── child-side ops (stdlib + pypdf only — no app imports) ─────────────────────

def op_page_count(job: dict) -> dict:
    import pdfdoc
    return pdfdoc._op_pdf_page_count(job)


# Compatibility export for historical callers; the suite owns trade suggestions.
from suites.flooring.selection import _page_is_flooring


def op_curate(job: dict) -> dict:
    import pdfdoc
    return pdfdoc._op_pdf_curate(job, _page_is_flooring)


def op_subset(job: dict) -> dict:
    import pdfdoc
    return pdfdoc._op_pdf_subset(job)


def op_split(job: dict) -> dict:
    import pdfdoc
    return pdfdoc._op_pdf_split(job)


def op_text_blob(job: dict) -> dict:
    import pdfdoc
    return pdfdoc._op_pdf_text_blob(job)


def op_token_estimates(job: dict) -> dict:
    """Conservative input envelope: native UTF-8 bytes plus a page image allowance.

    This is a local estimate, not a provider tokenizer measurement. It deliberately
    counts a full rendered image even for native sheets; real usage stays in ai_log.
    """
    import pypdf
    from pypdf.errors import LimitReachedError
    data = base64.b64decode(job["b64"])
    reader = pypdf.PdfReader(io.BytesIO(data))
    pdfium_doc = None
    out = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text() or ""
        except LimitReachedError:
            # A dense CAD sheet runs past pypdf's per-stream token budget (live 2026-10-23: a fire
            # station drawing set); PDFium reads the same page's text without that limit.
            try: import pdfium_guard  # noqa: F401,E401  PDFium is not thread-safe: one lock per process (pdfium_guard.py)
            except ImportError: from backend import pdfium_guard  # noqa: F401
            import pypdfium2 as pdfium
            pdfium_doc = pdfium_doc or pdfium.PdfDocument(data)
            text = pdfium_doc[i].get_textpage().get_text_range()
        out.append(8192 + len(text.encode()) + 512)
    return {"page_tokens": out}


def op_test_sleep(job: dict) -> dict:
    """Test hook: hold the child alive so the timeout-kill path is testable
    without manufacturing a genuinely pathological PDF."""
    import time

    time.sleep(float(job["s"]))
    return {"slept": True}


_OPS = {
    "page_count": op_page_count,
    "token_estimates": op_token_estimates,
    "curate": op_curate,
    "subset": op_subset,
    "split": op_split,
    "text_blob": op_text_blob,
    "_test_sleep": op_test_sleep,
}


def _main() -> int:
    try:
        job = json.loads(sys.stdin.read())
        fn = _OPS[job["op"]]
        res = fn(job)
    except Exception as e:  # noqa: BLE001 — a bad PDF is a result, not a crash
        sys.stdout.write(json.dumps({"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}))
        return 0
    sys.stdout.write(json.dumps({"ok": True, **res}))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
