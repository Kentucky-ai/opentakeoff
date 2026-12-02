import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import pdf_render


@pytest.mark.parametrize("url", ["https://example.com/logo.png", "http://127.0.0.1:8000/", "file:///etc/passwd", "ftp://example.com/", "//example.com/logo.png"])
def test_fetcher_refuses_non_data(url):
    with pytest.raises(ValueError, match="data:"):
        pdf_render.data_only_fetcher(url)


def test_weasyprint_renders_self_contained_pdf(tmp_path):
    try:
        pytest.importorskip("weasyprint")
    except OSError:
        pytest.skip("WeasyPrint system libraries unavailable")
    source, target = tmp_path / "document.html", tmp_path / "document.pdf"
    source.write_text("<html><body><h1>Fictional bid</h1><p>Total 123.45</p></body></html>")
    assert pdf_render.html_to_pdf(source, target)
    assert target.read_bytes().startswith(b"%PDF-")


def test_weasyprint_renders_in_a_child_that_a_deadline_can_stop(tmp_path, monkeypatch):
    try:
        pytest.importorskip("weasyprint")
    except OSError:
        pytest.skip("WeasyPrint system libraries unavailable")
    import pdfdoc
    # the server process never lays the document out itself
    monkeypatch.setattr(pdfdoc, "html_bytes_to_pdf", lambda *a, **k: pytest.fail("rendered in-process"))
    source, target = tmp_path / "document.html", tmp_path / "document.pdf"
    source.write_text("<html><body><h1>Fictional bid</h1></body></html>")
    assert pdf_render.html_to_pdf(source, target)
    # a render past the deadline is killed and reported, not handed to the browser to hang again: in the kept child...
    monkeypatch.setattr(pdf_render, "_WEASY_TIMEOUT_S", 1)
    monkeypatch.setattr(pdf_render, "_worker_cmd", lambda: [sys.executable, "-c",
                                                            "import sys, time; sys.stdin.readline(); time.sleep(60)"])
    pdf_render._WORKER._stop()
    browser = []
    monkeypatch.setattr(pdf_render, "_protocol_pdf", lambda *a, **k: browser.append(a) or True)
    monkeypatch.setattr(pdf_render.shutil, "which", lambda name: "/fake/chromium")
    started = time.monotonic()
    assert pdf_render.html_to_pdf(source, tmp_path / "late.pdf") is False
    assert not browser and time.monotonic() - started < 5 and pdf_render._WORKER.proc is None
    assert not (tmp_path / "late.pdf").exists()
    # ...and in the one-off child a document gets while the kept one is busy
    calls = []
    def overdue(cmd, **kw):
        calls.append(cmd)
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
    monkeypatch.setattr(pdf_render.subprocess, "run", overdue)
    with pdf_render._WORKER.lock:
        assert pdf_render.html_to_pdf(source, tmp_path / "late2.pdf") is False
    assert len(calls) == 1 and "--weasyprint" in calls[0] and not browser
    assert not (tmp_path / "late2.pdf").exists()


def test_one_render_child_serves_one_document_after_another(tmp_path):
    """Live 2026-10-29: a child per document paid Python's start and WeasyPrint's import on every export."""
    try:
        pytest.importorskip("weasyprint")
    except OSError:
        pytest.skip("WeasyPrint system libraries unavailable")
    pdf_render._WORKER._stop()
    pids = []
    for i in range(3):
        source, target = tmp_path / f"d{i}.html", tmp_path / f"d{i}.pdf"
        source.write_text(f"<html><body><h1>Fictional bid {i}</h1></body></html>")
        assert pdf_render.html_to_pdf(source, target)
        assert target.read_bytes().startswith(b"%PDF-")
        pids.append(pdf_render._WORKER.proc.pid)
    assert len(set(pids)) == 1
    pdf_render._WORKER._stop()


def test_data_asset_is_allowed():
    try:
        pytest.importorskip("weasyprint")
    except OSError:
        pytest.skip("WeasyPrint system libraries unavailable")
    result = pdf_render.data_only_fetcher("data:text/plain;base64,aGVsbG8=")
    assert result.read() == b"hello"


SECRET = "SECRET-FILE-CONTENT"


@pytest.mark.parametrize("tag", [
    '<meta http-equiv="refresh" content="0;url=file:///etc/passwd">',
    '<META HTTP-EQUIV=refresh CONTENT="0; URL=file:///etc/passwd"/>',
    '<meta http-equiv="&#114;efresh" content="0;url=file:///etc/passwd">',
    "<meta\nhttp-equiv='refresh'\ncontent='0;url=file:///a>b'>",
    '<meta/http-equiv="refresh" content="0;url=file:///etc/passwd">',
])
def test_navigation_tags_are_stripped(tag):
    out = pdf_render.neutralise_navigation(f"<html><head>{tag}<base href='file:///'></head><body>ok</body></html>")
    assert "refresh" not in out.lower() and "file:" not in out and "<base" not in out.lower()
    assert "ok</body>" in out


def _chrome():
    return next((p for p in pdf_render._CHROME_PATHS if Path(p).is_file()), None) or shutil.which("chromium")


@pytest.mark.parametrize("meta", [
    '<meta http-equiv="refresh" content="0;url={uri}">',
    '<meta http-equiv="&#114;efresh" content="0; URL={uri}"/>',
])
def test_chrome_fallback_cannot_read_local_files_and_is_fast(tmp_path, monkeypatch, caplog, meta):
    caplog.set_level('DEBUG', logger='pdf_render')
    if not _chrome():
        pytest.skip("no Chrome-family browser")
    monkeypatch.setitem(__import__("sys").modules, "weasyprint", None)   # force the Chrome path
    secret = tmp_path / "secret.txt"
    secret.write_text(SECRET)
    source, target = tmp_path / "doc.html", tmp_path / "doc.pdf"
    source.write_text(f"<html><head>{meta.format(uri=secret.as_uri())}</head><body><h1>Fictional bid</h1></body></html>")
    started = time.monotonic()
    assert pdf_render.html_to_pdf(source, target), caplog.text
    # the guard is against the 90 s hang (no --virtual-time-budget); a shared CI runner has taken 37 s on a
    # cold Chrome start, so the bound sits between the two
    assert time.monotonic() - started < 60
    text = subprocess.run(["strings", str(target)], capture_output=True, text=True).stdout
    assert SECRET not in text and SECRET.encode() not in target.read_bytes()
    import pdfdoc
    with pdfdoc.open_pdf(target, engine='pdfium') as document:
        rendered = ''.join(pdfdoc.text(page) for page in document)
    assert 'Fictional bid' in rendered and SECRET not in rendered


def test_chrome_command_keeps_virtual_time_budget(tmp_path, monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "weasyprint", None)
    monkeypatch.setattr(pdf_render, "_CHROME_PATHS", ())
    seen = {}
    monkeypatch.setattr(pdf_render.shutil, "which", lambda name: "/fake/chromium" if name == "chromium" else None)

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        Path([a for a in cmd if a.startswith("--print-to-pdf=")][0].split("=", 1)[1]).write_bytes(b"%PDF-1.4")
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(pdf_render.subprocess, "run", fake_run)
    src = tmp_path / "d.html"; src.write_text("<p>x</p>")
    assert pdf_render.html_to_pdf(src, tmp_path / "d.pdf")
    assert "--virtual-time-budget=4000" in seen["cmd"] and not any(a.startswith("--user-data-dir") for a in seen["cmd"])


def test_protocol_timeout_kills_browser_descendants(tmp_path, monkeypatch):
    import os
    import sys
    if os.name != 'posix' or not shutil.which('node'):
        pytest.skip('requires POSIX process groups and the bundled Node driver')
    root=Path(pdf_render.__file__).resolve().parents[1]
    if not (root/'frontend/node_modules/playwright-core/package.json').is_file():
        pytest.skip('browser driver unavailable')
    pid_file=tmp_path/'browser.pid'
    original=subprocess.Popen
    script='import subprocess,time,pathlib; child=subprocess.Popen(["sleep","30"]); pathlib.Path('+repr(str(pid_file))+').write_text(str(child.pid)); time.sleep(30)'
    def hung_browser(command, **kwargs):
        return original([sys.executable,'-c',script],**kwargs)
    monkeypatch.setattr(pdf_render.subprocess,'Popen',hung_browser)
    started=time.monotonic()
    assert pdf_render._protocol_pdf('/fake/chrome','<p>Fictional</p>',tmp_path/'out.pdf',timeout=.5) is False
    assert time.monotonic()-started<3
    pid=int(pid_file.read_text())
    stat=Path('/proc')/str(pid)/'stat'

    def gone():   # no such process any more, or a zombie; it can vanish between two looks, so one read decides
        try:
            return stat.read_text().split(') ',1)[1].startswith('Z ')
        except (FileNotFoundError, ProcessLookupError, IndexError):
            return True
    # killpg dispatches SIGKILL; reaping the driver does not synchronously
    # schedule every descendant. Require termination within a bounded interval.
    deadline=time.monotonic()+1.5
    while not gone() and time.monotonic()<deadline:
        time.sleep(.01)
    assert gone()
