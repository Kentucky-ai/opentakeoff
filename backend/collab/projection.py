"""The project documents as individually versioned entities and back (pure; no storage).

encode/decode_document turn a model or annotations document into entity rows and back; keys_for_lists gives list
rows their order keys. The teams relay (teams_sync) uses them in files mode. Reading the rows from the Postgres store of a
Team workspace (document, project_model, annotations, revision, project_record(s), decisions) is collab.team.entities,
in the private repository only; the functions of the same names here hand over to it."""
from __future__ import annotations

import copy

from collab.order import between

MODEL_LISTS = {
    "spec_lines": ("spec_line", "id"), "finish_schedule": ("schedule_row", "id"),
    "buildings": ("building", "id"), "rooms": ("room", "id"), "unit_types": ("unit_type", "id"),
    "scope_items": ("scope_item", "id"), "products": ("product", "id"),
    "assemblies": ("assembly", "id"), "standards": ("standard", "id"),
    "risks": ("risk", "id"), "flags": ("flag", "id"), "rfis": ("rfi", "id"),
    "questions": ("question", "id"), "compliance": ("compliance", "id"),
    "estimate_lines": ("estimate_line", "id"), "scratch": ("scratch", "id"),
    "addons": ("addon", "id"), "alternates": ("alternate", "id"),
}
MODEL_MAPS = {"labor_rate_overrides": ("labor_override", "rate"),
              "finish_price_overrides": ("finish_price_override", "price"), "issue_desk": ("issue", None)}
ANN_LISTS = {"sheets": ("sheet", "sheet_id"), "conditions": ("condition", "id"),
             "shapes": ("shape", "id"), "markups": ("markup", "id"), "approvals": ("approval", "id")}
ANN_MAPS = {"sheet_levels": ("sheet_level", "level"), "_agent_receipts": ("agent_receipt", None),
            "_agent_candidates": ("agent_candidate", None), "_agent_approvals": ("agent_action_approval", None)}




def _same(value):
    return value




def decode_document(rows: list[dict], name: str, *, share: bool = False) -> dict | None:
    """The document from its rows. ``share``: the result holds the rows' own values instead of copies (a caller that
    built the rows from a fresh read and writes the result out at once: teams_sync applying a teammate's edits)."""
    cp = _same if share else copy.deepcopy
    if name not in ("model", "annotations"):
        raise ValueError("unknown collaboration document")
    meta_kind = "model_meta" if name == "model" else "annotation_meta"
    setting_kind = "model_setting" if name == "model" else "annotation_setting"
    meta = next((row["data"] for row in rows if row["kind"] == meta_kind and row["id"] == "root" and not row["deleted"]), None)
    if meta is None:
        return None
    active = [row for row in rows if not row["deleted"]]
    result = {row["id"]: cp(row["data"].get("value")) for row in active
              if row["kind"] == setting_kind and row["id"] in meta["fields"]}
    audit = next((row for row in active if row["kind"] == "model_setting" and row["id"] == "audit"), None)
    if name == "model" and audit and audit["data"].get("has_decisions"):
        result["audit"]["decisions"] = [cp(row["data"]["record"]) for row in active if row["kind"] == "model_audit_decision"]
    for field, kind in meta.get("lists", {}).items():
        result[field] = [cp(row["data"]) for row in active if row["kind"] == kind]
    for field, info in meta.get("maps", {}).items():
        kind, value_field = info
        result[field] = {row["id"]: cp(row["data"] if value_field is None else row["data"].get(value_field))
                         for row in active if row["kind"] == kind}
    return result














def encode(name: str, data: dict, *, share: bool = False) -> dict[tuple[str, str], dict]:
    """Keep anonymous legacy lists intact; identifiable rows get their own entity. ``share``: the rows hold ``data``'s own
    values instead of copies (see decode_document)."""
    cp = _same if share else copy.deepcopy
    list_types, map_types = (MODEL_LISTS, MODEL_MAPS) if name == "model" else (ANN_LISTS, ANN_MAPS)
    meta_kind = "model_meta" if name == "model" else "annotation_meta"
    setting_kind = "model_setting" if name == "model" else "annotation_setting"
    result, meta = {}, {"fields": [], "lists": {}, "maps": {}}
    for field, value in data.items():
        if name == "model" and field == "audit" and isinstance(value, dict) and isinstance(value.get("decisions"), list):
            metadata = {key: cp(item) for key, item in value.items() if key != "decisions"}
            meta["fields"].append(field)
            result[(setting_kind, field)] = {"data": {"value": metadata, "has_decisions": True}, "order_key": None}
            for index, record in enumerate(value["decisions"]):
                result[("model_audit_decision", f"audit-{index}")] = {"data": {"record": cp(record)}, "order_key": f"a{index:012d}V"}
            continue
        if field in list_types and isinstance(value, list):
            kind, id_field = list_types[field]
            ids = [item.get(id_field) if isinstance(item, dict) else None for item in value]
            if all(isinstance(entity, str) and entity and len(entity) <= 256 for entity in ids) and len(set(ids)) == len(ids):
                meta["lists"][field] = kind
                for index, item in enumerate(value):
                    result[(kind, item[id_field])] = {"data": cp(item), "order_key": f"a{index:012d}V"}
                continue
        if field in map_types and isinstance(value, dict) and all(key and len(key) <= 256 for key in value):
            kind, value_field = map_types[field]
            if value_field is not None or all(isinstance(item, dict) for item in value.values()):
                meta["maps"][field] = [kind, value_field]   # as stored (JSON): a tuple never equals the stored list
                for key, item in value.items():
                    result[(kind, key)] = {"data": {value_field: cp(item)} if value_field else cp(item), "order_key": None}
                continue
        meta["fields"].append(field)
        result[(setting_kind, field)] = {"data": {"value": cp(value)}, "order_key": None}
    result[(meta_kind, "root")] = {"data": meta, "order_key": None}
    return result


UNORDERED_KINDS = {"sheet"}


def keys_for_lists(desired: dict, existing: dict, name: str) -> None:
    kinds = {kind for kind, _ in (MODEL_LISTS if name == "model" else ANN_LISTS).values()}
    for kind in kinds:
        items = sorted((key for key in desired if key[0] == kind), key=lambda key: desired[key]["order_key"])
        old_items = sorted((key for key in existing if key[0] == kind and not existing[key]["deleted"]),
                           key=lambda key: (existing[key]["order_key"] is None, existing[key]["order_key"] or "", key[1]))
        old_positions = {key: index for index, key in enumerate(old_items)}
        if kind in UNORDERED_KINDS:
            # Sheet records are keyed by sheet id; their list order is whatever each canvas happened to know first.
            # A save never moves one (every open canvas re-ordering them was a "move" per sheet per save).
            last = max((existing[key]["order_key"] for key in old_items if existing[key]["order_key"]), default=None)
            for key in items:
                if key in old_positions and existing[key]["order_key"]:
                    desired[key]["order_key"] = existing[key]["order_key"]
                else:
                    try:
                        last = desired[key]["order_key"] = between(last, None)
                    except ValueError:
                        last = desired[key]["order_key"]   # a legacy key: keep the encoded one
            continue
        preserved = [key for key in items if key in old_positions]
        if preserved != sorted(preserved, key=lambda key: old_positions[key]):
            continue  # encode supplied safe, evenly spaced keys for this reorder
        try:
            for index, key in enumerate(items):
                if key in old_positions and existing[key]["order_key"]:
                    desired[key]["order_key"] = existing[key]["order_key"]
                else:
                    left = desired[items[index - 1]]["order_key"] if index else None
                    next_old = next((following for following in items[index + 1:] if following in old_positions), None)
                    right = existing[next_old]["order_key"] if next_old else None
                    desired[key]["order_key"] = between(left, right)
        except ValueError:
            for index, key in enumerate(items):
                desired[key]["order_key"] = f"a{index:012d}V"


def _entities():
    from collab.team_gate import team
    return team("entities")


def document(project_id: str, name: str) -> dict | None:
    return _entities().document(project_id, name)


def project_model(project_id: str) -> dict | None:
    return document(project_id, "model")


def annotations(project_id: str) -> dict | None:
    return document(project_id, "annotations")


def revision(project_id: str, name: str = "model") -> dict | None:
    return _entities().revision(project_id, name)


def project_record(project_id: str) -> dict | None:
    return _entities().project_record(project_id)


def project_records() -> list[dict]:
    return _entities().project_records()


def decisions(project_id: str) -> list[dict]:
    return _entities().decisions(project_id)
