"""PDFium is not thread-safe: every call in a process runs under one lock (pdfium_guard.py).

Before: 8 threads rendering and reading text through pypdfium2, each on its own document, aborted or segfaulted the
process in 6 of 6 runs ("bad_variant_access ... variant is valueless", SIGSEGV). The app does that: tile and thumbnail
renders on FastAPI's thread pool beside the plan index pool, the floor-takeoff pools and durable PDF jobs, and readers
that call pypdfium2 directly (the title-block OCR, sheet images, price documents) hold no document lock.

The stress runs in a child process, so a native crash fails the test instead of killing the test worker."""
import ast
import pathlib
import subprocess
import sys
import textwrap

import pytest

BACKEND = pathlib.Path(__file__).resolve().parents[1]

STRESS = textwrap.dedent('''
    import sys, threading
    sys.path[:0] = [{backend!r}, {tests!r}]
    if __name__ == "__main__":
        import pdfdoc, pdf_fixtures as fz, reading.pdfiumtext as pt
        import pypdfium2 as pdfium
        path = {path!r}
        d = fz.open()
        for i in range(10):
            p = d.new_page(width=1800, height=1200)
            for k in range(30):
                p.insert_text((60 + (k % 6) * 280, 80 + (k // 6) * 220), f"ROOM {{i}}{{k:02d}} A{{100 + i}}")
        open(path, "wb").write(d.tobytes())
        errors, done = [], []
        def raw_reader(n):              # straight pypdfium2, as the OCR, sheet images and price documents do
            try:
                for _ in range(3):
                    doc = pdfium.PdfDocument(path)
                    for i in range(len(doc)):
                        page = doc[i]
                        page.render(scale=0.4).to_pil()
                        tp = page.get_textpage(); tp.get_text_range(); tp.close(); page.close()
                    doc.close()
                done.append(n)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))
        def app_reader(n):              # through the app's own readers (pdfdoc's document lock, pdfiumtext's words)
            try:
                for _ in range(2):
                    doc = pdfdoc.open_pdf(path)
                    for i in range(pdfdoc.page_count(doc)):
                        page = doc[i]
                        pdfdoc.words(page); pdfdoc.render(page, zoom=0.4)
                    doc.close()
                    raw = pdfium.PdfDocument(path)
                    pt.page_words(path, 1, ink=False); raw.close()
                done.append(n)
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))
        ts = [threading.Thread(target=raw_reader if n % 2 else app_reader, args=(n,)) for n in range(8)]
        [t.start() for t in ts]; [t.join() for t in ts]
        print("DONE", len(done), "ERRORS", errors[:3], flush=True)
''')


def _child(script: str, tmp_path, *args, timeout=600):
    f = tmp_path / "child.py"
    f.write_text(script)
    return subprocess.run([sys.executable, str(f), *args], cwd=BACKEND, capture_output=True, text=True, timeout=timeout)


def test_many_threads_rendering_and_reading_at_once_do_not_crash(tmp_path):
    for attempt in range(3):     # unguarded, every single run crashed; three in a row must all survive
        r = _child(STRESS.format(backend=str(BACKEND), tests=str(BACKEND / "tests"), path=str(tmp_path / "set.pdf")), tmp_path)
        out = r.stdout + r.stderr
        assert r.returncode == 0, f"run {attempt + 1}: exit {r.returncode} (a native crash is 134/139 or -6/-11)\n{out[-3000:]}"
        assert "DONE 8 ERRORS []" in r.stdout, out[-3000:]


def test_every_pdfium_function_is_guarded_and_both_import_names_share_one_lock():
    import pdfium_guard
    import pypdfium2.raw as raw
    lock = pdfium_guard.install()
    assert pdfium_guard.install() is lock and raw._otp_pdfium_lock is lock
    sys.path.insert(0, str(BACKEND.parent))
    try:
        from backend import pdfium_guard as again    # the sidecars' name for the same file
    finally:
        sys.path.remove(str(BACKEND.parent))
    assert again is not pdfium_guard and again.LOCK is lock
    import ctypes
    unguarded = [n for n in dir(raw) if isinstance(getattr(raw, n), ctypes._CFuncPtr)]   # noqa: SLF001
    assert unguarded == []
    assert hasattr(raw.FPDF_RenderPageBitmap, "__wrapped_pdfium__")


def test_a_call_waits_while_another_thread_holds_the_lock():
    import threading
    import time

    import pdfium_guard
    import pypdfium2 as pdfium
    started, finished = threading.Event(), []
    with pdfium_guard.lock():
        def other():
            started.set()
            pdfium.PdfDocument.new().close()
            finished.append(time.monotonic())
        t = threading.Thread(target=other)
        t.start()
        started.wait(5)
        time.sleep(0.2)
        held_until = time.monotonic()
        assert finished == []           # it is waiting for the lock, not inside PDFium
    t.join(10)
    assert finished and finished[0] >= held_until


def _app_sources(root: pathlib.Path):
    """The app's own Python files: not tests, and nothing under a hidden or vendored directory. The README's Quickstart
    puts the venv at backend/.venv, and walking it failed this test on 86 site-packages files (trade check 2026-11-21)."""
    for f in sorted(root.rglob("*.py")):
        parts = f.relative_to(root).parts[:-1]
        if any(p == "tests" or p.startswith(".") or p in ("node_modules", "site-packages", "__pycache__") for p in parts):
            continue
        yield f


def test_the_guard_check_reads_the_app_not_a_venv_inside_backend(tmp_path):
    for rel in ("app.py", "pkg/mod.py", ".venv/lib/python3.12/site-packages/pdfplumber/display.py", "tests/test_x.py",
                "venv/lib/python3.12/site-packages/x.py", "frontend/node_modules/y.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("import pypdfium2\n")
    assert [f.relative_to(tmp_path).as_posix() for f in _app_sources(tmp_path)] == ["app.py", "pkg/mod.py"]


def test_every_module_that_imports_pypdfium2_imports_the_guard_first():
    missing = []
    for f in _app_sources(BACKEND):
        if f.name == "pdfium_guard.py":
            continue
        source = f.read_text()
        if "pypdfium2" not in source:
            continue
        tree = ast.parse(source)
        guarded_lines = {n.lineno for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                         and any(a.name.endswith("pdfium_guard") for a in n.names)}
        for n in ast.walk(tree):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            if any(x == "pypdfium2" or x.startswith("pypdfium2.") for x in names):
                if not any(g < n.lineno for g in guarded_lines):
                    missing.append(f"{f.relative_to(BACKEND)}:{n.lineno}")
    assert missing == []


EXIT_IN_PDFIUM = textwrap.dedent('''
    import sys, threading, time
    sys.path[:0] = [{backend!r}, {tests!r}]
    if __name__ == "__main__":
        import pdf_fixtures as fz
        import pdfium_guard  # noqa: F401
        import pypdfium2 as pdfium
        d = fz.open()
        for i in range(40):
            d.new_page(width=2400, height=1800).insert_text((100, 100), f"A{{100 + i}} FLOOR PLAN")
        data = d.tobytes()
        inside = threading.Event()
        def reader():                 # a daemon still rendering when the interpreter exits
            doc = pdfium.PdfDocument(data)
            while True:
                for i in range(len(doc)):
                    inside.set()
                    doc[i].render(scale=1.5)
        threading.Thread(target=reader, daemon=True).start()
        inside.wait(30)
        time.sleep(0.05)
        print("EXITING", flush=True)
''')


# unguarded, 1 exit in 12 crashed here (abort, 134), and the hook run in the wrong order crashed 2 in 3 (SIGTRAP)
@pytest.mark.parametrize("attempt", range(6))
def test_exiting_while_a_thread_renders_is_clean(tmp_path, attempt):
    r = _child(EXIT_IN_PDFIUM.format(backend=str(BACKEND), tests=str(BACKEND / "tests")), tmp_path, timeout=120)
    out = r.stdout + r.stderr
    assert r.returncode == 0 and "EXITING" in r.stdout, f"exit {r.returncode}\n{out[-3000:]}"
    assert "Segmentation" not in out and "terminate called" not in out and "Fatal Python error" not in out
