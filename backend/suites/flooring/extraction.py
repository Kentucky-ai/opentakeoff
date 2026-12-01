"""Bind the existing Flooring extractor to a package and immutable source bytes.

Indexing never enters this adapter. Unsupported suites retain general measurement;
metadata is lineage, not approval authority or a semantic verification grade.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
from pathlib import Path

from fastapi import HTTPException

from agent_runtime.receipts import digest
from project_scope import active_package, projection
import store
import suites
from suites.registry import DEFINITIONS

CURRENT = ContextVar("suite_extraction_binding", default=None)
SCHEMA = "opentakeoff.suite_extraction.v1"


def capture(project_id):
    record = store.get_project(project_id)
    if record is None:
        raise HTTPException(404, "project not found")
    if "work_packages" not in record:
        return None  # Preserve the historical extractor and its stable IDs.
    package = active_package(record)
    definition = DEFINITIONS.get((package or {}).get("suite_id"))
    if not definition or definition.extraction_adapter != "flooring.legacy.v1":
        raise HTTPException(409, "This package has no released extraction adapter. Use shared documents and general measurement.")
    suites.require_available(definition.id, project_id)
    if package["phase"] != "installation" or package["scope_ownership"] != "contractor" or package["inclusion"] or package["exclusion"]:
        raise HTTPException(409, "This legacy extraction adapter cannot apply the package's phase or responsibility filters. Use estimator-authored scope for those policies.")
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(project_id)
    if model and any(not row.work_package_id and row.trade in ("", "flooring") for row in model.scope_items):
        raise HTTPException(409, "Legacy Flooring scope needs explicit package adoption before extraction. Existing measurements and exports remain available; link the saved conditions to the package first.")
    from agent_runtime.candidates import _identity, _source_hash
    import background_jobs
    root = (store.PROJECTS_DIR / project_id / "source").resolve()
    sources = []
    for meta in record.get("source_files", []):
        if meta.get("kind") == "attachment" or not str(meta.get("name", "")).lower().endswith(".pdf"):
            continue
        path = (root / meta["name"]).resolve()
        if path.parent != root:
            raise HTTPException(409, "Invalid extraction source path")
        try:
            sha = _source_hash(str(path), _identity(path))
        except OSError as error:
            raise HTTPException(409, "Extraction source is unavailable; upload or restore it before reading.") from error
        if sha != meta.get("sha256"):
            raise HTTPException(409, "Source bytes changed without a matching revision. Start a new read after restoring or uploading the source.")
        sources.append({"file": meta["name"], "sha256": sha})
    if not sources:
        raise HTTPException(400, "Upload a supported PDF before extraction")
    bound = {"schema": SCHEMA, "project_id": project_id, "package": copy.deepcopy(package),
             "package_version": projection(record)["version"], "adapter": definition.extraction_adapter,
             "suite_version": definition.version, "source_stamp": background_jobs.source_stamp(project_id),
             "sources": sources}
    bound["idempotency_key"] = digest(bound)
    return bound


def require_binding(project_id):
    if CURRENT.get() is None and "work_packages" in (store.get_project(project_id) or {}):
        raise HTTPException(409, "Scope derivation for this package requires its bound extraction adapter. Shared source documents and general measurement remain available.")


def validate(project_id, binding=None):
    binding = CURRENT.get() if binding is None else binding
    if binding is not None and capture(project_id) != binding:
        raise HTTPException(409, "Source, work package or adapter changed during extraction. Review the current documents and request a new read.")


@contextmanager
def bound(project_id, binding):
    # Explicit packages require a captured binding, including after a restart.
    if binding is None and "work_packages" in (store.get_project(project_id) or {}):
        raise HTTPException(409, "This job predates package binding. Start a new read for the selected package.")
    token = CURRENT.set(binding)
    try:
        validate(project_id)
        yield
    finally:
        CURRENT.reset(token)


def validate_pdf(project_id, meta, raw_bytes):
    binding = CURRENT.get()
    if binding is None:
        return
    import hashlib
    validate(project_id)
    expected = next((row["sha256"] for row in binding["sources"] if row["file"] == meta.get("name")), None)
    if expected is None or hashlib.sha256(raw_bytes).hexdigest() != expected:
        raise HTTPException(409, "PDF bytes do not match this approved extraction source revision")


def raw_path(project_id):
    binding = CURRENT.get()
    package = binding["package"] if binding else active_package(store.get_project(project_id) or {})
    if "work_packages" in (store.get_project(project_id) or {}) and package:
        return store.PROJECTS_DIR / project_id / "suite_scope" / package["id"] / "raw.json"
    return store.PROJECTS_DIR / project_id / "raw.json"


def isolate_scope(project_id, model):
    """Keep existing scope owned by other packages intact, including same tags.

    Parsed IDs are stable within their package. Existing legacy IDs are never
    reassigned just because a newly explicit package happens to use the same tag.
    """
    binding = CURRENT.get()
    if binding is None:
        return preserve_other_packages(project_id, model)
    validate(project_id)
    package = binding["package"]
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.extract_merge import norm_tag
    current = pipeline.load_model(project_id)
    mine = [row for row in current.scope_items if row.work_package_id == package["id"] and row.trade in ("", package["trade"])] if current else []
    mapping = {}
    for item in model.scope_items:
        before = item.id
        candidate_id = "SI-pkg-" + digest({"package": package["id"], "scope": before})[:24]
        hits = [row for row in mine if row.id == candidate_id]
        if not hits and norm_tag(item.finish_tag):
            hits = [row for row in mine if norm_tag(row.finish_tag) == norm_tag(item.finish_tag)]
        if len(hits) > 1:
            raise HTTPException(409, "Parsed scope has ambiguous accepted identities within this package; review its explicit links before reading again")
        item.id = hits[0].id if hits else candidate_id
        if hits and hits[0].measure.source in ("takeoff", "manual", "override"):
            item.measure = hits[0].measure.model_copy(deep=True)
            item.buildup = copy.deepcopy(hits[0].buildup)
        mapping[before] = item.id
        # Blank trade remains the legacy Flooring estimator contract. The package
        # and neutral scope view explicitly identify Flooring without selecting
        # the generic recipe branch. A deliberately generic accepted item keeps
        # its existing trade value when its identity is reused.
        if hits:
            item.trade = hits[0].trade
        item.work_package_id, item.phase = package["id"], package["phase"]
        from measurement_metadata import MethodRef
        item.method = MethodRef(id="flooring.extraction", version="1", adapter_version=binding["suite_version"])
    for rows in (model.rfis, model.risks, model.flags, model.compliance, model.questions):
        for row in rows:
            relates = getattr(row, "relates_to", None)
            if isinstance(relates, dict) and "scope_items" in relates:
                relates["scope_items"] = [mapping.get(key, key) for key in relates["scope_items"]]
    return preserve_other_packages(project_id, model)


def preserve_other_packages(project_id, model):
    binding = CURRENT.get()
    validate(project_id)
    from modules.estimator_guide import pipeline
    current = pipeline.load_model(project_id)
    if current is None:
        return model
    package_id = binding["package"]["id"] if binding else ""
    foreign = lambda row: (row.work_package_id != package_id or row.trade not in ("", binding["package"]["trade"])) if binding else bool(row.work_package_id or row.trade not in ("", "flooring"))
    other = [row.model_copy(deep=True) for row in current.scope_items if foreign(row)]
    mine = [row for row in model.scope_items if not foreign(row)]
    incoming_ids = {row.id for row in mine}
    mine += [row.model_copy(deep=True) for row in current.scope_items if not foreign(row) and row.id not in incoming_ids
             and row.measure.source in ("takeoff", "manual", "override")]
    if {row.id for row in other} & {row.id for row in mine}:
        raise HTTPException(409, "Scope identity conflicts across packages; no extraction was published")
    model.scope_items = other + mine
    foreign_ids = {row.id for row in other}
    for field in ("rfis", "risks", "flags", "compliance", "questions"):
        fresh = getattr(model, field)
        old = [row.model_copy(deep=True) for row in getattr(current, field)
               if foreign_ids & set((getattr(row, "relates_to", None) or {}).get("scope_items", []))]
        old_ids = {row.id for row in old}
        incoming = {row.id: row for row in fresh}
        for row in old:
            duplicate = incoming.get(row.id)
            refs = (getattr(duplicate, "relates_to", None) or {}).get("scope_items", []) if duplicate else []
            if duplicate and duplicate.model_dump() != row.model_dump() and not foreign_ids.intersection(refs):
                raise HTTPException(409, "A derived issue conflicts with another package's accepted issue identity; no extraction was published")
        setattr(model, field, [row for row in fresh if row.id not in old_ids] + old)
    return model
