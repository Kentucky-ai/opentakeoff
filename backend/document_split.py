"""A mixed upload (drawings and a specification book in one PDF) shown as two documents, from the Plan Indexer's answer.

The app does not read pages to sort them: an upload is kept whole, shown as one document with its page sizes, and sent
to the Plan Indexer as it came. The service sorts the pages and its result lists the project's documents
(``documents[]``): a mixed file comes back as two documents, "<stem> - Drawings.pdf" and "<stem> - Specifications.pdf",
each with ``split_from`` {name, sha256, pages, pages_here (1-based ranges, "1-3, 7-8")} and a ``document_role``. Every
per-file part of the result (sheet index, page blocks, the placed readers...) is keyed by those documents' hashes.

apply() makes the same two files here: the listed pages copied unchanged, in order (page_sort.write_pages, no text is
read), and puts them in the project's source files in place of the upload, which is kept beside the sources to undo the
split (POST documents/unsplit), as the upload's own split did. When this copy's bytes differ from the service's, the
file keeps its own hash and ``indexer_sha256`` names the service's, so a query or a stored part finds its file.

A file the person put back whole (``unsplit``) is never split again. Roles the result gives an unsplit file are set
unless the person typed it (by hand, or a drawing or specification type chosen for the upload)."""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

log = logging.getLogger(__name__)

SPLIT_ORIGINALS = ".split-originals"
_SHA = re.compile(r"[0-9a-f]{64}")


def pages_of(ranges: str) -> list[int]:
    """"1-3, 7-8" -> [1, 2, 3, 7, 8] (1-based, in order)."""
    out: list[int] = []
    for part in str(ranges or "").split(","):
        part = part.strip()
        if not part:
            continue
        a, _, b = part.partition("-")
        lo, hi = int(a), int(b or a)
        if lo < 1 or hi < lo:
            raise ValueError(f"bad page range {part!r}")
        out.extend(range(lo, hi + 1))
    return out


def _pieces(documents: list) -> dict[str, list[dict]]:
    """The result's split documents by the hash of the upload they came from (two or more each)."""
    by: dict[str, list[dict]] = {}
    for d in documents or []:
        src = (d or {}).get("split_from") if isinstance(d, dict) else None
        if isinstance(src, dict) and _SHA.fullmatch(str(src.get("sha256") or "")) and _SHA.fullmatch(str(d.get("sha256") or "")):
            by.setdefault(src["sha256"], []).append(d)
    return {k: v for k, v in by.items() if len(v) >= 2}


def apply(project_id: str, project_dir: Path, documents: list) -> dict:
    """Split each mixed upload the result split, and set the roles it read. Returns {"split": [names], "roles": n,
    "renamed": {old project files key: new}} (empty when nothing changed). Never reads page content."""
    import page_sort
    import store
    project_dir = Path(project_dir)
    source_dir = project_dir / "source"
    pieces = _pieces(documents)
    by_sha = {str(d.get("sha256")): d for d in documents or [] if isinstance(d, dict) and d.get("sha256")}
    made: dict[str, list[dict]] = {}
    for sha, parts in pieces.items():
        rows = [r for r in (store.get_project(project_id) or {}).get("source_files") or []
                if isinstance(r, dict) and r.get("sha256") == sha and not r.get("superseded_by")]
        if not rows or rows[0].get("unsplit") or not str(rows[0].get("name", "")).lower().endswith(".pdf"):
            continue
        original = source_dir / rows[0]["name"]
        try:
            data = original.read_bytes()
        except OSError:
            continue
        if hashlib.sha256(data).hexdigest() != sha:
            continue
        out = []
        try:
            for d in parts:
                pages = pages_of(d["split_from"].get("pages_here"))
                body = page_sort.write_pages(original, pages)
                own = hashlib.sha256(body).hexdigest()
                name = Path(str(d.get("name") or "")).name or f"{original.stem} - part.pdf"
                out.append((d, name, body, own, pages))
        except (ValueError, IndexError, OSError) as e:
            log.warning("document split: %s not split (%s)", original.name, e)
            continue
        made[sha] = [{"row": rows[0], "doc": d, "name": n, "body": b, "own": own, "pages": p} for d, n, b, own, p in out]
    if not made and not by_sha:
        return {}
    split_names: list[str] = []
    typed_now: list[str] = []
    roles = 0

    def mutate(rec):
        nonlocal roles
        saved = list(rec.get("source_files") or [])
        for sha, items in made.items():
            at = next((i for i, r in enumerate(saved) if isinstance(r, dict) and r.get("sha256") == sha
                       and not r.get("superseded_by")), None)
            if at is None:
                continue
            names = {r.get("name") for r in saved if isinstance(r, dict)}
            new_rows = []
            for it in items:
                name, stem, k = it["name"], it["name"][:-4], 2
                while name in names:
                    name, k = f"{stem}-{k}.pdf", k + 1
                names.add(name)
                (source_dir / name).write_bytes(it["body"])
                d = it["doc"]
                row = {"name": name, "bytes": len(it["body"]), "sha256": it["own"],
                       "kind": d.get("kind") or ("spec" if d.get("document_role") == "specification" else "plan"),
                       "pages": len(it["pages"]), "split_from": dict(d["split_from"]),
                       "document_role_origin": "content"}
                if d.get("document_role") in ("drawing", "specification"):
                    row["document_role"] = d["document_role"]
                if it["own"] != d["sha256"]:
                    row["indexer_sha256"] = d["sha256"]
                new_rows.append(row)
                split_names.append(name)
            kept = source_dir / SPLIT_ORIGINALS / f"{sha}.pdf"
            kept.parent.mkdir(parents=True, exist_ok=True)
            original = source_dir / saved[at]["name"]
            if not kept.exists():
                kept.write_bytes(original.read_bytes())
            original.unlink(missing_ok=True)
            saved[at:at + 1] = new_rows
        for r in saved:
            d = by_sha.get(str(r.get("sha256") if isinstance(r, dict) else ""))
            # Only a type a person chose by hand stands. The upload box's type ("upload") is not sent to the Plan Indexer
            # (plan_indexer_client._typed_roles), which sorts the file by its pages: a spec book dropped in the plans box
            # was indexed as a spec but kept showing as drawings here.
            typed = r.get("document_role_origin") == "human"
            if d and d.get("document_role") in ("drawing", "specification") and not r.get("unsplit") and not typed \
                    and r.get("document_role") != d["document_role"]:
                r["document_role"], r["document_role_origin"] = d["document_role"], "content"
                roles += 1
                typed_now.append(r.get("name"))
        rec["source_files"] = saved

    store.mutate_project(project_id, mutate)
    if not split_names and not roles:
        return {}
    try:                                       # the specification pieces go to the spec reader, as at upload
        from specifications import intake
        for r in (store.get_project(project_id) or {}).get("source_files") or []:
            if isinstance(r, dict) and r.get("name") in (*split_names, *typed_now) and r.get("document_role") == "specification":
                intake.request(project_id, r["sha256"])
    except Exception:   # noqa: BLE001 - the spec reader's queue says its own errors; the split stands
        log.warning("document split: spec reader not queued for %s", project_id, exc_info=True)
    return {"split": split_names, "roles": roles}


def indexer_sha(project_dir: Path, sha: str) -> str:
    """The hash the Plan Indexer knows this project file by (its own split copy's, when this one's bytes differ)."""
    import json
    try:
        rows = json.loads((Path(project_dir) / "project.json").read_text()).get("source_files") or []
    except (OSError, ValueError, AttributeError):
        return sha
    for r in rows:
        if isinstance(r, dict) and r.get("sha256") == sha and r.get("indexer_sha256"):
            return str(r["indexer_sha256"])
    return sha


def aliases(project_dir: Path) -> dict[str, str]:
    """{the Plan Indexer's hash: this project's own} for each split piece whose bytes differ from the service's copy."""
    import json
    try:
        rows = json.loads((Path(project_dir) / "project.json").read_text()).get("source_files") or []
    except (OSError, ValueError, AttributeError):
        return {}
    return {str(r["indexer_sha256"]): str(r["sha256"]) for r in rows
            if isinstance(r, dict) and r.get("indexer_sha256") and r.get("sha256")}
