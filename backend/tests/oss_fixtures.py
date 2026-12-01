"""Fixtures for the open-source import formats (oss_import.py).

Written in Python to the open-source writer's own code, read from verbatim copies on this repository's
claude/oss-reference branch (docs/oss-reference/: browserExport.js, profile.js, store.js, cloudStore.js,
companySetup.js, templates.js, protocol INVENTORY.md): the $otkx value tags, idb/<store>/000001.json batches of
{k, v}, bin/<store>/<n>.bin bytes stored uncompressed, manifest.json written last; snapshot records
{id, ts, label, project, payload}; pdfs {name, bytes, hash, rev, ts}; pdf_revs key "name\0rev"; Drive sidecar
.opentakeoff/annotations.json + sheets.json {files: [{id, name}]}; sheets[] scale_source / scale_confirmed;
estimate_settings {tax_pct, overhead_pct, profit_pct, profit_mode}; bid_proposal text fields. They were NOT produced
by running the open-source code (not runnable from this environment); replace them with real exports when they are.
"""
from __future__ import annotations

import io
import json
import struct
import zipfile

import pdf_fixtures as fitz


def pdf(text: str) -> bytes:
    doc = fitz.open()
    doc.new_page(width=300, height=200).insert_text((40, 60), text)
    return doc.tobytes()


def oss_takeoff(sheet: str = "A101.pdf", tag: str = "CPT-1") -> dict:
    """An open-source takeoff document with every field the old importers dropped."""
    return {
        "schema": "takeoff_canvas.v1", "units": "imperial", "rev": 41,
        "project_name": "Lincoln Elementary",
        "sheets": [{"sheet_id": f"{sheet}#1", "units_per_px": 0.0625, "scale_source": "detected", "scale_confirmed": False},
                   {"sheet_id": "A102.pdf", "units_per_px": 0.05, "scale_source": "calibrated", "scale_confirmed": True}],
        "conditions": [
            {"id": "c1", "finish_tag": tag, "flooring_type": "carpet_tile", "color": "#2563eb", "waste_pct": 8,
             "pricing": {"unit": "SF", "material": 3.25, "labor": 1.1},
             "materials": [{"name": "Carpet adhesive", "unit": "gal", "per": 150, "basis": "area", "price": 31.9}]},
            {"id": "c2", "finish_tag": "RB-1", "flooring_type": "rubber_base", "measure": "linear", "thickness_in": 4,
             "pricing": {"unit": "LF", "material": 2.1, "labor": 0.9}},
        ],
        "shapes": [
            {"id": "s1", "sheet_id": f"{sheet}#1", "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]], "computed": {"area_sf": 640.0, "perimeter_lf": 101.2},
             "origin": {"actor": "agent", "method": "floor_model", "reviewed": False, "author": "OpenTakeoff assistant",
                        "agent_correction": {"id": "corr-1", "from": [[0.1, 0.1]], "by": "Pat"}}},
            {"id": "s2", "sheet_id": f"{sheet}#1", "condition_id": "c1", "measure_role": "deduct",
             "verts_norm": [[0.2, 0.2], [0.3, 0.2], [0.3, 0.3]], "computed": {"area_sf": 12.5},
             "origin": {"actor": "human", "author": "Pat Estimator", "method": "pencil", "reviewed": True}},
            {"id": "s3", "sheet_id": f"{sheet}#1", "condition_id": "c2", "measure_role": "linear",
             "verts_norm": [[0.1, 0.1], [0.5, 0.1]], "computed": {"perimeter_lf": 80.0, "area_sf": 26.67},
             "origin": {"actor": "human", "author": "Pat Estimator", "method": "linear"}},
            {"id": "s4", "sheet_id": "A102.pdf", "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4]], "computed": {"area_sf": 210.0}},
            {"id": "s5", "sheet_id": "GONE.pdf#3", "condition_id": "c1", "measure_role": "floor_area",
             "verts_norm": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.4]], "computed": {"area_sf": 99.0}},
        ],
        "markups": [{"id": "m1", "sheet_id": f"{sheet}#1", "type": "cloud", "rect": [[0.6, 0.6], [0.8, 0.7]], "text": "verify base"},
                    {"id": "m2", "sheet_id": f"{sheet}#1", "type": "cloud", "text": "no geometry"}],
        "approvals": [{"id": "ap1", "shape_id": "s2", "sheet_id": f"{sheet}#1", "actor": "estimator", "by": "Pat Estimator",
                       "x": 0.3, "y": 0.3, "ts": "2026-05-02T09:00:00Z"}],
        "proposals": [{"id": "p1", "kind": "shape", "shape": {"id": "s9"}, "state": "pending"}],
        "condition_edit_proposals": [{"id": "cep1", "condition_id": "c1", "patch": {"waste_pct": 0.1}}],
        "rfis": [{"id": "rfi-1", "number": "RFI-001", "title": "Base height at gym?", "question": "Is the base 4 or 6 inch?",
                  "status": "answered", "response": "6 inch per A-601.", "impact": {"cost": True}}],
        "estimate_settings": {"tax_pct": 7.0, "overhead_pct": 10.0, "profit_pct": 12.0, "profit_mode": "markup"},
        "bid_proposal": {"itemized": True, "scope_note": "Flooring per finish schedule",
                         "inclusions": "Carpet tile\nRubber base", "exclusions": "- Moisture mitigation\n- Floor prep beyond 1/8 in.",
                         "terms": "Net 30.", "valid_days": 30},
        "client_info": {"company": "Acme Builders", "contact": "Sam GC", "email": "sam@example.test",
                        "address": "100 Main St", "architect": "Studio A"},
        "condition_columns": ["tag", "area", "cost"], "provenance_counters": {"agent": 1, "human": 3},
        "door_answers": {"D1": "yes"}, "layer_overrides": {"A101.pdf#1": {"hidden": ["E-LITE"]}},
        "session": {"client": "opentakeoff-web", "last": "2026-05-02"},
    }


# ── .otkx ────────────────────────────────────────────────────────────────────

class _Otkx:
    def __init__(self):
        self.bins: dict[str, bytes] = {}
        self.counts: dict[str, int] = {}

    def bin(self, store: str, data: bytes) -> str:
        n = self.counts.get(store, 0)
        self.counts[store] = n + 1
        path = f"bin/{store}/{n}.bin"
        self.bins[path] = data
        return path

    def blob(self, store, data, mime="application/pdf"):
        return {"$otkx": "blob", "path": self.bin(store, data), "size": len(data), "type": mime}

    def view(self, store, ctor, fmt, nums):
        data = struct.pack(f"<{len(nums)}{fmt}", *nums)
        return {"$otkx": "view", "ctor": ctor, "path": self.bin(store, data), "size": len(data)}


def otkx(*, profile: bool = True, extra_meta: dict | None = None, complete: bool = True, schema: str = "opentakeoff.browser_export.v1",
         unknown_tag: bool = False) -> bytes:
    w = _Otkx()
    browser = oss_takeoff()
    # encoded values the writer produces: a Date, NaN, undefined, an escaped object, a typed array
    browser["shapes"][0]["created"] = {"$otkx": "date", "v": "2026-05-01T10:00:00.000Z"}
    browser["shapes"][1]["weight"] = {"$otkx": "num", "v": "NaN"}
    browser["shapes"][2]["tmp"] = {"$otkx": "undef"}
    browser["markups"][0]["meta"] = {"$otkx": "obj", "v": {"$otkx": "literal", "n": 1}}
    browser["markups"][0]["ink"] = w.view("meta", "Float32Array", "f", [0.5, 0.25, 1.0])
    if unknown_tag:
        browser["markups"][0]["weird"] = {"$otkx": "symbol"}
    drive = oss_takeoff(sheet="B201.pdf", tag="LVT-2")
    drive["project_name"] = "Riverside Clinic"
    drive["sheets"] = drive["sheets"][:1]
    drive["shapes"] = [s for s in drive["shapes"] if s["sheet_id"].startswith("B201")]
    meta = [
        {"k": "annotations", "v": browser},
        {"k": "annotations:1AbCdriveFolder", "v": drive},
        {"k": "condition_templates", "v": [{"finish_tag": "CPT-9", "name": "Carpet tile 9", "color": "#059669",
                                             "flooring_type": "carpet_tile", "pricing": {"material_unit_cost": 2.5}, "materials": []},
                                            {"finish_tag": "VCT-1", "name": "VCT", "color": "#d97706", "hatch": "grid",
                                             "flooring_type": "vct", "waste_pct": 5,
                                             "materials": [{"name": "VCT adhesive", "unit": "gal", "per": 200}]}]},
        {"k": "material_library", "v": [{"id": "mat1", "name": "Tile adhesive", "unit": "gal", "cost": 30}]},
        {"k": "stamp_library", "v": {"stamps": [{"id": "st1", "text": "APPROVED"}], "sets": []}},
        {"k": "sheet_pages", "v": {"A101.pdf": 1}},
        {"k": "rotations", "v": {"A101.pdf#1": 90}},
        *({"k": k, "v": v} for k, v in (extra_meta or {}).items()),
    ]
    a101_old, a101 = pdf("A101 REV 1"), pdf("A101 REV 2")
    pdfs = [
        {"k": "A101.pdf", "v": {"name": "A101.pdf", "bytes": w.blob("pdfs", a101), "hash": "h-a101-2", "rev": 2,
                                "ts": {"$otkx": "date", "v": "2026-05-01T00:00:00.000Z"}}},
        {"k": "A102.pdf", "v": {"name": "A102.pdf", "bytes": {"$otkx": "ab", "path": w.bin("pdfs", pdf("A102")), "size": 0},
                                "hash": "h-a102", "rev": 1}},
        {"k": "B201.pdf", "v": {"name": "B201.pdf", "bytes": w.blob("pdfs", pdf("B201")), "hash": "h-b201", "rev": 1}},
    ]
    pdf_revs = [{"k": "A101.pdf\u00001", "v": {"key": "A101.pdf\u00001", "name": "A101.pdf", "rev": 1, "hash": "h-a101-1",
                                              "ts": {"$otkx": "date", "v": "2026-04-01T00:00:00.000Z"},
                                              "bytes": w.blob("pdf_revs", a101_old)}}]
    snap_payload = oss_takeoff()
    snap_payload["shapes"] = snap_payload["shapes"][:2]
    snapshots = [{"k": "snap_1", "v": {"id": "snap_1", "label": "Before addendum 1", "ts": 1767225600000, "project": None,
                                       "payload": snap_payload}},
                 {"k": "snap_2", "v": {"id": "snap_2", "label": "Drive bid set", "project": "1AbCdriveFolder", "ts": 1767312000000,
                                       "payload": {"conditions": drive["conditions"], "shapes": drive["shapes"][:1]}}}]
    buf = io.BytesIO()
    files = {}
    with zipfile.ZipFile(buf, "w") as z:
        for store, recs in (("meta", meta), ("pdfs", pdfs), ("pdf_revs", pdf_revs), ("snapshots", snapshots)):
            name = f"idb/{store}/000001.json"
            z.writestr(name, json.dumps(recs), compress_type=zipfile.ZIP_DEFLATED)
            files[store] = [name]
        for path, data in w.bins.items():
            z.writestr(path, data, compress_type=zipfile.ZIP_STORED)
        # the writer already leaves credentials out; the reader is a second fence for a hand-edited file
        z.writestr("local_storage.json", json.dumps({"opentakeoff.units": "imperial", "ot-recent": "[\"A101.pdf\"]",
                                                     "opentakeoff.byok_api_key": "sk-should-never-travel"}))
        if profile:
            z.writestr("profile.otprofile", json.dumps({
                "schema": "opentakeoff.profile.v1", "app": "opentakeoff", "created": "2026-05-04T00:00:00Z", "name": "Pat",
                "condition_templates": [{"finish_tag": "CPT-9", "name": "Carpet tile 9", "color": "#059669",
                                         "flooring_type": "carpet_tile", "pricing": {"material_unit_cost": 2.5}, "materials": []},
                                        {"finish_tag": "VCT-1", "name": "VCT", "color": "#d97706", "hatch": "grid",
                                         "flooring_type": "vct", "waste_pct": 5,
                                         "materials": [{"name": "VCT adhesive", "unit": "gal", "per": 200}]}],
                "material_library": [{"id": "mat1", "name": "Tile adhesive", "unit": "gal", "cost": 30}],
                "stamp_library": {"stamps": [{"id": "st1", "text": "APPROVED"}], "sets": [{"id": "set1", "stamps": ["st1"]}]},
                "report_templates": [{"id": "r1", "name": "Bid summary"}], "report_theme": {"accent": "#123456"},
                "report_cols": {"tag": True, "qty": True}, "report_groupby": "sheet",
                "company_profiles": {"profiles": [{"id": "p1", "name": "Acme Flooring", "phone": "555-0100"}], "active": "p1"},
                "estimating_defaults": {"tax_pct": 7, "overhead_pct": 10, "profit_pct": 12, "profit_mode": "markup",
                                        "valid_days": 30, "inclusions": "", "exclusions": "", "terms": "Net 30."},
                "assembly_library": [{"id": "asm1", "name": "Carpet tile install",
                                      "items": [{"name": "Carpet adhesive", "unit": "gal", "per": 150, "basis": "area",
                                                 "round": True, "note": ""}]}],
            }))
        manifest = {"schema": schema, "app": "opentakeoff", "app_version": "1.42.0", "created": "2026-05-04T00:00:00Z",
                    "complete": complete, "counts": {"projects": 2, "pdfs": 3, "pdf_revs": 1, "snapshots": 2},
                    "projects": ["annotations", "annotations:1AbCdriveFolder"], "files": {**files, "bin": len(w.bins)},
                    "local_storage_keys": 2, "omitted": [] if complete else [{"store": "pdfs", "key": "Huge.pdf", "bytes": 9e9,
                                                                             "reason": "over the size limit"}],
                    "excluded": [{"store": "localStorage", "key": "opentakeoff_ai_key", "reason": "a credential: stays in this browser"}],
                    "limits": {"max_bytes": 2 * 1024 ** 3, "max_entries": 10_000}}
        z.writestr("manifest.json", json.dumps(manifest))
    return buf.getvalue()


def canvas_export() -> bytes:
    doc = oss_takeoff()
    doc["schema"] = "opentakeoff.takeoff_canvas.v1"
    return json.dumps(doc).encode()


def profile() -> bytes:
    with zipfile.ZipFile(io.BytesIO(otkx())) as z:
        return z.read("profile.otprofile")


def otk_v1_with_everything() -> bytes:
    """A hand-made v1 archive as the open-source app writes it: the full takeoff (every field), bare plan names."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("opentakeoff.project.json", json.dumps({
            "schema": "opentakeoff.project_archive.v1", "app": "opentakeoff-lite", "project_name": "Lincoln Elementary",
            "project": {"name": "Lincoln Elementary", "gc": "Acme Builders", "bid_due_date": "2026-06-01", "market": "K-12"},
            "plans": ["A101.pdf", "A102.pdf"], "plan_files": [{"name": "A101.pdf", "rev": 2}], "takeoff": oss_takeoff()}))
        z.writestr("plans/A101.pdf", pdf("A101"))
        z.writestr("plans/A102.pdf", pdf("A102"))
    return buf.getvalue()


def folder(root, *, with_snapshot: bool = True):
    """A Drive-synced project folder on disk under `root`."""
    proj = root / "Riverside Clinic"
    (proj / ".opentakeoff" / "snapshots").mkdir(parents=True)
    (proj / "A101.pdf").write_bytes(pdf("A101"))
    (proj / "Specs").mkdir()
    (proj / "Specs" / "A102.pdf").write_bytes(pdf("A102"))
    doc = oss_takeoff()
    doc["project_name"] = "Riverside Clinic"
    (proj / ".opentakeoff" / "annotations.json").write_text(json.dumps(doc))
    (proj / ".opentakeoff" / "sheets.json").write_text(json.dumps({"files": [{"id": "drv-a101", "name": "A101.pdf"},
                                                                             {"id": "drv-a102", "name": "A102.pdf"}]}))
    (proj / ".opentakeoff" / "sync.json").write_text(json.dumps({"drive_folder_id": "1AbC", "etag": "x"}))
    if with_snapshot:
        (proj / ".opentakeoff" / "snapshots" / "snap_abc.json").write_text(json.dumps(
            {"id": "snap_abc", "ts": 1767225600000, "label": "As submitted", "project": "1AbC", "payload": doc}))
    return proj
