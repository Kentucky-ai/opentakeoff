"""Render an RFI through the company's RFI template — as a printable document and as a
ready-to-send email (subject + plain-text body).

The template (company_library.py, kind "rfi") owns the numbering format
("RFI-{{n:03}}"), the subject line, the body layout, the signature block and the
distribution list; ``library_render`` fills it. The estimator opens the email as a
mailto draft and sends it themselves — nothing here sends anything.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

import tenant_text as _tt
from modules.estimator_guide.model import RFI, WorksheetModel


def _priority(rfi: RFI) -> str:
    p = rfi.priority
    return (p.value if hasattr(p, "value") else str(p)).replace("_", " ")


def _citations(model: WorksheetModel, rfi: RFI) -> list[str]:
    """Turn an RFI's relates_to ids into human plan/spec citations the GC can find,
    e.g. 'A-160 Finish Schedule, p.4' (scope item) or 'Spec 09 65 19, p.12' (spec
    line). Falls back to the raw reference string when an id doesn't resolve (manual
    RFIs carry a free-text reference, not an id)."""
    scope_by_id = {s.id: s for s in model.scope_items}
    spec_by_id = {sl.id: sl for sl in model.spec_lines}
    rel = rfi.relates_to or {}
    out: list[str] = []
    for sid in rel.get("scope_items", []):
        si = scope_by_id.get(sid)
        if si and si.source_sheet:
            cite = si.source_sheet + (f", p.{si.source_page}" if si.source_page else "")
        elif si and si.finish_tag:
            cite = f"finish {si.finish_tag}"
        else:
            cite = sid
        if cite not in out:
            out.append(cite)
    for slid in rel.get("spec_lines", []):
        sl = spec_by_id.get(slid)
        if sl and sl.section:
            cite = f"Spec {sl.section}" + (f", p.{sl.page}" if sl.page else "")
        elif sl and sl.source_path:
            cite = Path(sl.source_path).name + (f", p.{sl.page}" if sl.page else "")
        else:
            cite = slid  # manual RFI free-text reference, or unresolved id
        if cite not in out:
            out.append(cite)
    return out


def rfi_seq(model: WorksheetModel, rfi: RFI) -> int:
    try:
        return [r.id for r in model.rfis].index(rfi.id) + 1
    except ValueError:
        return len(model.rfis) + 1


def rfi_number(model: WorksheetModel, rfi: RFI, template: Optional[dict] = None, project: Optional[dict] = None) -> str:
    """The RFI's printed number. With no template this is the bare sequence ("003"),
    which is what older callers expect; with one, the template's numbering format."""
    n = rfi_seq(model, rfi)
    if template is None:
        return f"{n:03d}"
    import library_render
    fmt = template.get("numbering") or "RFI-{{n:03}}"
    out, _ = library_render.render(fmt, {"n": n, "year": date.today().year,
                                         "project_number": (project or {}).get("project_number") or ""}, mode="text")
    return out.strip()


def _template(template: Optional[dict]) -> dict:
    if template:
        return template
    import company_library
    return company_library.builtin_template("rfi")


def _settings(settings: Optional[dict]) -> dict:
    if settings is not None:
        return settings
    import settings as settings_mod
    return settings_mod.get_settings()


def template_fields(model: WorksheetModel, rfi: RFI, project: dict, estimator: str = "",
                    template: Optional[dict] = None, settings: Optional[dict] = None,
                    logo_uri: str = "") -> dict:
    """Every RFI merge field (library_render.RFI_FIELDS) for one RFI."""
    import library_render as lr
    tpl = _template(template)
    cs = _settings(settings)
    pm = model.project_meta
    company = {k: (cs.get(f"company_{k}") or "").strip() for k in ("name", "address", "phone", "email")}
    company["name"] = company["name"] or _tt.COMPANY
    signer = estimator.strip() or (cs.get("company_contact") or "").strip()
    number = rfi_number(model, rfi, tpl, project)
    today = date.today().strftime("%B %d, %Y")
    refs = "; ".join(_citations(model, rfi))
    proj = model.project_name or project.get("name") or model.project_id
    client = (project.get("gc") or "").strip()
    header = lr.kv_block([
        ("Project", proj),
        ("Address", (project.get("address") or pm.address or "").strip()),
        ("To", client),
        ("Attn", (project.get("gc_attn") or "").strip()),
        ("Architect", (project.get("architect") or pm.architect or "").strip()),
        ("Date", today),
        ("Priority", _priority(rfi)),
        ("Reference", refs),
    ])
    sig_caption = " · ".join(x for x in (signer or "Estimating", company["name"]) if x)
    signature = lr.Block(
        f'<div class="sig"><div><div class="line"></div><div class="cap">{lr.e(sig_caption)}</div></div></div>',
        "\n".join(x for x in (signer or "Estimating", company["name"]) if x))
    return {
        "company_name": company["name"], "company_address": company["address"],
        "company_phone": company["phone"], "company_email": company["email"],
        "estimator_name": signer,
        "letterhead": lr.letterhead_block(company, logo_uri, "Request for Information", [number, today]),
        "signature": signature,
        "project_name": proj, "project_address": (project.get("address") or pm.address or "").strip(),
        "project_owner": (project.get("building_owner") or "").strip(),
        "architect": (project.get("architect") or pm.architect or "").strip(),
        "plan_date": (project.get("plan_date") or pm.plan_date or "").strip(),
        "client_name": client, "client_attn": (project.get("gc_attn") or "").strip(),
        "client_address": (project.get("gc_address") or "").strip(),
        "client_phone": (project.get("gc_phone") or "").strip(),
        "client_email": (project.get("gc_email") or "").strip(),
        "bid_due_date": (project.get("bid_due_date") or "").strip(), "year": str(date.today().year),
        "rfi_number": number, "n": rfi_seq(model, rfi),
        "rfi_title": rfi.title.strip(), "rfi_detail": rfi.rationale.strip(),
        "proposed_solution": rfi.alternative.strip(), "references": refs,
        "priority": _priority(rfi), "date": today,
        "rfi_header": header, "distribution": lr.list_block(tpl.get("distribution") or []),
        "page_break": lr.PAGE_BREAK,
    }


def render_rfi_html(model: WorksheetModel, rfis: list[RFI], project: dict, estimator: str = "",
                    template: Optional[dict] = None, settings: Optional[dict] = None,
                    logo_uri: str = "") -> str:
    """One or more RFIs as a printable document, each on its own page."""
    import library_render as lr
    tpl = _template(template)
    parts = []
    for i, rfi in enumerate(rfis):
        fields = template_fields(model, rfi, project, estimator, tpl, settings, logo_uri)
        body, _ = lr.render(tpl.get("body") or lr.DEFAULT_RFI, fields)
        parts.append(('<div class="pagebreak"></div>' if i else "") + body)
    proj = model.project_name or project.get("name") or model.project_id
    title = (rfi_number(model, rfis[0], tpl, project) if len(rfis) == 1 else f"RFIs ({len(rfis)})") + f" — {proj}"
    return lr.document(title, "\n".join(parts))


def render_rfi_email(model: WorksheetModel, rfi: RFI, project: dict, estimator: str = "",
                     template: Optional[dict] = None, settings: Optional[dict] = None) -> dict:
    import library_render as lr
    tpl = _template(template)
    fields = template_fields(model, rfi, project, estimator, tpl, settings)
    body, _ = lr.render(tpl.get("body") or lr.DEFAULT_RFI, fields, mode="text")
    subject, _ = lr.render(tpl.get("subject") or "{{rfi_number}} — {{project_name}}", fields, mode="text")
    return {
        "to": (project.get("gc_email") or "").strip(),
        "subject": " ".join(subject.split()),
        "body": body,
        "number": fields["rfi_number"],
    }


def render_rfi_package(model: WorksheetModel, rfis: list[RFI], project: dict, estimator: str = "",
                       template: Optional[dict] = None, settings: Optional[dict] = None) -> dict:
    """Bundle multiple open RFIs into one GC-addressed email: a short cover, then each RFI
    rendered through the template, separated by a rule. Same mailto send path."""
    import library_render as lr
    tpl = _template(template)
    proj = model.project_name or project.get("name") or model.project_id
    cs = _settings(settings)
    company = (cs.get("company_name") or "").strip() or _tt.COMPANY
    signer = estimator.strip() or (cs.get("company_contact") or "").strip() or "Estimating"
    lines = [date.today().strftime("%B %d, %Y"), "", f"RE: Requests for Information — {proj}", "",
             f"The following {len(rfis)} item(s) need an answer so we can finalize our estimate.", ""]
    for rfi in rfis:
        f = template_fields(model, rfi, project, estimator, tpl, settings)
        refs = f"\n   Drawing / spec reference: {f['references']}" if f["references"] else ""
        detail = f"\n   {f['rfi_detail']}" if f["rfi_detail"] else ""
        carry = (f"\n   Absent a timely response, we intend to carry: {f['proposed_solution']}"
                 if f["proposed_solution"] else "")
        lines.append(f"{f['rfi_number']} [{f['priority']}] — {f['rfi_title']}{refs}{detail}{carry}")
        lines.append("")
    dist = [d for d in (tpl.get("distribution") or []) if d]
    if dist:
        lines += ["Distribution:"] + [f"- {d}" for d in dist] + [""]
    lines += ["Thank you,", signer, company]
    return {
        "to": (project.get("gc_email") or "").strip(),
        "subject": f"RFI package ({len(rfis)} items) — {proj}",
        "body": "\n".join(lines),
        "count": len(rfis),
    }
