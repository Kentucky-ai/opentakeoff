"""A disposable local app for the mail-ingestion browser pass (e2e/mail-ingest.mjs): local mode (no sign-in), a fake
Gmail behind the app's mailbox HTTP seam (mailboxes.http.TRANSPORT) serving synthetic corpus mail, and a signed-in
Kentucky AI account with job-mail ingestion (no network, no model). Refuses to reuse a folder.

    backend/.venv/bin/python e2e/mail-ingest-server.py /tmp/otp-mail-e2e 8031
"""
import os
import secrets
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
port = int(sys.argv[2]) if len(sys.argv) > 2 else 8031
root.mkdir(parents=True, exist_ok=False)
here = Path(__file__).resolve().parents[1]
os.environ.update({"OTP_LOCAL": "1", "OTP_REQUIRE_SIGN_IN": "0", "SPLINE_WORKSPACE": str(root / "workspace"), "SPLINE_PRODUCT": "opentakeoff",
                   "SPLINE_SESSION_SECRET": secrets.token_urlsafe(40), "OTP_SECRET_KEY": secrets.token_urlsafe(24),
                   "GOOGLE_OAUTH_CLIENT_ID": "fictional-google-client", "GOOGLE_OAUTH_CLIENT_SECRET": "fictional-secret",
                   "OTP_PUBLIC_URL": f"http://127.0.0.1:{port}", "OTP_COLLAB_STORE": "files"})
sys.path[:0] = [str(here / "backend"), str(here / "backend" / "tests")]

import httpx  # noqa: E402

import kentucky_ai  # noqa: E402
import main  # noqa: E402
from mail_ingest import pipeline  # noqa: E402
from mailboxes import http as mhttp  # noqa: E402
from mailcorpus import generator  # noqa: E402
from test_mail_ingest_providers import FakeProvider  # noqa: E402

GRANT = {"signed_in": True, "account": {"email": "local@localhost", "name": "Local estimator", "company": "Fictional Floors",
                                        "company_id": "c1", "can_add_features": True, "owner_name": "", "source": "test"},
         "features": {name: name in ("mail_ingestion",) for name in kentucky_ai.FEATURES}, "teams": None, "error": None}
kentucky_ai.me = lambda force=False: GRANT
kentucky_ai.signed_in_now = lambda: False          # no model reader: the deterministic read only
pipeline._llm = lambda: None

fake = FakeProvider()
fake.valid_tokens = set()
dev = generator.generate("dev")
pick = {"bc_invite": 1, "procore_invite": 1, "scanned_invite": 1, "digest": 1, "personal": 1}
for e in dev:
    if pick.get(e["scenario"]) and not e["world"]["jobs"] == "skip":
        if e["scenario"] in ("bc_invite", "procore_invite"):
            from mailcorpus import newsys
            if newsys.predict(e, mode="rules+ml")["ask"]:
                continue
        pick[e["scenario"]] -= 1
        fake.add(e["msg"], f"e2e-{e['scenario'].replace('_', '-')}")
mhttp.TRANSPORT = httpx.MockTransport(fake)

import uvicorn  # noqa: E402
print(f"mail-ingest e2e app on http://127.0.0.1:{port} (workspace {root})", flush=True)
uvicorn.run(main.app, host="127.0.0.1", port=port, log_level="warning")
