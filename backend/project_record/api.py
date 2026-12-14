"""record.get / search / review / correct / coverage (docs/plans/2026-10-27-project-record.md, "API")."""
from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

from . import storage
from .schema import KINDS, canonical, norm_entity_id

MAX_FACT_TEXT = 240


def _dir(project_id: str, project_dir: Path | None = None) -> Path:
    if project_dir is not None:
        return Path(project_dir)
    import store
    if not store.is_safe_id(project_id):
        raise ValueError("invalid project id")
    return store.PROJECTS_DIR / project_id


def _brief(facts: dict, limit: int = 14) -> dict:
    out = {}
    for k, v in list(facts.items())[:limit]:
        if k in ("cell_bbox", "row_ids", "shape_ids"):
            continue
        if isinstance(v, str) and len(v) > MAX_FACT_TEXT:
            v = v[:MAX_FACT_TEXT] + "…"
        elif isinstance(v, list) and len(v) > 8:
            v = v[:8] + [f"… {len(v) - 8} more"]
        out[k] = v
    return out


def _find(record: dict, entity_id: str) -> dict | None:
    entities = record.get("entities") or {}
    for candidate in (entity_id, norm_entity_id(entity_id)):
        if candidate in entities:
            return entities[candidate]
    kind, _, rest = str(entity_id).partition(":")
    if kind in ("code", "room", "opening") and rest:
        homonyms = [e for k, e in entities.items() if k.startswith(f"{kind}:{canonical(rest)}@")]
        if len(homonyms) == 1:
            return homonyms[0]
    return None


def get(project_id: str, entity_id: str, *, project_dir: Path | None = None, link_limit: int = 200) -> dict:
    """The entity, its links resolved one hop (targets' labels and facts), its conflicts and unresolved items, and its
    sources. A missing entity says what the record holds instead (never an empty answer)."""
    record = storage.ensure_or_empty(_dir(project_id, project_dir))
    e = _find(record, entity_id)
    if e is None:
        hits = search(project_id, str(entity_id).partition(":")[2] or str(entity_id), project_dir=project_dir, limit=8)
        return {"found": False, "entity_id": entity_id, "record_state": record.get("state"),
                "suggestions": hits["results"],
                "next": "No entity has this id. Pick one of the suggestions, or search the record."}
    entities, links = record["entities"], record["links"]
    resolved = []
    for lid in e["links"][:link_limit]:
        lk = links.get(lid)
        if not lk:
            continue
        other_id = lk["to"] if lk["from"] == e["id"] else lk["from"]
        other = entities.get(other_id) or {}
        resolved.append({**lk, "direction": "out" if lk["from"] == e["id"] else "in",
                         "other": {"id": other_id, "kind": other.get("kind"), "label": other.get("label"),
                                   "status": other.get("status"), "facts": _brief(other.get("facts") or {})}})
    resolved.sort(key=lambda r: (r["rel"], -r["confidence"], r["other"]["label"] or ""))
    return {"found": True, "entity": e, "links": resolved, "links_total": len(e["links"]),
            "conflicts": [c for c in record["conflicts"] if c["about"] == e["id"]],
            "unresolved": [u for u in record["unresolved"] if u["entity_id"] == e["id"]],
            "resolved": [u for u in record.get("resolved") or [] if u["entity_id"] == e["id"]],
            "sources": e["sources"], "record_state": record.get("state")}


def search(project_id: str, text: str, kinds=None, limit: int = 20, *, project_dir: Path | None = None) -> dict:
    """Entities whose key, label or aliases match `text` (exact key first, then prefix, then contained words)."""
    record = storage.ensure_or_empty(_dir(project_id, project_dir))
    kinds = [k for k in (kinds or []) if k in KINDS] or None
    q = canonical(text)
    words = [w for w in re.findall(r"[A-Z0-9]+", str(text or "").upper()) if w]
    scored = []
    for e in record["entities"].values():
        if kinds and e["kind"] not in kinds:
            continue
        key = canonical(e["key"].split("@")[0].rsplit(":", 1)[-1])
        aliases = [canonical(a) for a in (e["facts"].get("aliases") or [])]
        label = str(e.get("label") or "").upper()
        if q and (key == q or q in aliases):
            score = 0
        elif q and (key.startswith(q) or any(a.startswith(q) for a in aliases)):
            score = 1
        elif q and q in canonical(label):
            score = 2
        elif words and all(w in label for w in words):
            score = 3
        else:
            continue
        scored.append((score, e["kind"] != "code", len(label), e))
    scored.sort(key=lambda s: s[:3])
    return {"query": text, "results": [{"id": e["id"], "kind": e["kind"], "label": e["label"], "status": e["status"]}
                                       for *_, e in scored[:max(1, min(int(limit), 200))]], "total": len(scored)}


_PRIORITY = {"near_key": 0, "code_without_row": 1, "room_without_finish": 2, "opening_without_hardware_set": 3,
             "callout_target_missing": 4, "index_sheet_missing": 5, "stack_unplaced": 4, "hatch_unresolved": 4, "legend_code_unmatched": 5, "quantity_without_condition": 6,
             "condition_without_quantity": 7, "hardware_set_without_spec": 8, "sheet_without_scale": 9,
             "row_without_use": 10, "spec_citation_unresolved": 8, "mark_mismatch": 5, "spec_link_ambiguous": 9, "spec_code_unused": 9}


def review(project_id: str, status: str = "open", *, project_dir: Path | None = None, limit: int = 500) -> dict:
    """Open conflicts and unresolved items (status='open'), or the resolved ones (status='resolved')."""
    record = storage.ensure_or_empty(_dir(project_id, project_dir))
    entities = record["entities"]
    label = lambda eid: (entities.get(eid) or {}).get("label")   # noqa: E731
    if status == "resolved":
        conflicts = [c for c in record["conflicts"] if c["status"] == "resolved"]
        unresolved = list(record.get("resolved") or [])
    else:
        conflicts = [c for c in record["conflicts"] if c["status"] == "open"]
        unresolved = sorted(record["unresolved"], key=lambda u: (_PRIORITY.get(u["kind"], 99), str(label(u["entity_id"]))))
    from collections import Counter
    return {"status": status, "conflicts": [{**c, "label": label(c["about"])} for c in conflicts[:limit]],
            "unresolved": [{**u, "label": label(u["entity_id"])} for u in unresolved[:limit]],
            "counts": {"conflicts": len(conflicts), "unresolved": len(unresolved),
                       "by_kind": dict(Counter(u["kind"] for u in unresolved)),
                       "conflicts_by_field": dict(Counter(c["field"] for c in conflicts))},
            "truncated": len(conflicts) > limit or len(unresolved) > limit, "record_state": record.get("state")}


def correct(project_id: str, entity_id: str, field: str, value, user: str, *, project_dir: Path | None = None,
            resolves: str = "") -> dict:
    """A person's correction: stored in projects/<id>/record_corrections.json, applied now and replayed on every
    rebuild. `value` naming an entity id writes a `person` link (defined_by, finish, hardware, specified_in,
    references, code, condition …); any other value sets the fact. The matching conflict or unresolved item is
    resolved with {value, by, at}."""
    project_dir = _dir(project_id, project_dir)
    record = storage.ensure_or_empty(project_dir)
    e = _find(record, entity_id)
    if e is None:
        raise KeyError(f"no record entity {entity_id}")
    field = str(field or "").strip()
    if not field or len(field) > 60 or not re.fullmatch(r"[a-z_][a-z0-9_.]*", field):
        raise ValueError("field must be a short lower-case name")
    if isinstance(value, str) and ":" in value and value not in record["entities"]:
        target = _find(record, value)
        value = target["id"] if target else value
    row = {"id": "cor_" + uuid.uuid4().hex[:12], "entity_id": e["id"], "field": field, "value": value,
           "user": str(user or "")[:80], "at": time.time(), **({"resolves": resolves} if resolves else {})}
    with storage._lock(project_dir):
        rows = storage.corrections(project_dir)
        rows.append(row)
        storage.save_corrections(project_dir, rows)
    record = storage.build(project_dir, parts=(), trigger="correction")
    return {"correction": row, **get(project_id, e["id"], project_dir=project_dir)}


def coverage(project_id: str, *, project_dir: Path | None = None) -> dict:
    """What was built: counts per kind, per-sheet completeness and the state of every source (a source that failed
    to read is named; none is left out)."""
    record = storage.ensure_or_empty(_dir(project_id, project_dir))
    entities = record["entities"]
    parts = record.get("parts") or {}
    sources = {}
    for name in storage.PARTS:
        sources.update((parts.get(name) or {}).get("status") or {})
    failed = {k: v for k, v in sources.items() if not str(v).startswith(("read", "none"))}
    failed.update({f"part:{k}": v for k, v in (record.get("failures") or {}).items()})
    issues = {}
    for issue in (parts.get("plans") or {}).get("sheet_issues") or []:
        issues.setdefault(issue.get("sheet"), []).append(issue.get("reason") or issue.get("engine"))
    per_sheet = []
    counts_by_sheet = {}
    for ent in entities.values():
        if ent["kind"] in ("schedule", "room", "code", "opening", "note", "legend"):
            for s in ent["sheet_ids"][:40]:
                counts_by_sheet.setdefault(s, {}).setdefault(ent["kind"], 0)
                counts_by_sheet[s][ent["kind"]] += 1
    for ent in entities.values():
        if ent["kind"] != "sheet":
            continue
        f = ent["facts"]
        missing = [name for name, ok in (("number", f.get("number")), ("title", f.get("title") or f.get("view_titles")),
                                          ("discipline", f.get("discipline")),
                                          ("scale", f.get("scale") or f.get("canvas_scale") or f.get("sheet_type_digit") not in ("1",)),
                                          ("text", f.get("has_text") is not False)) if not ok]
        per_sheet.append({"sheet_id": ent["key"], "number": f.get("number"), "title": f.get("title"),
                          "discipline": f.get("discipline"), "sheet_type": f.get("sheet_type"), "levels": f.get("levels"),
                          "scale": (f.get("scale") or {}).get("label") if f.get("scale") else None,
                          "counts": counts_by_sheet.get(ent["key"], {}), "missing": missing,
                          "reading_issues": issues.get(ent["key"], []), "complete": not missing and not issues.get(ent["key"])})
        r = f.get("resolved") if isinstance(f.get("resolved"), dict) else {}
        if r.get("basis") not in (None, "printed", "none"):
            # the number read missing, the sheet's identity from the drawing index (stated with its basis)
            per_sheet[-1]["resolved"] = {k: r.get(k) for k in ("number", "title", "discipline", "basis", "confidence")}
    per_sheet.sort(key=lambda r: (r["number"] or "~", r["sheet_id"]))
    from collections import Counter
    return {"state": record.get("state"), "built_at": record.get("built_at"), "key": record.get("key"),
            "counts": dict(Counter(e["kind"] for e in entities.values())), "links": len(record["links"]),
            "conflicts": len([c for c in record["conflicts"] if c["status"] == "open"]),
            "unresolved": len(record["unresolved"]), "sources": sources, "failed_sources": failed,
            "per_sheet": per_sheet, "report": record.get("report"),
            "meaning": "Built from indexed observations and printed references. A missing link is not proof of absence."}


# ── one resolved identity per sheet, for every label the model and the UI show ──

_IDENTITIES: dict[str, tuple[dict, dict]] = {}


def sheet_identities(project_id: str, *, project_dir: Path | None = None, named: bool = True) -> dict:
    """{sheet key: resolved identity} (inventory.identity: number, title, discipline, sheet_type, levels, basis,
    confidence, note, label, read) of every sheet in the record as last built. Never builds: a label must not wait on
    a rebuild. The record's file stamp keys the read (storage.load), so a rebuilt record's labels replace the old ones
    at once. {} without a record. A record built before identities were stored computes them from its facts.
    ``named=False`` leaves out the names people gave (sheet_names), for the plan index rows, which lay them over once."""
    from .inventory import identity
    d = _dir(project_id, project_dir)
    record = storage.load(d)
    if not record:
        return {}
    hit = _IDENTITIES.get(str(d))
    if hit and hit[0] is record:
        return _named(project_id, hit[1]) if named else hit[1]
    out = {}
    for e in (record.get("entities") or {}).values():
        if e.get("kind") != "sheet":
            continue
        f = e.get("facts") or {}
        ident = f.get("resolved") if isinstance(f.get("resolved"), dict) else identity(f, None, _page_no(e["key"]))
        if not ident.get("title") and ident.get("title_note"):
            # the Plan Indexer read no title (a repeated title-block string or a generic label): the sheet is named by
            # its number alone, never by the text it dropped
            ident = {**ident, "title": "", "label": ident.get("number") or ""}
        out[e["key"]] = {**ident, **({"superseded_by": f["superseded_by"]} if f.get("superseded_by") else {})}
    if len(_IDENTITIES) > 32:
        _IDENTITIES.pop(next(iter(_IDENTITIES)))
    _IDENTITIES[str(d)] = (record, out)
    return _named(project_id, out) if named else out


def _named(project_id: str, ids: dict) -> dict:
    """The names people gave sheets (sheet_names.py) over the read identities: the Assistant, proposals and exports say
    what the canvas and the gallery say."""
    try:
        import sheet_names
        return sheet_names.apply_to_identities(project_id, ids)
    except Exception:   # noqa: BLE001 - the read identities stand
        return ids


def _page_no(key: str) -> int:
    _, _, page = str(key).partition("#")
    return int(page) if page.isdigit() else 1


def _key_of(ids: dict, sheet) -> str:
    sheet = str(sheet or "").strip()
    for k in (sheet, sheet.removesuffix("#1"), sheet + "#1" if sheet and "#" not in sheet else ""):
        if k and k in ids:
            return k
    return ""


def sheet_identity(project_id: str, sheet: str, *, project_dir: Path | None = None) -> dict | None:
    ids = sheet_identities(project_id, project_dir=project_dir)
    key = _key_of(ids, sheet)
    return ids[key] if key else None


def sheet_label(project_id: str, sheet: str, *, note: bool = True, project_dir: Path | None = None) -> str:
    """"C2.0 — SITE IMPROVEMENT PLAN (number from the drawing index)" for a page id; "" when the record does not hold
    the sheet (the caller keeps its own label)."""
    from .inventory import display_label
    return display_label(sheet_identity(project_id, sheet, project_dir=project_dir), note=note)


def sheet_ref(project_id: str, text: str, *, project_dir: Path | None = None) -> str:
    """The page id a sheet is named by: a page id as stored (with or without "#1"), or a sheet number, resolved or as
    read ("C2.0" is the page the drawing index places it on). "" when no single current sheet has it."""
    ids = sheet_identities(project_id, project_dir=project_dir)
    key = _key_of(ids, text)
    if key:
        return key
    from .inventory import sheet_key
    want = sheet_key(text)
    if not want or len(str(text)) > 24:
        return ""
    current = [k for k, v in ids.items() if not v.get("superseded_by")]
    for number_of in (lambda v: v.get("number"), lambda v: (v.get("read") or {}).get("number")):
        hits = [k for k in current if sheet_key(number_of(ids[k])) == want]
        if hits:
            return hits[0] if len(hits) == 1 else ""
    return ""


_NUMBER_FIELDS = ("sheet_no", "sheet_number")


def relabel(project_id: str, payload, *, project_dir: Path | None = None, limit: int = 4000):
    """A result with every sheet named by its resolved identity. In each object carrying the `sheet_id` of a sheet the
    record resolved differently from the reader (a page whose number came from the drawing index, a title the reader
    misread): a sheet number field holding the read value (or nothing) takes the resolved number, a `title` that is
    the read title takes the resolved one, and `sheet_label` gives the label with its basis. Sheets read as printed are
    left as they are. Changes the payload in place and returns it."""
    ids = sheet_identities(project_id, project_dir=project_dir)
    changed = {k: v for k, v in ids.items() if v.get("read") or v.get("basis") not in ("printed", "none")}
    if not changed:
        return payload
    from .inventory import display_label
    count = [0]

    def fix(node: dict):
        key = _key_of(changed, node.get("sheet_id")) if isinstance(node.get("sheet_id"), str) else ""
        if not key:
            return
        ident = changed[key]
        read = ident.get("read") or {"number": ident.get("number"), "title": ident.get("title")}
        numbered = False
        for field in _NUMBER_FIELDS:
            if field in node and ident["number"] and str(node[field] or "") in ("", str(read.get("number") or "")):
                node[field] = ident["number"]
                numbered = True
        title = node.get("title")
        if isinstance(title, str) and ident["title"] and title != ident["title"] and \
                (title and title == read.get("title") or not title and numbered):
            node["title"] = ident["title"]
        node["sheet_label"] = display_label(ident)

    def walk(node, depth=0):
        if depth > 8 or count[0] > limit:
            return
        if isinstance(node, dict):
            count[0] += 1
            fix(node)
            values = node.values()
        elif isinstance(node, list):
            values = node
        else:
            return
        for v in values:
            if isinstance(v, (dict, list)):
                walk(v, depth + 1)
    walk(payload)
    return payload
