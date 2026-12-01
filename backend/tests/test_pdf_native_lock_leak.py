"""A document dropped without close() must not freeze every other PDF reader."""
from concurrent.futures import ThreadPoolExecutor
import gc
import threading

from pypdf import PdfWriter

import pdfdoc


def source(tmp_path):
    path = tmp_path / 'leak.pdf'
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=200)
    writer.add_blank_page(width=300, height=200)
    with path.open('wb') as output:
        writer.write(output)
    return path


def leak(path):
    # The old pattern: an exception between open and close skipped close().
    try:
        doc = pdfdoc.open_pdf(path)
        doc[0].get_text()
        doc[5]
        doc.close()
    except IndexError:
        pass


def test_leaked_document_in_another_thread_does_not_block_readers(tmp_path):
    path = source(tmp_path)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(leak, path).result(timeout=10)
        gc.collect()
    done = threading.Event()
    def read():
        with pdfdoc.open_pdf(path) as doc:
            assert doc.page_count == 2
        done.set()
    threading.Thread(target=read, daemon=True).start()
    assert done.wait(10)


def test_leaked_document_kept_alive_by_a_cycle_is_freed_by_a_stalled_waiter(tmp_path, monkeypatch):
    path = source(tmp_path)
    monkeypatch.setattr(pdfdoc._NativeLock, 'STALL_S', 0.2)
    gc.disable()
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            def cycle():
                doc = pdfdoc.open_pdf(path)
                doc[0]                     # page -> parent -> pages -> page
                doc.self_ref = doc
            pool.submit(cycle).result(timeout=10)
        done = threading.Event()
        def read():
            with pdfdoc.open_pdf(path) as doc:
                doc[1]
            done.set()
        threading.Thread(target=read, daemon=True).start()
        assert done.wait(10)
    finally:
        gc.enable()


def test_close_from_another_thread_releases_for_the_opener(tmp_path):
    path = source(tmp_path)
    with ThreadPoolExecutor(max_workers=1) as pool:
        doc = pool.submit(pdfdoc.open_pdf, path).result(timeout=10)
    doc.close()
    assert pdfdoc._NATIVE_LOCK.acquire(timeout=1)
    pdfdoc._NATIVE_LOCK.release()


def test_lock_is_reentrant_for_one_thread(tmp_path):
    path = source(tmp_path)
    with pdfdoc.open_pdf(path) as a, pdfdoc.open_pdf(path) as b:
        assert a.page_count == b.page_count == 2
    assert pdfdoc._NATIVE_LOCK.acquire(blocking=False)
    pdfdoc._NATIVE_LOCK.release()
