"""Conditions from the documents — the API half of doc_conditions.py.

    POST /api/projects/{id}/conditions/doc-buildup
        {tag, flooring_type, labor_class, substrate, condition_id?, condition?, raise_decisions?}
        -> the documents' build-up for one condition (rows with src + cited source,
           alternates, tile_spec), the Decisions it raised, and — when the caller
           hands in the CURRENT condition — the pencil plan that would bring it to
           the documents (add / patch / remove). Writes nothing but Decisions.
    POST /api/projects/{id}/canvas/rebuild-from-documents {condition_id}
        -> the same plan written onto the stored condition as PENCIL (the
           propose-condition-edit shape the canvas's Accept/Reject already reads).

Templates are applied only by the estimator: the assemblies/*.yaml recipes give
this path the LABOR line and nothing else (Q3); the estimator's own playbook is
offered as an option on each Decision and rides as pencil (Q1).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

import library
import store
from project_lock import project_write_lock
from deps import ModelWriteBody, model_base_rev, actor_fields, acting_name, current_user, require_auth

router = APIRouter()

ENGINE_SOURCE = "engine:documents"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def labor_rows(flooring_type: str, labor_class: str = "") -> list[dict]:
    """The recipe's LABOR rows only — the labor-class / rate-table reference. The
    recipe's material rows are never read here."""
    from modules.estimator_guide.engines import takeoff as takeoff_engine

    recipes = takeoff_engine.load_recipes()
    recipe = recipes.get(flooring_type) or recipes.get("_default", {})
    variant = (recipe.get("variants") or {}).get(labor_class) if labor_class else None
    if variant:
        recipe = {**recipe, **variant}
    return [{"item": c.get("item", ""), "unit": c.get("unit", ""), "basis": c.get("basis", "area_sf"),
             "surface_labor": c.get("surface_labor", "")}
            for c in recipe.get("components", []) if (c.get("role") or "") == "labor"]


def build_for(project_id: str, *, tag: str, flooring_type: str, labor_class: str = "", substrate: str = "",
              estimator: str = "", condition_id: str = "", mint_key=None) -> dict:
    from modules.estimator_guide import doc_conditions as D
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.doc_locate import locator_for
    from modules.estimator_guide.model import WorksheetModel

    model = pipeline.load_model(project_id) or WorksheetModel(project_id=project_id)
    indexed = False
    # The project record first (2026-10-27, B1): the code's schedule row cells, its legend description and the
    # specification products that name it. The paid-parse model answers only a code the record does not hold.
    defined = record_definition(project_id, tag)
    if defined is not None and not any(D.norm_tag(r.tag) == D.norm_tag(str(tag).split(' — ')[0])
                                       for r in model.finish_schedule or []):
        model = model.model_copy(update={"finish_schedule": [*model.finish_schedule, defined["row"]],
                                         "spec_lines": [*model.spec_lines, *defined["spec_lines"]]})
        indexed = True
    # Reading the drawings is the Plan Indexer, an optional add-on. Without it a condition is still free to add (by hand
    # or by the person's own agent): it is built from the library and recipe, and the document reads below are skipped
    # rather than failing the whole add with a 402 (test 2026-11-21 ISSUE-05: the agent's add_condition was refused and
    # its fallback condition lost the labor line).
    import kentucky_ai
    import plan_reading
    reading = plan_reading.allowed()
    if reading and not (model.finish_schedule or model.spec_lines):
        # No AI document parse: the free index has read every page. The legend's own rows (GROUT, ADHESIVE ...) are
        # the documents' word on supporting products; they are offered as cited lines, never saved into the model.
        legend, finish, indexed = legend_evidence(project_id, tag, D.PRIMARY_ROLE.get(flooring_type, "finish"))
        rows, support = indexed_schedule_row(project_id, tag)
        if legend or finish or rows or support:
            model = model.model_copy(update={"spec_lines": [*model.spec_lines, *legend, *support],
                                             "products": [*model.products, *finish],
                                             "finish_schedule": [*model.finish_schedule, *rows]})
    try:
        loc = locator_for(store.PROJECTS_DIR / project_id / "source", model) if reading else None
    except kentucky_ai.PaidFeatureLocked:
        loc = None
    plays = library.list_plays(estimator) if estimator else []
    built = D.build(model, tag, flooring_type or "unknown", labor_class=labor_class, substrate=substrate,
                   plays=plays, labor_rows=labor_rows(flooring_type or "unknown", labor_class),
                   locate=loc, mint_key=mint_key, condition_id=condition_id, documents_indexed=indexed)
    if defined is not None:
        # the record's own citation: the schedule row's box on its sheet (the locator may not find a merged-cell row)
        prim = next((row for row in built['rows'] if row.get('role') == D.PRIMARY_ROLE.get(flooring_type, 'finish')
                     and row.get('src') == 'document' and (row.get('source') or {}).get('kind') in ('schedule', 'legend')), None)
        if prim is not None:
            src = prim.setdefault('source', {})
            for k, v in defined["cite"].items():
                if v and not src.get(k):
                    src[k] = v
            src['record_entity'] = defined["entity_id"]
    _check_labor_against_product(built, D.PRIMARY_ROLE.get(flooring_type, 'finish'))
    retarget_base_labor(built["rows"], model, tag, flooring_type, labor_class)
    primary = next((row for row in built['rows'] if row.get('role') == D.PRIMARY_ROLE.get(flooring_type, 'finish')
                    and row.get('src') == 'document' and row.get('source', {}).get('kind') == 'none'), None)
    if primary is not None and reading:
        source = indexed_assignment_source(project_id, tag, flooring_type, labor_class)
        if source:
            # A room's finish assignment proves the tag is scheduled. It does
            # not supply a product, color, coverage, price or a missing spec.
            primary['source'] = source
    return built


def finish_candidates(model, conditions=None) -> dict:
    """{tag: (kind, texts)} of the project's floor / wall finishes for kind_from_shared_word: the schedule row and product
    of each tag, the scope items' and canvas conditions' own material rows, and their flooring type (porcelain = tile)
    when no word says it (run D 2026-11-06: on a new project the assistant's conditions carry a product name only)."""
    from modules.estimator_guide import identity
    from modules.estimator_guide.doc_conditions import PRIMARY_ROLE
    from modules.estimator_guide.engines import takeoff as T
    out: dict = {}

    def add(tag, ft, texts):
        key = identity.ntag(str(tag or "").split(" — ")[0])
        if not key or str(ft or "") in ("base", "transition"):
            return
        kind, have = out.get(key, ("", []))
        texts = [t for t in texts if t]
        out[key] = (kind or T.material_kind(*texts) or T.type_kind(ft), [*have, *texts])

    if model is not None:
        fs_by_tag, prod_by_tag = identity.index_by_tag(getattr(model, "finish_schedule", []), getattr(model, "products", []))
        for key in set(fs_by_tag) | set(prod_by_tag):
            fs, prod = fs_by_tag.get(key), prod_by_tag.get(key)
            add(key, "", [*((fs.type, fs.description, fs.manufacturer, fs.product) if fs else ()),
                          *((getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if prod else ())])
        for si in getattr(model, "scope_items", None) or []:
            ft = getattr(si.flooring_type, "value", si.flooring_type)
            add(si.finish_tag, ft, [getattr(b, "item", "") for b in si.buildup or []
                                    if T.is_material_row(getattr(b, "role", "") or "", ft)])
    for c in conditions or []:
        if isinstance(c, dict):
            ft = c.get("flooring_type") or ""
            add(c.get("finish_tag"), ft, [r.get("item") or "" for r in c.get("buildup") or [] if isinstance(r, dict)
                                          and r.get("role") in ("finish", PRIMARY_ROLE.get(ft, "finish"))])
    return out


def retarget_base_labor(rows: list, model, tag: str, flooring_type: str, labor_class: str = "",
                        conditions=None) -> str:
    """A base condition's install labor follows its material: the rate-table labor rows of a base with no labor class
    are the resilient default ("Vinyl Base Labor"), so a tile / quarry / stone cove base takes the tile base labor
    rows and a wood base the millwork rows. The material is read from the primary row's own words, else from the floor
    product line it shares a distinctive word with ("Astronomy Solstice cove" ~ "Astronomy Solstice 12x24" = tile;
    live 2026-11-06 a new user saw "Vinyl Base Labor" on a tile base). Only untouched rate-table rows change; the
    labor class used ("" when none) is returned."""
    from modules.estimator_guide import identity
    from modules.estimator_guide.engines import takeoff as T
    if (flooring_type or "") != "base" or labor_class:
        return labor_class or ""
    prim = next((r for r in rows if r.get("role") == "base"), None)
    if prim is None:
        return ""
    own = [prim.get("item") or "", (prim.get("source") or {}).get("text") or ""]
    kind = T.material_kind(*own)
    if not kind and (model is not None or conditions):
        me = identity.ntag(str(tag or "").split(" — ")[0])
        cands = {k: v for k, v in finish_candidates(model, conditions).items() if k != me}
        fs_by_tag, prod_by_tag = (identity.index_by_tag(getattr(model, "finish_schedule", []), getattr(model, "products", []))
                                  if model is not None else ({}, {}))
        fs, prod = fs_by_tag.get(me), prod_by_tag.get(me)
        kind = T.kind_from_shared_word([*own, *((fs.manufacturer, fs.product, fs.description) if fs else ()),
                                        *((getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if prod else ())],
                                       cands)
    lc = T.base_labor_class(kind)
    if not lc:
        return ""
    default = {r["item"] for r in labor_rows("base")}
    fresh = labor_rows("base", lc)
    at = [i for i, r in enumerate(rows) if r.get("role") == "labor" and r.get("src") == "labor"
          and (r.get("item") in default or r.get("item") == "Choose labor item")]
    for n, i in enumerate(at):
        if n < len(fresh):
            rows[i].update(item=fresh[n]["item"], unit=fresh[n]["unit"], basis=fresh[n]["basis"])
            rows[i].pop("need", None)
            rows[i].pop("note", None)
    return lc if at else ""


def _check_labor_against_product(built: dict, primary_role: str) -> None:
    """The rate-table labor row follows the condition's flooring type, which may have been read from the code alone
    ("RF" taken as rubber). When the condition's own schedule or legend entry names a different material (RF-1:
    "TARKETT · LVT iD LATITUDE"), the labor row is left as "Choose labor item" with the reason, never priced as a
    guess (audit #32, 2026-10-30)."""
    import estimate_matching
    prim = next((r for r in built.get("rows") or [] if r.get("role") == primary_role and r.get("src") == "document"), None)
    if prim is None or (prim.get("source") or {}).get("kind") in (None, "none"):
        return   # nothing in the documents to check the type against
    texts = [prim.get("item") or "", (prim.get("source") or {}).get("text") or ""]
    for row in built.get("rows") or []:
        if row.get("role") != "labor" or row.get("src") != "labor":
            continue
        issue = estimate_matching.labor_conflict(row.get("item") or "", texts)
        if issue:
            row.update(item=estimate_matching.CHOOSE_LABOR, need="labor", note=issue)


_REC_COLS = [("manufacturer", re.compile(r"\bMANUFACTURER\b|\bMFR\.?\b|\bMFGR?\.?$|\bMANUF\.?\b|\bMAKE\b", re.I)),
             ("product", re.compile(r"\bSTYLE\b|\bPRODUCT\b|\bLINE\b|\bPATTERN\b|\bMODEL\b|\bCOLLECTION\b|\bSERIES\b", re.I)),
             ("color", re.compile(r"\bCOLOU?R\b|\bFINISH\b(?! CODE)", re.I)),
             ("size", re.compile(r"\bSIZE\b|\bDIMENSIONS?\b|\bTHICKNESS\b|\bHEIGHT\b", re.I)),
             ("description", re.compile(r"\bDESCRIPTION\b|\bTYPE\b|\bMATERIAL\b", re.I)),
             ("remarks", re.compile(r"\bREMARKS?\b|\bNOTES?\b|\bINSTALL\w*\b|\bCOMMENTS?\b", re.I))]
_SUPPORT_COL = re.compile(r"^\s*(GROUT|MORTAR|THIN-?SET|SETTING(?: MATERIALS?)?|ADHESIVES?|PRIMER|UNDERLAYMENT|CUSHION|PAD|"
                          r"SEALER|WELD ROD)\b", re.I)
_LEGEND_FIELD = re.compile(r"^\s*(MANUFACTURER|MFR\.?|STYLE|PRODUCT|COLLECTION|COLOU?R|SIZE|PROFILE|FINISH)\s*:\s*(.+)$", re.I)
_TYPE_WORDS = [("carpet", r"CARPET"), ("tile", r"TILE|PORCELAIN|CERAMIC"), ("vct", r"\bVCT\b"), ("resilient", r"VINYL|LVT|RESILIENT|RUBBER FLOOR"),
               ("base", r"\bBASE\b"), ("paint", r"PAINT|COATING"), ("wall-covering", r"WALL ?COVERING")]


def record_definition(project_id: str, tag: str) -> dict | None:
    """The project record's definition of a finish code as the build-up reads it: a FinishScheduleRow built from the
    record's schedule row cells (or its legend description), the specification products that name the code as cited
    spec lines, and the row's citation. None when the record does not hold the code (the model.json path answers)."""
    from modules.estimator_guide.model import FinishScheduleRow, SpecLine
    try:
        from project_record.answers import condition_definition
        d = condition_definition(store.PROJECTS_DIR / project_id, tag)
    except Exception:   # noqa: BLE001 - an unreadable record leaves the old path in charge
        import logging
        logging.getLogger("spline").warning("doc conditions: record definition unavailable for %s", project_id, exc_info=True)
        return None
    if not d or ((d.get("row") or {}).get("excluded")):
        return None
    code = d["code"]
    fields = {k: "" for k, _ in _REC_COLS}
    cite = {}
    support = {}
    if d.get("row"):
        row = d["row"]
        for col, val in row["cells"].items():
            val = " ".join(str(val or "").split())
            if not val or val.upper() == code.upper() or val in ("-", "--", "N/A"):
                continue
            sup = _SUPPORT_COL.match(col)
            if sup:     # GROUT MANUF / GROUT COLOR: the supporting product's own columns, never the finish's
                label = sup.group(1).upper()
                support[label] = f"{support.get(label, '')} {val}".strip()
                continue
            for name, rule in _REC_COLS:
                if rule.search(col):
                    fields[name] = f"{fields[name]} {val}".strip() if fields[name] else val
                    break
        where, sheet_id = row.get("sheet_number") or "", row.get("sheet_id") or ""
        title = row.get("schedule_title") or "schedule"
        cite = {"sheet_id": sheet_id, "sheet_label": where, "bbox_norm": row.get("bbox_norm")}
    else:
        lg = d["legend"]
        for line in str(lg.get("description") or "").splitlines():
            m = _LEGEND_FIELD.match(line)
            if not m:
                continue
            key = m.group(1).upper().rstrip(".")
            name = {"MFR": "manufacturer", "MANUFACTURER": "manufacturer", "STYLE": "product", "PRODUCT": "product",
                    "COLLECTION": "product", "COLOR": "color", "COLOUR": "color", "SIZE": "size", "PROFILE": "size",
                    "FINISH": "color"}[key]
            fields[name] = f"{fields[name]} {m.group(2).strip()}".strip()
        if not any(fields.values()):
            fields["description"] = " ".join(str(lg.get("description") or "").split())[:300]
        where, sheet_id, title = lg.get("sheet_number") or "", lg.get("sheet_id") or "", lg.get("title") or "legend"
        cite = {"sheet_id": sheet_id, "sheet_label": where, "bbox_norm": lg.get("bbox_norm")}
    name, _, page = sheet_id.partition("#")
    text = f"{title} {fields['description']} {fields['product']}".upper()
    kind = next((k for k, pat in _TYPE_WORDS if re.search(pat, text)), "other")
    row = FinishScheduleRow(id=f"FS-REC-{D_norm(code)}", tag=code, type=kind, source_sheet=f"{where} {title}".strip(),
                            source_page=int(page) if page.isdigit() else 1, source_file=name, **fields)
    lines = [SpecLine(id=f"SL-REC-{D_norm(code)}-{i}", section=s["number"] or "", requirement_type="material",
                      text=f"{code}: {p}", confidence="high")
             for s in d.get("specs") or [] for i, p in enumerate(s.get("products") or [])][:6]
    ref = f"{where} {title} · {code}".strip()
    lines += [SpecLine(id=f"SL-REC-{D_norm(code)}-S{i}", section=ref, source_path=name, page=int(page) if page.isdigit() else 1,
                       requirement_type="material", text=f"{code} {label}: {value}", confidence="high")
              for i, (label, value) in enumerate(support.items())]
    return {"row": row, "spec_lines": lines, "cite": {k: v for k, v in cite.items() if v}, "entity_id": d["entity_id"]}


def D_norm(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper())


# legend property labels that name a supporting product (the finish's own MFR./PRODUCT rows are the finish, not support)
_SUPPORT_LABELS = re.compile(r"^(?:GROUT|MORTAR|THIN-?SET|SETTING(?: MATERIALS?)?|ADHESIVES?|PRIMER|UNDERLAYMENT|MEMBRANE|"
                             r"WATERPROOFING|CRACK ISOLATION|CUSHION|PAD|SEALER|SEALANT|WELD ROD)$", re.I)


def legend_evidence(project_id: str, tag: str, role: str = "finish") -> tuple[list, list, bool]:
    """(cited spec lines for supporting products, the finish's own product, whether the free index has read the set),
    from the block legend that describes ``tag``.

    owner 2026-10-23: a tile condition's grout came back "The documents have not been read yet. Run Read documents"
    on a set whose every page the free index had read; the bank job's A-700 names each tile's grout and the SDT adhesive
    under the code (GROUT | LATICRETE PERMACOLOR SELECT GROUT ...). The legend pages are the indexed pages with a line
    that is the code alone; the rows come from sheet_image.legend_properties. Offered to the build, never saved."""
    import plan_index
    import sheet_image
    from modules.estimator_guide import doc_conditions as D
    from modules.estimator_guide.model import ProductRef, SpecLine
    code = str(tag).split(' — ')[0].strip()
    key = D.norm_tag(code)
    project_dir = store.PROJECTS_DIR / project_id
    try:
        files = plan_index.plan_files(project_dir, store.get_project(project_id) or {})
    except Exception:   # noqa: BLE001 - no record or index: nothing read, nothing offered
        return [], [], False
    lines, products, indexed, opened = [], [], False, 0
    head = code.upper()
    for f in files:
        pages = plan_index.pages_for(project_dir, f["sha256"])
        if pages is None:
            continue
        indexed = True
        for page in pages:
            if (products and len(lines) >= 6) or opened >= 8:
                break
            # the index joins a legend code and its description into one line ("SDT STATIC-DISSIPATIVE VINYL ...")
            if not any(isinstance(ln, list) and (str(ln[0]).strip().upper() == head
                                                 or str(ln[0]).strip().upper().startswith(head + " "))
                       for ln in page.get("lines") or []):
                continue
            opened += 1
            sheet = plan_index.sheet_key(f["name"], int(page["page"]))
            rows = sheet_image.legend_properties(project_dir / "source", sheet, code)
            if not rows:
                continue
            label = page.get("sheet_no") or sheet
            ref = f"{label} legend · {code}"
            for i, row in enumerate(r for r in rows if _SUPPORT_LABELS.match(r["label"])):
                lines.append(SpecLine(id=f"SL-LEGEND-{key}-{page['page']}-{i}", section=ref, source_path=f["name"],
                                      page=int(page["page"]), requirement_type="material",
                                      text=f"{code} {row['label']}: {row['value']}", confidence="high"))
            got = {r["label"].upper().rstrip("."): r["value"] for r in rows}
            if not products and got.get("MFR") and got.get("PRODUCT"):
                name = " ".join(x for x in (got["PRODUCT"], got.get("COLOR", "")) if x)
                products.append(ProductRef(id=f"PROD-LEGEND-{key}", role=role, finish_tag=code, name=name[:200],
                                           manufacturer=got["MFR"][:120], source_sheet=ref))
    return lines, products, indexed


# A material schedule's columns, by what they hold. One finish schedule prints a manufacturer, a line and a style, a color,
# a size, a type, the setting materials and remarks per code (Office Building A161A: PORCELAIN TILE AND BASE SCHEDULE |
# FINISH CODE | MANUFACTURER | MFG. LINE | COLOR | TYPE | SIZE | FINISH | GROUT MANUF | GROUT NO. | GROUT COLOR | REP CONTACT
# | REMARKS; the PAINT, RUBBER BASE and lighting (MISC) schedules beside it the same way).
_COL_MANUFACTURER = re.compile(r"^(MANUFACTURER|MANUF\.?|MFR\.?|MFG\.?|MAKER|BRAND)$", re.I)
_COL_PRODUCT = re.compile(r"^(MFG\.?\s*LINE|PRODUCT(\s+LINE)?|LINE|SERIES|COLLECTION|STYLE(\s+(NAME|NO\.?|#|NUMBER))?|MODEL(\s+NO\.?)?|"
                          r"CATALOG(\s+NO\.?)?|PATTERN|SPECIES)$", re.I)
_COL_COLOR = re.compile(r"^(COLOU?R|COLOU?R\s*(NAME|NO\.?)|.*COLOU?R)$", re.I)
_COL_SIZE = re.compile(r"^(SIZE|DIMENSIONS?|NOMINAL\s+SIZE|TILE\s+SIZE|WIDTH|HEIGHT)$", re.I)
_COL_DESCRIPTION = re.compile(r"^(TYPE|DESCRIPTION|MATERIAL|FINISH|FINISH\s*/\s*SHEEN|SHEEN|THICKNESS|GAUGE|INSTALLATION|"
                              r"INSTALL(ATION)?\s+(METHOD|PATTERN)|PATTERN\s+LAYOUT)$", re.I)
_COL_REMARKS = re.compile(r"^(REMARKS|NOTES?|COMMENTS?|LOCATIONS?)$", re.I)
_COL_SUPPORT = re.compile(r"^(GROUT|MORTAR|THIN-?SET|SETTING(\s+MATERIALS?)?|ADHESIVES?|PRIMER|UNDERLAYMENT|MEMBRANE|"
                          r"WATERPROOFING|CRACK\s+ISOLATION|CUSHION|PAD|SEALER|SEALANT|WELD\s+ROD)\b\s*(.*)$", re.I)


def indexed_schedule_row(project_id: str, tag: str) -> tuple[list, list]:
    """([the schedule row the free index read for ``tag``], [cited lines for the supporting products its columns name]).

    Any trade: the paint row (manufacturer, color, sheen), a lighting row (type, size, remarks with its quantity), a tile
    row with its grout. Offered to the build like the block legend's rows, never saved into the model: before this a set
    with no paid read had only the legend text ("PTF-2 TRINITY TILE AUTORE ...") and the grout the schedule names came
    back "not given"."""
    import plan_index
    from modules.estimator_guide import doc_conditions as D
    from modules.estimator_guide.model import FinishScheduleRow, SpecLine
    code = str(tag).split(" — ")[0].strip()
    key = D.norm_tag(code)
    project_dir = store.PROJECTS_DIR / project_id
    try:
        graph = plan_index.graph(project_dir) or {}
    except Exception:   # noqa: BLE001 - no index: nothing read, nothing offered
        return [], []
    sheet_nos = {s.get("key") or s.get("sheet"): s.get("sheet_no") for s in graph.get("sheets") or [] if isinstance(s, dict)}
    for t in graph.get("tables") or []:
        if not isinstance(t, dict) or t.get("kind") == "room-finish":
            continue
        for r in t.get("rows") or []:
            if D.norm_tag(str(r.get("key") or "")) != key:
                continue
            cells = {str(h).strip(): str((v or {}).get("text") or "").strip() for h, v in (r.get("cells") or {}).items()
                     if isinstance(v, dict)}
            cells = {h: v for h, v in cells.items() if v and D.norm_tag(v) != key}
            if not cells:
                continue
            # a supporting product's columns (GROUT COLOR) describe the grout, never the finish
            pick = lambda pat: " ".join(v for h, v in cells.items() if pat.match(h) and not _COL_SUPPORT.match(h))   # noqa: E731
            title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else str(t.get("title") or "")
            sheet = r.get("sheet") or t.get("sheet") or ""
            label = sheet_nos.get(sheet) or sheet
            page = int(sheet.rsplit("#", 1)[1]) if "#" in sheet and sheet.rsplit("#", 1)[1].isdigit() else 1
            ref = f"{label} {title}".strip()
            row = FinishScheduleRow(id=f"FS-INDEX-{key}", tag=code, description=" · ".join(x for x in (title, pick(_COL_DESCRIPTION)) if x),
                                    manufacturer=pick(_COL_MANUFACTURER), product=pick(_COL_PRODUCT), color=pick(_COL_COLOR),
                                    size=pick(_COL_SIZE), remarks=pick(_COL_REMARKS), source_sheet=ref, source_page=page,
                                    source_file=sheet.split("#", 1)[0])
            # GROUT MANUF | GROUT NO. | GROUT COLOR -> one line per supporting product, its columns in print order
            support: dict[str, list[str]] = {}
            for h, v in cells.items():
                m = _COL_SUPPORT.match(h)
                if m and v.upper() not in ("TBD", "N/A", "NA", "-", "--"):
                    support.setdefault(m.group(1).upper(), []).append(v)
            lines = [SpecLine(id=f"SL-INDEX-{key}-{i}", section=ref, source_path=sheet.split("#", 1)[0], page=page,
                              requirement_type="material", text=f"{code} {fn}: {' '.join(vals)}", confidence="high")
                     for i, (fn, vals) in enumerate(support.items())]
            return [row], lines
    return [], []


def indexed_assignment_source(project_id: str, tag: str, flooring_type: str, labor_class: str = '') -> dict | None:
    """Reuse current cited room-finish cells when the legacy model lacks a row."""
    import math
    from modules.estimator_guide import doc_conditions as D
    from reading.tools import project_context
    key = D.norm_tag(str(tag).split(' — ')[0])
    if not key or flooring_type in ('unknown', 'transition', ''):
        return None
    context = project_context(project_id)
    prefix = 'BASE' if flooring_type == 'base' else 'WALL' if labor_class in D.WALL_CLASSES else 'FLOOR'
    for table in context['graph'].get('tables', []):
        if table.get('kind') != 'room-finish':
            continue
        for row in table.get('rows', []):
            for column, cell in row.get('cells', {}).items():
                # per-wall schedules key their wall columns NORTH/EAST/SOUTH/WEST, not WALL...
                wall_column = prefix == 'WALL' and column.upper() in ('NORTH', 'EAST', 'SOUTH', 'WEST')
                if (not (column.upper().startswith(prefix) or wall_column) or not isinstance(cell, dict)
                        or D.norm_tag(cell.get('text', '')) != key):
                    continue
                box = cell.get('bbox')
                sheet = cell.get('sheet') or row.get('sheet') or table.get('sheet')
                if (not sheet or not isinstance(box, list) or len(box) != 4
                        or any(type(n) not in (int, float) or not math.isfinite(n) or not 0 <= n <= 1 for n in box)
                        or box[0] >= box[2] or box[1] >= box[3]):
                    continue
                title = table.get('title', {})
                title = title.get('text', 'Room finish schedule') if isinstance(title, dict) else str(title)
                return {'kind': 'schedule', 'ref': f"{title} · {row.get('key', '')} · {column} · {cell['text']}",
                        'sheet_id': sheet, 'bbox_norm': box, 'text': cell['text'],
                        'evidence_scope': 'finish assignment only; product and price remain unspecified'}
    return None


def raise_decisions(project_id: str, decisions: list[dict], raised_by: str = "", actor: dict | None = None, base_rev: int | None = None) -> list[dict]:
    """Record the build's Decisions (engine:documents) through the decision log, so
    they survive a reparse. A question already raised (same title = same id) is left
    exactly as it is — its answer, its note and its place in the numbering."""
    from modules.estimator_guide import pipeline
    from modules.estimator_guide import questions as Q
    from modules.estimator_guide.model import WorksheetModel, question_id

    actor = actor or actor_fields({"name": raised_by or "system", "role": "system"})
    with project_write_lock(project_id):
        pipeline._check_decision_conflicts(project_id, [], actor, base_rev)
        if not decisions:
            return []
        model = pipeline.load_model(project_id)
        if model is None:
            model = WorksheetModel(project_id=project_id)
            pipeline.save_model(project_id, model, by=actor.get("on_behalf_of") or actor["by"])
        existing = {q.id: q for q in model.questions}
        have = set(existing)
        records, out = [], []
        for d in decisions:
            payload = {k: v for k, v in d.items() if k not in ("kind", "need")}
            try:
                fields, _warn = Q.validate_raise(payload)
            except ValueError:
                continue
            qid = question_id(fields["title"])
            out.append({"id": qid, "title": fields["title"], "kind": d.get("kind", ""), "new": qid not in have})
            if qid in have:
                # ONE question per (need, family): a later tag joins it. Only the tag list,
                # the condition list and the evidence grow; the words, the answer, the note
                # and the Q number stand (raised_at is kept so the numbering does not move).
                q = existing.get(qid)
                if q is None:
                    continue
                rel = {k: list(v) for k, v in (q.relates_to or {}).items()}
                grew = False
                for k, v in (fields.get("relates_to") or {}).items():
                    for x in v:
                        if x not in rel.setdefault(k, []):
                            rel[k].append(x)
                            grew = True
                cits = [c.model_dump() for c in q.citations]
                seen_c = {(c.get("sheet_id"), c.get("ref")) for c in cits}
                for c in fields.get("citations") or []:
                    if (c.get("sheet_id"), c.get("ref")) not in seen_c and len(cits) < 6:
                        cits.append(c)
                        seen_c.add((c.get("sheet_id"), c.get("ref")))
                        grew = True
                if grew:
                    tags = rel.get("finish_tags", [])
                    ctx = q.context.split(" Applies to: ")[0]
                    upd = {**{k: getattr(q, k) for k in ("title", "options", "recommended", "carried", "audience", "rank",
                                                         "source", "raised_by", "raised_at", "reviewed", "rfi_id")},
                           "options": [o.model_dump() for o in q.options], "citations": cits, "relates_to": rel,
                           "context": f"{ctx} Applies to: {', '.join(tags)}." if len(tags) > 1 else ctx}
                    records.append({"target": "question_raise", "id": qid, "fields": upd})
                continue
            fields.update({"source": ENGINE_SOURCE, "raised_by": raised_by or "OpenTakeoff (documents)",
                           "raised_at": _now(), "reviewed": True})
            records.append({"target": "question_raise", "id": qid, "fields": fields})
            have.add(qid)
        if records:
            pipeline.record_and_project(project_id, records, actor=actor, base_rev=base_rev)
        return out


class DocBuildupBody(ModelWriteBody):
    tag: str
    flooring_type: str = ""
    labor_class: str = ""
    substrate: str = ""
    condition_id: str = ""
    condition: dict | None = None      # the CURRENT condition -> also return the rebuild plan
    raise_decisions: bool = True


@router.post("/api/projects/{project_id}/conditions/doc-buildup")
def doc_buildup(project_id: str, body: DocBuildupBody, request: Request, _: None = Depends(require_auth)) -> dict:
    from modules.estimator_guide import doc_conditions as D

    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(status_code=404, detail="project not found")
    u = current_user(request)
    ft = (body.flooring_type or "").strip() or "unknown"
    import uuid
    built = build_for(project_id, tag=body.tag.strip(), flooring_type=ft, labor_class=body.labor_class.strip(),
                      substrate=body.substrate.strip(), estimator=u.get("name", ""),
                      condition_id=body.condition_id.strip(), mint_key=lambda: "bld-" + uuid.uuid4().hex[:8])
    raised = raise_decisions(project_id, built["decisions"], u.get("name", ""), actor=actor_fields(u), base_rev=model_base_rev(request, body)) if body.raise_decisions else []
    out = {"source": "documents", "flooring_type": ft, "components": built["rows"],
           "alternates": built["alternates"], "tile_spec": built["tile_spec"], "needs": built["needs"],
           "missing": built["missing"], "decisions": raised, "summary": built["summary"]}
    if body.condition is not None:
        out["plan"] = D.rebuild_plan(body.condition, built)
    return out


class RebuildBody(ModelWriteBody):
    condition_id: str


@router.post("/api/projects/{project_id}/canvas/rebuild-from-documents")
def rebuild_from_documents(project_id: str, body: RebuildBody, request: Request,
                           _: None = Depends(require_auth)) -> dict:
    """Propose the documents' build-up onto an EXISTING condition as pencil. Nothing
    is overwritten: every change waits on the estimator's Accept. Rows the estimator typed or
    edited are never proposed for change; labor rows stay (the rate tables price them)."""
    import main as app_main
    from modules.estimator_guide import doc_conditions as D

    from modules.estimator_guide import pipeline
    with project_write_lock(project_id):
        pipeline.check_model_revision(project_id, model_base_rev(request, body))
        if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
            raise HTTPException(status_code=404, detail="project not found")
        u = current_user(request)
        with app_main._ANN_LOCK:
            ann = app_main._read_annotations(project_id)
            conds = ann.get("conditions") or []
            i = next((k for k, c in enumerate(conds) if c.get("id") == body.condition_id), None)
            if i is None:
                raise HTTPException(status_code=404, detail=f"no condition {body.condition_id!r}")
            cond = conds[i]
            import uuid
            built = build_for(project_id, tag=cond.get("finish_tag", ""), flooring_type=cond.get("flooring_type") or "unknown",
                              labor_class=cond.get("labor_class") or "", substrate=cond.get("substrate") or "",
                              estimator=u.get("name", ""), condition_id=cond.get("id", ""),
                              mint_key=lambda: "bld-" + uuid.uuid4().hex[:8])
            plan = D.rebuild_plan(cond, built)
            conds[i] = D.apply_plan_as_pencil(cond, plan, now=_now())
            if built["alternates"]:
                conds[i]["doc_alternates"] = built["alternates"]
            if built["tile_spec"]:
                conds[i]["tile_spec"] = built["tile_spec"]
            ann["conditions"] = conds
            rev = app_main._write_annotations(project_id, ann)
        raised = raise_decisions(project_id, built["decisions"], u.get("name", ""), actor=actor_fields(u), base_rev=model_base_rev(request, body))
        return {"ok": True, "condition_id": body.condition_id, "rev": rev,
                "proposed": {"added": len(plan["add"]), "patched": len(plan["patch"]), "removed": len(plan["remove"])},
                "decisions": raised, "summary": built["summary"]}
