#!/usr/bin/env python3
"""Exercise production routes against disposable COPIES of fixture projects.

No hosted calls, parsing, deployments or live-workspace writes. Case files use
relative API paths, agent read-only tools and explicit request bodies. Captures
fail on any HTTP error; an unavailable export/tool is never a passing baseline.
"""
from __future__ import annotations

import argparse
import datetime
import io
import json
import os
import re
import shutil
import tempfile
import unicodedata
import zipfile
from pathlib import Path

from pdf_parity import (ROOT, SEARCH, capture_pdf, compare_image, digest, reader_match,
                        save_render, serial, write_json)


def client_for(workspace):
    # Set before importing app modules; disabled external integrations also
    # prevent .env defaults from selecting a developer/customer workspace.
    os.environ.update(SPLINE_WORKSPACE=str(workspace), DATABASE_URL="", OTP_ENV="test",
                      SPLINE_CAPTURE_MIRROR_DIR="", SPLINE_CAPTURE_JOB_MIRROR_ROOT="")
    import config
    import store
    import users
    import main
    from fastapi.testclient import TestClient
    config.WORKSPACE_DIR = workspace
    store.PROJECTS_DIR = workspace / "projects"
    config.AGENT_TOKEN = "synthetic-pdf-parity-agent"
    config.ROSTER = {"PDF Parity Manager": "precon_manager"}
    with (workspace / "otp_users.json").open("x") as fixture:
        json.dump([{"email": "parity@example.invalid", "name": "PDF Parity Manager", "role": "precon_manager", "pw": ""}], fixture)
    client = TestClient(main.app)
    client.cookies.set("spline_session", users.make_token("PDF Parity Manager"))
    return client


def require(response):
    if response.status_code != 200:
        raise ValueError(f"{response.request.method} {response.request.url.path}: HTTP {response.status_code} {response.text[:400]}")
    return response


def workbook(data):
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    try:
        return {ws.title: [[cell.coordinate, cell.data_type, serial(cell.value)
                            if not isinstance(cell.value, (datetime.date, datetime.datetime))
                            else cell.value.isoformat()]
                           for row in ws for cell in row if cell.value is not None]
                for ws in book.worksheets}
    finally:
        book.close()


def archive(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        result = {}
        for name in z.namelist():
            content = z.read(name)
            if name == "opentakeoff.project.json":
                manifest = json.loads(content)
                # This is the only volatile manifest field; embedded takeoff
                # and plan content are exact, including any stored metadata.
                manifest.pop("created", None)
                result[name] = manifest
            else:
                result[name] = digest(content)
        return result


def dxf(data):
    import ezdxf
    def one(payload):
        doc = ezdxf.read(io.StringIO(payload.decode()))
        entities = []
        for e in doc.modelspace():
            attrs = {k: serial(v) for k, v in e.dxf.all_existing_dxf_attribs().items()
                     if k not in {"handle", "owner"}}
            if e.dxftype() == "LWPOLYLINE":
                attrs["points"] = serial(list(e.get_points()))
            entities.append({"type": e.dxftype(), "attributes": attrs})
        return {"entities": entities, "layers": [l.dxf.name for l in doc.layers],
                "audit_errors": len(doc.audit().errors)}
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return {name: one(z.read(name)) for name in sorted(z.namelist())}
    return one(data)


def optional_content(data):
    """Resolve OCG references so layer hierarchy/configuration is comparable."""
    from pypdf import PdfReader
    from pypdf.generic import BooleanObject, IndirectObject, NullObject
    def resolve(value, depth=0):
        if depth > 32:
            raise ValueError("cyclic or excessive optional-content structure")
        if isinstance(value, IndirectObject):
            return resolve(value.get_object(), depth + 1)
        if isinstance(value, BooleanObject):
            return value.value
        if isinstance(value, NullObject):
            return None
        if isinstance(value, dict):
            return {str(k): resolve(v, depth + 1) for k, v in value.items()}
        if isinstance(value, list):
            return [resolve(v, depth + 1) for v in value]
        return serial(value)
    return resolve(PdfReader(io.BytesIO(data)).trailer["/Root"].get("/OCProperties"))


def record(projects, output, as_of=None):
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="otp-pdf-projects-") as scratch:
        workspace = Path(scratch)
        shutil.copytree(projects, workspace / "projects")
        client = client_for(workspace)
        if as_of:
            fixed = datetime.date.fromisoformat(as_of)
            class ExportDate(datetime.date):
                @classmethod
                def today(cls):
                    return fixed
            class ExportDateTime(datetime.datetime):
                @classmethod
                def now(cls, tz=None):
                    return cls.combine(fixed, datetime.time(), tzinfo=tz)
            import bidsheet_export
            import canvas_export
            import proposal_export
            bidsheet_export.date = proposal_export.date = ExportDate
            canvas_export.datetime = ExportDateTime
        result = {}
        for project in sorted((workspace / "projects").iterdir()):
            if not project.is_dir() or not (project / "project.json").is_file():
                continue
            pid = project.name
            folder = output / pid
            folder.mkdir()
            write_json(folder / "input-hashes.json", {
                str(p.relative_to(project)): digest(p.read_bytes()) for p in sorted(project.rglob("*"))
                if p.is_file()})
            prefix = f"/api/projects/{pid}"
            old_model = require(client.get(prefix + "/model")).json()
            headers = {"X-Model-Base-Rev": str(old_model["rev"])}
            estimates = require(client.post(prefix + "/estimate", json={"base_rev": old_model["rev"]},
                                             headers=headers)).json()
            priced = require(client.get(prefix + "/priced-estimate")).json()
            import agent_tools
            from modules.estimator_guide.model import WorksheetModel
            model = WorksheetModel.model_validate(require(client.get(prefix + "/model")).json())
            ann = require(client.get(prefix + "/canvas/annotations")).json()
            # Match the actual estimate's quantity join and tool presentation.
            accepted = {"shapes": [{k: shape.get(k) for k in
                        ("id", "condition_id", "sheet_id", "measure_role", "verts_norm", "computed")}
                        for shape in ann.get("shapes", [])
                        if not (shape.get("origin") or {}).get("reviewed") is False],
                        "scope_items": [s.model_dump() for s in model.scope_items]}
            state = {"accepted": accepted, "build_estimate": estimates,
                     "estimate_summary": agent_tools._view_priced_summary(priced, {}),
                     "priced_lines": priced, "cases": {}, "text_tools": {}, "assistant_images": {}}
            import plan_search
            import sheet_image
            import store
            from PIL import Image
            rec = store.get_project(pid)
            # the sheet titles come with the set's index (the Plan Indexer's): not read here
            state["text_tools"]["search_drawings"] = {
                q: plan_search.search_plan_set(project, rec, q) for q in SEARCH}
            for sheet in ann["sheets"]:
                key = sheet["sheet_id"]
                state["text_tools"][key] = {
                    "read_sheet_text": sheet_image.extract_sheet_text(project / "source", key),
                    "find_text": {q: sheet_image.search_sheet_text(project / "source", key, q) for q in SEARCH}}
                for number, crop in enumerate((None, (.1, .2, .65, .75))):
                    data, meta = sheet_image.render_sheet_image(project / "source", key, crop=crop, px=1100,
                                                                 ann=ann, grid_ppf=10)
                    name = f"assistant-{len(state['assistant_images'])}"
                    with Image.open(io.BytesIO(data)) as image:
                        pixels = save_render(image, folder, name)
                    state["assistant_images"][name] = {"meta": meta, **pixels}
            cases_path = project / "pdf_parity_cases.json"
            if not cases_path.is_file():
                raise ValueError(f"{pid}: missing pdf_parity_cases.json; do not silently omit measurement gates")
            cases = json.loads(cases_path.read_text())
            required = {"base", "transitions", "symbols", "rooms", "trace", "wall_model"}
            if not required <= {c["gate"] for c in cases}:
                raise ValueError(f"{pid}: cases must cover {sorted(required)}")
            agent_headers = {"X-Spline-Agent-Token": "synthetic-pdf-parity-agent"}
            for case in cases:
                if case["method"] not in {"GET", "POST"}:
                    raise ValueError("parity cases only permit GET and read-only POST")
                path = case["path"]
                allowed = {"/canvas/derive-base", "/canvas/derive-transitions", "/canvas/symbol-sweep",
                           "/canvas/agent-detect-rooms", "/canvas/agent-trace-room", "/canvas/wall-model"}
                if path not in allowed or (case.get("body") or {}).get("propose"):
                    raise ValueError("parity cases must be read-only measurement routes")
                with TestClientAgent(client):
                    reply = require(client.request(case["method"], prefix + path, json=case.get("body"),
                                                   headers=agent_headers)).json()
                # Execution timing is not measurement output.
                if isinstance(reply, dict):
                    reply.pop("elapsed_ms", None)
                    # These are operational receipts, not PDF-reader geometry.
                    # Their contracts are exercised by the bounded-analysis and
                    # candidate tests. Keep every measurement/unknown field exact.
                    for field in ("metrics", "coverage", "partial", "reason", "label_count"):
                        reply.pop(field, None)
                state["cases"][case["name"]] = reply
            write_json(folder / "state.json", state)
            exports = {"bidsheet.xlsx": "/bidsheet", "condition-report.xlsx": "/condition-report",
                       "proposal.pdf": "/proposal", "marked-set.pdf": "/canvas/export",
                       "takeoff.dxf": "/canvas/dxf", "project.otk": "/archive"}
            metadata = {}
            for name, route in exports.items():
                data = require(client.get(prefix + route)).content
                (folder / name).write_bytes(data)
                if name.endswith(".xlsx"):
                    metadata[name] = workbook(data)
                elif name.endswith(".otk"):
                    metadata[name] = archive(data)
                elif name.endswith(".dxf"):
                    metadata[name] = dxf(data)
                else:
                    capture_pdf(folder / name, folder / (name + ".inspection"), "pymupdf")
                    import pdfdoc
                    with pdfdoc.open_pdf(data, engine="pymupdf") as doc:
                        metadata[name] = {"pages": len(doc), "sizes": [list(p.rect) for p in doc],
                                          "text": [p.get_text() for p in doc],
                                          "drawings": [len(p.get_drawings(extended=True)) for p in doc],
                                          "images": [len(p.get_images()) for p in doc],
                                          "layers": [v for v in pdfdoc.optional_content_groups(doc).values()],
                                          "optional_content": optional_content(data)}
            write_json(folder / "exports.json", metadata)
            result[pid] = {"exports": len(exports), "cases": len(cases), "estimate_lines": len(model.estimate_lines)}
        client.close()
        if not result:
            raise ValueError("no fixture projects")
        write_json(output / "projects.json", result)


class TestClientAgent:
    """Agent routes forbid presenting a human cookie at the same time."""
    def __init__(self, client):
        self.client = client

    def __enter__(self):
        self.saved = dict(self.client.cookies)
        self.client.cookies.clear()

    def __exit__(self, *_):
        self.client.cookies.update(self.saved)


# The WeasyPrint proposal embeds whatever Helvetica-class font the host's
# fontconfig resolves (Nimbus Sans, Helvetica, DejaVu...), so glyph boxes,
# drawings and pixels are host-dependent. Cross-host diagnostics compare
# page count/sizes, normalized text and money; release mode also checks visuals.
def normalize_text(text):
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"-\s*\n\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def money(text):
    return sorted(re.findall(r"-?\$\s?[\d,]+(?:\.\d+)?", normalize_text(text)))


def near_sizes(a, b):
    return len(a) == len(b) and all(len(x) == len(y) and all(abs(i - j) <= 1e-6 for i, j in zip(x, y))
                                    for x, y in zip(a, b))


def compare_font_independent(key, old, new, check):
    name = key + "/proposal.pdf"
    check("proposal_pages", name, old["pages"] == new["pages"])
    check("proposal_sizes", name, near_sizes(old["sizes"], new["sizes"]))
    check("proposal_text", name, [normalize_text(t) for t in old["text"]] ==
          [normalize_text(t) for t in new["text"]])
    check("proposal_money", name, [money(t) for t in old["text"]] == [money(t) for t in new["text"]])


# Exact structure; coordinates tolerate platform libm noise (~1e-5 pt).
EXPORT_TOLERANCE = {"drawings": .25, "layers": 0, "frame": 1e-6, "words": .5, "blocks": .5, "search": .5}


def compare_project(old_dir, new_dir, diff_dir, check, *, cross_host=False):

    key = old_dir.name
    for filename in ("input-hashes.json", "state.json", "exports.json"):
        old = json.loads((old_dir / filename).read_text())
        new = json.loads((new_dir / filename).read_text())
        check("project_fields", key, old.keys() == new.keys())
        for field in old.keys() & new.keys():
            if field == "assistant_images":
                check("assistant_inventory", key, old[field].keys() == new[field].keys())
                for name in old[field].keys() & new[field].keys():
                    a, b = old[field][name], new[field][name]
                    check("assistant_meta", key, a["meta"] == b["meta"] and a["size"] == b["size"])
                    detail = compare_image(old_dir / a["image"], new_dir / b["image"], diff_dir / (name + ".png"))
                    check("assistant_renders", key, detail["passed"], detail.get("exact", False), detail)
            elif cross_host and filename == "exports.json" and field == "proposal.pdf":
                compare_font_independent(key, old[field], new[field], check)
            else:
                check("project:" + field, key, old[field] == new[field])
    # Cross-host diagnostics do not establish the proposal's visual gate.
    for name in (("marked-set.pdf",) if cross_host else ("proposal.pdf", "marked-set.pdf")):
        a_dir, b_dir = old_dir / (name + ".inspection"), new_dir / (name + ".inspection")
        old = json.loads((a_dir / "pages.json").read_text())["pages"]
        new = json.loads((b_dir / "pages.json").read_text())["pages"]
        check("export_page_count", key + "/" + name, len(old) == len(new))
        for n, (a, b) in enumerate(zip(old, new)):
            for field in ("drawings", "layers", "frame", "words", "blocks", "search"):
                check("export:" + field, f"{key}/{name}#{n + 1}",
                      reader_match(field, a[field], b[field], EXPORT_TOLERANCE[field]), a[field] == b[field])
            check("export_render_count", name, len(a["renders"]) == len(b["renders"]))
            for ri, (ar, br) in enumerate(zip(a["renders"], b["renders"])):
                detail = compare_image(a_dir / ar["image"], b_dir / br["image"],
                                       diff_dir / name / f"p{n + 1}-r{ri}.png")
                check("export_renders", f"{key}/{name}#{n + 1}", detail["passed"],
                      detail.get("exact", False), detail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("record", "demo"))
    parser.add_argument("projects", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--as-of", default=datetime.date.today().isoformat())
    args = parser.parse_args()
    if args.command == "record":
        record(args.projects, args.output, args.as_of)
    else:
        # Demo reset performs the same acceptance/estimate path as the tour.
        with tempfile.TemporaryDirectory(prefix="otp-pdf-demo-") as scratch:
            client = client_for(Path(scratch))
            require(client.post("/api/demo/reset"))
            # Four quantity/export projects exercise the actual normalized
            # geometry path through rotated CropBox + UserUnit pages.
            import hashlib
            import store
            from pdf_parity_fixtures import frame_fixture
            demo = Path(scratch) / "projects/demo-tour"
            base_ann = json.loads((demo / "takeoff_canvas/annotations.json").read_text())
            for rotation in (0, 90, 180, 270):
                pid = f"pdf-frame-{rotation}"
                project = Path(scratch) / "projects" / pid
                (project / "source").mkdir(parents=True)
                source = project / "source/frame.pdf"
                frame_fixture(source, rotation, "unit")
                fixture_record = {"id": pid, "name": f"Synthetic PDF frame {rotation}", "modules": {},
                          "source_files": [{"name": source.name, "kind": "plan", "bytes": source.stat().st_size,
                                            "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]}
                store._write(pid, fixture_record)
                # Expected visual dimensions follow the fixture's explicit
                # boxes; generation never depends on the migrating reader.
                w, h = (465.0625, 271.90625) if rotation in (0, 180) else (271.90625, 465.0625)
                shapes = []
                for index, (x0, x1) in enumerate(((.1, .5), (.502, .9))):
                    width, height = (x1 - x0) * w * .1, .6 * h * .1
                    shapes.append({"id": f"room-{index}", "sheet_id": source.name,
                                   "condition_id": f"cnd-{index:06d}", "measure_role": "floor_area",
                                   "verts_norm": [[x0, .2], [x1, .2], [x1, .8], [x0, .8]],
                                   "computed": {"area_sf": round(width * height, 2),
                                                "perimeter_lf": round(2 * (width + height), 2)}})
                ann = {"schema": "spline.takeoff_canvas.v1", "project_id": pid, "units": "imperial",
                       "conditions": base_ann["conditions"], "shapes": shapes, "markups": [],
                       "sheets": [{"sheet_id": source.name, "units_per_px": .05}]}
                write_json(project / "takeoff_canvas/annotations.json", ann)
                require(client.post(f"/api/projects/{pid}/canvas/commit"))
            shutil.copytree(Path(scratch) / "projects", args.projects)
            cases = json.loads((ROOT / "scripts/fixtures/pdf-parity-demo-cases.json").read_text())
            write_json(args.projects / "demo-tour/pdf_parity_cases.json", cases)
            for rotation in (0, 90, 180, 270):
                frame_cases = json.loads(json.dumps(cases).replace("A2.01-FINISH-PLAN.pdf", "frame.pdf"))
                for case in frame_cases:
                    if case["gate"] == "symbols":
                        case["body"]["seed"] = {"rect": [0, 0, 1, 1]}
                    if case["gate"] == "trace":
                        case["body"]["seed_norm"] = [.5, .5]
                write_json(args.projects / f"pdf-frame-{rotation}/pdf_parity_cases.json", frame_cases)
            client.close()


if __name__ == "__main__":
    main()
