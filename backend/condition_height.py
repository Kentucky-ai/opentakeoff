"""A condition's height from the documents, or a labelled assumption (agent tool set_condition_height)."""
import math

from pydantic import BaseModel, Field


class ConditionHeightBody(BaseModel):
    condition_id: str = Field(max_length=200)
    height_ft: float = Field(gt=0, le=60)
    source: str = Field(default="", max_length=200)
    assumed: bool = False
    param: str = Field(default="height_ft", pattern=r"^(height_ft|mount_height_ft|bottom_ft)$")


def condition_height_ft(cond) -> float | None:
    """A condition's height in feet, or None: the ONE rule every reader uses (frontend lib/conditionHeight.js
    conditionHeightFt). height_ft is the field and params.height_ft its mirror; a record saved while the two disagreed
    reads params.height_ft on another trade's condition (what its H box and parameter list showed) and height_ft on any
    other (what its H box showed)."""
    if not isinstance(cond, dict):
        return None
    params = cond.get("params") if isinstance(cond.get("params"), dict) else {}

    def given(v):
        if v is None or v == "" or isinstance(v, bool):
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if math.isfinite(f) else None

    own, param = given(cond.get("height_ft")), given(params.get("height_ft"))
    if cond.get("trade") and param is not None:
        return param
    return own if own is not None else param


def condition_height_entry(cond: dict, body: "ConditionHeightBody", by: str = "") -> dict:
    """The condition's height (wall / tile height_ft, a device / fixture mount_height_ft, or a fur-down / soffit's
    bottom_ft: the elevation its underside finishes at) with where it came from. A
    documented height is source/resolved (quantities use it); an assumption stays inferred/candidate, labelled, so it
    never passes as the documents' figure (owner 2026-12-03: heights from the documents, never blank)."""
    params = dict(cond.get("params") or {})
    prior = (cond.get("parameter_metadata") or {}).get(body.param) or {}
    if body.assumed and prior.get("origin") in ("source", "user") and params.get(body.param):
        # a height read from the documents (or typed by the person) is never replaced by an assumption (live 2026-12-04:
        # a second wall run overwrote 10'-0" from A8.0 with an assumed 12'-0")
        return {"condition_id": cond.get("id"), "finish_tag": cond.get("finish_tag"), body.param: params[body.param],
                "source": ((prior.get("source_refs") or [{}])[0].get("ref") or ""), "assumed": False,
                "kept": "a documented height is already set; the assumption was not applied"}
    params[body.param] = round(float(body.height_ft), 4)
    meta = dict(cond.get("parameter_metadata") or {})
    src = (body.source or "").strip() or ("assumed, not in the documents" if body.assumed else "")
    if not src:
        raise ValueError("a height from the documents needs its source (sheet and note); otherwise pass assumed: true")
    meta[body.param] = {"dimension": "length", "unit": "ft",
                        "origin": "inferred" if body.assumed else "source",
                        "state": "candidate" if body.assumed else "resolved",
                        "attributed_to": (("assumption by " if body.assumed else "read by ") + (by or "assistant"))[:120],
                        "source_refs": [{"ref": ("ASSUMED: " if body.assumed else "") + src[:180]}]}
    cond["params"], cond["parameter_metadata"] = params, meta
    if body.param == "height_ft":
        cond["height_ft"] = params["height_ft"]
    return {"condition_id": cond.get("id"), "finish_tag": cond.get("finish_tag"), body.param: params[body.param],
            "source": meta[body.param]["source_refs"][0]["ref"], "assumed": body.assumed}
