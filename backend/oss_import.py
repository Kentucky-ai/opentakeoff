"""Import every project format an OpenTakeoff (open-source) user has today into Premium.

One service, five readers, one mapping, one writer:

    .otkx           browser backup (opentakeoff.browser_export.v1): every IndexedDB store of the
                    open-source web app, batched as idb/<store>/NNNNNN.json [{k, v}] with values
                    in the $otkx tagged encoding, binary bytes under bin/<store>/<n>.bin, plus
                    local_storage.json and profile.otprofile. One Premium project per annotations
                    record (meta "annotations" — the browser's own project — and every
                    "annotations:<driveFolderId>").
    .otk            project archive v1/v2 (opentakeoff.project_archive.v1/v2), read through
                    project_archive.Archive (its hostile-archive budgets), but WITHOUT the
                    whitelist: what the canvas has no key for is kept, not dropped.
    .takeoff.json   a canvas export (opentakeoff.takeoff_canvas.v1).
    .otprofile      the open-source company profile (opentakeoff.profile.v1): libraries only.
    folder          a Drive-synced project folder: loose PDFs + .opentakeoff/annotations.json,
                    sheets.json, snapshots/ (uploaded as a folder, or as a zip of one).

The mapping is lossless by construction: every field Premium has a place for is mapped there
(annotations, source_files lineage, takeoff revisions, model.json, the company library); every
other byte of the source is kept verbatim in takeoff_canvas/oss_extras.json (per project) or
library/oss_profile.json (company), and the report names what went where. Imported work keeps
its provenance — shape origins (author, method, agent vs person, reviewed), approvals, scale
origins — and is never downgraded to pencil. Quantities are carried as computed, never
recomputed: the same scale gives the same numbers.

Nothing here writes until `commit`: `open_bundle` + `summarize` is the preview the UI shows
before anything lands. Credentials never ride along: local-storage keys that look like secrets
are dropped (the open-source exporter already excludes them; this is the second fence).
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import math
import re
import shutil
import struct
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

import project_archive

OTKX_SCHEMA = "opentakeoff.browser_export.v1"
PROFILE_SCHEMA = "opentakeoff.profile.v1"
CANVAS_SCHEMA = "opentakeoff.takeoff_canvas.v1"
EXTRAS_SCHEMA = "opentakeoff.oss_extras.v1"
EXTRAS_NAME = "oss_extras.json"
TAG = "$otkx"

MAX_TOTAL_BYTES = project_archive.MAX_TOTAL_BYTES
MAX_ENTRIES = 50_000
MAX_JSON_ENTRY = 64 * 1024 * 1024          # one idb batch / one JSON document
MAX_ANN_BYTES = 8 * 1024 * 1024             # main._MAX_ANN_BYTES (kept equal; asserted in tests)
INLINE_FILE_MIN = 1024                      # a data: URI at least this long may move to a project file
_CHUNK = 1024 * 1024

# What a Premium annotations document carries (TakeoffCanvas buildPayload): the archive whitelist
# plus the canvas's own seals and names. The rest of a source document is kept in oss_extras.
ANN_KEYS = project_archive.TAKEOFF_KEYS + ("approvals", "sheet_names", "rejected_proposals")
_SERVER_KEYS = ("schema", "project_id", "rev", "base_rev")     # stamped by Premium's writer
_LIST_KEYS = ("sheets", "conditions", "shapes", "markups", "approvals")
_SECRET_KEY = re.compile(r"(api[-_]?key|secret|token|password|passwd|credential|auth|bearer|cookie|session)", re.I)
# AI settings never travel: this app takes no person's AI key or provider (everything runs through the company's account)
_AI_SETTING = re.compile(r"(^|[._:-])(ai|llm|openai|anthropic|claude|gemini|provider|model|byok)([._:-]|$)", re.I)
_SAFE_PLAN = re.compile(r"^[^/\\\x00]{1,200}\.pdf$", re.I)

# Library categories of an .otprofile / the browser's meta store. Condition templates and assemblies
# map onto Premium's library; the rest has no Premium equivalent yet and is kept for review.
LIBRARY_KEYS = ("condition_templates", "material_library", "stamp_library", "report_templates", "report_theme",
                "report_cols", "report_groupby", "company_profiles", "estimating_defaults", "assembly_library")

_TYPED = {"Int8Array": "b", "Uint8Array": "B", "Uint8ClampedArray": "B", "Int16Array": "h", "Uint16Array": "H",
          "Int32Array": "i", "Uint32Array": "I", "Float32Array": "f", "Float64Array": "d",
          "BigInt64Array": "q", "BigUint64Array": "Q"}


class ImportFailure(ValueError):
    """A file this importer will not open; the message says why, in words a person can act on."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── $otkx value decoding ─────────────────────────────────────────────────────

class _Undefined:
    __slots__ = ()


UNDEFINED = _Undefined()


@dataclass
class BinRef:
    """Bytes the export stored beside the JSON (a Blob, File, ArrayBuffer or DataView)."""
    path: str
    size: int | None = None
    type: str = ""
    kind: str = "blob"
    file: str = ""
    mtime: Any = None
    ctor: str = ""

    def as_json(self) -> dict:
        out = {"oss_binary": self.path, "kind": self.kind}
        for k in ("size", "type", "file", "mtime", "ctor"):
            v = getattr(self, k)
            if v not in (None, ""):
                out[k] = v
        return out


class Decoder:
    """The open-source exporter's tagged encoding (web/src/lib/browserExport.js), decoded into JSON-safe values:
    undefined → dropped from objects (null in arrays, as JSON.stringify does), NaN / ±Infinity → null (counted),
    bigint → int, Date → its ISO string, numeric typed arrays → number lists, other bytes → BinRef. An unknown tag
    is an error, never a guess."""

    def __init__(self, read_bin: Callable[[str], bytes] | None = None):
        self.read_bin = read_bin
        self.non_finite = 0

    def decode(self, value):
        if isinstance(value, list):
            return [None if (x := self.decode(v)) is UNDEFINED else x for v in value]
        if isinstance(value, dict):
            if TAG in value:
                return self._tag(value)
            out = {}
            for k, v in value.items():
                x = self.decode(v)
                if x is not UNDEFINED:
                    out[k] = x
            return out
        return value

    def _tag(self, v: dict):
        t = v.get(TAG)
        if t == "undef":
            return UNDEFINED
        if t == "num":
            if v.get("v") not in ("NaN", "Infinity", "-Infinity"):
                raise ImportFailure(f"Couldn't read the backup: a number is encoded as {v.get('v')!r}.")
            self.non_finite += 1
            return None
        if t == "bigint":
            try:
                return int(str(v.get("v")))
            except ValueError:
                raise ImportFailure("Couldn't read the backup: a big integer is not a number.")
        if t == "date":
            d = v.get("v")
            return d if isinstance(d, str) or d is None else None
        if t == "obj":
            inner = v.get("v")
            if not isinstance(inner, dict):
                raise ImportFailure("Couldn't read the backup: an escaped object has no fields.")
            return {k: x for k, x in ((k, self.decode(x)) for k, x in inner.items()) if x is not UNDEFINED}
        if t in ("blob", "ab", "view"):
            path = v.get("path")
            if not isinstance(path, str) or not path.startswith("bin/") or ".." in path.split("/"):
                raise ImportFailure("Couldn't read the backup: a binary value points outside bin/.")
            ref = BinRef(path=path, size=v.get("size") if isinstance(v.get("size"), int) else None,
                         type=str(v.get("type") or ""), kind=t, file=str(v.get("file") or ""), mtime=v.get("mtime"),
                         ctor=str(v.get("ctor") or ""))
            if t == "view" and ref.ctor in _TYPED and self.read_bin is not None and (ref.size or 0) <= 16 * 1024 * 1024:
                fmt = _TYPED[ref.ctor]
                data = self.read_bin(path)
                width = struct.calcsize(fmt)
                if len(data) % width:
                    raise ImportFailure(f"Couldn't read the backup: {path} is not a whole {ref.ctor}.")
                nums = list(struct.unpack(f"<{len(data) // width}{fmt}", data))
                if fmt in "fd":
                    bad = sum(1 for n in nums if not math.isfinite(n))
                    self.non_finite += bad
                    nums = [n if math.isfinite(n) else None for n in nums]
                return nums
            return ref
        raise ImportFailure(f"Couldn't read the backup: unknown value tag {t!r} (made by a newer OpenTakeoff?).")


def _jsonable(value):
    """A decoded value with BinRefs as plain {oss_binary: …} objects (for oss_extras / previews)."""
    if isinstance(value, BinRef):
        return value.as_json()
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value


def _binrefs(value) -> Iterator[BinRef]:
    if isinstance(value, BinRef):
        yield value
    elif isinstance(value, list):
        for v in value:
            yield from _binrefs(v)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _binrefs(v)


# ── what a reader produces ───────────────────────────────────────────────────

@dataclass
class PlanSource:
    """One PDF to store on the project: its name, lineage, and how to copy its bytes."""
    name: str
    meta: dict
    copy_to: Callable[[Path], int]
    size: int | None = None
    sha256: str = ""
    origin: str = ""


@dataclass
class ProjectDraft:
    key: str                         # the source's own id for this project (meta key, folder id, file name)
    name: str
    takeoff: dict                    # the source takeoff document, decoded, untouched
    facts: dict = field(default_factory=dict)
    plans: list[PlanSource] = field(default_factory=list)
    snapshots: list[dict] = field(default_factory=list)   # {name, created_at, saved_by, payload, source}
    extras: dict = field(default_factory=dict)            # verbatim leftovers the reader saw
    binaries: dict[str, Callable[[], bytes]] = field(default_factory=dict)   # bin path → reader
    notes: list[str] = field(default_factory=list)
    source_sha256: str = ""          # a Drive folder's project: the hash of its annotations.json (the whole upload is no one project)


@dataclass
class Bundle:
    format: str
    source_name: str
    projects: list[ProjectDraft] = field(default_factory=list)
    library: dict = field(default_factory=dict)
    library_source: str = ""
    notes: list[str] = field(default_factory=list)
    extras: dict = field(default_factory=dict)
    source_sha256: str = ""          # the uploaded file's hash: how a second import of the same file is recognised
    _closers: list[Callable[[], None]] = field(default_factory=list)

    def close(self) -> None:
        for c in reversed(self._closers):
            try:
                c()
            except Exception:   # noqa: BLE001 — closing a zip must not hide the import's own error
                pass
        self._closers.clear()


# ── detection ────────────────────────────────────────────────────────────────

def detect(path: Path, source_name: str | None = None) -> str:
    """The format of a staged upload: a directory is a folder; a zip is .otkx / .otk / a zipped folder;
    a JSON document is a canvas export or a profile (an .otkx with no manifest.json is refused)."""
    if path.is_dir():
        if _find_oss_dir(path) is None:
            raise ImportFailure("Couldn't import the folder: it has no .opentakeoff/annotations.json (an OpenTakeoff "
                                "Drive project folder keeps its takeoff there).")
        return "folder"
    with open(path, "rb") as f:
        head = f.read(4)
    if head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as z:
                names = z.namelist()
        except zipfile.BadZipFile:
            raise ImportFailure("Couldn't import: the file looks like a zip but is damaged.")
        if "manifest.json" in names and "README.txt" in names and any(n.startswith("workspace/") for n in names):
            # Settings → Download everything: the whole workspace, restored as a workspace, not imported as a project (read
            # as a loose folder it landed as one project called "takeoff_canvas" with no plans)
            raise ImportFailure("Couldn't import: this is a whole-workspace download (Settings → Download everything), "
                                "not a project file. Restore it into an empty folder with "
                                "`python scripts/workspace_import.py <this zip> <empty folder>` and start the app on that "
                                "folder (its README.txt says how). To bring one job into this workspace, use that job's "
                                "project archive (.otk).")
        if "manifest.json" in names and any(n.startswith("idb/") for n in names) or path.suffix.lower() == ".otkx":
            return "otkx"
        if project_archive.MANIFEST_NAME in names:
            return "otk"
        if any(n.endswith(".opentakeoff/annotations.json") or n.endswith("/annotations.json") or n == "annotations.json"
               for n in names) and any(n.lower().endswith(".pdf") for n in names):
            return "folder_zip"
        if "manifest.json" in names:
            return "otkx"
        raise ImportFailure("Couldn't import: the zip is not an OpenTakeoff backup (.otkx), project archive (.otk) "
                            "or project folder.")
    name = source_name or path.name
    if path.stat().st_size == 0:
        raise ImportFailure(f"Couldn't import: {name} is empty (the download may have been cut off).")
    try:
        doc = _read_json_file(path, name)
    except ImportFailure:
        if name.lower().endswith((".otk", ".otkx", ".zip")):
            # said in the person's words and with THEIR file's name, not the staging copy's
            raise ImportFailure(f"Couldn't import: {name} isn't a zip archive, so it isn't an OpenTakeoff .otk, .otkx or "
                                f"project folder (it may have been cut off, or saved under the wrong name).") from None
        raise
    schema = doc.get("schema") if isinstance(doc, dict) else None
    if schema == CANVAS_SCHEMA:
        return "canvas"
    if schema == PROFILE_SCHEMA:
        return "profile"
    raise ImportFailure(f"Couldn't import: a JSON file with schema {schema!r} — this reads {CANVAS_SCHEMA} "
                        f"(.takeoff.json) and {PROFILE_SCHEMA} (.otprofile).")


def _no_constant(text):
    raise ValueError(text)


def _read_json_bytes(raw: bytes, what: str):
    try:
        # NaN / Infinity are not JSON; the open-source exporter tags them ($otkx num) instead
        return json.loads(raw, parse_constant=_no_constant)
    except (ValueError, UnicodeDecodeError):
        raise ImportFailure(f"Couldn't import: {what} isn't valid JSON.")


def _read_json_file(path: Path, what: str | None = None):
    if path.stat().st_size > MAX_JSON_ENTRY:
        raise ImportFailure(f"Couldn't import: {what or path.name} is over the {MAX_JSON_ENTRY // 2**20} MB limit.")
    return _read_json_bytes(path.read_bytes(), what or path.name)


# ── reader: .otkx browser backup ─────────────────────────────────────────────

class _Zip:
    """A bounded zip reader: entry count and inflated bytes are budgeted up front and again on the bytes read."""

    def __init__(self, path: Path):
        try:
            self.z = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise ImportFailure("Couldn't import: the file is not a zip.")
        infos = self.z.infolist()
        if len(infos) > MAX_ENTRIES:
            self.z.close()
            raise ImportFailure(f"Couldn't import: {len(infos)} entries is over the {MAX_ENTRIES} limit.")
        if sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            self.z.close()
            raise ImportFailure("Couldn't import: it inflates past the 2 GB limit.")
        self.names = {i.filename: i for i in infos}
        self.budget = MAX_TOTAL_BYTES

    def read(self, name: str, limit: int = MAX_JSON_ENTRY) -> bytes:
        info = self.names.get(name)
        if info is None:
            raise ImportFailure(f"Couldn't import: {name} is missing from the backup.")
        if info.file_size > limit:
            raise ImportFailure(f"Couldn't import: {name} is over the {limit // 2**20} MB limit.")
        try:
            with self.z.open(info) as f:
                data = f.read(limit + 1)
        except (zipfile.BadZipFile, zlib.error, EOFError):
            raise ImportFailure(f"Couldn't import: {name} is damaged (it failed its checksum).")
        if len(data) > limit:
            raise ImportFailure(f"Couldn't import: {name} is over the {limit // 2**20} MB limit.")
        self.budget -= len(data)
        if self.budget < 0:
            raise ImportFailure("Couldn't import: it inflates past the 2 GB limit.")
        return data

    def copy_to(self, name: str, dest: Path, *, pdf: bool = True) -> int:
        info = self.names.get(name)
        if info is None:
            raise ImportFailure(f"Couldn't import: {name} is missing from the backup.")
        n = 0
        try:
            with self.z.open(info) as src, open(dest, "wb") as out:
                chunk = src.read(_CHUNK)
                if pdf and not chunk.startswith(b"%PDF"):
                    raise ImportFailure(f"Couldn't import: {name} is not a PDF.")
                while chunk:
                    n += len(chunk)
                    self.budget -= len(chunk)
                    if self.budget < 0:
                        raise ImportFailure("Couldn't import: it inflates past the 2 GB limit.")
                    out.write(chunk)
                    chunk = src.read(_CHUNK)
        except (zipfile.BadZipFile, zlib.error, EOFError):
            raise ImportFailure(f"Couldn't import: {name} is damaged (it failed its checksum).")
        return n

    def close(self):
        self.z.close()


def _otkx_records(zf: _Zip, manifest: dict, store_name: str, dec: Decoder) -> list[tuple[Any, Any]]:
    files = (manifest.get("files") or {}).get(store_name)
    if files is None:
        files = sorted(n for n in zf.names if n.startswith(f"idb/{store_name}/") and n.endswith(".json"))
    if not isinstance(files, list):
        raise ImportFailure(f"Couldn't read the backup: the manifest's {store_name} file list is not a list.")
    out = []
    for name in files:
        name = name if str(name).startswith("idb/") else f"idb/{store_name}/{name}"
        batch = _read_json_bytes(zf.read(name), name)
        if not isinstance(batch, list):
            raise ImportFailure(f"Couldn't read the backup: {name} is not a list of records.")
        for rec in batch:
            if not isinstance(rec, dict) or "k" not in rec:
                raise ImportFailure(f"Couldn't read the backup: {name} holds a record with no key.")
            out.append((dec.decode(rec["k"]), dec.decode(rec.get("v"))))
    return out


def _project_name(doc: dict, fallback: str) -> str:
    for k in ("project_name", "name", "title"):
        v = doc.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()[:200]
    info = doc.get("client_info") if isinstance(doc.get("client_info"), dict) else {}
    for k in ("project_name", "project", "job_name"):
        v = info.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()[:200]
    return fallback


def _sheet_names(doc: dict) -> set[str]:
    names = set()
    for key in ("sheets", "shapes", "markups"):
        for x in doc.get(key) or []:
            if isinstance(x, dict) and isinstance(x.get("sheet_id"), str) and x["sheet_id"]:
                names.add(x["sheet_id"].split("#")[0])
    return names


def _plan_name(raw: str, taken: set[str]) -> str | None:
    name = Path(str(raw or "").replace("\\", "/")).name.strip()
    if not name:
        return None
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    if not _SAFE_PLAN.match(name) or name.casefold() in taken:
        return None
    return name


def _revision_name(name: str, rev, taken: set[str]) -> str:
    stem = name[:-4]
    tag = re.sub(r"[^A-Za-z0-9._-]+", "-", str(rev))[:20] or "old"
    cand, i = f"{stem}.rev{tag}.pdf", 2
    while cand.casefold() in taken:
        cand, i = f"{stem}.rev{tag}-{i}.pdf", i + 1
    return cand


def _lineage(meta: dict) -> dict:
    return project_archive._clean_meta(meta or {})


def read_otkx(path: Path, source_name: str) -> Bundle:
    zf = _Zip(path)
    bundle = Bundle("otkx", source_name, _closers=[zf.close])
    try:
        if "manifest.json" not in zf.names:
            raise ImportFailure("Couldn't import the backup: it has no manifest.json (the export may have been cut off).")
        manifest = _read_json_bytes(zf.read("manifest.json"), "manifest.json")
        if not isinstance(manifest, dict) or manifest.get("schema") != OTKX_SCHEMA:
            got = manifest.get("schema") if isinstance(manifest, dict) else None
            raise ImportFailure(f"Couldn't import the backup: version {got!r} — this reads {OTKX_SCHEMA}.")
        if manifest.get("complete") is False:
            bundle.notes.append("The backup says it is incomplete (the browser stopped before the end); "
                                "what it holds is imported and the omissions are listed.")
        for o in manifest.get("omitted") or []:
            if isinstance(o, dict):
                bundle.notes.append(f"Left out by the browser when it exported: {o.get('store')} "
                                    f"{str(o.get('key'))[:80]} ({o.get('reason') or 'no reason given'}).")

        def read_bin(p: str) -> bytes:
            return zf.read(p, limit=MAX_TOTAL_BYTES)

        dec = Decoder(read_bin)
        meta = dict(_otkx_records(zf, manifest, "meta", dec))
        pdfs = _otkx_records(zf, manifest, "pdfs", dec)
        pdf_revs = _otkx_records(zf, manifest, "pdf_revs", dec)
        snapshots = _otkx_records(zf, manifest, "snapshots", dec)
        local = {}
        if "local_storage.json" in zf.names:
            raw = _read_json_bytes(zf.read("local_storage.json"), "local_storage.json")
            if isinstance(raw, dict):
                dropped = [k for k in raw if _SECRET_KEY.search(str(k))]
                ai = [k for k in raw if k not in dropped and _AI_SETTING.search(str(k))]
                local = {k: v for k, v in raw.items() if k not in dropped and k not in ai}
                if dropped:
                    bundle.notes.append(f"{len(dropped)} browser setting(s) that look like credentials were not imported.")
                if ai:
                    bundle.notes.append(f"{len(ai)} AI provider setting(s) were not imported: this app runs AI through "
                                        "the company's account and takes no personal AI key or provider.")
        # the browser's libraries are its meta records (condition_templates, material_library, stamp_library); the
        # embedded profile.otprofile is a copy of those plus the localStorage sections (report setup, company
        # profiles, estimating defaults, assemblies), so it contributes only what the records do not hold
        bundle.library = _library_from({k: meta.get(k) for k in LIBRARY_KEYS if k in meta})
        if "profile.otprofile" in zf.names:
            prof = _read_json_bytes(zf.read("profile.otprofile"), "profile.otprofile")
            if isinstance(prof, dict) and prof.get("schema") == PROFILE_SCHEMA:
                for k, v in _library_from(prof).items():
                    bundle.library.setdefault(k, v)
        bundle.library_source = "the backup's libraries"

        project_keys = [k for k in meta if isinstance(k, str) and (k == "annotations" or k.startswith("annotations:"))]
        listed = manifest.get("projects")
        if isinstance(listed, list):
            for p in listed:
                k = p.get("key") if isinstance(p, dict) else p
                if isinstance(k, str) and k not in meta:
                    bundle.notes.append(f"The manifest lists project {k[:80]} but the backup holds no record for it.")

        # PDFs by name (pdfs keyPath name); older revisions from pdf_revs (key "name\0rev")
        current: dict[str, dict] = {}
        for k, v in pdfs:
            if isinstance(v, dict):
                current[str(v.get("name") or k)] = v
        older: dict[str, list[dict]] = {}
        for k, v in pdf_revs:
            if isinstance(v, dict):
                name = str(v.get("name") or str(k).split("\x00")[0])
                older.setdefault(name, []).append(v)

        used_pdfs: set[str] = set()
        browser_extras = {k: _jsonable(v) for k, v in meta.items()
                          if not (isinstance(k, str) and (k == "annotations" or k.startswith("annotations:")))
                          and k not in LIBRARY_KEYS}
        for key in sorted(project_keys, key=lambda k: (k != "annotations", k)):
            doc = meta[key]
            if not isinstance(doc, dict):
                bundle.notes.append(f"Project record {key[:80]} is not a takeoff document; it was skipped.")
                continue
            folder = key.split(":", 1)[1] if ":" in key else ""
            fallback = f"Drive project {folder[:12]}" if folder else "Browser project"
            draft = ProjectDraft(key=key, name=_project_name(doc, fallback), takeoff=doc)
            draft.extras["browser"] = {"meta_key": key, "app": manifest.get("app"), "app_version": manifest.get("app_version"),
                                       "exported": manifest.get("created"), "meta": browser_extras,
                                       **({"local_storage": local} if local else {})}
            wanted = _sheet_names(doc)
            if key == "annotations":
                # the browser's own project works on every PDF the browser holds that no Drive project names
                folder_names = set()
                for other in project_keys:
                    if other != "annotations" and isinstance(meta.get(other), dict):
                        folder_names |= _sheet_names(meta[other])
                wanted |= {n for n in current if n not in folder_names}
            taken: set[str] = set()
            for name in sorted(wanted):
                rec = current.get(name)
                revs = sorted(older.get(name, []), key=lambda r: str(r.get("rev") or ""))
                if rec is None and not revs:
                    continue
                pname = _plan_name(name, taken)
                if pname is None:
                    draft.notes.append(f"Plan {name[:80]} has a name Premium can't store; it was kept out.")
                    continue
                prev_name = None
                for r in revs:
                    if rec is not None and r.get("hash") and r.get("hash") == rec.get("hash"):
                        continue                      # the current file, also banked as a revision
                    b = r.get("bytes")
                    if not isinstance(b, BinRef):
                        draft.notes.append(f"Revision {r.get('rev')} of {name[:80]} has no bytes in the backup.")
                        continue
                    rname = _revision_name(pname, r.get("rev") or "old", taken | {pname.casefold()})
                    taken.add(rname.casefold())
                    m = {"rev": r.get("rev"), "superseded_by": pname}
                    if prev_name:
                        m["revises"] = prev_name
                    draft.plans.append(PlanSource(rname, _lineage(m) | {"oss_hash": r.get("hash"), "oss_ts": r.get("ts")},
                                                  lambda d, p=b.path: zf.copy_to(p, d), b.size, origin="pdf_revs"))
                    prev_name = rname
                if rec is not None:
                    b = rec.get("bytes")
                    if not isinstance(b, BinRef):
                        draft.notes.append(f"Plan {name[:80]} has no bytes in the backup.")
                        continue
                    taken.add(pname.casefold())
                    m = {"rev": rec.get("rev")}
                    if prev_name:
                        m["revises"] = prev_name
                    draft.plans.append(PlanSource(pname, _lineage(m) | {"oss_hash": rec.get("hash"), "oss_ts": rec.get("ts")},
                                                  lambda d, p=b.path: zf.copy_to(p, d), b.size, origin="pdfs"))
                    used_pdfs.add(name)
                elif prev_name:
                    # only older revisions survive: the newest becomes the plan under its own name
                    last = draft.plans[-1]
                    last.meta.pop("superseded_by", None)
            missing = sorted(n for n in _sheet_names(doc) if n not in current and n not in older)
            if missing:
                draft.notes.append(f"{len(missing)} plan(s) this project draws on are not in the backup "
                                   f"({', '.join(missing[:5])}{'…' if len(missing) > 5 else ''}); their shapes are kept "
                                   "and wait for the PDF.")
            for k, v in snapshots:
                if isinstance(v, dict) and _snapshot_project(v, key, project_keys):
                    snap = _snapshot(v, k)
                    if snap:
                        draft.snapshots.append(snap)
            for ref in _binrefs(doc):
                draft.binaries[ref.path] = lambda p=ref.path: zf.read(p, limit=MAX_TOTAL_BYTES)
            bundle.projects.append(draft)
        unused = sorted(set(current) - used_pdfs)
        if unused and bundle.projects:
            bundle.notes.append(f"{len(unused)} PDF(s) in the backup are not drawn on by any project and were not imported: "
                                f"{', '.join(unused[:5])}{'…' if len(unused) > 5 else ''}.")
        if not project_keys:
            bundle.notes.append("The backup holds no projects (only libraries and settings).")
        if dec.non_finite:
            bundle.notes.append(f"{dec.non_finite} non-numeric value(s) (NaN / Infinity) were read as empty.")
        bundle.extras = {"manifest": {k: manifest.get(k) for k in ("app", "app_version", "created", "complete", "counts",
                                                                     "omitted", "excluded", "limits") if k in manifest}}
        return bundle
    except BaseException:
        bundle.close()
        raise


def _snapshot_project(v: dict, key: str, project_keys: list[str]) -> bool:
    """Whether snapshot record `v` belongs to the project stored under meta key `key`."""
    for f in ("project", "project_key", "annotations_key", "meta_key", "key", "folder_id", "folderId",
              "drive_folder_id", "driveFolderId"):
        p = v.get(f)
        if not isinstance(p, str) or not p:
            continue
        if p in project_keys:
            return p == key
        if f"annotations:{p}" in project_keys:
            return key == f"annotations:{p}"
    return key == "annotations"     # a snapshot that names no project is the browser's own project's


def _snapshot_payload(v: dict) -> dict | None:
    for f in ("annotations", "payload", "doc", "data", "takeoff", "state"):
        p = v.get(f)
        if isinstance(p, dict) and any(k in p for k in ("shapes", "conditions", "sheets", "markups")):
            return p
    if any(k in v for k in ("shapes", "conditions")):
        return {k: x for k, x in v.items() if k not in ("id", "name", "label", "ts", "created_at", "createdAt")}
    return None


def _snapshot(v: dict, k) -> dict | None:
    payload = _snapshot_payload(v)
    if payload is None:
        return None
    when = next((v[f] for f in ("created_at", "createdAt", "ts", "date", "time", "saved_at") if v.get(f) not in (None, "")), "")
    if isinstance(when, (int, float)) and not isinstance(when, bool):
        try:
            when = datetime.fromtimestamp(when / (1000 if when > 1e11 else 1), timezone.utc).isoformat()
        except (OverflowError, OSError, ValueError):
            when = str(when)
    name = next((str(v[f]) for f in ("name", "label", "title", "reason") if isinstance(v.get(f), str) and v[f].strip()), "")
    rest = {f: x for f, x in v.items() if x is not payload}
    return {"name": (name or "Snapshot")[:120], "created_at": str(when), "saved_by": str(v.get("saved_by") or v.get("author") or ""),
            "payload": payload, "source": {"id": k if isinstance(k, (str, int)) else str(k), **_jsonable(rest)}}


# ── reader: .otk project archive ─────────────────────────────────────────────

def read_otk(path: Path, source_name: str) -> Bundle:
    f = open(path, "rb")
    try:
        arc = project_archive.Archive(f)
    except BaseException:
        f.close()
        raise
    bundle = Bundle("otk", source_name, _closers=[f.close, arc._z.close])
    try:
        manifest = arc.manifest
        import upload_limits
        doc = arc.takeoff
        draft = ProjectDraft(key=source_name, name=arc.project_name or Path(source_name).stem.removesuffix(".otk") or "Imported job",
                             takeoff=doc, facts=dict(arc.project))
        for pname, info, meta in arc.plans:
            full = next((p for p in manifest.get("plan_files") or [] if isinstance(p, dict) and p.get("name") == pname), {})
            role = full.get("document_role")
            draft.plans.append(PlanSource(pname, {**meta, **({"document_role": role} if isinstance(role, str) else {})},
                                          lambda d, i=info: upload_limits.extract_archive(arc, i, d), info.file_size, origin="plans/"))
        draft.extras["archive"] = {k: v for k, v in manifest.items() if k not in ("takeoff", "plans")}
        project = manifest.get("project") if isinstance(manifest.get("project"), dict) else {}
        leftover = {k: v for k, v in project.items() if k not in draft.facts}
        if leftover:
            draft.extras["archive_project"] = leftover
        if not arc.plans:
            draft.notes.append("The archive carries no plan PDFs; the takeoff is imported and waits for its plans.")
        bundle.projects.append(draft)
        return bundle
    except BaseException:
        bundle.close()
        raise


# ── reader: .takeoff.json canvas export ──────────────────────────────────────

def read_canvas(path: Path, source_name: str) -> Bundle:
    doc = _read_json_file(path, source_name)
    if not isinstance(doc, dict) or doc.get("schema") != CANVAS_SCHEMA:
        raise ImportFailure(f"Couldn't import takeoff: not an OpenTakeoff export (expected schema \"{CANVAS_SCHEMA}\").")
    base = re.sub(r"(\.takeoff)?\.json$", "", source_name, flags=re.I) or "Imported takeoff"
    draft = ProjectDraft(key=source_name, name=_project_name(doc, base), takeoff=doc)
    draft.notes.append("A takeoff export carries no PDFs: its shapes are kept and light up once the plans are uploaded "
                       "under the same file names.")
    return Bundle("canvas", source_name, projects=[draft])


# ── reader: .otprofile ───────────────────────────────────────────────────────

def _library_from(prof: dict) -> dict:
    return {k: _jsonable(prof[k]) for k in LIBRARY_KEYS if k in prof and prof[k] not in (None, [], {})}


def _merge_library_dicts(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in b.items():
        if k not in out:
            out[k] = copy.deepcopy(v)
        elif isinstance(out[k], list) and isinstance(v, list):
            seen = {json.dumps(x, sort_keys=True) for x in out[k]}
            out[k] += [x for x in v if json.dumps(x, sort_keys=True) not in seen]
        elif isinstance(out[k], dict) and isinstance(v, dict):
            for kk, vv in v.items():
                if kk not in out[k]:
                    out[k][kk] = vv
                elif isinstance(out[k][kk], list) and isinstance(vv, list):
                    seen = {json.dumps(x, sort_keys=True) for x in out[k][kk]}
                    out[k][kk] += [x for x in vv if json.dumps(x, sort_keys=True) not in seen]
    return out


def read_profile(path: Path, source_name: str) -> Bundle:
    prof = _read_json_file(path, source_name)
    if not isinstance(prof, dict) or prof.get("schema") != PROFILE_SCHEMA:
        raise ImportFailure(f"Couldn't import the profile: expected schema \"{PROFILE_SCHEMA}\".")
    unknown = sorted(k for k in prof if k not in LIBRARY_KEYS and k not in ("schema", "app", "app_version", "created", "exported", "name"))
    b = Bundle("profile", source_name, library=_library_from(prof), library_source=source_name)
    if unknown:
        b.library["_unrecognized"] = {k: prof[k] for k in unknown}
    return b


# ── reader: Drive-synced project folder ──────────────────────────────────────

def _find_oss_dirs(root: Path) -> list[Path]:
    """Every project's annotations folder under a Drive download: a whole Drive folder holds one <project>/.opentakeoff/ per
    job, and every one is a project (a zip of several jobs used to import the first and say nothing of the rest)."""
    direct = root / ".opentakeoff"
    found = sorted({p.parent for p in root.rglob("annotations.json") if p.parent.name == ".opentakeoff"}
                   | ({direct} if (direct / "annotations.json").is_file() else set()))
    if found:
        return found
    first = _find_oss_dir(root)
    return [first] if first is not None else []


def _find_oss_dir(root: Path) -> Path | None:
    """The folder holding the project's annotations.json: <project>/.opentakeoff/ (cloudStore.js SIDECAR_NAME), or, for
    a folder written before the sidecar existed, the project folder itself (a LEGACY loose annotations.json, which
    cloudStore still reads as a fallback)."""
    direct = root / ".opentakeoff"
    if (direct / "annotations.json").is_file():
        return direct
    found = sorted(p.parent for p in root.rglob("annotations.json") if p.parent.name == ".opentakeoff")
    if found:
        return found[0]
    loose = sorted((p for p in root.rglob("annotations.json") if ".opentakeoff" not in p.parts),
                   key=lambda p: len(p.parts))
    for p in loose:
        try:
            doc = json.loads(p.read_text()) if p.stat().st_size <= MAX_JSON_ENTRY else None
        except (ValueError, OSError, UnicodeDecodeError):
            continue
        if isinstance(doc, dict) and str(doc.get("schema") or "").endswith("takeoff_canvas.v1"):
            return p.parent
    return None


def read_folder(root: Path, source_name: str) -> Bundle:
    dirs = _find_oss_dirs(root)
    if not dirs:
        raise ImportFailure("Couldn't import the folder: it has no .opentakeoff/annotations.json.")
    folders = [d if d.name != ".opentakeoff" else d.parent for d in dirs]
    drafts = [_read_project_folder(root, oss, source_name, [f for f in folders if f != own and own in f.parents])
              for oss, own in zip(dirs, folders)]
    return Bundle("folder", source_name, projects=drafts)


def _read_project_folder(root: Path, oss: Path, source_name: str, inner: list[Path]) -> ProjectDraft:
    """One project of a folder: `inner` are the project folders nested inside it, whose plans are theirs, not this one's."""
    legacy = oss.name != ".opentakeoff"
    folder = oss if legacy else oss.parent
    doc = _read_json_file(oss / "annotations.json", ".opentakeoff/annotations.json")
    if not isinstance(doc, dict):
        raise ImportFailure("Couldn't import the folder: .opentakeoff/annotations.json is not a takeoff document.")
    name = _project_name(doc, folder.name if folder != root else Path(source_name).stem or "Drive project")
    draft = ProjectDraft(key=str(folder.relative_to(root)) or ".", name=name, takeoff=doc,
                         source_sha256=project_archive.file_sha256(oss / "annotations.json"))
    sheets_meta: dict[str, dict] = {}
    if (oss / "sheets.json").is_file():
        sj = _read_json_file(oss / "sheets.json", ".opentakeoff/sheets.json")
        draft.extras["sheets_json"] = sj
        rows = sj if isinstance(sj, list) else (sj.get("sheets") or sj.get("files") or []) if isinstance(sj, dict) else []
        if isinstance(sj, dict) and not rows:
            rows = [{"name": k, **v} for k, v in sj.items() if isinstance(v, dict)]
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict):
                n = r.get("name") or r.get("file") or r.get("filename") or r.get("sheet_id")
                if isinstance(n, str):
                    sheets_meta[Path(n.split("#")[0]).name] = r
    taken: set[str] = set()
    if legacy:
        draft.notes.append("This folder keeps its takeoff in a loose annotations.json (written before the "
                           ".opentakeoff folder existed); it was read from there.")
    pdf_paths = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"
                       and ".opentakeoff" not in p.relative_to(folder).parts
                       and not any(i in p.parents for i in inner))
    for p in pdf_paths:
        pname = _plan_name(p.name, taken)
        if pname is None:
            draft.notes.append(f"{p.relative_to(folder)} has the same name as another plan (or one Premium can't "
                               "store); it was kept out.")
            continue
        taken.add(pname.casefold())
        draft.plans.append(PlanSource(pname, _lineage(sheets_meta.get(p.name, {})),
                                      lambda d, src=p: _copy_pdf(src, d), p.stat().st_size, origin="folder"))
    snap_dir = oss / "snapshots"
    if snap_dir.is_dir():
        for sp in sorted(snap_dir.glob("*.json")):
            v = _read_json_file(sp, f".opentakeoff/snapshots/{sp.name}")
            if isinstance(v, dict):
                snap = _snapshot(v, sp.stem)
                if snap:
                    draft.snapshots.append(snap)
                else:
                    draft.extras.setdefault("unread_snapshots", {})[sp.name] = v
    others = [] if legacy else sorted(str(p.relative_to(oss)) for p in oss.rglob("*") if p.is_file()
                    and p.name not in ("annotations.json", "sheets.json") and "snapshots" not in p.relative_to(oss).parts)
    for rel in others[:200]:
        p = oss / rel
        if p.suffix.lower() == ".json" and p.stat().st_size <= MAX_JSON_ENTRY:
            try:
                draft.extras.setdefault("folder_files", {})[rel] = _read_json_file(p, rel)
                continue
            except ImportFailure:
                pass
        draft.extras.setdefault("folder_files_not_read", []).append(rel)
    missing = sorted(n for n in _sheet_names(doc) if n.casefold() not in taken)
    if missing:
        draft.notes.append(f"{len(missing)} plan(s) the takeoff draws on are not in the folder "
                           f"({', '.join(missing[:5])}{'…' if len(missing) > 5 else ''}); their shapes wait for the PDF.")
    return draft


def _copy_pdf(src: Path, dest: Path) -> int:
    with open(src, "rb") as f:
        if not f.read(4).startswith(b"%PDF"):
            raise ImportFailure(f"Couldn't import: {src.name} is not a PDF.")
    shutil.copyfile(src, dest)
    return dest.stat().st_size


def _unzip_folder(zpath: Path, dest: Path) -> None:
    """A zipped project folder, extracted under dest with every path checked (no traversal, no links)."""
    zf = _Zip(zpath)
    try:
        import stat
        for name, info in zf.names.items():
            if info.is_dir():
                continue
            parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
            if not parts or ".." in parts or stat.S_ISLNK(info.external_attr >> 16):
                raise ImportFailure(f"Couldn't import: {name[:80]} is not a plain file inside the folder.")
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            zf.copy_to(name, target, pdf=False)
    finally:
        zf.close()


# ── opening a staged upload ──────────────────────────────────────────────────

@contextmanager
def open_bundle(path: Path, source_name: str) -> Iterator[Bundle]:
    """The staged upload (a file, or a directory a folder upload was rebuilt into) read into a Bundle.
    Nothing is written to any project. Closes its zips on exit."""
    fmt = detect(path, source_name)
    sha = project_archive.file_sha256(path) if path.is_file() else ""
    if fmt == "folder_zip":
        tmp = path.parent / (path.name + ".folder")
        if not tmp.exists():
            tmp.mkdir()
            _unzip_folder(path, tmp)
        bundle = read_folder(tmp, source_name)
    else:
        bundle = {"otkx": read_otkx, "otk": read_otk, "canvas": read_canvas, "profile": read_profile,
                  "folder": read_folder}[fmt](path, source_name)
    bundle.source_sha256 = sha
    try:
        yield bundle
    finally:
        bundle.close()


# ── the mapping: a source takeoff → a Premium annotations document + what stays verbatim ──

def _validate_item_fields(kind: str, item: dict) -> dict:
    """Fields of one sheet / condition / shape that Premium validates and this one fails: removed from the item and
    returned (they go to oss_extras), instead of refusing the whole project."""
    bad = {}
    if kind == "shapes" and item.get("drywall_openings"):
        from measurement_metadata import WallOpening
        try:
            if not isinstance(item["drywall_openings"], list) or len(item["drywall_openings"]) > 100:
                raise ValueError
            for row in item["drywall_openings"]:
                WallOpening.model_validate(row)
        except ValueError:
            bad["drywall_openings"] = item.pop("drywall_openings")
    if kind == "sheets":
        axes = item.get("calibration_axes")
        if isinstance(axes, dict) and axes.get("schema_version") == "opentakeoff.calibration_axes.v1":
            from agent_runtime.calibration import axes_supported
            if not axes_supported(axes) or item.get("calibration_regions"):
                bad["calibration_axes"] = item.pop("calibration_axes")
        regions = item.get("calibration_regions")
        if isinstance(regions, list) and any(isinstance(r, dict) and r.get("schema_version") == "opentakeoff.calibration_region.v1" for r in regions):
            from agent_runtime.calibration import regions_supported
            if not regions_supported(regions):
                bad["calibration_regions"] = item.pop("calibration_regions")
        upp = item.get("units_per_px")
        if upp is not None and (isinstance(upp, bool) or not isinstance(upp, (int, float)) or not math.isfinite(upp) or upp < 0):
            bad["units_per_px"] = item.pop("units_per_px")
    if kind == "conditions":
        if item.get("drywall"):
            from measurement_metadata import DrywallSpec
            try:
                DrywallSpec.model_validate(item["drywall"])
            except ValueError:
                bad["drywall"] = item.pop("drywall")
        from modules.estimator_guide.model import Measure, BuildupComponent
        pm = item.get("parameter_metadata")
        if pm is not None:
            try:
                if not isinstance(pm, dict):
                    raise ValueError
                if pm:
                    Measure(params=item.get("params") or {}, parameter_metadata=pm)
            except ValueError:
                bad["parameter_metadata"] = item.pop("parameter_metadata")
        qm = item.get("quantity_metadata")
        if qm is not None:
            try:
                if not isinstance(qm, dict):
                    raise ValueError
                if qm:
                    Measure(quantity_metadata=qm)
            except ValueError:
                bad["quantity_metadata"] = item.pop("quantity_metadata")
        rows = item.get("buildup")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and (row.get("formula_dimension") is not None or row.get("formula_unit") is not None):
                    try:
                        BuildupComponent.model_validate(row)
                    except ValueError:
                        bad["buildup"] = item.pop("buildup")
                        break
    return bad


@dataclass
class Mapped:
    doc: dict
    extras: dict
    held: dict
    notes: list[str]
    files: dict[str, bytes] = field(default_factory=dict)    # takeoff_canvas/oss_files/<name> → bytes


def map_takeoff(raw: dict, plan_names: set[str] | None, *, label: str = "takeoff") -> Mapped:
    """`raw` (any OpenTakeoff takeoff document) as a Premium annotations document. Every key and field Premium has is
    kept as it was — provenance included; the rest of the document is returned as `extras`. Shapes and markups on a
    sheet with no plan (when `plan_names` is given) are `held`, never dropped."""
    raw = _jsonable(raw if isinstance(raw, dict) else {})
    notes: list[str] = []
    doc = {k: copy.deepcopy(raw[k]) for k in ANN_KEYS if k in raw}
    extras: dict = {}
    top = {k: v for k, v in raw.items() if k not in ANN_KEYS and k not in _SERVER_KEYS}
    if top:
        extras["fields"] = top
    source = {k: raw[k] for k in _SERVER_KEYS if k in raw}
    if source:
        extras["source"] = source
    for key in _LIST_KEYS:
        if key in doc and not isinstance(doc[key], list):
            extras.setdefault("not_lists", {})[key] = doc.pop(key)
            notes.append(f"The {label}'s {key} was not a list; it is kept for review.")
        elif key in doc:
            junk = [x for x in doc[key] if not isinstance(x, dict)]
            if junk:
                extras.setdefault("non_object_items", {})[key] = junk
                doc[key] = [x for x in doc[key] if isinstance(x, dict)]
    undrawable = [m for m in doc.get("markups") or [] if not _markup_drawable(m)]
    if undrawable:
        extras["undrawable_markups"] = undrawable
        doc["markups"] = [m for m in doc["markups"] if _markup_drawable(m)]
        notes.append(f"{len(undrawable)} markup(s) carry no geometry this canvas can draw; they are kept for review.")
    bad_geometry = [x for x in doc.get("shapes") or [] if "verts_norm" in x and not (
        isinstance(x["verts_norm"], list) and all(_pair(v) for v in x["verts_norm"]))]
    if bad_geometry:
        extras["undrawable_shapes"] = bad_geometry
        doc["shapes"] = [x for x in doc["shapes"] if not any(x is b for b in bad_geometry)]
        notes.append(f"{len(bad_geometry)} shape(s) have outlines this canvas cannot read; they and their quantities "
                     "are kept for review.")
    wraps = _hole_wraps(doc)
    if wraps:
        doc["shapes"] = list(doc["shapes"]) + wraps
        extras["hole_wraps"] = [w["id"] for w in wraps]
        notes.append(f"{len(wraps)} base run(s) OpenTakeoff derived from a room with a cut-out also counted the cut-out's "
                     "edge (a column wrap) without drawing it; that edge is added as its own run, linked to the base, so "
                     "the length survives every recompute.")
    renamed = _normalize_sheet_ids(doc, extras)
    if renamed:
        notes.append(f"{renamed} sheet reference(s) written as page \"#1\" now name the file, as this app keys a "
                     "plan's first page.")
    for key in ("sheets", "conditions", "shapes"):
        for i, item in enumerate(doc.get(key) or []):
            bad = _validate_item_fields(key, item)
            if bad:
                ident = str(item.get("id") or item.get("sheet_id") or i)
                extras.setdefault("unsupported_fields", {}).setdefault(key, {})[ident] = bad
    if extras.get("unsupported_fields"):
        n = sum(len(v) for v in extras["unsupported_fields"].values())
        notes.append(f"{n} item(s) carried a field Premium could not validate; those fields are kept for review.")
    # provenance stays: shape origins (author, method, agent_correction, reviewed) and scale origins are
    # not touched; the import says where they came from
    # the quantities as OpenTakeoff stored them: this app's ruler recomputes them from the outline on the next save
    # (and shows none on a sheet whose scale is not confirmed yet), so the originals are kept beside the project
    computed = {str(x.get("id")): x["computed"] for x in doc.get("shapes") or []
                if isinstance(x, dict) and isinstance(x.get("computed"), dict)}
    if computed:
        extras["source_computed"] = computed
    unconfirmed = [x.get("sheet_id") for x in doc.get("sheets") or [] if isinstance(x, dict)
                   and x.get("scale_confirmed") is False and x.get("units_per_px") is not None]
    if unconfirmed:
        notes.append(f"OpenTakeoff had not confirmed the scale of {', '.join(map(str, unconfirmed[:5]))}"
                     f"{'…' if len(unconfirmed) > 5 else ''}: confirm it on the canvas to show its measured quantities "
                     "(the quantities OpenTakeoff stored are kept, and the estimate is carried either way).")
    for s in doc.get("sheets") or []:
        so = s.get("scale_origin")
        if isinstance(so, dict):
            so.setdefault("imported", True)
        elif s.get("scale_confirmed") is False and s.get("units_per_px") is not None:
            # OpenTakeoff marks a scale nobody confirmed (an MCP / agent read) scale_confirmed: false. It stays
            # unconfirmed here: the canvas asks the estimator to confirm it before its quantities go out. A confirmed
            # or legacy (absent) one is the person's own and is stamped as such on write (main._stamp_scale_origins).
            s["scale_origin"] = {"actor": "imported", "confirmed": False, "imported": True,
                                 **({"source": s["scale_source"]} if isinstance(s.get("scale_source"), str) else {})}
    held: dict = {}
    if plan_names is not None:
        def on_plan(sid) -> bool:
            return not sid or str(sid).split("#")[0] in plan_names
        for key in ("shapes", "markups", "approvals"):
            if key not in doc:
                continue
            keep = [x for x in doc[key] if on_plan(x.get("sheet_id"))]
            wait = [x for x in doc[key] if not on_plan(x.get("sheet_id"))]
            if wait:
                held[key] = wait
                doc[key] = keep
        if held:
            n = sum(len(v) for v in held.values())
            notes.append(f"{n} shape(s)/markup(s) are on plans that were not imported; they are kept and return when "
                         "the plan is uploaded (Restore waiting shapes).")
    doc.setdefault("sheets", []); doc.setdefault("conditions", []); doc.setdefault("shapes", [])
    m = Mapped(doc, extras, held, notes)
    _fit_cap(m)
    return m


def _hole_wraps(doc: dict) -> list[dict]:
    """OpenTakeoff's derive_base sets a run's length from its room's perimeter, and a room a cut-out was reconciled into
    counts the hole's edge in that perimeter (shapeMetrics #140), so the run's stated gross_lf includes a wrap around the
    hole that its outline (the outer ring) does not draw. Any recompute from the outline — this app's ruler, or
    OpenTakeoff's own on a rescale — drops it. For each such hole, a linear run on the hole's ring, same condition and
    provenance, with no stored quantity: until the ruler measures it the base's stored length already counts it, and
    after, the base measures its ring and this its hole, so the condition's LF is the same either way."""
    by_id = {x.get("id"): x for x in doc.get("shapes") or [] if isinstance(x, dict)}
    out = []
    for run in doc.get("shapes") or []:
        if not isinstance(run, dict) or run.get("measure_role") != "linear":
            continue
        derived = (run.get("origin") or {}).get("derived") if isinstance(run.get("origin"), dict) else None
        if not isinstance(derived, dict):
            continue
        parent = by_id.get(derived.get("from_shape_id"))
        holes = parent.get("verts_norm_holes") if isinstance(parent, dict) else None
        gross = derived.get("gross_lf")
        perim = ((parent or {}).get("computed") or {}).get("perimeter_lf")
        if not (isinstance(holes, list) and holes and isinstance(gross, (int, float)) and isinstance(perim, (int, float))
                and abs(gross - perim) <= 0.05):
            continue          # the stated gross is not the holed room's perimeter: nothing undrawn to add
        for i, ring in enumerate(holes):
            if not (isinstance(ring, list) and len(ring) >= 3 and all(_pair(v) for v in ring)):
                continue
            origin = {k: v for k, v in run["origin"].items() if k not in ("derived", "proposed_verts_norm")}
            out.append({"id": f"{run.get('id')}-wrap{i + 1}", "sheet_id": run.get("sheet_id"),
                        "condition_id": run.get("condition_id"), "measure_role": "linear",
                        "verts_norm": [list(v) for v in ring] + [list(ring[0])],
                        "origin": {**origin, "method": "imported_hole_wrap",
                                   "derived": {"from_shape_id": parent.get("id"), "wrap_of": run.get("id"), "hole": i}},
                        **({"label": run["label"]} if run.get("label") else {})})
    return out


def _pair(v) -> bool:
    return isinstance(v, list) and len(v) == 2 and all(isinstance(c, (int, float)) and not isinstance(c, bool)
                                                       and math.isfinite(c) for c in v)


def _markup_drawable(m: dict) -> bool:
    """Whether TakeoffCanvas can draw markup `m` (its render branches by type read these fields unguarded): a
    highlight's pts, a cloud's rect, a callout's target + at, an arrow's / dimension's from + to, any other type's
    at. An image is guarded by the canvas itself; a Premium annotation-style markup draws through its own renderer."""
    if m.get("annotation_style") or m.get("type") == "image":
        return True
    t = m.get("type")
    if t == "highlight":
        return isinstance(m.get("pts"), list) and all(_pair(x) for x in m["pts"])
    if t == "cloud":
        return isinstance(m.get("rect"), list) and len(m["rect"]) == 2 and all(_pair(x) for x in m["rect"])
    if t == "callout":
        return _pair(m.get("target")) and _pair(m.get("at"))
    if t in ("arrow", "dimension"):
        return _pair(m.get("from")) and _pair(m.get("to"))
    return _pair(m.get("at"))


def _sheet_key(v):
    """Premium's sheet key: a plan's first page is the file name alone ("A101.pdf"), page n is "A101.pdf#n"."""
    return v[:-2] if isinstance(v, str) and v.endswith("#1") and not v.endswith("##1") else v


def _normalize_sheet_ids(doc: dict, extras: dict) -> int:
    """Every sheet reference in the document in Premium's key form. Two sheet entries that become the same key keep
    the first; the other is kept in extras. Returns how many references changed."""
    n = 0
    for key in ("sheets", "shapes", "markups", "approvals", "stitches", "scale_reads", "rejected_proposals"):
        for item in doc.get(key) or []:
            if not isinstance(item, dict):
                continue
            for f in ("sheet_id", "sheet", "from_sheet", "to_sheet"):
                if f in item and _sheet_key(item[f]) != item[f]:
                    item[f] = _sheet_key(item[f]); n += 1
            for member in item.get("members") or [] if isinstance(item.get("members"), list) else []:
                if isinstance(member, dict) and _sheet_key(member.get("key")) != member.get("key"):
                    member["key"] = _sheet_key(member["key"]); n += 1
            if isinstance(item.get("sheets"), list):
                fixed = [_sheet_key(x) for x in item["sheets"]]
                n += sum(1 for a, b in zip(fixed, item["sheets"]) if a != b)
                item["sheets"] = fixed
    for key in ("sheet_tabs", "sheet_group", "last_group"):
        if isinstance(doc.get(key), list):
            fixed = [_sheet_key(x) for x in doc[key]]
            n += sum(1 for a, b in zip(fixed, doc[key]) if a != b)
            doc[key] = fixed
    for key in ("sheet_levels", "sheet_names"):
        if isinstance(doc.get(key), dict):
            out = {}
            for k, v in doc[key].items():
                nk = _sheet_key(k)
                n += nk != k
                if nk in out:
                    extras.setdefault("duplicate_sheet_entries", {}).setdefault(key, {})[k] = v
                else:
                    out[nk] = v
            doc[key] = out
    if isinstance(doc.get("sheets"), list):
        seen, kept = set(), []
        for item in doc["sheets"]:
            sid = item.get("sheet_id") if isinstance(item, dict) else None
            if sid is not None and sid in seen:
                extras.setdefault("duplicate_sheet_entries", {}).setdefault("sheets", []).append(item)
                continue
            seen.add(sid)
            kept.append(item)
        doc["sheets"] = kept
    return n


_DATA_URI = re.compile(r"^data:([a-z0-9.+-]+/[a-z0-9.+-]+)?(;[a-z0-9=.+-]+)*;base64,", re.I)


def _fit_cap(m: Mapped) -> None:
    """A document over the annotations cap gets its inline images (data: URIs) moved to project files, replaced by
    "oss-file:<name>" (oss_extras.inline_files lists each one). Still over: an ImportFailure that says so."""
    size = len(json.dumps(m.doc))
    if size <= MAX_ANN_BYTES:
        return
    moved = {}

    def walk(v, path):
        if isinstance(v, str) and len(v) >= INLINE_FILE_MIN and _DATA_URI.match(v):
            mt = _DATA_URI.match(v)
            mime = (mt.group(1) or "application/octet-stream").lower()
            try:
                data = base64.b64decode(v[mt.end():], validate=False)
            except (ValueError, base64.binascii.Error):
                return v
            ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp",
                   "image/svg+xml": ".svg", "application/pdf": ".pdf"}.get(mime, ".bin")
            name = hashlib.sha256(data).hexdigest()[:24] + ext
            m.files[name] = data
            moved[path] = {"file": f"takeoff_canvas/oss_files/{name}", "mime": mime, "bytes": len(data)}
            return f"oss-file:{name}"
        if isinstance(v, list):
            return [walk(x, f"{path}/{i}") for i, x in enumerate(v)]
        if isinstance(v, dict):
            return {k: walk(x, f"{path}/{k}") for k, x in v.items()}
        return v

    m.doc = walk(m.doc, "")
    if moved:
        m.extras["inline_files"] = moved
        m.notes.append(f"{len(moved)} inline image(s) were moved to project files to fit the 8 MB takeoff limit.")
    if len(json.dumps(m.doc)) > MAX_ANN_BYTES:
        raise ImportFailure(f"Couldn't import this project: its takeoff is {size / 2**20:.1f} MB, over the "
                            f"{MAX_ANN_BYTES // 2**20} MB limit even with its images moved out.")


# ── estimate: what of a source document maps onto model.json ──────────────────

# OpenTakeoff's markups (web/src/lib/estimate.js priceEstimate), in order: sales tax = tax_pct of MATERIAL cost;
# overhead = overhead_pct of cost (material + labor + tax); profit on cost + overhead, as a markup (x p) or a margin
# (/(1 - p)). There are no labor / material margins and no freight. Premium's markup stack expresses exactly that order
# (markup.rollup: a tax on cost carried in the material, then "sell" steps over the work's selling price, which then
# holds material + labor + tax, then + overhead), so the project carries the estimator's own markups as a stack with
# Premium's margins and freight at 0. The tax is figured the same; it prints inside the material, not as its own row. A margin converts to the markup that
# equals it (p / (1 - p)); one of 50 % or more is past the stack's 100 % step limit and is kept for review.
_MODEL_SCALARS = ("currency", "units_system")
_TEXT_LISTS = ("inclusions", "exclusions")          # bid_proposal: plain text, one item per line; Premium: a list


def _pct(v) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return 0.0
    return n if math.isfinite(n) and n >= 0 else 0.0


def markup_stack_for(settings: dict) -> tuple[dict | None, str]:
    """(model fields carrying OpenTakeoff's estimate_settings as a Premium markup stack, note). None when they cannot
    be carried exactly (the note says why)."""
    from modules.estimator_guide.model import COST_CATEGORIES
    import markup
    tax, overhead, profit = _pct(settings.get("tax_pct")), _pct(settings.get("overhead_pct")), _pct(settings.get("profit_pct"))
    mode = settings.get("profit_mode") if settings.get("profit_mode") in ("markup", "margin") else "markup"
    if mode == "margin":
        if profit >= 50:
            return None, (f"a {profit:g}% profit margin is a {profit / (100 - profit) * 100:.4g}% markup, past the 100% "
                          "a markup step can carry") if profit < 100 else f"a {profit:g}% margin can't be priced"
        profit_markup = float(repr(profit / (100 - profit) * 100)) if profit else 0.0
    else:
        profit_markup = profit
    for name, value in (("tax_pct", tax), ("overhead_pct", overhead), ("profit_pct", profit_markup)):
        if value > 100:
            return None, f"{name} {value:g}% is past the 100% a markup step can carry"
    # the work the markups apply to: every category but "other", which carries only the import's rounding line
    work = [c for c in COST_CATEGORIES if c != "other"]
    stack = markup.normalize_stack([
        # tax_pct of material COST, carried in the material (so overhead, figured next, is taken of material + labor +
        # tax, as estimate.js takes it of its cost)
        {"id": "tax", "kind": "tax", "name": "Sales tax", "categories": ["material"], "basis": markup.TAX_IN_COST, "rate_pct": tax},
        {"id": "overhead", "kind": "sell", "name": "Overhead", "categories": work, "basis": "sell", "rate_pct": overhead},
        {"id": "profit", "kind": "sell", "name": "Profit" if mode == "markup" else f"Profit ({profit:g}% margin)",
         "categories": work, "basis": "sell", "rate_pct": profit_markup},
    ])
    fields = {"markup_stack": stack, "labor_margin_pct": 0.0, "material_margin_pct": 0.0, "margin_pct": 0.0,
              "freight_rate_pct": 0.0, "tax_rate_pct": tax, "tax_basis": markup.TAX_IN_COST, "overhead_pct": overhead,
              "profit_pct": profit_markup, "contingency_pct": 0.0, "bond_pct": 0.0, "round_to": 0.0,
              "escalation_pct": 0.0, "equipment_margin_pct": 0.0, "subcontract_margin_pct": 0.0,
              "rounding_method": "per_line"}   # each line to the cent, each markup to the cent: estimate.js's rounding
    return fields, ""


def oss_markups(material: float, labor: float, settings: dict) -> dict:
    """OpenTakeoff's own markup arithmetic (estimate.js priceEstimate, money to the cent at every step) — the reference
    the imported stack is checked against."""
    r2 = round2   # num.js round2, at every step, as estimate.js does
    tax_p, oh_p, pr_p = _pct(settings.get("tax_pct")), _pct(settings.get("overhead_pct")), _pct(settings.get("profit_pct"))
    material, labor = r2(material), r2(labor)
    tax = r2(material * tax_p / 100)
    cost = r2(material + labor + tax)
    overhead = r2(cost * oh_p / 100)
    base = r2(cost + overhead)
    if settings.get("profit_mode") == "margin":
        profit = 0.0 if pr_p >= 100 else r2(base / (1 - pr_p / 100) - base)
    else:
        profit = r2(base * pr_p / 100)
    return {"material": material, "labor": labor, "tax": tax, "cost": cost, "overhead": overhead, "profit": profit,
            "total": r2(base + profit)}


# ── OpenTakeoff's own estimate, ported exactly (web/src/lib/totals.js conditionTotals + estimate.js priceEstimate) ──
# Both read only the stored `computed` quantities and the condition's pricing, never geometry, so the port is a few
# dozen lines. It is how the import knows each OSS line's order / measured quantity and cost; the lines are then carried
# onto the Premium estimate as typed lines (model.addons) at those quantities and rates, and the markups as the stack
# above, so the imported estimate totals what the open-source app totals.

_EPS = 2.220446049250313e-16
PRICE_UNITS = ("SF", "SY", "LF", "EA")


def round2(n) -> float:
    """num.js round2: Math.round((n + Number.EPSILON) * 100) / 100 (ties toward +infinity, like Math.round)."""
    y = (float(n) + _EPS) * 100
    r = math.floor(y)
    return (r + 1 if y - r >= 0.5 else r) / 100


def _js_number(v) -> float:
    """JS Number(v) || 0 for the values a record holds."""
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(v) else 0.0
    if isinstance(v, str):
        t = v.strip()
        if not t:
            return 0.0
        try:
            n = float(t)
        except ValueError:
            return 0.0
        return n if math.isfinite(n) else 0.0
    return 0.0


def _price_value(v):
    """estimate.js priceValue: null for null / undefined / "" / a boolean; otherwise Number(v) when finite and >= 0."""
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        n = float(v)
    elif isinstance(v, str):
        t = v.strip()
        try:
            n = float(t) if t else 0.0
        except ValueError:
            return None
    else:
        return None
    return n if math.isfinite(n) and n >= 0 else None


def _item_rule(m) -> str:
    return "each" if (m or {}).get("rule") == "each" else "coverage"


def oss_condition_totals(conditions: list, shapes: list) -> tuple[list[dict], bool]:
    """totals.js conditionTotals(conditions, shapes) with no roll-layout context. Returns (rows, uses_seams): a
    supporting row on basis "seam_lf" reads 0 here, as in totals.js without the figured roll layout."""
    rows, uses_seams = [], False
    for c in conditions:
        if not isinstance(c, dict):
            continue
        mult = _js_number(c.get("multiplier")) or 1
        waste = max(0.0, _js_number(c.get("waste_pct")))
        w = 1 + waste / 100
        cs = [x for x in shapes if isinstance(x, dict) and x.get("condition_id") == c.get("id")]
        floor = wall = border = lf = ea = 0.0
        for x in cs:
            cp = x.get("computed") if isinstance(x.get("computed"), dict) else {}
            role = x.get("measure_role")
            if role == "deduct":
                if not x.get("cuts_shape_id"):
                    floor -= _js_number(cp.get("area_sf"))
            elif role == "floor_area":
                floor += _js_number(cp.get("area_sf"))
            elif role == "surface_area":
                wall += _js_number(cp.get("area_sf"))
            elif role == "linear":
                lf += _js_number(cp.get("perimeter_lf")); border += _js_number(cp.get("area_sf"))
            elif role == "count":
                ea += _js_number(cp.get("count")) or 1
        floor *= mult; wall *= mult; border *= mult; lf *= mult; ea *= mult
        total = floor + wall + border
        materials = []
        for m in c.get("materials") or []:
            if not (isinstance(m, dict) and m.get("name")):
                continue
            per = max(0.0, _js_number(m.get("per")))
            basis = m.get("basis") or "area"
            if basis == "seam_lf":
                uses_seams = True
            basis_val = lf if basis == "linear" else ea if basis == "count" else 0.0 if basis == "seam_lf" else total
            item_waste = max(0.0, _js_number(m.get("waste_pct")))
            raw = 0.0 if not per > 0 else (basis_val * per if _item_rule(m) == "each" else basis_val / per)
            q = raw * (1 + item_waste / 100)
            q = round2(q) if m.get("round") is False else math.ceil(q - 1e-9)
            materials.append({"name": m["name"], "unit": m.get("unit") or "", "per": per, "basis": basis,
                              "basis_qty": round2(basis_val), "qty": q, "rule": _item_rule(m), "waste_pct": item_waste})
        rows.append({"id": c.get("id"), "finish_tag": c.get("finish_tag"), "shape_count": len(cs),
                     "floor_sf": round2(floor), "wall_sf": round2(wall), "border_sf": round2(border), "lf": round2(lf),
                     "ea": ea, "total_sf": round2(total), "total_sf_net": round2(total * w), "lf_net": round2(lf * w),
                     "sy_net": round2(total * w / 9), "materials": materials})
    return rows, uses_seams


def _default_price_unit(row) -> str:
    if (row.get("total_sf") or 0) > 0:
        return "SF"
    if (row.get("lf") or 0) > 0:
        return "LF"
    if (row.get("ea") or 0) > 0:
        return "EA"
    return "SF"


_KIND = {"SF": "area", "SY": "area", "LF": "length", "EA": "count"}


def _line_units(row, main_unit) -> list[str]:
    main = main_unit if main_unit in PRICE_UNITS else _default_price_unit(row)
    out = [main]
    for kind, unit, has in (("area", "SF", (row.get("total_sf") or 0) > 0), ("length", "LF", (row.get("lf") or 0) > 0),
                            ("count", "EA", (row.get("ea") or 0) > 0)):
        if has and kind != _KIND[main]:
            out.append(unit)
    return out


def _optional_line(row, unit, main) -> bool:
    if main or not (row.get("border_sf") or 0) > 0:
        return False
    if unit == "LF":
        return True
    if _KIND[unit] == "area":
        return not (row.get("floor_sf") or 0) > 0 and not (row.get("wall_sf") or 0) > 0
    return False


def _price_quantities(row, unit) -> tuple[float, float]:
    if unit == "SY":
        return row.get("sy_net") or 0, round2((row.get("total_sf") or 0) / 9)
    if unit == "LF":
        return row.get("lf_net") or 0, row.get("lf") or 0
    if unit == "EA":
        return row.get("ea") or 0, row.get("ea") or 0
    return row.get("total_sf_net") or 0, row.get("total_sf") or 0


def _sanitize_pricing(p) -> dict:
    if not isinstance(p, dict):
        return {}
    out = {}
    if p.get("unit") in PRICE_UNITS:
        out["unit"] = p["unit"]
    for k in ("material", "labor"):
        v = _price_value(p.get(k))
        if v is not None:
            out[k] = v
    by = {}
    if isinstance(p.get("by_unit"), dict):
        for u in PRICE_UNITS:
            src = p["by_unit"].get(u)
            pair = {k: _price_value(src.get(k)) for k in ("material", "labor")} if isinstance(src, dict) else {}
            pair = {k: v for k, v in pair.items() if v is not None}
            if pair:
                by[u] = pair
    if by:
        out["by_unit"] = by
    return out


def oss_price_estimate(raw: dict) -> dict:
    """estimate.js priceEstimate over totals.js conditionTotals for an OpenTakeoff takeoff document: its lines
    (each with order / measured quantity, rates and cents) and its totals."""
    conditions = [c for c in raw.get("conditions") or [] if isinstance(c, dict)]
    rows, uses_seams = oss_condition_totals(conditions, [x for x in raw.get("shapes") or [] if isinstance(x, dict)])
    by_id = {c.get("id"): c for c in conditions}
    lines = []
    for row in rows:
        if not row["shape_count"] > 0:
            continue
        c = by_id.get(row["id"]) or {}
        pricing = _sanitize_pricing(c.get("pricing"))
        src_materials = [m for m in c.get("materials") or [] if isinstance(m, dict) and m.get("name")]
        for li, unit in enumerate(_line_units(row, pricing.get("unit"))):
            main = li == 0
            rates = pricing if main else (pricing.get("by_unit") or {}).get(unit, {})
            mq, lq = _price_quantities(row, unit)
            mr, lr = rates.get("material"), rates.get("labor")
            items = []
            if main:
                for i, m in enumerate(row["materials"]):
                    src = src_materials[i] if i < len(src_materials) else {}
                    price, labor = _price_value(src.get("price")), _price_value(src.get("labor_price"))
                    per = m["per"]
                    labor_qty = round2(m["basis_qty"] * per if m["rule"] == "each" else m["basis_qty"] / per) if per > 0 else 0
                    items.append({"name": m["name"], "unit": m["unit"], "qty": m["qty"], "price": price,
                                  "cost": 0 if price is None else round2(m["qty"] * price), "labor_qty": labor_qty,
                                  "labor_rate": labor, "labor_cost": 0 if labor is None else round2(labor_qty * labor),
                                  "priced": price is not None or not m["qty"] > 0})
            optional = _optional_line(row, unit, main)
            missing = ([] if mr is not None or optional else ["material"]) + ([] if lr is not None or optional else ["labor"]) + \
                [f"material row: {m['name']}" for m in items if not m["priced"]]
            mc = 0 if mr is None else round2(mq * mr)
            lc = 0 if lr is None else round2(lq * lr)
            ic = round2(sum(m["cost"] for m in items))
            il = round2(sum(m["labor_cost"] for m in items))
            lines.append({"id": row["id"], "finish_tag": row["finish_tag"], "unit": unit, "main": main, "optional": optional,
                          "material_qty": mq, "labor_qty": lq, "material_rate": mr, "labor_rate": lr,
                          "material_cost": mc, "labor_cost": lc, "materials": items, "materials_cost": ic,
                          "materials_labor_cost": il, "total": round2(mc + lc + ic + il), "missing": missing})
    material = round2(sum(l["material_cost"] + l["materials_cost"] for l in lines))
    labor = round2(sum(l["labor_cost"] + l["materials_labor_cost"] for l in lines))
    settings = raw.get("estimate_settings") if isinstance(raw.get("estimate_settings"), dict) else {}
    totals = oss_markups(material, labor, settings)
    return {"lines": lines, **totals, "uses_seams": uses_seams,
            "unpriced": [{"id": l["id"], "unit": l["unit"], "missing": l["missing"]} for l in lines if l["missing"]]}


_ADDON_UNITS = ("ls", "ea", "day", "wk", "mo", "hr", "sf", "sy", "lf")


def oss_estimate_addons(est: dict) -> tuple[list[dict], list[str]]:
    """The OpenTakeoff estimate's priced lines as Premium typed lines (EstimateAddon), each costing exactly what it
    cost there: quantity x rate when this app's line math (printed quantity x printed rate, to the cent) gives the same
    cents, else the line's cents as a lump sum with the quantity and rate in its name."""
    from markup import line_amount
    out, notes = [], []

    def add(key, name, section, qty, unit, rate, cost):
        if rate is None:
            return
        u = str(unit or "").lower()
        if line_amount(qty, rate) == cost:
            if u not in _ADDON_UNITS:     # a package unit (gal, bag, roll) counts as each, named in the line
                name, u = (f"{name} ({unit})" if unit else name), "ea"
            out.append({"id": key, "name": name, "qty": qty, "unit": u, "unit_cost": rate, "section": section,
                        "note": "Imported from OpenTakeoff"})
        else:
            out.append({"id": key, "name": f"{name} — {qty:g} {unit or 'units'} @ {rate:g}", "qty": 1, "unit": "ls",
                        "unit_cost": cost, "section": section, "note": "Imported from OpenTakeoff (carried as a lump sum to keep its cents)"})
    for l in est["lines"]:
        base = re.sub(r"[^a-z0-9]+", "-", f"oss-{l['id']}-{l['unit']}".lower())[:40]
        tag = f"{l['finish_tag'] or 'Condition'} {l['unit']}"
        add(f"{base}-m", f"{tag} material", "material", l["material_qty"], l["unit"], l["material_rate"], l["material_cost"])
        add(f"{base}-l", f"{tag} labor", "labor", l["labor_qty"], l["unit"], l["labor_rate"], l["labor_cost"])
        for i, m in enumerate(l["materials"]):
            add(f"{base}-i{i}-m", f"{tag}: {m['name']}", "material", m["qty"], m["unit"], m["price"], m["cost"])
            add(f"{base}-i{i}-l", f"{tag}: {m['name']} labor", "labor", m["labor_qty"], m["unit"], m["labor_rate"], m["labor_cost"])
    if est.get("uses_seams"):
        notes.append("A supporting row priced per seam LF reads 0 seams here (the roll layout that figures seams is not "
                     "imported); its quantity needs the layout redone.")
    if est["unpriced"]:
        notes.append(f"{len(est['unpriced'])} OpenTakeoff estimate line(s) had no price there and have none here.")
    return out, notes


def reconcile_cents(fields: dict, target: float, project_id: str = "oss-import") -> tuple[dict, float]:
    """The carried estimate priced by this app's engine, and — when its exact-decimal rounding of a markup lands a cent
    away from estimate.js's floating-point rounding (a half-cent boundary) — one typed line, "Rounding carried from
    OpenTakeoff", that makes the bid total what the open-source app showed. Returns (fields, the adjustment)."""
    from modules.estimator_guide.model import WorksheetModel
    import pricing

    def total(f):
        m = WorksheetModel.model_validate({"project_id": project_id, **f})
        return round(pricing.price_model(m, {"items": {}, "units": {}, "source": "oss-import"})["totals"]["bid_total"], 2)

    got = total(fields)
    if got == round(target, 2):
        return fields, 0.0
    gap = round(target - got, 2)
    # the line sits in "other", which no markup step takes, so it moves the total by exactly its own cents
    trial = {**fields, "addons": list(fields.get("addons") or []) + [
        {"id": "oss-rounding", "name": "Rounding carried from OpenTakeoff", "qty": 1, "unit": "ls", "unit_cost": gap,
         "section": "other", "note": "estimate.js rounds each markup in floating point; this keeps the imported bid "
                                     "total equal to the OpenTakeoff total"}]}
    if total(trial) == round(target, 2):
        return trial, gap
    return fields, 0.0


def map_estimate(raw: dict, project_id: str, project_name: str) -> tuple[dict | None, dict, list[str]]:
    """(model.json fields or None, {source key: [fields mapped]}, notes). Only fields whose meaning is the same in both
    apps are mapped; the source objects stay whole in oss_extras either way."""
    from modules.estimator_guide.model import WorksheetModel, RFI, ProjectMeta
    fields: dict = {}
    mapped: dict = {}
    notes: list[str] = []
    settings = raw.get("estimate_settings")
    if isinstance(settings, dict):
        for k, v in settings.items():
            if k in _MODEL_SCALARS and isinstance(v, (int, float, str, bool)) and not (isinstance(v, float) and not math.isfinite(v)):
                fields[k] = v
                mapped.setdefault("estimate_settings", []).append(k)
        if any(k in settings for k in ("tax_pct", "overhead_pct", "profit_pct", "profit_mode")):
            stack, why = markup_stack_for(settings)
            if stack:
                fields.update(stack)
                mapped.setdefault("estimate_settings", []).extend(
                    k for k in ("tax_pct", "overhead_pct", "profit_pct", "profit_mode") if k in settings)
                notes.append("OpenTakeoff markups carried in their own order (tax on material cost, then overhead, then "
                             "profit); this app's labor/material margins and freight are 0 on this project.")
            else:
                notes.append(f"OpenTakeoff markups kept for review, not applied: {why}.")
    proposal = raw.get("bid_proposal")
    if isinstance(proposal, dict):
        for k in _TEXT_LISTS:
            v = proposal.get(k)
            if isinstance(v, str) and v.strip():
                fields[k] = [line.strip(" \t-•*") for line in v.splitlines() if line.strip(" \t-•*")]
                mapped.setdefault("bid_proposal", []).append(k)
            elif isinstance(v, list) and all(isinstance(x, str) for x in v):
                fields[k] = list(v)
                mapped.setdefault("bid_proposal", []).append(k)
        rest = [k for k in ("scope_note", "valid_days") if proposal.get(k) not in (None, "", [])]
        if proposal.get("itemized") is False:
            rest.append("itemized: off")
        if rest:
            notes.append(f"Proposal {', '.join(rest)} kept for review: this app has no per-project field that prints "
                         "them the same way (validity is the company's, from the send date).")
    # the priced estimate: every line the open-source app priced, at its own quantity, rate and cents
    est = oss_price_estimate(raw)
    addons, addon_notes = oss_estimate_addons(est)
    if addons:
        fields["addons"] = addons
        mapped["condition_pricing"] = sorted({str(l["finish_tag"] or l["id"]) for l in est["lines"]
                                              if l["material_rate"] is not None or l["labor_rate"] is not None
                                              or any(m["price"] is not None or m["labor_rate"] is not None for m in l["materials"])})
        notes.extend(addon_notes)
        notes.append(f"The OpenTakeoff estimate (${est['total']:,.2f}) is carried as {len(addons)} typed estimate line(s) at "
                     "its own quantities and prices. Bringing the canvas takeoff into the estimate adds this app's own "
                     "lines beside them: keep one or the other.")
        if "markup_stack" not in fields:
            stack, why = markup_stack_for(settings if isinstance(settings, dict) else {})
            if stack:
                fields.update(stack)
    info = raw.get("client_info")
    if isinstance(info, dict):
        meta = {k: info[k] for k in ProjectMeta.model_fields if isinstance(info.get(k), str)}
        if meta:
            fields["project_meta"] = meta
            mapped["client_info"] = sorted(meta)
    # OpenTakeoff RFI (web/src/lib/rfi.js): {id, number, subject, question, status open|answered|closed|void, to,
    # priority, cost_impact, schedule_impact, date, response, response_date, sheet_id, origin}
    rfis = []
    priority_words = {"urgent": "blocking", "critical": "blocking", "blocking": "blocking", "high": "high",
                      "normal": "high", "medium": "high", "low": "nice_to_have", "nice_to_have": "nice_to_have"}
    for i, r in enumerate(raw.get("rfis") or [] if isinstance(raw.get("rfis"), list) else []):
        if not isinstance(r, dict):
            continue
        title = str(r.get("title") or r.get("subject") or r.get("question") or r.get("text") or "").strip()
        number = r.get("number")
        if isinstance(number, (str, int)) and str(number).strip() and not title.startswith(str(number)):
            title = f"{number} — {title}" if title else str(number)
        status = str(r.get("status") or "open").lower()
        cand = {"id": str(r.get("id") or f"oss-rfi-{i + 1}"), "title": title[:300],
                "rationale": str(r.get("question") or r.get("rationale") or ""),
                "answer": str(r.get("response") or r.get("answer") or ""),
                "status": "resolved" if status in ("answered", "closed", "resolved", "void") else "open",
                "priority": priority_words.get(str(r.get("priority") or "normal").lower(), "high"),
                "sent_to": str(r.get("to") or "")}
        if status in ("answered", "closed", "void"):
            cand["resolved_at"] = str(r.get("response_date") or "")
            cand["resolution_note"] = {"answered": "Answered in OpenTakeoff", "closed": "Closed in OpenTakeoff",
                                       "void": "Voided in OpenTakeoff (withdrawn / not applicable)"}[status]
        try:
            rfis.append(RFI.model_validate(cand).model_dump(mode="json"))
        except ValueError:
            notes.append(f"RFI {cand['id']} could not be read; it is kept for review.")
    if any(isinstance(r, dict) and (r.get("origin") or {}).get("reviewed") is False for r in raw.get("rfis") or []
           if isinstance(raw.get("rfis"), list)):
        notes.append("An RFI the OpenTakeoff assistant drafted was not yet reviewed there; review it before sending.")
    if rfis:
        fields["rfis"] = rfis
        mapped["rfis"] = [r["id"] for r in rfis]
    if not fields:
        return None, mapped, notes
    try:
        WorksheetModel.model_validate({"project_id": project_id, "project_name": project_name, **fields})
    except ValueError as error:
        # one bad value must not cost the rest: drop fields one at a time until it validates
        for k in list(fields):
            try:
                WorksheetModel.model_validate({"project_id": project_id, "project_name": project_name,
                                               **{kk: vv for kk, vv in fields.items() if kk != k}})
            except ValueError:
                continue
            fields.pop(k)
            for src in mapped.values():
                if k in src:
                    src.remove(k)
            notes.append(f"Estimate setting {k} could not be used as-is; it is kept for review.")
            break
        else:
            notes.append(f"The estimate settings could not be read ({str(error)[:120]}); they are kept for review.")
            return None, {}, notes
    return fields, mapped, notes


def map_proposal(raw: dict) -> tuple[dict, list[str]]:
    """Project-record fields from OpenTakeoff's bid_proposal that print the same here: its terms (the proposal's Terms
    and conditions, proposal_export reads record.terms_text first) and an itemized layout (each line with its price)."""
    proposal = raw.get("bid_proposal")
    out: dict = {}
    if not isinstance(proposal, dict):
        return out, []
    if isinstance(proposal.get("terms"), str) and proposal["terms"].strip():
        out["terms_text"] = proposal["terms"].strip()[:8000]
    if proposal.get("itemized") is True:
        import proposal_export
        out["proposal_layout"] = {**proposal_export.clean_layout({}), "detail": "itemized"}
    return out, [k for k, f in (("terms", "terms_text"), ("itemized", "proposal_layout")) if f in out]


# ── the preview ──────────────────────────────────────────────────────────────

def _quantities(doc: dict) -> dict:
    area = linear = count = 0.0
    for s in doc.get("shapes") or []:
        c = s.get("computed") if isinstance(s.get("computed"), dict) else {}
        role = s.get("measure_role") or "floor_area"
        try:
            if role in ("count", "each"):
                count += float(s.get("count") or c.get("count") or 1)
            elif role == "linear":
                linear += float(c.get("perimeter_lf") or s.get("perimeter_lf") or 0)
            elif role == "deduct":
                area -= float(c.get("area_sf") or s.get("area_sf") or 0)
            else:
                area += float(c.get("area_sf") or s.get("area_sf") or 0)
        except (TypeError, ValueError):
            continue
    return {"area_sf": round(area, 2), "linear_lf": round(linear, 2), "count": round(count, 2)}


def _provenance(doc: dict) -> dict:
    out = {"agent": 0, "person": 0, "reviewed": 0, "pending_review": 0}
    for s in doc.get("shapes") or []:
        o = s.get("origin") if isinstance(s.get("origin"), dict) else {}
        actor = str(o.get("actor") or o.get("author") or "")
        out["agent" if actor in ("agent", "ai", "assistant") or o.get("agent") else "person"] += 1
        if o.get("reviewed") is False:
            out["pending_review"] += 1
        elif o.get("reviewed") is True:
            out["reviewed"] += 1
    return out


def _already_imported(draft: ProjectDraft, bundle: Bundle, existing: list[dict]) -> list[dict]:
    """Projects here that came from this same file (same hash and same project in it): the person is told before a second copy is made."""
    sha = draft.source_sha256 or bundle.source_sha256
    if not sha:
        return []
    out = []
    for p in existing:
        src = p.get("imported_from") or {}
        if src.get("sha256") == sha and str(src.get("key", "")) == str(draft.key)[:200]:
            out.append({"project_id": p["id"], "name": p.get("name") or p["id"], "at": src.get("at") or "",
                        "archived": bool(p.get("archived"))})
    return out


def summarize(bundle: Bundle, plan_names_for: Callable[[ProjectDraft], set[str] | None] | None = None) -> dict:
    """What an import WILL do, per project and for the library — nothing written."""
    import store
    existing = store.list_projects()
    projects = []
    for d in bundle.projects:
        names = plan_names_for(d) if plan_names_for else {p.name for p in d.plans}
        try:
            m = map_takeoff(d.takeoff, names)
            err = ""
        except ImportFailure as e:
            m, err = None, str(e)
        doc = m.doc if m else {}
        _, est_mapped, est_notes = map_estimate(d.takeoff, "preview", d.name) if m else (None, {}, [])
        if m:
            est_mapped.setdefault("bid_proposal", []).extend(map_proposal(d.takeoff)[1])
            if not est_mapped["bid_proposal"]:
                est_mapped.pop("bid_proposal")
        projects.append({
            "key": d.key, "name": d.name, "already_imported": _already_imported(d, bundle, existing), "plans": [{"name": p.name, "bytes": p.size, **({"rev": p.meta["rev"]} if "rev" in p.meta else {})} for p in d.plans],
            "conditions": len(doc.get("conditions") or []), "shapes": len(doc.get("shapes") or []),
            "markups": len(doc.get("markups") or []), "approvals": len(doc.get("approvals") or []),
            "held": sum(len(v) for v in (m.held.values() if m else [])),
            "snapshots": len(d.snapshots), "quantities": _quantities(doc), "provenance": _provenance(doc),
            "estimate": est_mapped, "kept_for_review": sorted((m.extras.get("fields") or {}).keys()) if m else [],
            **({"estimate_total": oss_price_estimate(d.takeoff)["total"]} if m and est_mapped.get("condition_pricing") else {}),
            "notes": d.notes + (m.notes if m else []) + (est_notes if m else []), **({"error": err} if err else {}),
        })
    return {"format": bundle.format, "source": bundle.source_name, "projects": projects,
            "library": library_summary(bundle.library), "library_plan": library_plan(bundle.library) if bundle.library else {},
            "notes": bundle.notes}


def library_summary(library: dict) -> dict:
    out = {}
    for k, v in library.items():
        if isinstance(v, list):
            out[k] = len(v)
        elif isinstance(v, dict):
            out[k] = sum(len(x) for x in v.values() if isinstance(x, list)) or len(v)
        else:
            out[k] = 1
    return out


# ── the company library merge ────────────────────────────────────────────────

def _template_condition(t: dict) -> dict:
    look = t.get("look") if isinstance(t.get("look"), dict) else {}
    color = t.get("color") or look.get("color")
    return {"tag": t.get("finish_tag") or t.get("tag") or t.get("name"), "name": t.get("name") or t.get("label") or "",
            "trade": t.get("trade") or "flooring",
            "measure_kind": {"floor_area": "area", "linear": "linear", "count": "count", "each": "count"}.get(
                str(t.get("measure_role") or t.get("measure_kind") or t.get("kind") or "area"),
                str(t.get("measure_kind") or "area")),
            "look": {"color": color, "fill": t.get("fill") or look.get("fill") or color,
                     "hatch": t.get("hatch") or look.get("hatch")},
            "params": t.get("params") if isinstance(t.get("params"), dict) else {},
            "flooring_type": t.get("flooring_type"), "notes": t.get("notes") or t.get("description") or "",
            "source": "import", "source_ref": "OpenTakeoff"}


# ── materials, assemblies and estimating defaults: what has a home in this app ───────────────────────────

_BASIS = {"floor": "area_sf", "area": "area_sf", "linear": "perimeter_lf", "perimeter": "perimeter_lf", "wall": "wall_sf",
          "count": "count", "each": "count"}
_DEFAULT_KEYS = {"tax_pct": "default_tax_rate_pct", "overhead_pct": "default_overhead_pct", "profit_pct": "default_profit_pct"}


def _key(name) -> str:
    return " ".join(str(name or "").casefold().split())


def _num(v, default=0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if x == x and abs(x) != float("inf") else default


def _materials(library: dict) -> list[dict]:
    return [m for m in library.get("material_library") or [] if isinstance(m, dict) and str(m.get("name") or "").strip()]


def _assemblies(library: dict) -> list[dict]:
    return [a for a in library.get("assembly_library") or [] if isinstance(a, dict) and str(a.get("name") or "").strip()]


def _defaults_offer(library: dict) -> dict:
    """The estimating defaults this app can carry, as {setting: new value}, with the company's own value beside each."""
    import settings as settings_mod
    d = library.get("estimating_defaults")
    if not isinstance(d, dict):
        return {}
    cur = settings_mod.get_settings()
    out: dict = {}
    for src, dst in _DEFAULT_KEYS.items():
        if d.get(src) is None:
            continue
        v = _num(d[src], -1)
        if v < 0:
            continue
        if src == "profit_pct" and str(d.get("profit_mode")) == "margin" and v < 100:
            v = round(v / (100 - v) * 100, 4)          # a margin on the price, as the markup on cost this app's profit step is
        out[dst] = {"new": v, "yours": cur.get(dst)}
    if _num(d.get("valid_days"), -1) > 0:
        out["proposal_valid_days"] = {"new": _num(d["valid_days"]), "yours": cur.get("proposal_valid_days")}
    for src, dst in (("inclusions", "standard_inclusions"), ("exclusions", "standard_exclusions")):
        if isinstance(d.get(src), str) and d[src].strip():
            out[dst] = {"new": [x.strip() for x in d[src].splitlines() if x.strip()], "yours": cur.get(dst)}
    if isinstance(d.get("terms"), str) and d["terms"].strip():
        out["terms_text"] = {"new": d["terms"].strip(), "yours": cur.get("terms_text")}
    return out


def library_plan(library: dict) -> dict:
    """What applying a library would do, item by item, before anything is written (the import preview)."""
    import costbook
    book = costbook.load()
    have = {}
    for row in book["items"].values():
        for n in [row.get("name")] + list(row.get("aliases") or []):
            have.setdefault(_key(n), row)
    mats, seen = {"new": [], "exists": []}, set()
    for m in _materials(library):
        k = _key(m["name"])
        if k in seen:
            continue
        seen.add(k)
        if k in have:
            mats["exists"].append({"name": m["name"], "yours": have[k].get("unit_cost"), "theirs": _num(m.get("price"), None) if m.get("price") is not None else None})
        else:
            mats["new"].append({"name": m["name"], "unit": m.get("unit") or "ea", "price": m.get("price")})
    asm = {"new": [], "exists": [], "needs_materials": []}
    import company_library as lib
    have_asm = {_key(t.get("name")) for t in lib.list_templates("assembly") if not t.get("builtin")}
    mat_names = {_key(m["name"]) for m in _materials(library)} | set(have)
    for a in _assemblies(library):
        if _key(a["name"]) in have_asm:
            asm["exists"].append(a["name"])
            continue
        missing = sorted({str(i.get("name")) for i in a.get("items") or [] if isinstance(i, dict) and _key(i.get("name")) not in mat_names})
        (asm["needs_materials"] if missing or not a.get("items") else asm["new"]).append(
            {"name": a["name"], "missing": missing} if missing or not a.get("items") else a["name"])
    names = {}
    st = library.get("stamp_library")
    if isinstance(st, dict):
        names["stamp_library"] = [str(x.get("name")) for k in ("stamps", "sets") for x in (st.get(k) or []) if isinstance(x, dict) and x.get("name")]
    cp = library.get("company_profiles")
    if isinstance(cp, dict):
        names["company_profiles"] = [str(x.get("name")) for x in (cp.get("profiles") or []) if isinstance(x, dict) and x.get("name")]
    return {"materials": mats, "assemblies": asm, "defaults": _defaults_offer(library), "kept_names": names}


def _apply_materials(library: dict, by: str, report: dict) -> dict[str, str]:
    """Add the materials this cost library lacks (matched by name or alias: never overwritten). Returns name key -> item id."""
    import costbook
    ids: dict[str, str] = {}
    book = costbook.load()
    for row in book["items"].values():
        for n in [row.get("name")] + list(row.get("aliases") or []):
            ids.setdefault(_key(n), row["id"])
    for m in _materials(library):
        k = _key(m["name"])
        if k in ids:
            if m.get("name") not in report["kept_existing"].get("material_library", []):
                report["kept_existing"].setdefault("material_library", []).append(m["name"])
            continue
        raw = {"name": str(m["name"]).strip()[:200], "category": "material", "unit": str(m.get("unit") or "ea")[:20],
               "unit_cost": _num(m.get("price")), "coverage": _num(m.get("per"), 0) or None}
        item_id = costbook._id_for_name(costbook.load(), "items", raw["name"])
        try:
            row = costbook.put("items", item_id, raw, by=by)
        except Exception as e:   # noqa: BLE001 — one bad row is named, the rest still land
            report["failed"].setdefault("material_library", []).append(f"{m.get('name')}: {getattr(e, 'message', e)}")
            continue
        ids[k] = row["id"]
        report["added"].setdefault("material_library", []).append(row["name"])
    return ids


def _apply_assemblies(library: dict, ids: dict[str, str], by: str, report: dict) -> None:
    import company_library as lib
    have = {_key(t.get("name")) for t in lib.list_templates("assembly") if not t.get("builtin")}
    for a in _assemblies(library):
        name = str(a["name"]).strip()
        if _key(name) in have:
            report["kept_existing"].setdefault("assembly_library", []).append(name)
            continue
        comps, missing = [], []
        for it in a.get("items") or []:
            if not isinstance(it, dict):
                continue
            ref = ids.get(_key(it.get("name")))
            if not ref:
                missing.append(str(it.get("name")))
                continue
            comps.append({"item": str(it["name"])[:200], "unit": str(it.get("unit") or "ea"), "role": "sundry", "cost_category": "material",
                          "cost_item_ref": ref, "basis": _BASIS.get(str(it.get("basis") or "area"), "area_sf"),
                          **({"coverage": _num(it.get("per"))} if _num(it.get("per")) > 0 else {}),
                          **({"notes": str(it["note"])[:200]} if it.get("note") else {})})
        if missing or not comps:
            report["failed"].setdefault("assembly_library", []).append(
                f"{name}: needs the material(s) {', '.join(missing) or '(none listed)'} in the cost library")
            continue
        try:
            lib.save_template("assembly", {"name": name[:80], "trade": "flooring", "measure_kind": "area", "components": comps,
                                           "description": "Imported from OpenTakeoff"}, by=by)
            report["added"].setdefault("assembly_library", []).append(name)
        except lib.LibraryError as e:
            report["failed"].setdefault("assembly_library", []).append(f"{name}: {e.message}")


def _apply_defaults(library: dict, report: dict) -> None:
    import settings as settings_mod
    offer = _defaults_offer(library)
    if offer:
        settings_mod.update_settings(**{k: v["new"] for k, v in offer.items()})
        report["added"].setdefault("estimating_defaults", []).extend(sorted(offer))



def merge_library(library: dict, *, by: str, source: str, apply: dict | None = None) -> dict:
    """Merge an open-source library into the company library. Existing items are never overwritten: a template whose
    trade + tag (or assembly name) is already in the library keeps yours, and the imported one is kept for review.
    Categories Premium has no place for yet are kept verbatim in library/oss_profile.json. Returns the report."""
    import company_library as lib
    import condition_library
    report: dict = {"added": {}, "kept_existing": {}, "kept_for_review": {}, "failed": {}}
    review: dict = {}
    for t in library.get("condition_templates") or []:
        if not isinstance(t, dict):
            continue
        cand = _template_condition(t)
        try:
            clean = condition_library.normalize(cand)
        except lib.LibraryError as e:
            review.setdefault("condition_templates", []).append(t)
            report["failed"].setdefault("condition_templates", []).append(f"{cand.get('tag')}: {e.message}")
            continue
        key = condition_library.entry_key(clean["trade"], clean["tag"])
        if any(condition_library.entry_key(r.get("trade"), r.get("tag")) == key for r in condition_library.list_entries()):
            review.setdefault("condition_templates", []).append(t)
            report["kept_existing"].setdefault("condition_templates", []).append(clean["tag"])
            continue
        entry, action = condition_library.save(cand, by=by)
        report["added"].setdefault("condition_templates", []).append(entry["tag"])
        # what the template carried that a Premium condition template has no field for
        rest = {k: v for k, v in t.items() if k not in ("finish_tag", "tag", "name", "trade", "measure_role", "measure_kind",
                                                     "kind", "color", "fill", "hatch", "look", "params", "flooring_type",
                                                     "notes", "description", "label")}
        if rest:
            review.setdefault("condition_template_details", {})[entry["id"]] = rest
    # OpenTakeoff assemblies (web/src/lib/assemblies.js) are recipes of named material rows {name, unit, per, basis,
    # rule, waste_pct} with no cost-library item behind them; this app's assemblies price through cost items, so they
    # are kept for review (with every row) rather than turned into assemblies that price nothing.
    apply = apply or {}
    material_ids: dict[str, str] = {}
    if apply.get("materials") and _materials(library):
        material_ids = _apply_materials(library, by, report)
    if apply.get("assemblies") and _assemblies(library):
        if not material_ids:     # materials this file did not bring (or were not asked for) may already be in the cost library
            import costbook
            for row in costbook.load()["items"].values():
                for n in [row.get("name")] + list(row.get("aliases") or []):
                    material_ids.setdefault(_key(n), row["id"])
        _apply_assemblies(library, material_ids, by, report)
    if apply.get("defaults") and isinstance(library.get("estimating_defaults"), dict):
        _apply_defaults(library, report)
    handled = {"material_library": "materials", "assembly_library": "assemblies", "estimating_defaults": "defaults"}
    for k, v in library.items():
        if k == "condition_templates":
            continue
        review[k] = v                                  # everything stays in oss_profile.json, applied or not
        if k in handled and apply.get(handled[k]):
            continue                                   # it has a home now: the report says what was added and kept
        report["kept_for_review"][k] = library_summary({k: v})[k]
    names = library_plan(library)["kept_names"]
    if names:
        report["kept_names"] = names
    if review:
        p = lib.root() / "oss_profile.json"
        current = lib._read_json(p, {})
        current = current if isinstance(current, dict) else {}
        imports = current.get("imports") if isinstance(current.get("imports"), list) else []
        imports.append({"imported_at": _now(), "by": by, "source": source, "library": review})
        lib._write_json(p, {"schema": "opentakeoff.oss_profile_import.v1", "imports": imports[-50:]})
    return {k: v for k, v in report.items() if v}


# ── the writer ───────────────────────────────────────────────────────────────

def _extras_path(project_id: str) -> Path:
    import store
    return store.PROJECTS_DIR / project_id / "takeoff_canvas" / EXTRAS_NAME


def read_extras(project_id: str) -> dict:
    p = _extras_path(project_id)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text())
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def write_extras(project_id: str, data: dict) -> None:
    from collab import workspace
    p = _extras_path(project_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    workspace.atomic_write(p, json.dumps(data, indent=1, default=str).encode())


def _opens(path: Path) -> bool:
    """Whether the PDF can be opened at all (a plan cut off mid-file in an old backup starts with %PDF but never opens)."""
    import pdfdoc
    try:
        doc = pdfdoc.open_pdf(str(path))
        try:
            return len(doc) > 0
        finally:
            close = getattr(doc, "close", None)
            if close:
                close()
    except Exception:   # noqa: BLE001 — any reader failure means "cannot be opened"
        return False


def _write_plan(plan: PlanSource, source_dir: Path) -> dict:
    import upload_limits
    from collab import workspace
    dest = source_dir / plan.name
    size = plan.copy_to(dest)
    with open(dest, "rb") as f:
        if not f.read(4).startswith(b"%PDF"):
            dest.unlink(missing_ok=True)
            raise ImportFailure(f"Couldn't import: {plan.name} is not a PDF.")
    if plan.origin != "plans/":            # an .otk plan already went through upload_limits.extract_archive
        upload_limits.check_expansion(dest, size)
        if workspace.enabled():
            workspace.write_bytes(dest, dest.read_bytes())
    meta = {k: v for k, v in plan.meta.items() if not k.startswith("oss_")}
    entry = project_archive.plan_entry(plan.name, size, project_archive.file_sha256(dest), meta)
    entry["imported_from"] = plan.origin or "import"
    if not _opens(dest):
        entry["unreadable"] = True        # kept exactly as the file had it: the person's only copy may be this one
    for k in ("oss_hash", "oss_ts"):
        if plan.meta.get(k) not in (None, ""):
            entry[k] = plan.meta[k]
    return entry


def _materialize_binaries(doc_or_extras, draft: ProjectDraft, files_dir: Path, moved: dict):
    """Binary values (BinRef objects already turned into {oss_binary: path}) copied into the project's files, the
    reference rewritten to the stored file."""
    def walk(v):
        if isinstance(v, dict) and isinstance(v.get("oss_binary"), str) and v["oss_binary"] in draft.binaries:
            path = v["oss_binary"]
            if path not in moved:
                data = draft.binaries[path]()
                name = hashlib.sha256(data).hexdigest()[:24] + (Path(path).suffix or ".bin")
                files_dir.mkdir(parents=True, exist_ok=True)
                (files_dir / name).write_bytes(data)
                moved[path] = f"takeoff_canvas/oss_files/{name}"
            return {**v, "stored_as": moved[path]}
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v
    return walk(doc_or_extras)


def commit_project(draft: ProjectDraft, user: dict, *, source_name: str, fmt: str, source_sha256: str = "") -> dict:
    """Write one draft as a NEW Premium project. Any failure removes the half-made project and raises."""
    import main
    import metering
    import store
    from deps import acting_name
    plan_names = {p.name for p in draft.plans}
    mapped = map_takeoff(draft.takeoff, plan_names)
    takeoff = mapped.doc
    facts = draft.facts
    rec = store.create_project(draft.name[:200] or "Imported job", str(facts.get("gc") or ""), str(facts.get("market") or ""),
                               main._iso_bid_date(str(facts.get("bid_due_date") or "")),
                               **{store.IMPORTING: True})   # swept at start if the app dies before the end
    pid = rec["id"]
    try:
        if acting_name(user):
            rec = store.update_project(pid, owner=acting_name(user))
        if facts.get("work_packages"):
            rec = store.update_project(pid, **{k: facts[k] for k in ("work_packages", "active_work_package_id",
                                                                     "work_package_version") if k in facts})
        elif not any(isinstance(c, dict) and not c.get("trade") for c in takeoff.get("conditions") or []):
            packages = main._company_packages()
            if packages:
                rec = store.update_project(pid, **packages)
        source_dir = store.PROJECTS_DIR / pid / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        saved, lost = [], []
        for plan in draft.plans:
            try:
                saved.append(_write_plan(plan, source_dir))
            except (ImportFailure, project_archive.ArchiveError) as e:
                (source_dir / plan.name).unlink(missing_ok=True)      # nothing half-written is left behind
                lost.append((plan.name, str(e)))
        if lost:
            # a plan the file could not give (missing from the backup, failed its checksum, not a PDF) does not cost the person
            # the project: it is imported without that plan and the shapes drawn on it wait for the PDF, as in a takeoff export
            mapped = map_takeoff(draft.takeoff, {e["name"] for e in saved})
            takeoff = mapped.doc
            for name, why in lost:
                mapped.notes.append(f"{name} could not be read from the file ({why.replace('Couldn' + chr(39) + 't import: ', '')}); "
                                    "the project was imported without it. What was drawn on it is kept and returns when the plan "
                                    "is uploaded under the same name.")
        for entry in saved:
            if entry.get("unreadable"):
                mapped.notes.append(f"{entry['name']} could not be opened: the file in the import is damaged (cut off or corrupt). "
                                    "It was kept exactly as it came, and what was drawn on it is kept; upload a good copy "
                                    "of the plan under the same name to see it.")
        estimate, est_mapped, est_notes = map_estimate(draft.takeoff, pid, draft.name)
        proposal_fields, proposal_mapped = map_proposal(draft.takeoff)
        if proposal_mapped:
            est_mapped.setdefault("bid_proposal", []).extend(proposal_mapped)
            rec = store.update_project(pid, **proposal_fields)
        info = draft.takeoff.get("client_info") if isinstance(draft.takeoff.get("client_info"), dict) else {}
        gc = next((info[k] for k in ("gc", "general_contractor", "company", "client") if isinstance(info.get(k), str) and info[k].strip()), "")
        rec = store.update_project(pid, source_files=saved, **({"gc": gc.strip()[:200]} if gc and not rec.get("gc") else {}),
                                   imported_from={"format": fmt, "file": Path(source_name).name[:200], "key": str(draft.key)[:200],
                                                  "at": _now(),
                                                  **({"sha256": draft.source_sha256 or source_sha256}
                                                     if (draft.source_sha256 or source_sha256) else {})})
        files_dir = store.PROJECTS_DIR / pid / "takeoff_canvas" / "oss_files"
        for name, data in mapped.files.items():
            files_dir.mkdir(parents=True, exist_ok=True)
            (files_dir / name).write_bytes(data)
        moved: dict = {}
        takeoff = _materialize_binaries(takeoff, draft, files_dir, moved)
        # a scale with no stated origin is the person's own (the canvas's rule for a human write); an origin the
        # source states — an agent's unconfirmed scale included — is kept as it was
        main._stamp_scale_origins(takeoff, {}, user)
        with main._ANN_LOCK, metering.exempt("archive import"):
            main._write_annotations(pid, takeoff)
        revisions = []
        for snap in draft.snapshots:
            sm = map_takeoff(snap["payload"], None, label=f"snapshot {snap['name']}")
            payload = _materialize_binaries(sm.doc, draft, files_dir, moved)
            if len(json.dumps(payload)) > MAX_ANN_BYTES:
                mapped.notes.append(f"Snapshot \"{snap['name']}\" is over the 8 MB limit; it is kept in the extras file.")
                mapped.extras.setdefault("snapshots_not_restorable", []).append(snap)
                continue
            r = main._write_revision(pid, snap["name"], payload, saved_by=snap.get("saved_by") or "OpenTakeoff",
                                     imported_from=fmt, source_created_at=snap.get("created_at") or None)
            revisions.append(r["id"])
            if sm.extras:
                mapped.extras.setdefault("snapshot_extras", {})[r["id"]] = sm.extras
            if snap.get("source"):
                mapped.extras.setdefault("snapshot_sources", {})[r["id"]] = snap["source"]
        if estimate:
            from modules.estimator_guide import pipeline
            from modules.estimator_guide.model import WorksheetModel
            if estimate.get("addons"):
                ref_total = oss_price_estimate(draft.takeoff)["total"]
                estimate, adjustment = reconcile_cents(estimate, ref_total, pid)
                if adjustment:
                    est_notes.append(f"A {adjustment:+.2f} rounding line keeps the bid total equal to OpenTakeoff's "
                                     f"${ref_total:,.2f} (the two apps round a markup's half cent differently).")
            model = WorksheetModel.model_validate({"project_id": pid, "project_name": rec.get("name") or draft.name, **estimate})
            pipeline.save_model(pid, model, by=acting_name(user) or "import")
        extras = {"schema": EXTRAS_SCHEMA, "imported_at": _now(), "format": fmt, "source": Path(source_name).name,
                  "source_key": draft.key, **mapped.extras, **_jsonable(draft.extras)}
        if mapped.held:
            extras["held"] = mapped.held
            # the project page offers "Restore waiting shapes" while this is set (restore_held keeps it current)
            store.update_project(pid, touch=False, import_waiting=sum(len(v) for v in mapped.held.values()))
        if est_mapped:
            extras["estimate_mapped"] = est_mapped
        if estimate and estimate.get("addons"):
            ref = oss_price_estimate(draft.takeoff)
            extras["oss_estimate_totals"] = {k: ref[k] for k in ("material", "labor", "tax", "cost", "overhead", "profit", "total")}
        if moved:
            extras["binaries"] = moved
        extras = _materialize_binaries(extras, draft, files_dir, moved)
        write_extras(pid, extras)
        store.finish_import(pid)
    except BaseException:
        store.delete_project(pid)
        raise
    try:
        import plan_index
        if saved:
            plan_index.schedule(pid)
    except Exception:   # noqa: BLE001 — indexing is a background nicety; the import itself landed
        pass
    return {"project_id": pid, "name": rec.get("name"), "plans": len(saved), "conditions": len(takeoff.get("conditions") or []),
            "shapes": len(takeoff.get("shapes") or []), "markups": len(takeoff.get("markups") or []),
            "approvals": len(takeoff.get("approvals") or []), "revisions": len(revisions),
            "held": sum(len(v) for v in mapped.held.values()), "estimate": est_mapped,
            **({"estimate_total": extras["oss_estimate_totals"]["total"]} if extras.get("oss_estimate_totals") else {}),
            "quantities": _quantities(takeoff), "provenance": _provenance(takeoff),
            "kept_for_review": sorted((mapped.extras.get("fields") or {}).keys()),
            "notes": draft.notes + mapped.notes + est_notes}


def commit(bundle: Bundle, user: dict, *, only: set[str] | None = None, library: bool = True,
           apply: dict | None = None) -> dict:
    """Write everything the bundle holds: one new project per draft (each on its own — one project's failure is
    reported and never stops the others) and the library merge."""
    from deps import acting_name
    results = []
    for d in bundle.projects:
        if only is not None and d.key not in only:
            continue
        try:
            results.append({"key": d.key, "ok": True, **commit_project(d, user, source_name=bundle.source_name, fmt=bundle.format,
                                                           source_sha256=bundle.source_sha256)})
        except (ImportFailure, project_archive.ArchiveError) as e:
            results.append({"key": d.key, "name": d.name, "ok": False, "error": str(e)})
        except Exception as e:   # noqa: BLE001 — named in the result; the other projects still land
            detail = getattr(e, "detail", None)
            results.append({"key": d.key, "name": d.name, "ok": False,
                            "error": f"Couldn't import this project: {detail if isinstance(detail, str) else type(e).__name__}"})
    lib_report = {}
    if library and bundle.library:
        lib_report = merge_library(bundle.library, by=acting_name(user) or "import", source=f"{bundle.format}: {bundle.source_name}",
                                   apply=apply)
    return {"format": bundle.format, "source": bundle.source_name, "projects": results, "library": lib_report,
            "notes": bundle.notes}


def restore_held(project_id: str, user: dict) -> dict:
    """Shapes / markups an import held because their plan was not there: the ones whose plan the project now has go
    back onto the takeoff (ids already present are not duplicated); the rest keep waiting."""
    import main
    import metering
    import store
    rec = store.get_project(project_id) or {}
    names = {Path(str(f.get("name") if isinstance(f, dict) else f)).name for f in rec.get("source_files") or []}
    extras = read_extras(project_id)
    held = extras.get("held") or {}
    if not held:
        return {"restored": 0, "waiting": 0}
    restored = 0
    # project lock first, then _ANN_LOCK (project_lock.py's order): _write_annotations takes the project lock (#756)
    with main.project_write_lock(project_id), main._ANN_LOCK, metering.exempt("archive import"):
        doc = main._read_annotations(project_id)
        for key, items in list(held.items()):
            have = {x.get("id") for x in doc.get(key) or [] if isinstance(x, dict)}
            back = [x for x in items if str(x.get("sheet_id") or "").split("#")[0] in names]
            if not back:
                continue
            doc[key] = list(doc.get(key) or []) + [x for x in back if x.get("id") is None or x.get("id") not in have]
            restored += len(back)
            held[key] = [x for x in items if x not in back]
            if not held[key]:
                held.pop(key)
        if restored:
            main._write_annotations(project_id, doc)
    extras["held"] = held
    if not held:
        extras.pop("held")
    write_extras(project_id, extras)
    store.update_project(project_id, touch=False, import_waiting=sum(len(v) for v in held.values()))
    return {"restored": restored, "waiting": sum(len(v) for v in held.values())}
