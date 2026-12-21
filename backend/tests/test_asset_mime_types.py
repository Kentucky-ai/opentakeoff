"""Customer report 2026-12-21 (1.0.62): no sheet would open ("The connection dropped while the sheet was loading.", earlier
"Setting up fake worker failed"), on every PDF and the practice set. On Windows, mimetypes reads the registry, and a registry
that calls .js/.mjs "text/plain" made /assets serve the PDF reader's module worker as text/plain, which the webview refuses.
main pins the app's own file types whatever the registry says."""
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

# a machine whose registry maps the app's script types to text/plain: what mimetypes.init() hands back there
_BAD_REGISTRY = """
import mimetypes
mimetypes.init()
for ext in ('.js', '.mjs', '.css'):
    mimetypes.add_type('text/plain', ext)
assert mimetypes.guess_type('pdf.worker.min.mjs')[0] == 'text/plain'
import main
from fastapi.testclient import TestClient
from pathlib import Path
mounted = next((r for r in main.app.routes if getattr(r, 'name', '') == 'assets' and hasattr(r, 'app')), None)
got = {ext: mimetypes.guess_type('x' + ext)[0] for ext in ('.js', '.mjs', '.css', '.wasm')}
served = None
if mounted is not None:
    f = Path(mounted.app.directory) / 'zz-mime-probe.mjs'
    f.write_text('export {}')
    try:
        served = TestClient(main.app).get('/assets/zz-mime-probe.mjs').headers.get('content-type')
    finally:
        f.unlink(missing_ok=True)
print(repr((got, served)))
"""


def test_app_script_types_win_over_a_bad_registry():
    out = subprocess.run([sys.executable, "-c", _BAD_REGISTRY], cwd=BACKEND, capture_output=True, text=True, timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    got, served = eval(out.stdout.strip().splitlines()[-1])
    assert got == {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css", ".wasm": "application/wasm"}
    if served is not None:  # /assets is mounted only when a built frontend is present
        assert served.startswith("text/javascript"), served
