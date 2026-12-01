"""Import projects (oss_import.py): every format an OpenTakeoff user has today lands in Premium with nothing lost.

Pinned here, per format (.otkx browser backup, .otk v1/v2, .takeoff.json, .otprofile, a Drive project folder):
- preview writes nothing and says what will land; commit makes one project per project in the file;
- diff check against the source: shape / condition / markup / approval counts, quantities as computed (same scale ⇒
  same numbers), provenance (author, method, agent vs person, reviewed, agent_correction, scale origin) kept, never
  downgraded to pencil; snapshots → takeoff revisions; pdf_revs → source_files lineage; estimate settings, bid
  proposal and RFIs → model.json; everything else verbatim in takeoff_canvas/oss_extras.json;
- shapes on plans that are not in the file wait (held) and come back once the plan is uploaded;
- libraries merge into the company library without overwriting existing items; credentials never travel;
- round trip: Premium .otk v2 export → import gives the same takeoff.
"""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

import main
import oss_import
import project_archive
import store
import oss_fixtures as fx


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path / "projects")
    (tmp_path / "projects").mkdir()
    return TestClient(main.app)


def _preview(client, name, data, **kw):
    r = client.post("/api/project-import/preview", files={"files": (name, data, "application/octet-stream")}, **kw)
    return r


def _import(client, name, data):
    r = _preview(client, name, data)
    assert r.status_code == 200, r.text
    c = client.post("/api/project-import/commit", json={"token": r.json()["token"]})
    assert c.status_code == 200, c.text
    return r.json(), c.json()


def _ann(client, pid):
    return client.get(f"/api/projects/{pid}/canvas/annotations").json()


def _by_id(items):
    return {x["id"]: x for x in items}


def _assert_same_takeoff(src: dict, ann: dict, held_ids=()):
    """The diff check: what the source has, the import has — counts, quantities, provenance. Sheet references are
    compared in this app's key form (page 1 is the file name alone)."""
    src = json.loads(json.dumps(src))
    for key in ("sheets", "shapes", "markups", "approvals"):
        for item in src.get(key) or []:
            item["sheet_id"] = oss_import._sheet_key(item["sheet_id"])
    src_shapes = {s["id"]: s for s in src["shapes"] if s["id"] not in held_ids}
    got = _by_id(ann["shapes"])
    assert set(got) == set(src_shapes)
    for sid, s in src_shapes.items():
        g = got[sid]
        assert g["computed"] == s["computed"], sid                       # quantities as computed, not recomputed
        assert g["verts_norm"] == s["verts_norm"] and g["measure_role"] == s["measure_role"]
        assert g.get("origin") == s.get("origin"), sid                   # provenance: never downgraded to pencil
        assert g["sheet_id"] == s["sheet_id"], sid
    assert _by_id(ann["conditions"]) == _by_id(src["conditions"])        # pricing and every field kept
    # a markup with no geometry the canvas can draw (m2) is kept in oss_extras, never put where it breaks the canvas
    assert [m["id"] for m in ann.get("markups", [])] == [m["id"] for m in src["markups"] if m["id"] not in held_ids and m["id"] != "m2"]
    assert ann.get("approvals") == src.get("approvals")
    src_sheets = {s["sheet_id"]: s for s in src["sheets"]}
    for s in ann["sheets"]:
        want = src_sheets[s["sheet_id"]]
        assert s["units_per_px"] == want["units_per_px"]
        assert (s.get("scale_source"), s.get("scale_confirmed")) == (want.get("scale_source"), want.get("scale_confirmed"))
        # an unconfirmed (agent / detected) scale stays unconfirmed; a confirmed one is the person's own
        assert s["scale_origin"]["confirmed"] is (want.get("scale_confirmed") is not False)


def _extras(pid):
    return json.loads((store.PROJECTS_DIR / pid / "takeoff_canvas" / "oss_extras.json").read_text())


# ── .otkx ────────────────────────────────────────────────────────────────────

def test_otkx_preview_writes_nothing_and_says_what_will_land(client):
    r = _preview(client, "browser.otkx", fx.otkx())
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["format"] == "otkx" and len(body["projects"]) == 2
    assert not list(store.PROJECTS_DIR.iterdir())
    browser = next(p for p in body["projects"] if p["key"] == "annotations")
    assert browser["name"] == "Lincoln Elementary" and browser["shapes"] == 4 and browser["held"] == 1
    assert {p["name"] for p in browser["plans"]} == {"A101.pdf", "A101.rev1.pdf", "A102.pdf"}
    assert browser["snapshots"] == 1 and browser["provenance"]["agent"] == 1 and browser["provenance"]["pending_review"] == 1
    assert browser["quantities"] == {"area_sf": 837.5, "linear_lf": 80.0, "count": 0.0}
    assert browser["estimate_total"] == 6206.89     # what the open-source app shows for this takeoff (by hand + its own JS)
    assert browser["estimate"] == {"estimate_settings": ["tax_pct", "overhead_pct", "profit_pct", "profit_mode"],
                                   "condition_pricing": ["CPT-1", "RB-1"],
                                   "bid_proposal": ["inclusions", "exclusions", "terms", "itemized"],
                                   "client_info": ["address", "architect"], "rfis": ["rfi-1"]}
    assert "rfis" in browser["kept_for_review"] and "door_answers" in browser["kept_for_review"]
    assert body["library"]["condition_templates"] == 2
    assert any("credentials" in n for n in body["notes"])


def test_otkx_imports_one_project_per_annotations_record_with_nothing_lost(client):
    _, out = _import(client, "browser.otkx", fx.otkx())
    assert [p["ok"] for p in out["projects"]] == [True, True]
    browser = next(p for p in out["projects"] if p["key"] == "annotations")
    drive = next(p for p in out["projects"] if p["key"] == "annotations:1AbCdriveFolder")
    pid = browser["project_id"]
    ann = _ann(client, pid)
    src = fx.oss_takeoff()
    _assert_same_takeoff(src, ann, held_ids={"s5"})
    # the canvas keys a plan's first page by the file name alone: "A101.pdf#1" lands on "A101.pdf"
    assert {s["sheet_id"] for s in ann["shapes"]} == {"A101.pdf", "A102.pdf"}
    assert {s["sheet_id"] for s in ann["sheets"]} == {"A101.pdf", "A102.pdf"}
    # decoded values: the Date is its ISO string, NaN is empty, undefined is gone, the escaped object is plain, the
    # typed array is its numbers
    shapes = _by_id(ann["shapes"])
    assert shapes["s1"]["created"] == "2026-05-01T10:00:00.000Z" and shapes["s2"]["weight"] is None
    assert "tmp" not in shapes["s3"]
    assert ann["markups"][0]["meta"] == {"$otkx": "literal", "n": 1} and ann["markups"][0]["ink"] == [0.5, 0.25, 1.0]
    # plans by name, lineage from pdf_revs; bytes verbatim
    rec = store.get_project(pid)
    files = {f["name"]: f for f in rec["source_files"]}
    assert set(files) == {"A101.pdf", "A101.rev1.pdf", "A102.pdf"}
    assert files["A101.rev1.pdf"]["superseded_by"] == "A101.pdf" and files["A101.rev1.pdf"]["rev"] == 1
    assert files["A101.pdf"]["revises"] == "A101.rev1.pdf" and files["A101.pdf"]["rev"] == 2
    assert (store.PROJECTS_DIR / pid / "source" / "A101.pdf").read_bytes().startswith(b"%PDF")
    assert rec["imported_from"]["format"] == "otkx" and rec["gc"] == "Acme Builders"
    # snapshot → takeoff revision
    revs = client.get(f"/api/projects/{pid}/canvas/revisions").json()["revisions"]
    assert [(r["name"], r["shapes"]) for r in revs] == [("Before addendum 1", 2)]
    # estimate settings / bid proposal / RFIs / client info → model.json
    model = json.loads((store.PROJECTS_DIR / pid / "model.json").read_text())
    assert model["exclusions"] == ["Moisture mitigation", "Floor prep beyond 1/8 in."]
    assert model["inclusions"] == ["Carpet tile", "Rubber base"]
    rfi = model["rfis"][0]
    assert (rfi["id"], rfi["title"], rfi["status"], rfi["answer"]) == ("rfi-1", "RFI-001 — Base height at gym?", "resolved", "6 inch per A-601.")
    # OpenTakeoff markups in their own order: tax on material cost, overhead and profit on the running total; no margins
    assert [(st["id"], st["kind"], st["basis"], st["rate_pct"]) for st in model["markup_stack"]] == [
        ("tax", "tax", "cost_marked_up", 7.0), ("overhead", "sell", "sell", 10.0), ("profit", "sell", "sell", 12.0)]
    assert (model["labor_margin_pct"], model["material_margin_pct"], model["freight_rate_pct"]) == (0.0, 0.0, 0.0)
    # proposal terms and the itemized layout print the same here; scope note and validity are kept and said
    assert rec["terms_text"] == "Net 30." and rec["proposal_layout"]["detail"] == "itemized"
    assert any("scope_note, valid_days" in n for n in browser["notes"])
    assert model["project_meta"]["address"] == "100 Main St" and model["project_meta"]["architect"] == "Studio A"
    # everything else verbatim
    ex = _extras(pid)
    for key in ("proposals", "condition_edit_proposals", "rfis", "estimate_settings", "bid_proposal", "client_info",
                "condition_columns", "provenance_counters", "door_answers", "layer_overrides", "session", "project_name"):
        assert ex["fields"][key] == src[key] or key in ("project_name",), key
    assert ex["held"]["shapes"][0]["id"] == "s5"
    assert [m["id"] for m in ex["undrawable_markups"]] == ["m2"]
    assert ex["browser"]["meta"]["rotations"] == {"A101.pdf#1": 90} and ex["browser"]["meta"]["sheet_pages"] == {"A101.pdf": 1}
    assert ex["browser"]["local_storage"] == {"opentakeoff.units": "imperial", "ot-recent": "[\"A101.pdf\"]"}
    assert "sk-should-never-travel" not in json.dumps(ex) and "sk-should-never-travel" not in json.dumps(out)
    # the Drive project: its own plans and its own snapshot
    dpid = drive["project_id"]
    assert drive["name"] == "Riverside Clinic" and {f["name"] for f in store.get_project(dpid)["source_files"]} == {"B201.pdf"}
    assert [r["name"] for r in client.get(f"/api/projects/{dpid}/canvas/revisions").json()["revisions"]] == ["Drive bid set"]


def test_otkx_library_merges_without_overwriting(client):
    import condition_library
    condition_library.save({"tag": "VCT-1", "name": "Our VCT", "trade": "flooring", "measure_kind": "area"}, by="Sam")
    _, out = _import(client, "browser.otkx", fx.otkx())
    lib = out["library"]
    assert lib["added"]["condition_templates"] == ["CPT-9"]
    assert lib["kept_existing"]["condition_templates"] == ["VCT-1"]
    assert next(e for e in condition_library.list_entries() if e["tag"] == "VCT-1")["name"] == "Our VCT"
    for k in ("material_library", "stamp_library", "report_templates", "report_theme", "company_profiles", "estimating_defaults"):
        assert k in lib["kept_for_review"], k
    import company_library
    kept = json.loads((company_library.root() / "oss_profile.json").read_text())["imports"][-1]["library"]
    assert kept["material_library"][0]["name"] == "Tile adhesive" and kept["condition_templates"][0]["finish_tag"] == "VCT-1"


def test_otkx_refusals_say_why(client):
    assert "browser_export.v1" in _preview(client, "x.otkx", fx.otkx(schema="opentakeoff.browser_export.v9")).json()["detail"]
    assert "unknown value tag" in _preview(client, "x.otkx", fx.otkx(unknown_tag=True)).json()["detail"]
    r = _preview(client, "x.otkx", fx.otkx(complete=False))
    assert r.status_code == 200 and any("incomplete" in n for n in r.json()["notes"])
    assert any("Huge.pdf" in n for n in r.json()["notes"])
    assert not list(store.PROJECTS_DIR.iterdir())


@pytest.mark.parametrize("name,data,words", [
    ("Lincoln job.otk", b"", ["Lincoln job.otk", "is empty"]),
    ("Lincoln job.otkx", b"", ["Lincoln job.otkx", "is empty"]),
    ("Lincoln job.otk", b"hello world" * 50, ["Lincoln job.otk", "isn't a zip archive"]),
    ("backup (1).otkx", b"<html>Sign in</html>", ["backup (1).otkx", "isn't a zip archive"]),
])
def test_a_damaged_download_is_named_by_the_persons_file_not_the_staging_copy(client, name, data, words):
    """A cut-off or saved-as-HTML .otk used to answer "upload.otk isn't valid JSON": the staging name, and JSON for a zip."""
    r = _preview(client, name, data)
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert all(w in detail for w in words), detail
    assert "upload." not in detail and "JSON" not in detail
    assert not list(store.PROJECTS_DIR.iterdir())


# ── .otk v1 / v2 ─────────────────────────────────────────────────────────────

def test_otk_v1_keeps_what_the_old_reader_dropped(client):
    _, out = _import(client, "job.otk", fx.otk_v1_with_everything())
    p = out["projects"][0]
    assert p["ok"] and p["plans"] == 2
    ann = _ann(client, p["project_id"])
    src = fx.oss_takeoff()
    _assert_same_takeoff(src, ann, held_ids={"s5"})
    shapes = _by_id(ann["shapes"])
    assert shapes["s1"]["origin"]["agent_correction"]["id"] == "corr-1"
    ex = _extras(p["project_id"])
    assert ex["fields"]["condition_edit_proposals"] == src["condition_edit_proposals"]
    assert ex["archive"]["schema"] == "opentakeoff.project_archive.v1" and ex["held"]["shapes"][0]["id"] == "s5"
    rec = store.get_project(p["project_id"])
    assert (rec["gc"], rec["bid_due_date"]) == ("Acme Builders", "2026-06-01")


def test_otk_with_no_plans_still_imports_and_holds_the_shapes(client):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(project_archive.MANIFEST_NAME, json.dumps({"schema": project_archive.ARCHIVE_SCHEMA, "takeoff": fx.oss_takeoff()}))
    _, out = _import(client, "noplans.otk", buf.getvalue())
    p = out["projects"][0]
    assert p["ok"] and p["plans"] == 0 and p["shapes"] == 0 and p["held"] == 7   # 5 shapes, 1 markup, 1 approval
    assert any("no plan PDFs" in n for n in p["notes"])


def test_a_plan_cut_off_in_the_file_is_kept_and_flagged_not_silently_imported(client):
    """A plan that starts with %PDF but never opens (a download cut off mid-file) used to import as if fine, and then every
    view of the sheet failed. It is kept exactly as it came, flagged on the project's file entry and named in the notes."""
    src = io.BytesIO(fx.otk_v1_with_everything())
    out = io.BytesIO()
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename.startswith("plans/") and info.filename.endswith("A101.pdf"):
                data = data[: len(data) // 2]
            zout.writestr(info.filename, data)
    _, res = _import(client, "job.otk", out.getvalue())
    p = res["projects"][0]
    assert p["ok"], p
    files = {f["name"]: f for f in store.get_project(p["project_id"])["source_files"]}
    damaged = [n for n, f in files.items() if f.get("unreadable")]
    assert damaged == ["A101.pdf"], files
    assert any("A101.pdf could not be opened" in n for n in p["notes"]), p["notes"]
    # the good plan is untouched and the takeoff still landed in full
    assert not any(f.get("unreadable") for n, f in files.items() if n != "A101.pdf")
    assert p["shapes"] > 0


def test_premium_otk_v2_round_trips(client, tmp_path):
    """Export a Premium project as .otk (v2), import it through the new service: the same takeoff, plans and facts."""
    rec = store.create_project("Round Trip", "Acme Builders", "K-12", "2026-11-03")
    pid = rec["id"]
    (store.PROJECTS_DIR / pid / "source" / "A101.pdf").write_bytes(fx.pdf("A101"))
    store.update_project(pid, source_files=[{"name": "A101.pdf", "sha256": "x", "kind": "plan", "rev": 3}],
                         work_packages=[{"id": "walls", "label": "Paint walls", "trade": "paint", "suite_id": None}],
                         active_work_package_id="walls", work_package_version=2)
    body = {"sheets": [{"sheet_id": "A101.pdf", "units_per_px": 0.05}],
            "conditions": [{"id": "c1", "finish_tag": "PT-1", "trade": "paint", "work_package_id": "walls",
                            "params": {"height_ft": 8},
                            "parameter_metadata": {"height_ft": {"dimension": "length", "unit": "ft", "origin": "user"}}}],
            "shapes": [{"id": "s1", "sheet_id": "A101.pdf", "condition_id": "c1", "measure_role": "floor_area",
                        "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]], "computed": {"area_sf": 120.0},
                        "origin": {"actor": "human", "method": "pencil"}}]}
    r = client.put(f"/api/projects/{pid}/canvas/annotations", json=body)
    assert r.status_code == 200, r.text
    data = client.get(f"/api/projects/{pid}/archive").content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert json.loads(z.read(project_archive.MANIFEST_NAME))["schema"] == project_archive.SCOPED_ARCHIVE_SCHEMA
    _, out = _import(client, "Round Trip.otk", data)
    new = out["projects"][0]["project_id"]
    a, b = _ann(client, pid), _ann(client, new)
    for key in ("conditions", "shapes", "units", "markups"):
        assert a.get(key) == b.get(key), key
    assert [s["units_per_px"] for s in a["sheets"]] == [s["units_per_px"] for s in b["sheets"]]
    nrec = store.get_project(new)
    assert [{k: w[k] for k in ("id", "label", "trade")} for w in nrec["work_packages"]] == \
        [{"id": "walls", "label": "Paint walls", "trade": "paint"}]
    assert nrec["active_work_package_id"] == "walls" and nrec["gc"] == "Acme Builders"
    assert nrec["source_files"][0]["rev"] == 3
    assert (store.PROJECTS_DIR / new / "source" / "A101.pdf").read_bytes() == (store.PROJECTS_DIR / pid / "source" / "A101.pdf").read_bytes()


# ── .takeoff.json ────────────────────────────────────────────────────────────

def test_canvas_export_keeps_every_shape_and_its_provenance(client):
    _, out = _import(client, "lincoln.takeoff.json", fx.canvas_export())
    p = out["projects"][0]
    assert p["ok"] and p["held"] == 7     # 5 shapes, 1 markup, 1 approval wait: a canvas export carries no PDFs
    pid = p["project_id"]
    held = _extras(pid)["held"]
    src = fx.oss_takeoff()
    assert [s["id"] for s in held["shapes"]] == [s["id"] for s in src["shapes"]]
    assert held["shapes"][0]["origin"] == src["shapes"][0]["origin"] and held["shapes"][0]["computed"] == src["shapes"][0]["computed"]
    # every role, not only floor_area / deduct / linear, and no recompute
    assert _by_id(_ann(client, pid)["conditions"]) == _by_id(src["conditions"])
    # upload the plans under the same names → the waiting shapes come back as they were
    src_dir = store.PROJECTS_DIR / pid / "source"
    for n in ("A101.pdf", "A102.pdf"):
        (src_dir / n).write_bytes(fx.pdf(n))
    store.update_project(pid, source_files=[{"name": "A101.pdf"}, {"name": "A102.pdf"}])
    r = client.post(f"/api/projects/{pid}/import/restore-held")
    assert r.json() == {"restored": 6, "waiting": 1}
    _assert_same_takeoff(src, _ann(client, pid), held_ids={"s5"})
    assert client.post(f"/api/projects/{pid}/import/restore-held").json() == {"restored": 0, "waiting": 1}


def test_canvas_export_with_wrong_schema_is_refused(client):
    r = _preview(client, "x.takeoff.json", json.dumps({"schema": "something.else"}).encode())
    assert r.status_code == 400 and "schema" in r.json()["detail"]


# ── .otprofile ───────────────────────────────────────────────────────────────

def test_profile_imports_libraries_only(client):
    prev, out = _import(client, "acme.otprofile", fx.profile())
    assert prev["projects"] == [] and out["projects"] == []
    assert sorted(out["library"]["added"]["condition_templates"]) == ["CPT-9", "VCT-1"]
    assert out["library"]["kept_for_review"]["company_profiles"] == 1
    # an open-source assembly is a recipe with no cost items behind it: kept for review, never a half-made assembly
    assert out["library"]["kept_for_review"]["assembly_library"] == 1
    # importing the same profile again adds nothing and overwrites nothing
    _, again = _import(client, "acme.otprofile", fx.profile())
    assert "added" not in again["library"] or "condition_templates" not in again["library"]["added"]
    assert sorted(again["library"]["kept_existing"]["condition_templates"]) == ["CPT-9", "VCT-1"]


# ── a Drive project folder ───────────────────────────────────────────────────

def test_folder_upload_imports_plans_takeoff_and_snapshots(client, tmp_path):
    proj = fx.folder(tmp_path / "drive")
    files, paths = [], []
    for p in sorted(proj.rglob("*")):
        if p.is_file():
            rel = str(p.relative_to(proj.parent))
            files.append(("files", (p.name, p.read_bytes(), "application/octet-stream")))
            paths.append(("paths", rel))
    r = client.post("/api/project-import/preview", files=files, data={"paths": [x[1] for x in paths]})
    assert r.status_code == 200, r.text
    assert r.json()["format"] == "folder" and r.json()["projects"][0]["name"] == "Riverside Clinic"
    out = client.post("/api/project-import/commit", json={"token": r.json()["token"]}).json()
    p = out["projects"][0]
    assert p["ok"] and p["plans"] == 2 and p["revisions"] == 1
    pid = p["project_id"]
    _assert_same_takeoff(fx.oss_takeoff(), _ann(client, pid), held_ids={"s5"})
    files = {f["name"]: f for f in store.get_project(pid)["source_files"]}
    assert _extras(pid)["folder_files"]["sync.json"] == {"drive_folder_id": "1AbC", "etag": "x"}
    assert _extras(pid)["sheets_json"]["files"][0] == {"id": "drv-a101", "name": "A101.pdf"}
    revs = client.get(f"/api/projects/{pid}/canvas/revisions").json()["revisions"]
    assert [r["name"] for r in revs] == ["As submitted"]


def test_zipped_folder_imports_too(client, tmp_path):
    proj = fx.folder(tmp_path / "drive", with_snapshot=False)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in proj.rglob("*"):
            if p.is_file():
                z.write(p, str(p.relative_to(proj.parent)))
    _, out = _import(client, "Riverside.zip", buf.getvalue())
    assert out["format"] == "folder" and out["projects"][0]["ok"] and out["projects"][0]["plans"] == 2


def _drive_job(parent, name, *, plan):
    """One more Drive project folder (its own plan, its own takeoff) beside others under `parent`."""
    proj = parent / name
    (proj / ".opentakeoff").mkdir(parents=True)
    (proj / f"{plan}.pdf").write_bytes(fx.pdf(plan))
    doc = fx.oss_takeoff()
    doc["project_name"] = name
    (proj / ".opentakeoff" / "annotations.json").write_text(json.dumps(doc))
    return proj


def test_a_whole_drive_download_imports_every_project_in_it(client, tmp_path):
    """A zip of the whole OpenTakeoff Drive folder holds one project per job. It used to import the first and say nothing
    of the rest: the others' takeoffs, estimates and plans stayed behind, unseen."""
    drive = tmp_path / "My Drive"
    jobs = [_drive_job(drive, "Riverside Clinic", plan="A101"), _drive_job(drive, "École № 7 — 学校", plan="B201"),
            _drive_job(drive / "Archive" / "2023", "Old Warehouse", plan="C301")]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for job in jobs:
            for p in job.rglob("*"):
                if p.is_file():
                    z.write(p, str(p.relative_to(tmp_path)))
    prev, out = _import(client, "My Drive.zip", buf.getvalue())
    assert prev["format"] == "folder" and [p["name"] for p in prev["projects"]] == sorted(
        ["Riverside Clinic", "École № 7 — 学校", "Old Warehouse"], key=lambda n: next(
            p["key"] for p in prev["projects"] if p["name"] == n))
    assert all(p["ok"] for p in out["projects"]) and len(out["projects"]) == 3, out
    by_name = {p["name"]: p for p in out["projects"]}
    # each project has ITS OWN plan: no job takes another's PDF
    for name, plan in (("Riverside Clinic", "A101.pdf"), ("École № 7 — 学校", "B201.pdf"), ("Old Warehouse", "C301.pdf")):
        files = [f["name"] for f in store.get_project(by_name[name]["project_id"])["source_files"]]
        assert files == [plan], (name, files)
        assert by_name[name]["plans"] == 1 and by_name[name]["conditions"] > 0


def test_a_download_everything_zip_is_named_and_pointed_at_the_restore_script_not_imported_as_a_project(client, tmp_path):
    """Read as a loose Drive folder, a whole-workspace download imported one project called "takeoff_canvas" with no plans."""
    import config
    import workspace_export
    job = config.WORKSPACE_DIR / "projects" / "lincoln-1a2b3c" / "takeoff_canvas"
    job.mkdir(parents=True)
    (job / "annotations.json").write_text(
        json.dumps({"schema": "spline.takeoff_canvas.v1", "conditions": [{"id": "c"}], "shapes": [], "sheets": []}))
    (config.WORKSPACE_DIR / "projects" / "lincoln-1a2b3c" / "project.json").write_text(json.dumps({"id": "lincoln-1a2b3c", "name": "Lincoln"}))
    snap = workspace_export.take_snapshot()
    data = b"".join(workspace_export.stream(snap))
    before = sorted(d.name for d in store.PROJECTS_DIR.iterdir())
    r = _preview(client, "opentakeoff-workspace.zip", data)
    assert r.status_code == 400, r.text
    assert "whole-workspace download" in r.json()["detail"] and "workspace_import.py" in r.json()["detail"]
    assert sorted(d.name for d in store.PROJECTS_DIR.iterdir()) == before


def test_a_single_project_folder_still_imports_as_one(client, tmp_path):
    proj = fx.folder(tmp_path / "drive", with_snapshot=False)
    _, out = _import(client, "Riverside.zip", _zip_of(proj, proj.parent))
    assert len(out["projects"]) == 1 and out["projects"][0]["ok"]


def _zip_of(folder, relative_to):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in folder.rglob("*"):
            if p.is_file():
                z.write(p, str(p.relative_to(relative_to)))
    return buf.getvalue()


def test_folder_paths_cannot_escape(client):
    r = client.post("/api/project-import/preview", files=[("files", ("a.json", b"{}", "application/json")),
                                                          ("files", ("b.json", b"{}", "application/json"))],
                    data={"paths": ["../evil/a.json", "x/b.json"]})
    assert r.status_code == 400 and "plain path" in r.json()["detail"]


# ── the guards ───────────────────────────────────────────────────────────────

def test_an_oversize_takeoff_moves_inline_images_to_project_files(client, monkeypatch):
    monkeypatch.setattr(oss_import, "MAX_ANN_BYTES", 200_000)
    doc = fx.oss_takeoff()
    import base64
    png = base64.b64encode(b"\x89PNG" + b"\0" * 300_000).decode()
    doc["conditions"][0]["swatch"] = "data:image/png;base64," + png
    doc["schema"] = "opentakeoff.takeoff_canvas.v1"
    _, out = _import(client, "big.takeoff.json", json.dumps(doc).encode())
    p = out["projects"][0]
    assert p["ok"], p
    pid = p["project_id"]
    ex = _extras(pid)
    (moved,) = ex["inline_files"].values()
    assert (store.PROJECTS_DIR / pid / moved["file"]).read_bytes().startswith(b"\x89PNG")
    swatch = _by_id(_ann(client, pid)["conditions"])["c1"]["swatch"]
    assert swatch == "oss-file:" + moved["file"].rsplit("/", 1)[1]


def test_a_plan_the_file_cannot_give_does_not_cost_the_project(client, monkeypatch):
    """A damaged or missing plan blob used to fail the whole project (its takeoff and estimate with it). The project is now
    imported without that plan, its shapes held for the PDF, and the plan is named in the notes."""
    real = oss_import._write_plan

    def boom(plan, source_dir):
        if plan.name == "B201.pdf":
            raise oss_import.ImportFailure("Couldn't import: bin/pdfs/2.bin is damaged (it failed its checksum).")
        return real(plan, source_dir)
    monkeypatch.setattr(oss_import, "_write_plan", boom)
    _, out = _import(client, "browser.otkx", fx.otkx())
    assert {p["key"]: p["ok"] for p in out["projects"]} == {"annotations": True, "annotations:1AbCdriveFolder": True}
    drive = next(p for p in out["projects"] if p["key"].startswith("annotations:"))
    assert drive["plans"] == 0 and drive["held"] > 0 and drive["conditions"] > 0
    assert any("B201.pdf could not be read from the file" in n and "failed its checksum" in n for n in drive["notes"]), drive["notes"]
    pid = drive["project_id"]
    assert not (store.PROJECTS_DIR / pid / "source" / "B201.pdf").exists()
    assert _extras(pid)["held"]["shapes"], "the shapes wait for the plan"


def test_a_project_that_truly_cannot_be_read_still_fails_alone(client, monkeypatch):
    real = main._write_annotations

    def boom(pid, doc, *a, **kw):
        if "B201.pdf" in json.dumps(doc):
            raise oss_import.ImportFailure("Couldn't import this project: its takeoff could not be saved.")
        return real(pid, doc, *a, **kw)
    monkeypatch.setattr(main, "_write_annotations", boom)
    _, out = _import(client, "browser.otkx", fx.otkx())
    oks = {p["key"]: p["ok"] for p in out["projects"]}
    assert oks == {"annotations": True, "annotations:1AbCdriveFolder": False}
    assert len([d for d in store.PROJECTS_DIR.iterdir() if d.is_dir()]) == 1   # the half-made one is removed


def test_commit_token_is_single_use_and_staging_is_removed(client):
    r = _preview(client, "x.takeoff.json", fx.canvas_export())
    token = r.json()["token"]
    assert client.post("/api/project-import/commit", json={"token": token}).status_code == 200
    assert client.post("/api/project-import/commit", json={"token": token}).status_code == 404
    assert client.post("/api/project-import/commit", json={"token": "../../etc"}).status_code == 404


def test_simultaneous_commits_of_one_token_write_the_project_once(client):
    """A double click, or a request retried while the first is still writing, used to run the import once per request:
    four commits of one preview made four copies of the job."""
    import threading
    token = _preview(client, "x.takeoff.json", fx.canvas_export()).json()["token"]
    codes = []

    def commit():
        codes.append(client.post("/api/project-import/commit", json={"token": token}).status_code)

    threads = [threading.Thread(target=commit) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200, 404, 404, 404], codes
    assert len([d for d in store.PROJECTS_DIR.iterdir() if d.is_dir()]) == 1


def _profile_with(**over):
    doc = json.loads(fx.otkx_profile_json() if hasattr(fx, "otkx_profile_json") else (
        (__import__("pathlib").Path(__file__).parent / "fixtures" / "oss_import" / "estimator.otprofile").read_text()))
    doc.update(over)
    return json.dumps(doc).encode()


def _commit_profile(client, data, apply=None, library=True):
    r = _preview(client, "estimator.otprofile", data)
    assert r.status_code == 200, r.text
    body = {"token": r.json()["token"], "library": library, **({"apply_library": apply} if apply is not None else {})}
    c = client.post("/api/project-import/commit", json=body)
    assert c.status_code == 200, c.text
    return r.json(), c.json()


def test_profile_preview_lists_each_library_item_and_what_applying_would_do(client):
    import costbook
    costbook.put("items", "mine", {"name": "  VCT   Adhesive ", "unit": "gal", "unit_cost": 29.0, "category": "material"})
    prev, _ = _commit_profile(client, _profile_with(), apply={})
    plan = prev["library_plan"]
    assert [m["name"] for m in plan["materials"]["new"]] == ["Carpet tile adhesive", "Seam sealer", "Floor finish", "Cove base adhesive"]
    (dup,) = plan["materials"]["exists"]
    assert dup["name"] == "VCT adhesive" and dup["yours"] == 29.0 and dup["theirs"] == 31, "an existing name is matched, with both prices shown"
    assert plan["assemblies"]["new"] == ["CPT-1 standard install", "VCT-1 standard install"]
    assert plan["defaults"]["default_overhead_pct"] == {"new": 10.0, "yours": 0.0}
    assert plan["kept_names"]["stamp_library"][0] == "Plank / tile direction"
    assert plan["kept_names"]["company_profiles"] == ["Bluegrass Flooring LLC"]


def test_nothing_beyond_condition_templates_is_applied_unless_asked(client):
    import costbook
    import settings as settings_mod
    _, out = _commit_profile(client, _profile_with())            # the old call shape: no apply_library
    assert not costbook.load()["items"] and settings_mod.get_settings()["default_overhead_pct"] == 0.0
    assert out["library"]["kept_for_review"]["material_library"] == 5 and out["library"]["kept_for_review"]["assembly_library"] == 2


def test_materials_assemblies_and_defaults_land_where_the_app_keeps_them_and_never_overwrite(client):
    import company_library as lib
    import costbook
    import settings as settings_mod
    costbook.put("items", "mine", {"name": "VCT adhesive", "unit": "gal", "unit_cost": 29.0, "category": "material"})
    settings_mod.update_settings(default_overhead_pct=4.0)
    _, out = _commit_profile(client, _profile_with(), apply={"materials": True, "assemblies": True})
    rep = out["library"]
    assert sorted(rep["added"]["material_library"]) == ["Carpet tile adhesive", "Cove base adhesive", "Floor finish", "Seam sealer"]
    assert rep["kept_existing"]["material_library"] == ["VCT adhesive"]
    items = {r["name"]: r for r in costbook.load()["items"].values()}
    assert items["Carpet tile adhesive"]["unit_cost"] == 42 and items["Carpet tile adhesive"]["unit"] == "gal"
    assert items["Carpet tile adhesive"]["coverage"] == 200 and items["Carpet tile adhesive"]["category"] == "material"
    assert items["VCT adhesive"]["unit_cost"] == 29.0, "the price you had is kept"
    asm = {t["name"]: t for t in lib.list_templates("assembly") if not t.get("builtin")}
    assert set(asm) == {"CPT-1 standard install", "VCT-1 standard install"} and rep["added"]["assembly_library"] == list(asm)
    comps = asm["VCT-1 standard install"]["components"]
    assert [c["item"] for c in comps] == ["VCT adhesive", "Floor finish"]
    assert comps[0]["cost_item_ref"] == "mine" and comps[1]["cost_item_ref"] == items["Floor finish"]["id"]   # linked to YOUR item
    assert comps[0]["coverage"] == 150 and comps[0]["basis"] == "area_sf"
    assert settings_mod.get_settings()["default_overhead_pct"] == 4.0, "defaults are not applied unless ticked"
    assert rep["kept_names"]["stamp_library"] and rep["kept_names"]["company_profiles"] == ["Bluegrass Flooring LLC"]
    assert "material_library" not in rep["kept_for_review"] and rep["kept_for_review"]["stamp_library"] == 5
    # the same file again adds nothing and overwrites nothing
    _, again = _commit_profile(client, _profile_with(), apply={"materials": True, "assemblies": True})
    assert "material_library" not in again["library"].get("added", {}) and "assembly_library" not in again["library"].get("added", {})
    assert len(costbook.load()["items"]) == 5 and len([t for t in lib.list_templates("assembly") if not t.get("builtin")]) == 2


def test_estimating_defaults_are_applied_only_when_ticked_and_say_what_changed(client):
    import settings as settings_mod
    _, out = _commit_profile(client, _profile_with(), apply={"defaults": True})
    got = settings_mod.get_settings()
    assert got["default_overhead_pct"] == 10.0 and got["default_profit_pct"] == 12.0 and got["default_tax_rate_pct"] == 6.0
    assert got["standard_exclusions"] == ["Moisture mitigation", "Asbestos abatement"] and got["terms_text"] == "Net 30."
    assert "default_overhead_pct" in out["library"]["added"]["estimating_defaults"]
    # a margin on the price is carried as the markup this app's profit step is: 15% of the price = 17.6471% on cost
    prof = json.loads(__import__("pathlib").Path(__file__).parent.joinpath("fixtures/oss_import/estimator.otprofile").read_text())
    prof["estimating_defaults"].update(profit_pct=15, profit_mode="margin")
    _commit_profile(client, json.dumps(prof).encode(), apply={"defaults": True})
    assert abs(settings_mod.get_settings()["default_profit_pct"] - 17.6471) < 0.001


def test_an_assembly_whose_material_is_nowhere_is_named_not_made_empty(client):
    import company_library as lib
    prof = json.loads(__import__("pathlib").Path(__file__).parent.joinpath("fixtures/oss_import/estimator.otprofile").read_text())
    prof["assembly_library"].append({"id": "asm-3", "name": "Mystery install", "items": [{"name": "Unobtainium", "unit": "ea", "per": 10, "basis": "area"}]})
    prev, out = _commit_profile(client, json.dumps(prof).encode(), apply={"materials": True, "assemblies": True})
    assert prev["library_plan"]["assemblies"]["needs_materials"] == [{"name": "Mystery install", "missing": ["Unobtainium"]}]
    assert [m for m in out["library"]["failed"]["assembly_library"]] == ["Mystery install: needs the material(s) Unobtainium in the cost library"]
    assert "Mystery install" not in {t["name"] for t in lib.list_templates("assembly")}


def test_a_file_already_imported_is_recognised_in_the_next_preview(client):
    """Importing the same file twice made a same-named duplicate with no word. The preview now names the project it already
    made from this file (same hash, same project in it); a different file or another project in it is not a match."""
    data = fx.otkx()
    first = _preview(client, "browser.otkx", data).json()
    assert all(p["already_imported"] == [] for p in first["projects"])
    commit = client.post("/api/project-import/commit", json={"token": first["token"], "projects": ["annotations"]}).json()
    made = commit["projects"][0]["project_id"]
    again = _preview(client, "renamed copy.otkx", data).json()          # the same bytes under another name
    by_key = {p["key"]: p for p in again["projects"]}
    (hit,) = by_key["annotations"]["already_imported"]
    assert hit["project_id"] == made and hit["name"] == store.get_project(made)["name"] and hit["at"]
    assert by_key["annotations:1AbCdriveFolder"]["already_imported"] == []      # the other project in the file was not imported
    assert store.get_project(made)["imported_from"]["sha256"]
    other = _preview(client, "other.otkx", fx.otkx(extra_meta={"note": [{"id": "n1"}]})).json()
    assert all(p["already_imported"] == [] for p in other["projects"])


def test_owner_seat_cannot_import(client):
    import users
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token("Olive Owner"))
    assert _preview(c, "x.takeoff.json", fx.canvas_export()).status_code == 403


def test_decoder_tags():
    d = oss_import.Decoder(read_bin=lambda p: b"\x01\x00\x02\x00")
    assert d.decode({"a": {"$otkx": "undef"}, "b": [{"$otkx": "undef"}], "c": {"$otkx": "bigint", "v": "9007199254740993"}}) == \
        {"b": [None], "c": 9007199254740993}
    assert d.decode({"$otkx": "view", "ctor": "Uint16Array", "path": "bin/meta/0.bin", "size": 4}) == [1, 2]
    ref = d.decode({"$otkx": "view", "ctor": "DataView", "path": "bin/meta/0.bin", "size": 4})
    assert isinstance(ref, oss_import.BinRef)
    with pytest.raises(oss_import.ImportFailure):
        d.decode({"$otkx": "blob", "path": "../../etc/passwd"})
    with pytest.raises(oss_import.ImportFailure):
        d.decode({"$otkx": "num", "v": "12"})


def test_unreadable_geometry_is_kept_for_review_not_put_on_the_canvas():
    doc = fx.oss_takeoff()
    doc["shapes"][1]["verts_norm"] = [{"x": 0.1, "y": 0.2}]
    m = oss_import.map_takeoff(doc, {"A101.pdf", "A102.pdf"})
    assert [s["id"] for s in m.extras["undrawable_shapes"]] == ["s2"]
    assert "s2" not in {s["id"] for s in m.doc["shapes"]}
    assert [x["id"] for x in m.extras["undrawable_markups"]] == ["m2"]


def test_a_legacy_drive_folder_with_a_loose_annotations_json_imports(client, tmp_path):
    proj = tmp_path / "Old Job"
    proj.mkdir()
    (proj / "A101.pdf").write_bytes(fx.pdf("A101"))
    doc = fx.oss_takeoff()
    doc["schema"] = "opentakeoff.takeoff_canvas.v1"
    (proj / "annotations.json").write_text(json.dumps(doc))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in proj.rglob("*"):
            z.write(p, str(p.relative_to(tmp_path)))
    prev, out = _import(client, "Old Job.zip", buf.getvalue())
    assert prev["format"] == "folder" and any("loose annotations.json" in n for n in prev["projects"][0]["notes"])
    assert out["projects"][0]["ok"] and out["projects"][0]["shapes"] == 3   # s1-s3 on A101; s4 / s5 wait for their plans


@pytest.mark.parametrize("settings", [
    {"tax_pct": 7, "overhead_pct": 10, "profit_pct": 12, "profit_mode": "markup"},
    {"tax_pct": 8.25, "overhead_pct": 12.5, "profit_pct": 20, "profit_mode": "margin"},
    {"tax_pct": 6, "overhead_pct": 0, "profit_pct": 33.33, "profit_mode": "margin"},
    {"tax_pct": 0, "overhead_pct": 0, "profit_pct": 0, "profit_mode": "markup"},
])
def test_open_source_markups_price_the_same_through_the_converted_stack(client, settings):
    """The stack an import writes reproduces estimate.js's arithmetic on the same material and labor cost, to the cent."""
    from modules.estimator_guide.model import WorksheetModel, EstimateAddon
    import pricing
    fields, why = oss_import.markup_stack_for(settings)
    assert fields, why
    addons = [EstimateAddon(id="m1", name="CPT-1 material", qty=687.5, unit="sf", unit_cost=3.25, section="material"),
              EstimateAddon(id="m2", name="Adhesive", qty=5, unit="ea", unit_cost=31.9, section="material"),
              EstimateAddon(id="l1", name="CPT-1 labor", qty=627.5, unit="sf", unit_cost=1.1, section="labor")]
    model = WorksheetModel(project_id="p", addons=addons, **fields)
    priced = pricing.price_model(model, {"items": {}, "units": {}, "source": "test"}, alternates=False) \
        if "alternates" in pricing.price_model.__code__.co_varnames else pricing.price_model(model, {"items": {}, "units": {}, "source": "test"})
    want = oss_import.oss_markups(687.5 * 3.25 + 5 * 31.9, 627.5 * 1.1, settings)
    t = priced["totals"]
    assert round(t.get("tax_in_cost", 0), 2) == want["tax"]
    fields2, adjustment = oss_import.reconcile_cents(fields | {"addons": [a.model_dump() for a in addons]}, want["total"])
    assert abs(adjustment) <= 0.02
    m2 = WorksheetModel(project_id="p", **fields2)
    assert round(pricing.price_model(m2, {"items": {}, "units": {}, "source": "test"})["totals"]["bid_total"], 2) == want["total"]


def test_a_margin_the_stack_cannot_carry_is_kept_for_review():
    fields, why = oss_import.markup_stack_for({"profit_pct": 60, "profit_mode": "margin"})
    assert fields is None and "past the 100%" in why


def test_the_ported_open_source_estimate_prices_the_fixture_by_hand():
    """totals.js + estimate.js, ported: CPT-1 = 640 - 12.5 + 210 + 99 SF (s5 counts there too: the open-source app
    totals every shape it holds), 8% waste; RB-1 = 80 LF; adhesive 1 gal / 150 SF rounded up."""
    est = oss_import.oss_price_estimate(fx.oss_takeoff())
    cpt = next(l for l in est["lines"] if l["finish_tag"] == "CPT-1" and l["main"])
    assert (cpt["material_qty"], cpt["labor_qty"]) == (1011.42, 936.5)
    assert cpt["materials"][0]["qty"] == 7 and cpt["materials"][0]["cost"] == 223.3
    assert cpt["labor_cost"] == 1030.15
    rb = [l for l in est["lines"] if l["finish_tag"] == "RB-1"]
    assert [(l["unit"], l["optional"], l["material_cost"], l["labor_cost"]) for l in rb] == [("LF", False, 168.0, 72.0), ("SF", True, 0, 0)]
    assert est["material"] == round(cpt["material_cost"] + 223.3 + 168.0, 2) and est["labor"] == 1102.15
    assert est["unpriced"] == []


def test_an_imported_estimate_totals_what_the_open_source_app_totals(client):
    _, out = _import(client, "browser.otkx", fx.otkx())
    pid = next(p for p in out["projects"] if p["key"] == "annotations")["project_id"]
    from modules.estimator_guide import pipeline
    import pricing
    model = pipeline.load_model(pid)
    priced = pricing.price_model(model, {"items": {}, "units": {}, "source": "test"})
    want = _extras(pid)["oss_estimate_totals"]
    assert want == {k: oss_import.oss_price_estimate(fx.oss_takeoff())[k] for k in want}
    t = priced["totals"]
    assert (round(t.get("tax_in_cost", 0), 2), round(t["bid_total"], 2)) == (want["tax"], want["total"])
    assert round(t["labor_cost"], 2) == want["labor"]
    names = [a.name for a in model.addons]
    assert "CPT-1 SF material" in names and "CPT-1 SF: Carpet adhesive (gal)" in names and "RB-1 LF labor" in names


def test_a_line_whose_cents_this_app_would_round_differently_is_carried_as_its_cents():
    est = {"lines": [{"id": "c", "finish_tag": "X", "unit": "SF", "material_qty": 10.0, "labor_qty": 10.0,
                      "material_rate": 1.23456, "labor_rate": None, "material_cost": 12.35, "labor_cost": 0, "materials": []}],
           "unpriced": []}
    addons, _ = oss_import.oss_estimate_addons(est)
    from markup import line_amount
    a = addons[0]
    assert line_amount(a["qty"], a["unit_cost"]) == 12.35


def test_ai_provider_settings_never_travel():
    """The app takes no user AI key or provider: a backup's AI settings are dropped, never mapped or kept."""
    keep = ["opentakeoff_units", "ot-author", "opentakeoff_recent_projects", "opentakeoff_company"]
    drop = ["opentakeoff_ai_provider", "ot.ai.model", "opentakeoff_byok", "ot-openai-base", "opentakeoff.provider"]
    assert [k for k in keep + drop if oss_import._AI_SETTING.search(k)] == drop
