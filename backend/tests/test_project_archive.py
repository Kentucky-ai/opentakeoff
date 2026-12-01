"""Project archive (.otk): the whole job as one portable file (project_archive.py).

Pinned here:
- GET /archive packs every source PDF verbatim plus the takeoff document and the
  project's facts, in OpenTakeoff's format (opentakeoff.project.json + plans/);
  nothing tenant-private rides along (no share token, owner, AI settings, rev);
- POST /import-archive makes a NEW project from it: plans byte-identical with
  their revision lineage, the takeoff loaded as the canvas annotations, facts kept;
- an OpenTakeoff (Lite) archive — plans as bare names, its own takeoff schema — opens;
- shapes on a sheet the archive has no plan for are left out and counted;
- a non-zip, a zip with no manifest, an unknown schema and an archive with no
  plans are 400s that say why.
"""
import io
import os
import json
import zipfile

import pdf_fixtures as fitz
import pytest
from fastapi.testclient import TestClient

import main
import project_archive
import store


def _pdf(text):
    doc = fitz.open()
    doc.new_page(width=300, height=200).insert_text((40, 60), text)
    return doc.tobytes()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", tmp_path)
    return TestClient(main.app)


def _seed(client, tmp_path):
    rec = store.create_project("Lincoln Elementary", "Acme Builders", "K-12", "2026-11-03")
    pid = rec["id"]
    src = tmp_path / pid / "source"
    (src / "A101.pdf").write_bytes(_pdf("A101 FLOOR PLAN"))
    (src / "A101-2.pdf").write_bytes(_pdf("A101 FLOOR PLAN REV 2"))
    (src / "finishes.xlsx").write_bytes(b"not a pdf")
    store.update_project(pid, share_token="secret-share", source_files=[
        {"name": "A101.pdf", "sha256": "x", "kind": "plan", "superseded_by": "A101-2.pdf"},
        {"name": "A101-2.pdf", "sha256": "y", "kind": "plan", "revises": "A101.pdf", "rev": 2},
        {"name": "finishes.xlsx", "sha256": "z", "kind": "attachment"},
    ])
    client.put(f"/api/projects/{pid}/canvas/annotations", json={
        "sheets": [{"sheet_id": "A101-2.pdf", "units_per_px": (1 / 160) ** .5}],
        "conditions": [{"id": "cnd-1", "finish_tag": "CPT-1", "flooring_type": "carpet_tile"}],
        "shapes": [{"id": "shp-1", "sheet_id": "A101-2.pdf", "condition_id": "cnd-1", "measure_role": "floor_area",
                    "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5]], "computed": {"area_sf": 120}}]})
    return pid


def _manifest(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return json.loads(z.read(project_archive.MANIFEST_NAME)), sorted(z.namelist())


def test_scoped_archive_preserves_packages_and_typed_parameters_without_actor_authority(client, tmp_path):
    from conftest import put_ann
    pid = _seed(client, tmp_path)
    packages = [{"id": "walls", "label": "Paint walls", "trade": "paint", "suite_id": None}]
    store.update_project(pid, work_packages=packages, active_work_package_id="walls", work_package_version=2)
    ann = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    ann['conditions'][0].update(trade='paint', work_package_id='walls', params={'height_ft': 8},
        parameter_metadata={'height_ft': {'dimension': 'length', 'unit': 'ft', 'origin': 'user', 'attributed_to': 'Original actor'}})
    response = put_ann(client, ann, project_id=pid)
    assert response.status_code == 200, response.text
    before = (tmp_path / pid / 'takeoff_canvas/annotations.json').read_bytes()
    archive = client.get(f"/api/projects/{pid}/archive").content
    manifest, _ = _manifest(archive)
    assert manifest['schema'] == project_archive.SCOPED_ARCHIVE_SCHEMA
    assert manifest['project']['active_work_package_id'] == 'walls'
    assert manifest['takeoff']['conditions'][0]['parameter_metadata']['height_ft']['unit'] == 'ft'
    assert 'attributed_to' not in manifest['takeoff']['conditions'][0]['parameter_metadata']['height_ft']
    assert (tmp_path / pid / 'takeoff_canvas/annotations.json').read_bytes() == before
    response = client.post('/api/projects/import-archive', files={'file': ('typed.otk', archive, 'application/zip')})
    assert response.status_code == 200, response.text
    imported = response.json()['project']['id']
    assert store.get_project(imported)['work_packages'][0]['trade'] == 'paint'
    assert store.get_project(imported)['active_work_package_id'] == 'walls'
    restored = client.get(f"/api/projects/{imported}/canvas/annotations").json()['conditions'][0]
    assert restored['work_package_id'] == 'walls' and restored['params'] == {'height_ft': 8}
    assert restored['parameter_metadata']['height_ft']['unit'] == 'ft'


def test_invalid_scoped_archive_metadata_is_refused_before_creating_project(client, tmp_path):
    pid = _seed(client, tmp_path)
    archive = client.get(f"/api/projects/{pid}/archive").content
    manifest, _ = _manifest(archive)
    manifest['schema'] = project_archive.SCOPED_ARCHIVE_SCHEMA
    manifest['project']['work_packages'] = [{'id': '../outside', 'label': 'Invalid', 'trade': 'paint'}]
    manifest['project']['active_work_package_id'] = '../outside'
    rewritten = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as source, zipfile.ZipFile(rewritten, 'w') as target:
        for member in source.namelist():
            target.writestr(member, json.dumps(manifest) if member == project_archive.MANIFEST_NAME else source.read(member))
    before = {record['id'] for record in store.list_projects()}
    response = client.post('/api/projects/import-archive', files={'file': ('bad.otk', rewritten.getvalue(), 'application/zip')})
    assert response.status_code == 400
    assert {record['id'] for record in store.list_projects()} == before


def test_archive_carries_the_job_and_nothing_private(client, tmp_path):
    pid = _seed(client, tmp_path)
    r = client.get(f"/api/projects/{pid}/archive")
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"].endswith('Lincoln Elementary.otk"')
    m, names = _manifest(r.content)
    assert names == [project_archive.MANIFEST_NAME, "plans/A101-2.pdf", "plans/A101.pdf"]
    assert m["schema"] == project_archive.ARCHIVE_SCHEMA and m["plans"] == ["A101.pdf", "A101-2.pdf"]
    assert m["project"] == {"name": "Lincoln Elementary", "gc": "Acme Builders", "market": "K-12", "bid_due_date": "2026-11-03"}
    assert m["takeoff"]["shapes"][0]["id"] == "shp-1" and "rev" not in m["takeoff"] and "project_id" not in m["takeoff"]
    assert m["left_out"] == [{"name": "finishes.xlsx", "reason": "not a PDF (kept on the project, not in the archive)"}]
    assert "secret-share" not in r.content.decode("latin-1")


def test_import_round_trips_into_a_new_project(client, tmp_path):
    pid = _seed(client, tmp_path)
    data = client.get(f"/api/projects/{pid}/archive").content
    r = client.post("/api/projects/import-archive", files={"file": ("Lincoln.otk", data, "application/zip")})
    assert r.status_code == 200, r.text
    body = r.json()
    new = body["project"]["id"]
    assert new != pid and body["plans"] == 2 and body["shapes"] == 1 and body["notes"] == []
    rec = store.get_project(new)
    assert rec["gc"] == "Acme Builders" and rec["bid_due_date"] == "2026-11-03"
    by = {e["name"]: e for e in rec["source_files"]}
    assert by["A101.pdf"]["superseded_by"] == "A101-2.pdf" and by["A101-2.pdf"]["revises"] == "A101.pdf"
    assert (tmp_path / new / "source" / "A101-2.pdf").read_bytes() == (tmp_path / pid / "source" / "A101-2.pdf").read_bytes()
    ann = client.get(f"/api/projects/{new}/canvas/annotations").json()
    assert ann["project_id"] == new and ann["shapes"][0]["computed"]["area_sf"] == 120
    assert ann["sheets"][0]["units_per_px"] == (1 / 160) ** .5
    assert "share_token" not in rec or rec.get("share_token") != "secret-share"


def _lite(takeoff, plans=("plan.pdf",)):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in plans:
            z.writestr("plans/" + p, _pdf(p))
        z.writestr(project_archive.MANIFEST_NAME, json.dumps({
            "schema": project_archive.ARCHIVE_SCHEMA, "app": "opentakeoff", "project_name": "Lite job",
            "plans": list(plans), "takeoff": takeoff}))
    return buf.getvalue()


def test_an_opentakeoff_lite_archive_opens_and_orphans_are_counted(client):
    takeoff = {"schema": "takeoff_canvas.v1",
               "conditions": [{"id": "c1", "finish_tag": "VCT-1"}],
               "shapes": [{"id": "s1", "sheet_id": "plan.pdf", "condition_id": "c1", "verts_norm": [[0, 0], [1, 0], [1, 1]]},
                          {"id": "s2", "sheet_id": "gone.pdf#2", "condition_id": "c1", "verts_norm": [[0, 0], [1, 0], [1, 1]]}]}
    r = client.post("/api/projects/import-archive", files={"file": ("job.otk", _lite(takeoff), "application/zip")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["project"]["name"] == "Lite job" and body["shapes"] == 1
    assert body["notes"] == ["1 shapes on sheets not in the archive were left out"]


@pytest.mark.parametrize("data,why", [
    (b"not a zip", "not a project archive"),
    (None, "no opentakeoff.project.json"),
    ("schema", "archive version"),
    ("noplans", "no plan PDFs"),
])
def test_refusals_say_why(client, data, why):
    if data is None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("plans/a.pdf", b"%PDF-1.4")
        data = buf.getvalue()
    elif data == "schema":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(project_archive.MANIFEST_NAME, json.dumps({"schema": "opentakeoff.project_archive.v9", "takeoff": {}}))
        data = buf.getvalue()
    elif data == "noplans":
        data = _lite({"shapes": []}, plans=())
    r = client.post("/api/projects/import-archive", files={"file": ("x.otk", data, "application/zip")})
    assert r.status_code == 400 and why in r.json()["detail"]


# ── hostile archives and the write-side rules (review fixes) ──────────────────

def _zip(manifest, plans=(), extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        if manifest is not None:
            z.writestr(project_archive.MANIFEST_NAME, json.dumps(manifest))
        for n, d in list(plans) + list(extra):
            z.writestr(n, d)
    return buf.getvalue()


def _imp(client, data):
    return client.post("/api/projects/import-archive", files={"file": ("x.otk", data, "application/zip")})


def _man(takeoff=None, **kw):
    return {"schema": project_archive.ARCHIVE_SCHEMA, "takeoff": takeoff if takeoff is not None else {}, **kw}


def _no_projects(tmp_path):
    return [p for p in tmp_path.iterdir() if p.is_dir()]


def test_owner_seat_cannot_import(client):
    import users
    c = TestClient(main.app)
    c.cookies.set("spline_session", users.make_token("Olive Owner"))
    assert _imp(c, _zip(_man(), [("plans/A.pdf", _pdf("a"))])).status_code == 403


def test_oversize_manifest_is_refused_not_inflated(client, tmp_path, monkeypatch):
    monkeypatch.setattr(project_archive, "MAX_MANIFEST_BYTES", 64 * 1024)
    big = _man(pad="a" * (200 * 1024))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(project_archive.MANIFEST_NAME, json.dumps(big))
        z.writestr("plans/A.pdf", _pdf("a"))
    r = _imp(client, buf.getvalue())
    assert r.status_code == 400 and "manifest is over" in r.json()["detail"]
    assert _no_projects(tmp_path) == []


def test_manifest_cap_holds_when_the_header_lies(client, tmp_path, monkeypatch):
    import struct
    monkeypatch.setattr(project_archive, "MAX_MANIFEST_BYTES", 64 * 1024)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(project_archive.MANIFEST_NAME, json.dumps(_man(pad="a" * (200 * 1024))))
        z.writestr("plans/A.pdf", _pdf("a"))
    raw = bytearray(buf.getvalue())
    i = raw.find(b"PK\x01\x02")
    while i != -1:                      # central directory: claim the manifest is 10 bytes
        nl = struct.unpack("<H", raw[i + 28:i + 30])[0]
        if raw[i + 46:i + 46 + nl] == project_archive.MANIFEST_NAME.encode():
            raw[i + 24:i + 28] = struct.pack("<I", 10)
        i = raw.find(b"PK\x01\x02", i + 4)
    r = _imp(client, bytes(raw))
    assert r.status_code == 400


def test_corrupt_plan_crc_is_a_400_and_leaves_no_project(client, tmp_path):
    data = bytearray(_zip(_man(), [("plans/A.pdf", _pdf("some plan text"))]))
    k = data.find(b"plans/A.pdf") + len("plans/A.pdf") + 40
    data[k] ^= 0xFF                      # flip a payload byte: stored CRC no longer matches
    r = _imp(client, bytes(data))
    assert r.status_code == 400 and "damaged" in r.json()["detail"]
    assert _no_projects(tmp_path) == []


def test_plans_must_be_pdfs(client, tmp_path):
    r = _imp(client, _zip(_man(), [("plans/ok.pdf", _pdf("ok")), ("plans/bad.pdf", b"NOT A PDF AT ALL")]))
    assert r.status_code == 400 and "bad.pdf is not a PDF" in r.json()["detail"]
    assert _no_projects(tmp_path) == []          # rolled back, including the plan already written


def test_duplicate_plan_names_are_refused(client, tmp_path):
    r = _imp(client, _zip(_man(), [("plans/ok.pdf", _pdf("1"))], [("plans/ok.pdf", _pdf("2"))]))
    assert r.status_code == 400 and "two plans named ok.pdf" in r.json()["detail"]
    r = _imp(client, _zip(_man(), [("plans/ok.pdf", _pdf("1")), ("plans/OK.PDF", _pdf("2"))]))
    assert r.status_code == 400
    assert _no_projects(tmp_path) == []


def test_symlink_plan_entries_are_refused(client, tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(project_archive.MANIFEST_NAME, json.dumps(_man()))
        zi = zipfile.ZipInfo("plans/link.pdf")
        zi.create_system = 3
        zi.external_attr = 0o120777 << 16
        z.writestr(zi, "/etc/passwd")
        z.writestr("plans/ok.pdf", _pdf("ok"))
    r = _imp(client, buf.getvalue())
    assert r.status_code == 400 and "symbolic link" in r.json()["detail"]
    assert _no_projects(tmp_path) == []


def test_traversal_names_are_skipped(client, tmp_path):
    r = _imp(client, _zip(_man(), [("plans/../evil.pdf", _pdf("x")), ("plans/..\\x.pdf", _pdf("x")),
                                   ("plans/ok.pdf", _pdf("ok"))]))
    assert r.status_code == 200, r.text
    assert [e["name"] for e in r.json()["project"]["source_files"]] == ["ok.pdf"]
    assert not (tmp_path / "evil.pdf").exists()


def test_takeoff_is_whitelisted_and_server_state_stripped(client):
    takeoff = {
        "units": "imperial", "rev": 99, "schema": "bad", "project_id": "other",
        "sheets": [{"sheet_id": "ok.pdf", "units_per_px": 0.01,
                    "scale_origin": {"actor": "human", "confirmed": True, "ts": "2020-01-01"}}],
        "conditions": [{"id": "c1"}, "junk"],
        "shapes": [{"id": "s1", "sheet_id": "ok.pdf", "verts_norm": [[0, 0], [1, 0], [1, 1]],
                    "origin": {"actor": "human", "agent_correction": {"id": "planted"}}}],
        "agent_correction_permission": {"granted": True}, "agent_correction_history": [1],
        "approvals": [{"actor": "agent"}], "session": {"last_canvas_put_ts": "z"},
        "rejected_proposals": [{"shape_id": "s9"}], "evil_key": {"x": 1}, "base_rev": 7,
    }
    r = _imp(client, _zip(_man(takeoff), [("plans/ok.pdf", _pdf("ok"))]))
    assert r.status_code == 200, r.text
    ann = client.get(f"/api/projects/{r.json()['project']['id']}/canvas/annotations").json()
    for gone in ("agent_correction_permission", "agent_correction_history", "approvals", "session",
                 "rejected_proposals", "evil_key", "base_rev"):
        assert gone not in ann, gone
    assert ann["schema"] == "spline.takeoff_canvas.v1" and ann["project_id"] == r.json()["project"]["id"] and ann["rev"] == 1
    assert ann["units"] == "imperial" and ann["conditions"] == [{"id": "c1"}]
    assert "agent_correction" not in ann["shapes"][0]["origin"]
    # the archive's claim that a human confirmed the scale is not trusted: re-stamped as this caller's write
    so = ann["sheets"][0]["scale_origin"]
    assert so["confirmed"] is True and so["ts"] != "2020-01-01"


def test_an_unconfirmed_scale_stays_unconfirmed_through_the_archive(client):
    takeoff = {"sheets": [{"sheet_id": "ok.pdf", "units_per_px": 0.01, "scale_origin": {"confirmed": False}}]}
    r = _imp(client, _zip(_man(takeoff), [("plans/ok.pdf", _pdf("ok"))]))
    ann = client.get(f"/api/projects/{r.json()['project']['id']}/canvas/annotations").json()
    assert ann["sheets"][0]["scale_origin"]["confirmed"] is False


@pytest.mark.parametrize("sheet", [{"sheet_id": "ok.pdf", "units_per_px": float("nan")},
                                   {"sheet_id": "ok.pdf", "units_per_px": -1}])
def test_an_archive_with_an_unusable_scale_opens_no_project(client, tmp_path, sheet):
    # json.dumps writes NaN; read back into the takeoff it made every GET of it a 500
    r = _imp(client, _zip(_man({"sheets": [sheet]}), [("plans/ok.pdf", _pdf("ok"))]))
    assert r.status_code == 400, r.text
    assert _no_projects(tmp_path) == []


def test_oversize_takeoff_is_refused(client, tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_MAX_ANN_BYTES", 1000)
    r = _imp(client, _zip(_man({"markups": [{"id": f"m{i}", "text": "x" * 50} for i in range(100)]}),
                          [("plans/ok.pdf", _pdf("ok"))]))
    assert r.status_code == 413
    assert _no_projects(tmp_path) == []


def test_plan_metadata_types_are_checked(client):
    meta = [{"name": "ok.pdf", "kind": {"a": 1}, "rev": "<script>", "pages": [1], "revises": "../../etc"},
            {"name": "two.pdf", "kind": "spec", "rev": 3, "pages": 12, "revises": "ok.pdf"}]
    r = _imp(client, _zip(_man(plan_files=meta), [("plans/ok.pdf", _pdf("1")), ("plans/two.pdf", _pdf("2"))]))
    by = {e["name"]: e for e in r.json()["project"]["source_files"]}
    assert by["ok.pdf"]["kind"] == "plan" and not {"rev", "pages", "revises"} & set(by["ok.pdf"])
    assert (by["two.pdf"]["kind"], by["two.pdf"]["rev"], by["two.pdf"]["pages"], by["two.pdf"]["revises"]) == ("spec", 3, 12, "ok.pdf")


def test_a_failed_plan_write_removes_the_half_made_project(client, tmp_path, monkeypatch):
    real = project_archive.Archive.extract
    calls = []

    def boom(self, info, dest):
        calls.append(dest)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(self, info, dest)

    monkeypatch.setattr(project_archive.Archive, "extract", boom)
    c = TestClient(main.app, raise_server_exceptions=False)
    r = _imp(c, _zip(_man(), [("plans/a.pdf", _pdf("a")), ("plans/b.pdf", _pdf("b"))]))
    assert r.status_code == 500 and len(calls) == 2
    assert _no_projects(tmp_path) == []


def test_export_is_a_whitelist_with_no_actor_or_session_data(client, tmp_path):
    pid = _seed(client, tmp_path)
    ann = client.get(f"/api/projects/{pid}/canvas/annotations").json()
    ann.update(approvals=[{"actor": "agent", "id": "a1"}], session={"client": "x", "last_canvas_put_ts": "t"},
               rejected_proposals=[{"shape_id": "s9"}], evil_key=1, base_rev=ann["rev"])
    ann["sheets"][0]["scale_origin"] = {"actor": "Sam Estimator", "confirmed": True, "ts": "t"}
    ann["shapes"][0]["origin"] = {"actor": "agent", "agent_correction": {"id": "c"}}
    assert client.put(f"/api/projects/{pid}/canvas/annotations", json=ann).status_code == 200
    main._write_annotations(pid, {**main._read_annotations(pid), "agent_correction_permission": {"granted": True},
                                  "agent_correction_history": [{"who": "x"}]})
    m, _ = _manifest(client.get(f"/api/projects/{pid}/archive").content)
    t = m["takeoff"]
    for gone in ("approvals", "session", "rejected_proposals", "agent_correction_permission",
                 "agent_correction_history", "evil_key", "base_rev", "rev", "project_id"):
        assert gone not in t, gone
    assert "Sam Estimator" not in json.dumps(m) and "agent_correction" not in json.dumps(t)
    assert t["sheets"][0]["units_per_px"] == (1 / 160) ** .5 and t["conditions"] and t["shapes"][0]["id"] == "shp-1"
    assert t["schema"]                                  # the reader's version tag survives


def test_download_streams_from_a_temp_file_that_is_cleaned_up(client, tmp_path, monkeypatch):
    import tempfile
    made = []
    real = tempfile.mkstemp
    monkeypatch.setattr(tempfile, "mkstemp", lambda *a, **k: (lambda r: (made.append(r[1]), r)[1])(real(*a, **k)))
    pid = _seed(client, tmp_path)
    r = client.get(f"/api/projects/{pid}/archive")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    assert made and not os.path.exists(made[0])


@pytest.mark.parametrize("range_header", ["bytes=abc", "bytes=999999999-"])
def test_download_temp_file_is_removed_when_the_range_is_refused(client, tmp_path, monkeypatch, range_header):
    # a malformed / unsatisfiable Range ends the response before its background cleanup ran
    import tempfile
    made = []
    real = tempfile.mkstemp
    monkeypatch.setattr(tempfile, "mkstemp", lambda *a, **k: (lambda r: (made.append(r[1]), r)[1])(real(*a, **k)))
    pid = _seed(client, tmp_path)
    r = client.get(f"/api/projects/{pid}/archive", headers={"Range": range_header})
    assert r.status_code in (400, 416)
    assert made and not os.path.exists(made[0])
