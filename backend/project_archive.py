"""Project archive (.otk) — the whole job as ONE portable file (ported from
OpenTakeoff's projectArchive.js, same format, so a job moves between this app
and OpenTakeoff in either direction).

    project.otk  =  zip {
      opentakeoff.project.json   — versioned manifest: the takeoff document
                                   (the canvas annotations: scales, conditions,
                                   shapes, markups), the plan list with each
                                   file's revision lineage, the project's own
                                   facts (name, GC, market, bid date)
      plans/<file>.pdf           — every stored plan/spec PDF, bytes verbatim
    }

What it is for: archiving a finished bid, handing a job to another tenant or
estimator, moving a job onto a self-hosted install, opening an OpenTakeoff
(Lite) job here. What it is NOT: a backup (the tenant's restic backups are) —
it carries the TAKEOFF and its plans, not the tenant's model runs, events,
AI logs, versions or keys. Nothing secret rides in it: no share tokens, no
owner, no AI settings.

Plans are stored uncompressed (PDF streams are already deflated); the
manifest compresses normally. Versioned by `schema`: a reader refuses an
unknown major shape loudly rather than half-loading it. Hostile-archive
budgets (total inflated bytes, entry count) are read from the central
directory before anything is inflated, and enforced again on the bytes
actually inflated (a header can lie): the manifest is read through a bounded
read, plans are streamed to disk one at a time, never held in memory.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import stat
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_NAME = "opentakeoff.project.json"
ARCHIVE_SCHEMA = "opentakeoff.project_archive.v1"
SCOPED_ARCHIVE_SCHEMA = "opentakeoff.project_archive.v2"
PLANS_DIR = "plans/"
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_TOTAL_ENTRIES = 10_000
MAX_MANIFEST_BYTES = 16 * 1024 * 1024
_CHUNK = 1024 * 1024
# the project facts that travel; everything else on the record is the tenant's
_FACTS = ("name", "gc", "market", "bid_due_date")
# per-plan fields that travel (revision lineage + page count)
_PLAN_FIELDS = ("kind", "rev", "revises", "superseded_by", "pages", "converted_from", "document_role")
_SAFE_NAME = re.compile(r"^[^/\\\x00]{1,200}\.pdf$", re.I)
_SAFE_REV = re.compile(r"^[A-Za-z0-9._-]{1,20}$")
_SAFE_KIND = re.compile(r"^[a-z_]{1,20}$")

# The takeoff document's content keys: what the canvas PUT (TakeoffCanvas
# buildPayload) writes. Anything else in an archive's takeoff is dropped, and
# actor / session / server-owned state never rides in either direction:
#   approvals, session, rejected_proposals, agent_correction_*  (who did what, when)
#   schema, project_id, rev, base_rev                           (the server stamps these)
TAKEOFF_KEYS = ("units", "sheets", "conditions", "shape_labels", "shapes", "markups", "palette",
                "sheet_group", "last_group", "sheet_tabs", "sheet_levels", "stitches", "rules",
                "removed_buildup", "scale_reads", "roll_seams", "roll_plans", "membrane_plans", "tile_plans")
_LIST_KEYS = ("sheets", "conditions", "shapes", "markups")
_SAFE_REV = re.compile(r"^[A-Za-z0-9._-]{1,20}$")
_SAFE_KIND = re.compile(r"^[a-z_]{1,20}$")

# The takeoff document's content keys — what the canvas PUT (TakeoffCanvas
# buildPayload) writes. Anything else in an archive's takeoff is dropped, and the
# actor / session / server-owned state never rides in either direction:
#   approvals, session, rejected_proposals, agent_correction_*  (who did what, when),
#   schema / project_id / rev / base_rev                        (the server stamps these)
TAKEOFF_KEYS = ("units", "sheets", "conditions", "shape_labels", "shapes", "markups", "palette",
                "sheet_group", "last_group", "sheet_tabs", "sheet_levels", "stitches", "rules",
                "removed_buildup", "scale_reads", "roll_seams", "roll_plans", "membrane_plans", "tile_plans")
_LIST_KEYS = ("sheets", "conditions", "shapes", "markups")


class ArchiveError(ValueError):
    """An archive this reader will not open — the message says why, in words."""


def _clean_takeoff(takeoff: dict) -> dict:
    """Whitelisted copy of a takeoff document with the actor-bearing bits of its
    parts removed: a shape's agent_correction record, a sheet's scale_origin actor
    (only whether the scale was confirmed survives)."""
    import copy
    doc = {k: copy.deepcopy(takeoff[k]) for k in TAKEOFF_KEYS if k in takeoff}
    for key in _LIST_KEYS:
        if key in doc and isinstance(doc[key], list):
            doc[key] = [x for x in doc[key] if isinstance(x, dict)]
    for s in doc.get("shapes") or []:
        if s.get("drywall_openings"):
            from measurement_metadata import WallOpening
            try:
                if not isinstance(s["drywall_openings"], list) or len(s["drywall_openings"]) > 100:
                    raise ValueError("unsupported opening list")
                for row in s["drywall_openings"]:
                    WallOpening.model_validate(row)
            except ValueError as error:
                raise ArchiveError("Couldn't open project: authored wall openings are invalid.") from error
        o = s.get("origin")
        if isinstance(o, dict) and "agent_correction" in o:
            s["origin"] = {k: v for k, v in o.items() if k != "agent_correction"}
    for s in doc.get("sheets") or []:
        axes = s.get("calibration_axes")
        if isinstance(axes, dict) and axes.get("schema_version") == "opentakeoff.calibration_axes.v1":
            from agent_runtime.calibration import axes_supported
            if not axes_supported(axes) or s.get("calibration_regions"):
                raise ArchiveError("Couldn't open project: axis calibration records are invalid or mixed with regions.")
        regions = s.get("calibration_regions")
        if isinstance(regions, list) and any(isinstance(row, dict) and row.get("schema_version") == "opentakeoff.calibration_region.v1" for row in regions):
            from agent_runtime.calibration import regions_supported
            if not regions_supported(regions):
                raise ArchiveError("Couldn't open project: regional calibration records are invalid.")
        so = s.get("scale_origin")
        if so is not None:
            if isinstance(so, dict) and so.get("confirmed") is False:
                s["scale_origin"] = {"confirmed": False}
            else:
                s.pop("scale_origin")
    for condition in doc.get("conditions") or []:
        if condition.get("drywall"):
            from measurement_metadata import DrywallSpec
            try:
                DrywallSpec.model_validate(condition["drywall"])
            except ValueError as error:
                raise ArchiveError("Couldn't open project: authored wall inputs are invalid.") from error
        parameter_metadata = condition.get("parameter_metadata") or {}
        if not isinstance(parameter_metadata, dict):
            raise ArchiveError("Couldn't open project: parameter metadata must be a mapping.")
        if parameter_metadata:
            from modules.estimator_guide.model import Measure
            try:
                Measure(params=condition.get("params") or {}, parameter_metadata=parameter_metadata)
            except ValueError as error:
                raise ArchiveError("Couldn't open project: parameter metadata is invalid or unsupported.") from error
        quantity_metadata = condition.get("quantity_metadata") or {}
        if not isinstance(quantity_metadata, dict):
            raise ArchiveError("Couldn't open project: quantity metadata must be a mapping.")
        try:
            from modules.estimator_guide.model import Measure, BuildupComponent
            if quantity_metadata:
                Measure(quantity_metadata=quantity_metadata)
            for row in condition.get("buildup") or []:
                if isinstance(row, dict) and (row.get("formula_dimension") is not None or row.get("formula_unit") is not None):
                    BuildupComponent.model_validate(row)
        except ValueError as error:
            raise ArchiveError("Couldn't open project: quantity or formula metadata is invalid or unsupported.") from error
        for metadata in parameter_metadata.values():
            if isinstance(metadata, dict):
                metadata.pop("attributed_to", None)
    return doc


def build_archive(record: dict, source_dir: Path, takeoff: dict, dest: Path,
                  producer: str = "opentakeoff-premium") -> dict:
    """Write the project's archive to the file `dest` and return its summary.
    Every source PDF whose file is on disk is packed (streamed, never read whole);
    anything else (an xlsx attachment, a file gone missing) is named in the
    manifest's `left_out`, never silently dropped."""
    plans, left_out = [], []
    clean = _clean_takeoff(takeoff or {})
    if isinstance((takeoff or {}).get("schema"), str):
        clean = {"schema": takeoff["schema"], **clean}     # the reader's version tag, not content
    with zipfile.ZipFile(dest, "w") as z:
        for entry in record.get("source_files") or []:
            name = entry.get("name") if isinstance(entry, dict) else entry
            name = Path(str(name or "")).name
            p = source_dir / name
            if not name.lower().endswith(".pdf"):
                left_out.append({"name": name, "reason": "not a PDF (kept on the project, not in the archive)"})
                continue
            if not p.is_file():
                left_out.append({"name": name, "reason": "file missing on the server"})
                continue
            if any(pl["name"] == name for pl in plans):
                continue
            z.write(p, PLANS_DIR + name, compress_type=zipfile.ZIP_STORED)
            meta = {k: entry[k] for k in _PLAN_FIELDS if isinstance(entry, dict) and entry.get(k) not in (None, "")}
            plans.append({"name": name, **meta})
        scope_facts = {}
        if record.get("work_packages") is not None:
            from project_scope import ProjectScope
            from pydantic import ValidationError
            try:
                context = ProjectScope(work_packages=record["work_packages"],
                    active_work_package_id=record.get("active_work_package_id", ""), base_version=0)
            except ValidationError as error:
                raise ArchiveError("Couldn't export project: work-package metadata needs review.") from error
            scope_facts = {"work_packages": [p.model_dump(mode="json") for p in context.work_packages],
                "active_work_package_id": context.active_work_package_id,
                "work_package_version": record.get("work_package_version", 0)}
        typed = bool(scope_facts) or any(s.get("calibration_regions") or s.get("calibration_axes") for s in clean.get("sheets", [])) or any(c.get("drywall") or c.get("parameter_metadata") or c.get("quantity_metadata") or c.get("phase") or
            any(row.get("formula_dimension") is not None or row.get("formula_unit") is not None for row in (c.get("buildup") or []) if isinstance(row, dict))
            for c in clean.get("conditions", []))
        manifest = {
            "schema": SCOPED_ARCHIVE_SCHEMA if typed else ARCHIVE_SCHEMA,
            "app": producer,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "project_name": record.get("name") or "",
            "project": {**{k: record.get(k) for k in _FACTS if record.get(k)}, **scope_facts},
            # OpenTakeoff's reader takes `plans` as file names; the lineage rides beside it
            "plans": [pl["name"] for pl in plans],
            "plan_files": plans,
            "takeoff": clean,
            **({"left_out": left_out} if left_out else {}),
        }
        z.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2), compress_type=zipfile.ZIP_DEFLATED)
    return {"plans": len(plans), "left_out": left_out, "shapes": len(clean.get("shapes") or [])}


def _clean_meta(pl: dict) -> dict:
    """A plan's lineage fields, each kept only if it has the right type and shape."""
    out: dict = {}
    k = pl.get("kind")
    if isinstance(k, str) and _SAFE_KIND.match(k):
        out["kind"] = k
    r = pl.get("rev")
    if (isinstance(r, int) and not isinstance(r, bool) and 0 <= r < 100_000) or (isinstance(r, str) and _SAFE_REV.match(r)):
        out["rev"] = r
    pg = pl.get("pages")
    if isinstance(pg, int) and not isinstance(pg, bool) and 0 < pg < 100_000:
        out["pages"] = pg
    for f in ("revises", "superseded_by", "converted_from"):
        v = pl.get(f)
        if isinstance(v, str) and _SAFE_NAME.match(v):
            out[f] = v
    return out


def _no_constant(text: str):
    raise ValueError(f"{text} is not a number")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} is not a finite number")
    return value


class Archive:
    """An opened .otk (a seekable file object): validated manifest up front, plans
    left in the zip to be streamed to disk by `extract`. Use as a context manager."""

    def __init__(self, fileobj):
        try:
            self._z = zipfile.ZipFile(fileobj)
        except zipfile.BadZipFile:
            raise ArchiveError("Couldn't open project: the file is not a project archive (.otk is a zip).")
        self._budget = MAX_TOTAL_BYTES
        try:
            self._load()
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError):
            self._z.close()
            raise ArchiveError("Couldn't open project: the archive is damaged or unreadable.")
        except Exception:
            self._z.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._z.close()

    def _load(self) -> None:
        z = self._z
        infos = z.infolist()
        if len(infos) > MAX_TOTAL_ENTRIES:
            raise ArchiveError(f"Couldn't open project: {len(infos)} entries is over the {MAX_TOTAL_ENTRIES} limit.")
        if sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            raise ArchiveError("Couldn't open project: it inflates past the 2 GB limit.")
        try:
            minfo = z.getinfo(MANIFEST_NAME)
        except KeyError:
            raise ArchiveError(f"Couldn't open project: no {MANIFEST_NAME} inside — this isn't a project archive.")
        too_big = ArchiveError(f"Couldn't open project: the manifest is over the {MAX_MANIFEST_BYTES // (1024 * 1024)} MB limit.")
        if minfo.file_size > MAX_MANIFEST_BYTES:
            raise too_big
        with z.open(minfo) as f:              # bounded: a header can lie about file_size
            raw = f.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            raise too_big
        try:
            # NaN / Infinity would be stored into the takeoff and fail every later read of it
            manifest = json.loads(raw, parse_constant=_no_constant, parse_float=_finite_float)
        except ValueError:
            raise ArchiveError("Couldn't open project: the archive's manifest isn't valid JSON.")
        if not isinstance(manifest, dict) or manifest.get("schema") not in (ARCHIVE_SCHEMA, SCOPED_ARCHIVE_SCHEMA):
            raise ArchiveError(f"Couldn't open project: archive version \"{(manifest or {}).get('schema', 'unknown') if isinstance(manifest, dict) else 'unknown'}\" — "
                               f"this server reads {ARCHIVE_SCHEMA}.")
        takeoff = manifest.get("takeoff")
        if not isinstance(takeoff, dict):
            raise ArchiveError("Couldn't open project: the archive carries no takeoff document.")
        for key in _LIST_KEYS:
            if key in takeoff and not isinstance(takeoff[key], list):
                raise ArchiveError(f"Couldn't open project: the takeoff's {key} is not a list.")
        meta_by_name = {}
        for pl in manifest.get("plan_files") or []:
            if isinstance(pl, dict) and isinstance(pl.get("name"), str):
                meta_by_name[pl["name"]] = _clean_meta(pl)
        self.plans: list[tuple[str, zipfile.ZipInfo, dict]] = []
        seen: set[str] = set()
        for info in infos:
            if not info.filename.startswith(PLANS_DIR) or info.is_dir():
                continue
            name = info.filename[len(PLANS_DIR):]
            if not _SAFE_NAME.match(name):
                continue                     # a nested path or a non-PDF: not a plan
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ArchiveError(f"Couldn't open project: plans/{name} is a symbolic link.")
            if name.casefold() in seen:
                raise ArchiveError(f"Couldn't open project: the archive carries two plans named {name}.")
            seen.add(name.casefold())
            self.plans.append((name, info, meta_by_name.get(name, {})))
        project = manifest.get("project") if isinstance(manifest.get("project"), dict) else {}
        self.project_name = str(manifest.get("project_name") or project.get("name") or "").strip()
        self.project = {k: str(project[k]) for k in _FACTS if isinstance(project.get(k), str)}
        if "work_packages" in project:
            from project_scope import ProjectScope
            from pydantic import ValidationError
            try:
                context = ProjectScope(work_packages=project["work_packages"],
                    active_work_package_id=project.get("active_work_package_id", ""),
                    base_version=project.get("work_package_version", 0))
            except ValidationError as error:
                raise ArchiveError("Couldn't open project: work-package metadata is invalid or unsupported.") from error
            self.project.update(work_packages=[p.model_dump(mode="json") for p in context.work_packages],
                active_work_package_id=context.active_work_package_id, work_package_version=context.base_version)
        self.takeoff = takeoff
        self.manifest = manifest   # the whole manifest, for a reader that keeps what the canvas has no key for (oss_import)
        self.app = str(manifest.get("app") or "")[:80]

    def extract(self, info: zipfile.ZipInfo, dest: Path, *, before_write=None) -> int:
        """Stream one plan to `dest`; returns its size. Must start with %PDF; the total
        inflated across the archive is held to the budget even if a header lied."""
        n = 0
        try:
            with self._z.open(info) as src, open(dest, "wb") as out:
                head = src.read(5)
                if not head.startswith(b"%PDF"):
                    raise ArchiveError(f"Couldn't open project: plans/{info.filename[len(PLANS_DIR):]} is not a PDF.")
                chunk = head
                while chunk:
                    n += len(chunk)
                    self._budget -= len(chunk)
                    if self._budget < 0:
                        raise ArchiveError("Couldn't open project: it inflates past the 2 GB limit.")
                    if before_write is not None:
                        before_write(n)
                    out.write(chunk)
                    chunk = src.read(_CHUNK)
        except (zipfile.BadZipFile, zlib.error, EOFError):
            raise ArchiveError("Couldn't open project: the archive is damaged (a plan failed its checksum).")
        return n


def plan_entry(name: str, size: int, sha256: str, meta: dict) -> dict:
    """A source_files entry for an imported plan, lineage kept."""
    entry = {"name": name, "bytes": size, "sha256": sha256,
             "kind": meta.get("kind") or ("spec" if "spec" in name.lower() else "plan")}
    for k in ("rev", "revises", "superseded_by", "pages", "converted_from"):
        if meta.get(k) not in (None, ""):
            entry[k] = meta[k]
    from specifications.roles import ROLES
    if meta.get('document_role') in ROLES:
        entry.update(document_role=meta['document_role'],document_role_origin='archive')
    return entry


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def takeoff_for_import(takeoff: dict, plan_names: set) -> tuple[dict, list[str]]:
    """The archive's takeoff as this app's annotations document, and notes on
    what could not come along. Only the canvas's own content keys survive; shapes
    and markups on a sheet whose plan is not in the archive are dropped and
    counted — a shape pointing at no sheet is an orphan the canvas cannot draw."""
    notes: list[str] = []
    doc = _clean_takeoff(takeoff)
    doc.setdefault("sheets", []); doc.setdefault("conditions", []); doc.setdefault("shapes", [])

    def on_plan(sheet_id) -> bool:
        return str(sheet_id or "").split("#")[0] in plan_names

    for key in ("shapes", "markups"):
        if key not in doc:
            continue
        kept = [x for x in doc[key] if not x.get("sheet_id") or on_plan(x["sheet_id"])]
        if len(kept) != len(doc[key]):
            notes.append(f"{len(doc[key]) - len(kept)} {key} on sheets not in the archive were left out")
        doc[key] = kept
    return doc, notes
