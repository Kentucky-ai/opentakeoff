"""Company Library API — bid sheets, templates, and each project's choice. The letterhead
logo is the company logo from Settings → Company (company_library.letterhead_data_uri).

    GET    /api/library                                  everything the Library page shows
    POST   /api/library/bidsheets                        upload a .xlsx (admin)
    GET    /api/library/bidsheets/{id}                   meta + mapping
    PATCH  /api/library/bidsheets/{id}                   rename (admin)
    DELETE /api/library/bidsheets/{id}                   (admin)
    GET    /api/library/bidsheets/{id}/preview?sheet=    grid of the worksheet, for mapping
    GET    /api/library/bidsheets/{id}/download          the workbook as stored
    PUT    /api/library/bidsheets/{id}/mapping           save the mapping (admin)
    POST   /api/library/defaults                         {kind, id} — the company default (admin)
    POST   /api/library/templates/{kind}                 create / duplicate (admin)
    PUT    /api/library/templates/{kind}/{id}            save (admin); an assembly's answer carries ``uses``
    GET    /api/library/templates/assembly/{id}/uses     projects / conditions priced with it, how many are stale
    POST   /api/library/templates/assembly/{id}/update-uses   re-apply it to them all (admin; submitted bids skipped)
    DELETE /api/library/templates/{kind}/{id}            (admin)
    POST   /api/library/preview/{kind}                   render a draft template with sample data

    GET    /api/projects/{id}/library                    the project's picks (+ defaults)
    PUT    /api/projects/{id}/library                    {bidsheet?, estimate?, proposal?, rfi?}
    POST   /api/projects/{id}/estimate-template/preview  what applying a template would change
    POST   /api/projects/{id}/estimate-template/apply    apply it (decision-log backed)
    GET    /api/projects/{id}/rfi/{rfi_id}/document      the RFI through the project's template
    GET    /api/projects/{id}/rfi-package/document       every open RFI, one per page

Reads are open to any signed-in seat; every library WRITE is the company admin's
(``precon_manager`` on a real session — deps.is_real_manager — never the agent or
service principals). The workspace is already one per tenant, so nothing is shared.
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse

import company_library as lib
import store
from project_lock import project_write_lock
from deps import ModelWriteBody, model_base_rev, actor_fields, acting_name, current_user, is_real_manager, require_auth

router = APIRouter()
log = logging.getLogger(__name__)


def _admin(request: Request) -> dict:
    u = current_user(request)
    if not (is_real_manager(request) and u.get("role") == "precon_manager"):
        raise HTTPException(status_code=403, detail="only a company admin can change the library")
    return u


def _can_edit(request: Request) -> bool:
    try:
        u = current_user(request)
    except HTTPException:
        return False
    return bool(is_real_manager(request) and u.get("role") == "precon_manager")


def _err(e: lib.LibraryError) -> HTTPException:
    return HTTPException(status_code=e.status, detail=e.message)


def _read_upload(file: UploadFile, cap: int) -> bytes:
    data = file.file.read(cap + 1)
    if len(data) > cap:
        raise HTTPException(status_code=413, detail=f"file is over {cap // (1024 * 1024)} MB")
    if not data:
        raise HTTPException(status_code=400, detail="empty file")
    return data


# ── library ───────────────────────────────────────────────────────────────────

@router.get("/api/library")
def library_summary(request: Request, _: None = Depends(require_auth)) -> dict:
    import library_render
    return {
        "can_edit": _can_edit(request),
        "bidsheets": lib.list_bidsheets(),
        "templates": {k: lib.list_templates(k) for k in lib.KINDS},
        "defaults": {k: lib.default_id(k) for k in lib.CHOICE_KINDS},
        "letterhead": {"logo": bool(lib.letterhead_data_uri())},
        "fields": {"proposal": library_render.PROPOSAL_FIELDS, "rfi": library_render.RFI_FIELDS},
        "mapping_fields": {"header": lib.HEADER_FIELDS, "columns": lib.LINE_COLUMNS, "totals": lib.TOTAL_FIELDS},
        "estimate": {"roles": lib.ROLE_NAMES, "units": lib.UNITS, "round_to": lib.ROUND_TO,
                     "formula_names": lib.FORMULA_NAMES},
    }


@router.post("/api/library/bidsheets")
def upload_bidsheet(request: Request, file: UploadFile = File(...), name: str = Form("")) -> dict:
    u = _admin(request)
    data = _read_upload(file, lib.MAX_XLSX_BYTES)
    try:
        return lib.add_bidsheet(data, file.filename or "", name, by=u.get("name", ""))
    except lib.LibraryError as e:
        raise _err(e)


@router.get("/api/library/bidsheets/{item_id}")
def get_bidsheet(item_id: str, _: None = Depends(require_auth)) -> dict:
    try:
        return {**lib.get_bidsheet(item_id), "mapping": lib.get_mapping(item_id)}
    except lib.LibraryError as e:
        raise _err(e)


@router.patch("/api/library/bidsheets/{item_id}")
def rename_bidsheet(item_id: str, body: dict, request: Request) -> dict:
    _admin(request)
    try:
        return lib.rename_bidsheet(item_id, str((body or {}).get("name") or ""))
    except lib.LibraryError as e:
        raise _err(e)


@router.delete("/api/library/bidsheets/{item_id}")
def delete_bidsheet(item_id: str, request: Request) -> dict:
    _admin(request)
    try:
        lib.delete_bidsheet(item_id)
    except lib.LibraryError as e:
        raise _err(e)
    return {"ok": True}


@router.get("/api/library/bidsheets/{item_id}/preview")
def preview_bidsheet(item_id: str, sheet: str | None = None, _: None = Depends(require_auth)) -> dict:
    try:
        return lib.preview(item_id, sheet)
    except lib.LibraryError as e:
        raise _err(e)


@router.get("/api/library/bidsheets/{item_id}/download")
def download_bidsheet(item_id: str, _: None = Depends(require_auth)) -> Response:
    try:
        meta = lib.get_bidsheet(item_id)
        data = lib.bidsheet_bytes(item_id)
    except lib.LibraryError as e:
        raise _err(e)
    fname = lib.sanitize_filename(meta.get("original_filename") or f"{meta['name']}.xlsx", "bid-sheet.xlsx")
    if not fname.lower().endswith(".xlsx"):
        fname += ".xlsx"
    return Response(content=data,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.put("/api/library/bidsheets/{item_id}/mapping")
def save_mapping(item_id: str, body: dict, request: Request) -> dict:
    u = _admin(request)
    try:
        m = lib.save_mapping(item_id, body or {}, by=u.get("name", ""))
        return {**lib.get_bidsheet(item_id), "mapping": m}
    except lib.LibraryError as e:
        raise _err(e)


@router.post("/api/library/defaults")
def set_default(body: dict, request: Request) -> dict:
    _admin(request)
    try:
        lib.set_default(str((body or {}).get("kind") or ""), str((body or {}).get("id") or ""))
    except lib.LibraryError as e:
        raise _err(e)
    return {"defaults": {k: lib.default_id(k) for k in lib.CHOICE_KINDS}}


@router.get("/api/library/assembly-starters")
def assembly_starters(_: None = Depends(require_auth)) -> dict:
    import assembly_starters as recipes
    return {"starters": recipes.catalog()}


@router.get("/api/library/templates/{kind}")
def list_templates(kind: str, _: None = Depends(require_auth)) -> dict:
    try:
        return {"templates": lib.list_templates(kind)}
    except lib.LibraryError as e:
        raise _err(e)


@router.post("/api/library/templates/{kind}")
def create_template(kind: str, body: dict, request: Request) -> dict:
    """Create a template — from the body, or ``{"from": id}`` to duplicate one (the
    built-in included), which is how a company starts its own from the standard."""
    u = _admin(request)
    body = body or {}
    try:
        if kind == "assembly" and body.get("starter_id"):
            import assembly_starters as recipes
            starter = recipes.get(str(body["starter_id"]))
            return lib.save_template(kind, {**starter, "name": body.get("name") or starter["name"],
                "starter_ref": starter["id"], "starter_version": starter["version"]}, by=u.get("name", ""))
        if body.get("from"):
            src = lib.get_template(kind, str(body["from"]))
            src = {**src, "name": body.get("name") or f"{src['name']} (copy)",
                   "description": "" if src.get("builtin") else src.get("description", "")}
            return lib.save_template(kind, src, by=u.get("name", ""))
        return lib.save_template(kind, body, by=u.get("name", ""))
    except lib.LibraryError as e:
        raise _err(e)


@router.put("/api/library/templates/{kind}/{item_id}")
def update_template(kind: str, item_id: str, body: dict, request: Request) -> dict:
    u = _admin(request)
    if item_id in (lib.BUILTIN, lib.LETTERHEAD):
        raise HTTPException(status_code=409, detail="the built-in template can't be edited — duplicate it")
    try:
        saved = lib.save_template(kind, body or {}, item_id, by=u.get("name", ""))
    except lib.LibraryError as e:
        raise _err(e)
    if kind == "assembly":
        # the conditions priced with it keep their copy until they are updated: the save says how many there are, so
        # the Library can offer "Used in N projects — Update them?" (assembly_uses.py)
        import assembly_uses
        try:
            saved["uses"] = assembly_uses.uses(saved["id"])
        except Exception:   # noqa: BLE001 - the save stands; the count is a courtesy
            log.warning("assembly uses not counted for %s", saved["id"], exc_info=True)
    return saved


@router.get("/api/library/templates/assembly/{item_id}/uses")
def assembly_template_uses(item_id: str, _: None = Depends(require_auth)) -> dict:
    """The projects and conditions priced with this assembly, and how many are on an older version of it."""
    import assembly_uses
    try:
        return assembly_uses.uses(item_id)
    except lib.LibraryError as e:
        raise _err(e)


@router.post("/api/library/templates/assembly/{item_id}/update-uses")
def assembly_template_update_uses(item_id: str, request: Request) -> dict:
    """Re-apply the assembly to every condition that uses it (the condition panel's Apply assembly, server side);
    a submitted bid is skipped and named."""
    import assembly_uses
    u = _admin(request)
    try:
        return assembly_uses.update_all(item_id, u)
    except lib.LibraryError as e:
        raise _err(e)


@router.delete("/api/library/templates/{kind}/{item_id}")
def delete_template(kind: str, item_id: str, request: Request) -> dict:
    _admin(request)
    try:
        lib.delete_template(kind, item_id)
    except lib.LibraryError as e:
        raise _err(e)
    return {"ok": True}


@router.post("/api/library/preview/{kind}")
def preview_template(kind: str, body: dict, _: None = Depends(require_auth)) -> dict:
    """Render a DRAFT template (unsaved editor contents) with fictional sample data —
    the editor's live preview. Nothing is stored; unknown fields come back listed."""
    import library_render
    body = body or {}
    text = str(body.get("body") or "")
    if len(text) > lib.MAX_TEMPLATE_CHARS:
        raise HTTPException(status_code=413, detail="template too long")
    if kind == "proposal":
        import proposal_export
        ctx = neutral_sample_context(proposal_export.sample_context())
        tpl = {"body": text, "doc_title": str(body.get("doc_title") or "Bid Proposal")[:60],
               **({"layout": proposal_export.clean_layout(body["layout"])} if isinstance(body.get("layout"), dict) else {})}
        html = proposal_export.render_html(ctx, tpl, lib.letterhead_data_uri())
        lay = proposal_export.layout_for(tpl)
        if lay:   # what "Edit as code" starts from: the builder's own template body
            return {"html": html, "unknown": [], "body": proposal_export.builder_body(lay)}
    elif kind == "rfi":
        from modules.estimator_guide.engines import rfi_doc
        model, rfi, rec = _sample_rfi()
        tpl = {"body": text, "numbering": str(body.get("numbering") or "RFI-{{n:03}}")[:40],
               "subject": str(body.get("subject") or "")[:200],
               "distribution": [str(x)[:120] for x in (body.get("distribution") or [])[:20]]}
        html = rfi_doc.render_rfi_html(model, [rfi], rec, "Sam Estimator", tpl, None, lib.letterhead_data_uri())
        email = rfi_doc.render_rfi_email(model, rfi, rec, "Sam Estimator", tpl)
        return {"html": html, "unknown": library_render.unknown_fields(text, "rfi"),
                "subject": email["subject"], "text": email["body"]}
    else:
        raise HTTPException(status_code=404, detail="no preview for that template kind")
    return {"html": html, "unknown": library_render.unknown_fields(text, kind)}


# ── the live previews speak the company's trades, never a flooring sample (audit S1: a drywall and paint company saw
#    "Acme Flooring … Division 9 flooring: carpet tile, LVT") ──────────────────────────────────────────────────────────
# Per trade: (sample tag, condition type, product, unit, quantity, material price, labor price). Fictional round numbers;
# the editor says the preview is a sample.
_SAMPLE_SCOPE = {
    "flooring": ("F-1", "resilient flooring", "Resilient flooring, Type F-1", "sf", 4100, 3.99, 2.94),
    "drywall": ("GWB-1", "gypsum board partition", "5/8 in. gypsum board on metal studs", "sf", 9600, 1.18, 1.62),
    "paint": ("PT-1", "interior paint", "Two coats, eggshell, on gypsum board", "sf", 12800, 0.21, 0.58),
    "acoustical ceiling": ("ACT-1", "acoustical ceiling", "2x2 lay-in tile and grid", "sf", 5200, 2.30, 1.70),
    "wall covering": ("WC-1", "wall covering", "Type II vinyl wall covering", "sy", 640, 18.50, 9.25),
    "doors and windows": ("D-1", "door opening", "Hollow metal frame, wood door, hardware set 1", "ea", 24, 865.0, 210.0),
    "casework": ("CW-1", "base cabinets", "Plastic laminate base cabinets", "lf", 86, 320.0, 64.0),
    "wood base": ("WB-1", "wood base", "Paint-grade wood base, 4 in.", "lf", 1450, 2.10, 2.40),
    "roofing": ("R-1", "roof membrane", "60 mil TPO, mechanically attached", "sq", 112, 128.0, 95.0),
    "waterproofing": ("WP-1", "below-grade waterproofing", "Fluid-applied membrane", "sf", 3800, 2.75, 2.10),
    "concrete": ("C-1", "slab on grade", "4 in. slab on grade, 3000 psi", "cy", 96, 165.0, 92.0),
    "masonry": ("CMU-1", "CMU wall", "8 in. CMU, running bond", "sf", 4200, 6.40, 8.10),
    "structural steel": ("S-1", "steel beams", "Wide-flange beams, erected", "ea", 38, 1240.0, 410.0),
    "carpentry": ("RC-1", "wood blocking", "2x fire-treated blocking", "lf", 900, 1.85, 2.60),
    "electrical": ("E-1", "duplex receptacle", "20 A duplex receptacle, box and cover", "ea", 140, 4.10, 31.50),
    "low voltage": ("LV-1", "data outlet", "Cat 6 data outlet with cable", "ea", 96, 38.0, 54.0),
    "fire alarm": ("FA-1", "fire alarm device", "Horn / strobe, wall mount", "ea", 42, 96.0, 68.0),
    "plumbing": ("P-1", "lavatory", "Wall-hung lavatory with faucet", "ea", 18, 410.0, 285.0),
    "mechanical": ("M-1", "supply diffuser", "24x24 supply diffuser with flex duct", "ea", 64, 72.0, 58.0),
    "fire sprinkler": ("FS-1", "sprinkler head", "Concealed pendent head", "ea", 210, 22.0, 41.0),
    "sitework": ("SW-1", "asphalt paving", "3 in. asphalt on 6 in. base", "sy", 1800, 21.0, 9.50),
    "landscaping": ("L-1", "sod", "Sod, rolled", "sf", 6400, 0.48, 0.32),
    "glazing": ("GL-1", "storefront", "Aluminum storefront, insulated glass", "sf", 860, 48.0, 22.0),
    "specialties": ("TA-1", "toilet accessory", "Grab bar set, stainless", "ea", 30, 145.0, 48.0),
}
_GENERIC_SCOPE = ("A-1", "scope item", "Scope item per the drawings, Type A-1", "ea", 40, 120.0, 80.0)


def sample_trades() -> list:
    """The company's picked trades (catalog entries, in its order), for the template previews."""
    import trade_catalog
    from project_scope import company_trades
    picked = []
    for name in company_trades() or []:
        trade = trade_catalog.find(name)
        if trade and trade.id not in [t.id for t in picked]:
            picked.append(trade)
    return picked


def neutral_sample_context(ctx: dict) -> dict:
    """The fictional preview context, re-scoped to the company's own name and picked trades (up to three): its lines,
    conditions, inclusions, alternates and qualifications describe what this company bids. A company that never picked
    trades gets a trade-neutral scope."""
    import settings
    picked = sample_trades()
    scopes = [(t.label, _SAMPLE_SCOPE.get(t.id, _GENERIC_SCOPE)) for t in picked[:3]] or [("General", _GENERIC_SCOPE)]
    labor, material, conditions, inclusions, scope_by_tag = [], [], [], [], []
    for _, (tag, kind, product, unit, qty, mat, lab) in scopes:
        labor.append({"item": f"{product} installation", "finish_tag": tag, "qty": qty, "unit": unit, "unit_price": lab,
                      "extended": round(qty * lab, 2)})
        material.append({"item": product, "finish_tag": tag, "qty": qty, "unit": unit, "unit_price": mat,
                         "extended": round(qty * mat, 2)})
        conditions.append({"tag": tag, "type": kind, "product": product, "allowance": None,
                           "quantities": f"{qty:,} {unit.upper()}"})
        inclusions.append(f"{tag} — {kind} ({qty:,} {unit.upper()})")
        scope_by_tag.append(f"{tag} {product}: as shown on the drawings")
    labor_cost = round(sum(line["extended"] for line in labor), 2)
    material_cost = round(sum(line["extended"] for line in material), 2)
    labor_bid, material_bid = round(labor_cost / 0.7, 2), round(material_cost / 0.7, 2)
    tax = round(material_bid * 0.06, 2)
    totals = {**ctx.get("totals", {}), "labor_cost": labor_cost, "material_cost": material_cost,
              "hard_material_cost": material_cost, "labor_bid": labor_bid, "hard_material_bid": material_bid,
              "tax": tax, "tax_rate_pct": 6.0, "bid_total": round(labor_bid + material_bid + tax, 2)}
    company = settings.get_settings()
    first_tag, first_kind = conditions[0]["tag"], conditions[0]["type"]
    return {**ctx,
            "company": {**ctx.get("company", {}), "name": company.get("company_name") or "Your company",
                        **{key: company[f"company_{key}"] for key in ("address", "phone", "email") if company.get(f"company_{key}")}},
            "scope_line": ", ".join(c["type"] for c in conditions), "trade_label": ", ".join(label for label, _ in scopes),
            "flooring_project": any(t.id == "flooring" for t in picked[:3]), "generic_trades": True,
            "conditions": conditions, "labor_lines": labor, "material_lines": material, "totals": totals,
            "inclusions": inclusions, "scope_by_tag": scope_by_tag,
            "alternates": [{"label": "ALT 1", "description": f"Upgrade {first_tag} to the premium product", "sign": "add",
                            "total": round(material_cost * 0.08, 2)}],
            "qualifications": [f"{first_tag} {first_kind}: carried per the specification section named on the drawings"]}


@router.post("/api/library/pricing/example")
def pricing_example(body: dict, _: None = Depends(require_auth)) -> dict:
    """What a sample cost becomes as a bid under the given company markups (Settings keys default_*_pct; a key left out
    uses the saved setting), priced by the functions every estimate uses (pricing._legacy_rollup and, when profit is
    set, the markup stack). Nothing is saved."""
    import math
    import costbook
    import pricing
    import settings
    from modules.estimator_guide.model import WorksheetModel
    body = body or {}
    saved = settings.get_settings()
    markups = body.get("markups") if isinstance(body.get("markups"), dict) else {}
    try:
        material, labor = float(body.get("material", 6000)), float(body.get("labor", 4000))
        round_to = float(body.get("round_to") or 0)
    except (TypeError, ValueError):
        raise HTTPException(422, "material, labor and round_to must be numbers")
    if not all(math.isfinite(v) and 0 <= v <= 1e9 for v in (material, labor, round_to)):
        raise HTTPException(422, "material, labor and round_to must be between 0 and 1,000,000,000")
    fields = {}
    for key, (field, top) in settings.MARKUP_DEFAULTS.items():
        if not key.startswith("default_"):
            continue
        try:
            value = float(markups.get(key, saved.get(key, 0)) or 0)
        except (TypeError, ValueError):
            raise HTTPException(422, f"{key} must be a number")
        if not math.isfinite(value) or not 0 <= value <= top:
            raise HTTPException(422, f"{key} must be between 0 and {top:g}")
        fields[field] = value
    fields.pop("round_to", None)   # company setup saves default_round_to too; the example's own round_to wins
    model = WorksheetModel(project_id="example", project_name="Example", **fields, round_to=round_to)
    totals = pricing._legacy_rollup(model, {"labor": labor}, material + labor)
    if model.profit_pct:
        from markup import default_stack
        buckets = {cat: 0.0 for cat in costbook.CATEGORIES}
        buckets.update(material=material, labor=labor)
        totals = pricing._stack_rollup(model, buckets, default_stack(model, {}), legacy=totals, taxable=dict(buckets))
    return {"material": material, "labor": labor, "markups": fields, "round_to": round_to,
            "engine": "stack" if model.profit_pct else "legacy", "totals": totals}


def _sample_rfi():
    from modules.estimator_guide.model import RFI, WorksheetModel
    m = WorksheetModel(project_id="sample", project_name="Sample Office Building")
    m.project_meta.address = "300 Center Ave, Springfield"
    m.project_meta.architect = "Sample Design Studio"
    rfi = RFI(id="sample-1", title="Confirm the product for tag A-1 on the second floor plan",
              rationale="The schedule lists A-1 but the specification section it cites names two products.",
              alternative="The first product named, per the specification",
              relates_to={"spec_lines": ["Specification section cited by the schedule, p.12"]})
    m.rfis = [RFI(id="sample-0", title="earlier"), RFI(id="sample-0b", title="earlier"), rfi]
    rec = {"name": "Sample Office Building", "gc": "Sample General Contractors", "gc_attn": "Jordan Builder",
           "gc_email": "jordan@samplegc.example"}
    return m, rfi, rec


# ── per-project choice ────────────────────────────────────────────────────────

def _record(project_id: str) -> dict:
    rec = store.get_project(project_id) if store.is_safe_id(project_id) else None
    if rec is None:
        raise HTTPException(status_code=404, detail="project not found")
    return rec


def _choice_payload(rec: dict) -> dict:
    got = lib.project_choice(rec)
    return {**got, "defaults": {k: lib.default_id(k) for k in lib.CHOICE_KINDS}}


@router.get("/api/projects/{project_id}/library")
def get_project_library(project_id: str, _: None = Depends(require_auth)) -> dict:
    return _choice_payload(_record(project_id))


@router.put("/api/projects/{project_id}/library")
def set_project_library(project_id: str, body: dict, _: None = Depends(require_auth)) -> dict:
    """Pick the bid sheet / templates THIS project uses. A blank value returns that kind
    to the library default. Any seat working the project may choose; only the library
    itself is admin-only."""
    _record(project_id)
    try:
        clean = lib.validate_choice(body or {})
    except lib.LibraryError as e:
        raise _err(e)

    def apply(rec):
        cur = dict(rec.get("library") or {})
        for k, v in clean.items():
            if v:
                cur[k] = v
            else:
                cur.pop(k, None)
        rec["library"] = cur
    rec = store.mutate_project(project_id, apply)
    return _choice_payload(rec)


def _estimate_template(project_id: str, body: dict) -> tuple[dict, object]:
    from modules.estimator_guide import pipeline
    rec = _record(project_id)
    want = (body or {}).get("template_id") or lib.project_choice(rec)["choice"]["estimate"]
    try:
        tpl = lib.get_template("estimate", str(want))
    except lib.LibraryError as e:
        raise _err(e)
    model = pipeline.load_model(project_id)
    if model is None:
        from modules.estimator_guide.model import empty_model
        model = empty_model(project_id, rec.get("name", ""))
    return tpl, model


@router.post("/api/projects/{project_id}/estimate-template/preview")
def preview_estimate_template(project_id: str, body: dict, _: None = Depends(require_auth)) -> dict:
    tpl, model = _estimate_template(project_id, body)
    from modules.estimator_guide import pipeline
    return {**lib.estimate_plan(model, tpl), "initializes": pipeline.load_model(project_id) is None, "rev": model.rev}   # the revision the plan was read from


@router.post("/api/projects/{project_id}/estimate-template/apply")
def apply_estimate_template(project_id: str, body: dict, request: Request) -> dict:
    from agent_runtime.protected_actions import perform
    return perform(project_id, request, "apply_estimate_template", body,
                   lambda: _apply_estimate_template(project_id, body, request))


def _apply_estimate_template(project_id: str, body: dict, request: Request) -> dict:
    """Apply an estimate template: markups set, missing default lines added as add-ons.
    Written through the decision log (the same records the Estimate tab writes), so it
    survives a reparse and every change is attributable. Nothing existing is removed."""
    from modules.estimator_guide import pipeline
    with project_write_lock(project_id):
        u = current_user(request)
        if u.get("role") in ("owner",):
            raise HTTPException(status_code=403, detail="the owner view is read-only")
        from bid_freeze import guard_locked
        guard_locked(project_id, body.get("locked_ok") is True)
        tpl, model = _estimate_template(project_id, body)
        plan = lib.estimate_plan(model, tpl)
        if plan["errors"]:
            raise HTTPException(status_code=422, detail="; ".join(plan["errors"]))
        recs = lib.estimate_decisions(plan)
        for r in recs:
            r["fields"] = {**r["fields"], "by": u.get("name") or ""} if r["target"] != "margin" else r["fields"]
        if recs or pipeline.load_model(project_id) is None:
            model = pipeline.record_and_project(project_id, recs, actor=actor_fields(u), base_rev=model_base_rev(request, body), initial_model=model)
        store.mutate_project(project_id, lambda rec: rec.__setitem__(
            "library", {**(rec.get("library") or {}), "estimate": tpl["id"]}))
        return {"plan": plan, "applied": len(recs), "model": model.model_dump(by_alias=True)}


# ── RFI documents ─────────────────────────────────────────────────────────────

def _signer(request: Request) -> str:
    u = current_user(request)
    return "" if u.get("role") in ("agent", "service") else (u.get("name") or "")


def rfi_template_for(rec: dict) -> dict:
    return lib.resolve_template("rfi", lib.project_choice(rec)["choice"]["rfi"])


def _rfi_doc_response(html_doc: str, name: str, format: str):
    import re
    import proposal_export
    if format == "html":
        return Response(content=html_doc, media_type="text/html")
    with tempfile.NamedTemporaryFile(suffix=".html", delete=False, mode="w") as th:
        th.write(html_doc)
    pdf = Path(th.name).with_suffix(".pdf")
    if not proposal_export.html_to_pdf(Path(th.name), pdf):
        raise HTTPException(status_code=503,
                            detail="PDF rendering is unavailable on this host (needs WeasyPrint or a Chrome-family browser) — use ?format=html and print from the browser")
    safe = " ".join(re.sub(r"[^\w \-]", " ", name).split())[:80].strip() or "RFI"
    return FileResponse(str(pdf), media_type="application/pdf", filename=f"{safe}.pdf")


def rfi_pdf(project_id: str, rfi_id: str | None, signer: str) -> "tuple[str, bytes] | None":
    """The RFI (or every open RFI, rfi_id None) as the PDF the document button gives, for an email attachment.
    None when this host cannot render PDFs or there is nothing to render: the email still goes, as text."""
    import re
    import proposal_export
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines import rfi_doc
    from modules.estimator_guide.model import RFIStatus, person_rfis
    rec = _record(project_id)
    model = pipeline.load_model(project_id)
    if model is None:
        return None
    tpl = rfi_template_for(rec)
    if rfi_id:
        rfis = [r for r in model.rfis if r.id == rfi_id]
        name = f"{rfi_doc.rfi_number(model, rfis[0], tpl, rec)} {rec.get('name') or project_id}" if rfis else ""
    else:
        rfis = [r for r in person_rfis(model) if r.status != RFIStatus.resolved]
        name = f"RFIs {rec.get('name') or project_id}"
    if not rfis:
        return None
    html_doc = rfi_doc.render_rfi_html(model, rfis, rec, signer, tpl, None, lib.letterhead_data_uri())
    with tempfile.TemporaryDirectory() as tmp:
        src, pdf = Path(tmp) / "rfi.html", Path(tmp) / "rfi.pdf"
        src.write_text(html_doc)
        if not proposal_export.html_to_pdf(src, pdf) or not pdf.exists():
            return None
        data = pdf.read_bytes()
    safe = re.sub(r"[^\w .()\-]", "", name).strip()[:80] or "RFI"
    return f"{safe}.pdf", data


@router.get("/api/projects/{project_id}/rfi/{rfi_id}/document")
def rfi_document(project_id: str, rfi_id: str, request: Request, format: str = "pdf"):
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines import rfi_doc
    rec = _record(project_id)
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(status_code=404, detail="no model — run parse first")
    rfi = next((r for r in model.rfis if r.id == rfi_id), None)
    if rfi is None:
        raise HTTPException(status_code=404, detail="rfi not found")
    tpl = rfi_template_for(rec)
    html_doc = rfi_doc.render_rfi_html(model, [rfi], rec, _signer(request), tpl, None, lib.letterhead_data_uri())
    name = f"{rfi_doc.rfi_number(model, rfi, tpl, rec)} {rec.get('name') or project_id}"
    return _rfi_doc_response(html_doc, name, format)


@router.get("/api/projects/{project_id}/rfi-package/document")
def rfi_package_document(project_id: str, request: Request, format: str = "pdf"):
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines import rfi_doc
    from modules.estimator_guide.model import RFIStatus, person_rfis
    rec = _record(project_id)
    model = pipeline.load_model(project_id)
    if model is None:
        raise HTTPException(status_code=404, detail="no model — run parse first")
    open_rfis = [r for r in person_rfis(model) if r.status != RFIStatus.resolved]
    if not open_rfis:
        raise HTTPException(status_code=404, detail="no open RFIs")
    html_doc = rfi_doc.render_rfi_html(model, open_rfis, rec, _signer(request), rfi_template_for(rec),
                                       None, lib.letterhead_data_uri())
    return _rfi_doc_response(html_doc, f"RFIs {rec.get('name') or project_id}", format)


@router.get("/api/library/template-files/{kind}/{item_id}")
def download_template_file(kind: str, item_id: str, _: None = Depends(require_auth)):
    import json
    try:
        packet = lib.template_file(kind, item_id)
    except lib.LibraryError as exc:
        raise _err(exc)
    return Response(json.dumps(packet, indent=2, allow_nan=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{kind}-template.json"'})


@router.post("/api/library/template-files/{kind}")
def import_template_file(kind: str, request: Request, file: UploadFile = File(...), preview: bool = Form(True)):
    u = _admin(request)
    if not (file.filename or "").lower().endswith(".json"):
        raise HTTPException(422, "upload a Library template JSON file")
    data = _read_upload(file, lib.MAX_TEMPLATE_FILE_BYTES)
    try:
        template = lib.read_template_file(kind, data)
        if preview:
            return {"kind": kind, "template": template}
        return lib.save_template(kind, template, by=u.get("name", ""))
    except lib.LibraryError as exc:
        raise _err(exc)
