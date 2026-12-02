"""Self-contained document PDFs on Linux and desktop hosts.

Document assets must be inline data URIs. Never fetch workspace files or remote
URLs while rendering customer-authored templates (including nested CSS assets).
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import platform_compat

log = logging.getLogger(__name__)
_CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
)
if os.name == "nt":   # Edge ships with Windows; Chrome where installed
    _CHROME_PATHS = _CHROME_PATHS + tuple(
        str(Path(base) / sub) for base in filter(None, (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"),
                                                         os.environ.get("LOCALAPPDATA")))
        for sub in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"))


# Every <meta> goes: http-equiv=refresh navigates the page (to file:/// too), and the value
# may hide behind entities or odd spacing, so no attempt is made to tell the good ones apart.
_META = re.compile(r"""<meta\b(?:[^>"']|"[^"]*"|'[^']*')*>?""", re.I)


def neutralise_navigation(html: str) -> str:
    """Strip <meta> tags (meta refresh) and <base> so the document cannot navigate Chrome."""
    html = _META.sub("", html)
    return re.sub(r"<base\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>?", "", html, flags=re.I)


def data_only_fetcher(url: str, *args, **kwargs):
    if urlsplit(url).scheme.lower() != "data":
        raise ValueError("PDF assets must use data: URIs")
    return _fetcher()(url, *args, **kwargs)


def _fetcher():
    import pdfdoc
    return pdfdoc.asset_fetcher()


def _protocol_pdf(chrome, html, output, *, timeout=25):
    """Use the bundled browser protocol driver when available; None means absent."""
    root = Path(__file__).resolve().parents[1]
    node = platform_compat.node_bin()
    driver = root / 'mcp/scripts/html_pdf.mjs'
    # Every OS: the driver's whole tree is killed through its process group (POSIX) or Job Object (Windows).
    if not node or not driver.is_file() or not (root / 'frontend/node_modules/playwright-core/package.json').is_file():
        return None
    try:
        process = subprocess.Popen([node, str(driver), chrome, str(output)], stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **platform_compat.NEW_PROCESS_GROUP)
        platform_compat.adopt(process)
    except OSError:
        return False
    try:
        process.communicate(html.encode(), timeout=timeout)
        return process.returncode == 0 and output.is_file() and output.read_bytes().startswith(b'%PDF-')
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        # Kill the whole job, including browser descendants, on every exit path.
        platform_compat.kill_process_group(process)
        process.wait()
        for stream in (process.stdin, process.stderr):
            if stream and not stream.closed:
                stream.close()


# WeasyPrint renders in a child process with a deadline: in-process it had none, so one
# pathological template held a server thread (and its CPU) for as long as layout took.
try:
    _WEASY_TIMEOUT_S = max(1, int(os.getenv("OTP_PDF_RENDER_TIMEOUT_S", "") or 120))
except ValueError:
    _WEASY_TIMEOUT_S = 120


# One render child kept between documents: a child started per document paid Python's start and WeasyPrint's import
# (~0.7 s) on every export (live 2026-10-29). It is replaced after WORKER_JOBS renders, after any failure and whenever a
# render runs past the deadline (it is killed); a document asked while it is busy renders in a one-off child, as before.
WORKER_JOBS = 50


def _worker_cmd() -> list:
    return [sys.executable, str(Path(__file__).resolve()), "--weasyprint-worker"]


class _Worker:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.jobs = 0

    def _stop(self):
        if self.proc is not None:
            platform_compat.kill_process_group(self.proc)
            self.proc.wait()
            for stream in (self.proc.stdin, self.proc.stdout):
                if stream and not stream.closed:
                    stream.close()
        self.proc = None

    def render(self, html_path: Path, output: Path) -> bool | None:
        """True on a PDF, None past the deadline (killed), False on a failure; NotImplemented when it is busy."""
        if not self.lock.acquire(blocking=False):
            return NotImplemented
        try:
            if self.proc is None or self.proc.poll() is not None or self.jobs >= WORKER_JOBS:
                self._stop()
                self.proc = subprocess.Popen(_worker_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, **platform_compat.NEW_PROCESS_GROUP)
                platform_compat.adopt(self.proc)
                self.jobs = 0
            self.jobs += 1
            self.proc.stdin.write((json.dumps([str(html_path), str(output)]) + "\n").encode())
            self.proc.stdin.flush()
            if not platform_compat.wait_readable(self.proc.stdout, _WEASY_TIMEOUT_S):
                log.warning("WeasyPrint did not finish within %s s; the PDF was not rendered", _WEASY_TIMEOUT_S)
                self._stop()
                return None
            line = self.proc.stdout.readline().strip()
            if line != b"ok":
                self._stop()             # a failed or lost render: the next document gets a fresh child
                return False
            return output.is_file() and output.read_bytes().startswith(b"%PDF-")
        except (OSError, ValueError):
            log.debug("WeasyPrint worker failed", exc_info=True)
            self._stop()
            return False
        finally:
            self.lock.release()


_WORKER = _Worker()


def _weasy_pdf(html_path: Path, output: Path) -> bool | None:
    """Render with WeasyPrint in a child. True on a PDF, None when it ran past the deadline
    (the child is killed), False on any other failure (the caller tries the browser)."""
    if os.name == "posix":
        kept = _WORKER.render(html_path, output)
        if kept is not NotImplemented:
            return kept
    try:
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--weasyprint", str(html_path), str(output)],
                                capture_output=True, timeout=_WEASY_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        log.warning("WeasyPrint did not finish within %s s; the PDF was not rendered", _WEASY_TIMEOUT_S)
        return None
    except OSError:
        log.debug("WeasyPrint child could not start", exc_info=True)
        return False
    if result.returncode:
        log.debug("WeasyPrint failed rc=%s: %s", result.returncode, result.stderr[-500:])
        return False
    return output.is_file() and output.read_bytes().startswith(b"%PDF-")


def html_to_pdf(html_path: Path, pdf_path: Path) -> bool:
    """Best effort; publish only a successfully rendered PDF, atomically."""
    html_path, pdf_path = Path(html_path), Path(pdf_path)
    with tempfile.TemporaryDirectory(dir=pdf_path.parent) as tmp:
        output = Path(tmp) / "document.pdf"
        try:
            import weasyprint  # noqa: F401  (installed here? the render itself runs in a child)
            rendered = _weasy_pdf(html_path, output)
        except Exception:
            log.debug("WeasyPrint unavailable or failed", exc_info=True)
            rendered = False
        if rendered:
            output.replace(pdf_path)
            return True
        if rendered is None:   # a document that outran the deadline would outrun the browser too
            return False
        chrome = next((p for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome", "msedge")
                       if (p := shutil.which(name))), None)
        chrome = chrome or next((p for p in _CHROME_PATHS if Path(p).is_file()), None)
        if not chrome:
            return False
        # Chrome's fallback must observe the same asset policy. The first meta
        # applies before any template bytes, including scripts and nested CSS.
        policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; font-src data:; base-uri \'none\'">'
        # Rendered from an otherwise empty directory, with navigation tags removed first.
        sandbox = Path(tmp) / "render"
        sandbox.mkdir()
        safe_html = sandbox / "document.html"
        safe_html.write_text('<meta charset="utf-8">' + policy + neutralise_navigation(html_path.read_text()))
        if _protocol_pdf(chrome, safe_html.read_text(), output):
            output.replace(pdf_path)
            return True
        # Absent, or failed (a slow first browser start can outrun its deadline): the plain headless call below.
        log.debug("Browser protocol PDF unavailable or failed; trying headless Chrome")
        output.unlink(missing_ok=True)
        # --virtual-time-budget lets headless Chrome exit once the page settles (without it
        # macOS never exits: 90 s timeout). No --user-data-dir either: a custom profile dir
        # hangs headless Chrome on macOS the same way.
        flags = ["--headless=new", "--disable-gpu", "--disable-javascript",
                 "--no-pdf-header-footer", "--virtual-time-budget=4000"]
        # Linux: Chrome's sandbox needs user namespaces, which root, containers and newer
        # Ubuntu (AppArmor) refuse; the sandboxed try then crashes slowly (CI: ~30 s) before any
        # fallback. This path only ever renders our own markup with scripts off, navigation
        # stripped and a CSP, and production (WeasyPrint) never reaches it, so skip the sandbox.
        attempts = [flags + ["--no-sandbox"]] if sys.platform.startswith("linux") else [flags]
        for attempt in attempts:
            try:
                result = subprocess.run([chrome, *attempt, f"--print-to-pdf={output}", safe_html.as_uri()],
                                        capture_output=True, timeout=90)
                if result.returncode == 0 and output.exists() and output.read_bytes().startswith(b"%PDF-"):
                    output.replace(pdf_path)
                    return True
                log.debug("Chrome PDF attempt failed rc=%s: %s", result.returncode, result.stderr[-500:])
            except Exception:
                log.debug("Chrome PDF fallback failed", exc_info=True)
    return False


if __name__ == "__main__" and sys.argv[1:2] == ["--weasyprint"]:
    # The render child (see _weasy_pdf): this file's folder is sys.path[0], so pdfdoc imports.
    import pdfdoc
    pdfdoc.html_bytes_to_pdf(Path(sys.argv[2]).read_text(), Path(sys.argv[3]))

if __name__ == "__main__" and sys.argv[1:2] == ["--weasyprint-worker"]:
    # The kept render child (_Worker): one [html path, pdf path] per line in, "ok" or "err" per line out. It ends when
    # the server closes its input (the server stopped) or kills it (a deadline).
    import pdfdoc
    import weasyprint  # noqa: F401 - imported once, before the first document
    for job in sys.stdin.buffer:
        try:
            html, out = json.loads(job)
            pdfdoc.html_bytes_to_pdf(Path(html).read_text(), Path(out))
            answer = b"ok"
        except Exception:  # noqa: BLE001 - reported to the server, which tries the browser
            answer = b"err"
        sys.stdout.buffer.write(answer + b"\n")
        sys.stdout.buffer.flush()
