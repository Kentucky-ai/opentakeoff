"""Create a fresh, disposable local tenant with invented seats and a synthetic drawing."""
import json
import os
from pathlib import Path
import secrets
import sys

if len(sys.argv) != 2:
    raise SystemExit("Usage: backend/.venv/bin/python e2e/bootstrap.py /tmp/new-test-tenant")
root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=False)
os.environ["SPLINE_WORKSPACE"] = str(root / "workspace")
os.environ["SPLINE_PRODUCT"] = "opentakeoff"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import config
import otp_users
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend/tests"))
import pdf_fixtures as fixtures

seats, rows = [], []
for name, role in [("Dana", "precon_manager"), ("Robin", "estimator"), ("Olive", "owner"), ("Vic", "estimator"), ("Eve", "estimator")]:
    email, password = f"{name.lower()}@example.invalid", secrets.token_urlsafe(24)
    seats.append({"email": email, "password": password})
    rows.append({"email": email, "name": name, "role": role, "pw": otp_users.hash_password(password)})
otp_users.save(rows)
credentials = root / "seats.json"
credentials.write_text(json.dumps(seats))
credentials.chmod(0o600)
pdf = fixtures.open()
page = pdf.new_page(width=600, height=600)
page.draw_rect(fixtures.Rect(100, 100, 500, 500))
page.insert_text((120, 130), "Maple Clinic - Synthetic A101")
pdf.save(root / "A101.pdf")
print(f"Created disposable test tenant at {root}; credentials saved privately, not printed.")
