"""Run from the repo root after building the frontend. Requires Playwright Chromium.
Creates a fresh fictional two-room sheet, a temporary workspace and local fake platform.
Screenshots go to a new temporary folder outside the repo.
"""

import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import urllib.parse

from io import BytesIO

from reportlab.pdfgen.canvas import Canvas
from playwright.sync_api import expect, sync_playwright

P = pathlib.Path
assert (P.cwd() / "backend/static/index.html").is_file(), "Build the frontend first"
sys.path.insert(0, str(P.cwd() / "backend"))
from tests.fake_ka_platform import serve

os.umask(0o077)
plat, srv = serve()
workspace = tempfile.TemporaryDirectory(prefix="rooms-")
work = P(workspace.name)
out = P(tempfile.mkdtemp(prefix="room-screenshots-"))
print("Browser captures in", out)
env = dict(
    os.environ,
    OTP_LOCAL="1",
    OTP_REQUIRE_SIGN_IN="0",
    SPLINE_WORKSPACE=str(work),
    KENTUCKY_AI_URL=plat.base,
    SPLINE_SESSION_SECRET=secrets.token_hex(20),
    OTP_SECRET_KEY=secrets.token_hex(16),
)
for key in (
    "OTP_LOCAL_TOKEN",
    "OTP_LOCAL_HANDOFF_KEY",
    "OTP_TEST_INDEXER_STANDIN",
    "OTP_DESKTOP",
):
    env.pop(key, None)
app = subprocess.Popen(
    [
        sys.executable,
        "backend/local_server.py",
        "--port",
        "0",
        "--log-level",
        "warning",
    ],
    env=env,
    stdout=subprocess.PIPE,
    stderr=subprocess.DEVNULL,
    text=True,
)
try:
    for line in app.stdout:
        if "/api/local/session?" in line:
            url = line.strip()
            break
    else:
        raise RuntimeError("Local server stopped before session handoff")
    base = url.split("/api/local")[0]
    assert base.startswith("http://127.0.0.1:")
    with sync_playwright() as pl:
        b = pl.chromium.launch()
        ctx = b.new_context(viewport={"width": 1550, "height": 1000})
        ctx.route(
            "**/*",
            lambda route: (
                route.continue_()
                if urllib.parse.urlsplit(route.request.url).hostname
                in ("localhost", "127.0.0.1", None)
                else route.abort()
            ),
        )
        page = ctx.new_page()
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        def api(path, method="GET", **kw):
            res = ctx.request.fetch(base + "/api/" + path, method=method, **kw)
            assert res.ok, (path, res.status, res.text()[:350])
            return res.json()

        def snap(n):
            page.screenshot(path=out / (n + ".png"))

        try:
            page.goto(url)
            name = "A101.pdf"
            pdf = BytesIO()
            doc = Canvas(pdf, pagesize=(800, 500))
            doc.setStrokeColorRGB(0.27, 0.32, 0.39)
            doc.setLineWidth(2)
            doc.setFont("Helvetica", 11)
            for i, x in enumerate([100, 440]):
                doc.rect(x, 170, 240, 210)
                doc.drawString(x, 392, f"ROOM {i + 1}")
            doc.save()
            pid = api("projects", "POST", data={"name": "Fictional room test"})["id"]
            pre = "projects/" + pid + "/"
            api(
                pre + "upload",
                "POST",
                multipart={
                    "files": {
                        "name": name,
                        "mimeType": "application/pdf",
                        "buffer": pdf.getvalue(),
                    }
                },
            )
            path = pre + "canvas/annotations"
            ann = api(path)
            shapes = []
            for i, (x, y) in enumerate(
                [(0.19, 0.35), (0.30, 0.35), (0.19, 0.50), (0.30, 0.50), (0.46, 0.36)]
            ):
                shapes.append(
                    {
                        "id": "item" + str(i),
                        "sheet_id": name,
                        "condition_id": "area",
                        "measure_role": "floor_area",
                        "verts_norm": [
                            [x, y],
                            [x + 0.045, y],
                            [x + 0.045, y + 0.06],
                            [x, y + 0.06],
                        ],
                        "computed": {},
                    }
                )
            marks = [
                {
                    "id": "note" + str(i),
                    "sheet_id": name,
                    "type": "arrow",
                    "from_": [x, y],
                    "to": [x + 0.04, y + 0.04],
                    "color": "#dc3d43",
                    "annotation_style": {"stroke_pt": 1.6},
                }
                for i, (x, y) in enumerate(
                    [(0.19, 0.28), (0.30, 0.28), (0.19, 0.60), (0.30, 0.60)]
                )
            ]
            for m in marks:
                m["from"] = m.pop("from_")
            ann.update(
                base_rev=ann["rev"],
                conditions=[
                    {
                        "id": "area",
                        "finish_tag": "AREA-1",
                        "trade": "paint",
                        "measure_kind": "area",
                        "multiplier": 1,
                        "color": "#448866",
                        "fill": "#558866",
                        "hatch": "solid",
                        "buildup": [],
                    }
                ],
                shapes=shapes,
                markups=marks,
                sheet_tabs=[name],
                sheets=[
                    {
                        "sheet_id": name,
                        "units_per_px": 8 / 144,
                        "scale_label": '1/8" = 1 ft',
                    }
                ],
            )
            api(path, "PUT", data=ann)
            page.goto(base + "/projects/" + pid + "/canvas")
            page.wait_for_timeout(1300)
            cont = page.get_by_text("Continue without an account", exact=True)
            if cont.is_visible():
                cont.click()
            stage = page.locator(
                "[data-presence-stage][data-render-status=ready] > canvas"
            ).first
            stage.wait_for(timeout=18000)
            page.keyboard.press("Escape")
            page.get_by_role("button", name="Fit sheet to view", exact=True).click(
                timeout=4000
            )
            page.wait_for_timeout(700)
            multi = page.get_by_role("button", name="Multi-select", exact=True)
            bar = page.locator(".room-pick-tools")

            def action(label):
                bar.get_by_role("button", name=label, exact=True).click()

            def at(x, y):
                r = stage.bounding_box()
                return r["x"] + r["width"] * x, r["y"] + r["height"] * y

            def click(x, y):
                page.mouse.click(*at(x, y))

            def drag(x, y, a, b):
                page.mouse.move(*at(x, y))
                page.mouse.down()
                page.mouse.move(*at(a, b), steps=10)
                page.mouse.up()

            def check(n):
                expect(bar.locator("[role=status]")).to_have_text(
                    str(n) + " selected", timeout=2200
                )

            def saved(n, k="shapes"):
                for i in range(45):
                    rows = api(path)[k]
                    if len(rows) == n:
                        return rows
                    page.wait_for_timeout(200)
                raise AssertionError((k, len(rows), n))

            def spacing(old, new, key):
                def starts(rows):
                    return sorted(
                        [r[key][0] if key == "verts_norm" else r[key] for r in rows]
                    )

                diffs = [
                    [b - a for a, b in zip(x, y)]
                    for x, y in zip(starts(old), starts(new))
                ]
                assert (
                    len(diffs) == 4
                    and diffs[0][0] > 0.35
                    and all(
                        abs(x - diffs[0][0]) < 0.0001 and abs(y - diffs[0][1]) < 0.0001
                        for x, y in diffs
                    )
                ), diffs
                print("Spacing preserved", key, diffs)

            assert not multi.count()
            page.get_by_role("button", name="More tools", exact=True).click()
            page.get_by_role("button", name="Try multi-select", exact=True).click()
            multi.click()
            bar.wait_for()
            click(0.21, 0.38)
            check(1)
            click(0.21, 0.38)
            check(0)
            drag(0.15, 0.32, 0.39, 0.59)
            check(4)
            snap("01-box")
            click(0.21, 0.38)
            check(3)
            click(0.21, 0.38)
            check(4)
            drag(0.21, 0.38, 0.38, 0.59)
            check(4)
            assert [s["verts_norm"] for s in saved(5)] == [
                s["verts_norm"] for s in shapes
            ]
            print("PASS rectangle, toggle, additive drag and original geometry")
            action("Copy to room")
            page.locator("[data-copy-placement]").wait_for()
            page.mouse.move(*at(0.69, 0.45))
            page.wait_for_timeout(160)
            snap("02-placement")
            click(0.69, 0.45)
            rows = saved(9)
            made = [s for s in rows if s["id"] not in {x["id"] for x in shapes}]
            spacing(shapes[:4], made, "verts_norm")
            assert all(
                s["condition_id"] == "area" and s["computed"]["area_sf"] > 0
                for s in made
            )
            page.keyboard.press("Escape")
            multi.click()
            action("Polygon")
            for pt in [(0.56, 0.28), (0.82, 0.28), (0.82, 0.64), (0.56, 0.64)]:
                click(*pt)
            snap("03-polygon")
            page.keyboard.press("Enter")
            check(4)
            snap("04-selected")
            action("Delete")
            saved(5)
            page.keyboard.press("Control+z")
            saved(9)
            print("PASS polygon, delete copy and undo")
            action("Markups")
            action("Rectangle")
            drag(0.14, 0.26, 0.39, 0.65)
            check(4)
            snap("05-markups")
            action("Copy to room")
            click(0.69, 0.45)
            rows = saved(8, "markups")
            spacing(
                marks,
                [m for m in rows if m["id"] not in {x["id"] for x in marks}],
                "from",
            )
            check(4)
            snap("06-copied")
            page.keyboard.press("Delete")
            saved(4, "markups")
            page.keyboard.press("Control+z")
            saved(8, "markups")
            saved(9)
            page.keyboard.press("Escape")
            expect(bar).to_have_count(0)
            print("PASS drawing markup copy/delete/undo, takeoffs intact, Escape")
            page.reload()
            stage.wait_for()
            page.wait_for_timeout(800)
            saved(9)
            saved(8, "markups")
            expect(multi).to_have_count(0)
            snap("07-reload")
            assert not errors, errors
            print("PASS reload, no browser exceptions")
        except Exception:
            snap("failure")
            print(errors, page.locator("body").inner_text()[:370])
            raise
finally:
    app.terminate()
    try:
        app.wait(8)
    except subprocess.TimeoutExpired:
        app.kill()
        app.wait()
    srv.shutdown()
    workspace.cleanup()
