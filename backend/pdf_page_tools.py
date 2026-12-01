# SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
"""PDF page tools: rotate, reorder, delete, extract, insert and merge pages, on bytes, with pypdf (BSD-3).

Ported from OpenTakeoff web/src/lib/pdfPageTools.ts (#578), which edits in the browser with pdf-lib. Premium keeps
plan files on its own server, so the edits run here and the canvas only asks for them (page_tools.py records the
original as a revision and remaps the takeoff). No PyMuPDF (AGPL): pypdf writes, PDFium keeps reading.

Every function takes the document's bytes and returns new bytes; the input is never modified. Pages are 1-based,
as the sheet keys name them ("plan.pdf#2"). What each edit keeps:
  - the document catalog, so /OCProperties (PDF layers), metadata, outlines and named destinations survive;
  - every page's own dictionary, its resources and annotations (the same objects, re-parented);
  - attributes a page inherits from its page-tree parents (/Resources, /MediaBox, /CropBox, /Rotate) are written
    onto the page itself before the tree is flattened, so a moved page draws exactly as it did.
Merged and inserted documents bring their layers along: each optional-content group their pages use is added to the
target's /OCProperties, hidden by default when its source hid it.
"""
from __future__ import annotations

import io

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject

PRODUCER = "OpenTakeoff Premium"
INHERITABLE = ("/Resources", "/MediaBox", "/CropBox", "/Rotate")


class PageToolError(ValueError):
    """A request the document cannot satisfy (a page out of range, the last page deleted, an order that is not a
    permutation). The message is written for the estimator."""


def _reader(data: bytes) -> PdfReader:
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise PageToolError("No PDF to edit.")
    try:
        reader = PdfReader(io.BytesIO(bytes(data)))
        if reader.is_encrypted:
            raise PageToolError("This PDF is password-protected; unlock it before editing its pages.")
        len(reader.pages)
        return reader
    except PageToolError:
        raise
    except Exception as e:  # noqa: BLE001 - any parse failure is the same answer to the person
        raise PageToolError(f"This file could not be read as a PDF ({type(e).__name__}).") from e


def _clone(data: bytes) -> PdfWriter:
    writer = PdfWriter(clone_from=_reader(data))
    _push_down_inherited(writer)
    return writer


def _push_down_inherited(writer: PdfWriter) -> None:
    """Copy every inheritable attribute from the page-tree ancestors onto each page that lacks it, so the page keeps
    its look when it is re-parented under a flat /Pages root."""
    for page in writer.pages:
        for key in INHERITABLE:
            if key in page:
                continue
            node = page.get("/Parent")
            while node is not None:
                node = node.get_object()
                if key in node:
                    page[NameObject(key)] = node[key]
                    break
                node = node.get("/Parent")


def _set_pages(writer: PdfWriter, pages: list) -> None:
    """Make `pages` (page objects of `writer`, in order) the whole page tree: one flat /Pages node."""
    root = writer._root_object["/Pages"].get_object()
    root_ref = writer._root_object.raw_get("/Pages")
    kids = ArrayObject()
    for page in pages:
        page[NameObject("/Parent")] = root_ref
        kids.append(page.indirect_reference)
    root[NameObject("/Kids")] = kids
    root[NameObject("/Count")] = NumberObject(len(pages))
    for key in INHERITABLE:          # pushed down already; a stale value on the root must not leak onto new pages
        if key in root:
            del root[key]
    # pypdf caches the flattened list
    if hasattr(writer, "_flatten"):
        writer.flattened_pages = None  # type: ignore[attr-defined]


def _bytes(writer: PdfWriter) -> bytes:
    writer.add_metadata({"/Producer": PRODUCER})
    try:
        writer.compress_identical_objects(remove_identicals=False, remove_orphans=True)
    except Exception:  # noqa: BLE001 - orphan removal is size hygiene, never a reason to fail the edit
        pass
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def page_count(data: bytes) -> int:
    return len(_reader(data).pages)


def _check_page(n: int, total: int) -> int:
    if isinstance(n, bool) or not isinstance(n, int) or n < 1 or n > total:
        raise PageToolError(f"Page {n} is not in this document (1..{total}).")
    return n


def normalize_angle(angle) -> int:
    """90 / 180 / 270 clockwise, or 0 for anything that is not a quarter turn."""
    try:
        a = int(round(float(angle))) % 360
    except (TypeError, ValueError):
        return 0
    return a if a in (90, 180, 270) else 0


def rotate_pages(data: bytes, rotations: dict[int, int]) -> bytes:
    """Turn pages clockwise: {page: 90 | 180 | 270}. The page's /Rotate changes; its content stream does not."""
    turns = {int(p): normalize_angle(a) for p, a in (rotations or {}).items()}
    turns = {p: a for p, a in turns.items() if a}
    if not turns:
        return bytes(data)
    writer = _clone(data)
    total = len(writer.pages)
    for p, a in turns.items():
        _check_page(p, total)
        page = writer.pages[p - 1]
        cur = int(page.get("/Rotate", 0) or 0)
        page[NameObject("/Rotate")] = NumberObject((cur + a) % 360)
    return _bytes(writer)


def rotate_page(data: bytes, page_number: int, angle: int) -> bytes:
    return rotate_pages(data, {page_number: angle})


def _check_order(order: list[int], total: int, *, permutation: bool) -> list[int]:
    if not isinstance(order, (list, tuple)) or not order:
        raise PageToolError("Name at least one page.")
    out = [_check_page(p, total) for p in order]
    if permutation:
        if len(out) != total or len(set(out)) != total:
            raise PageToolError(f"A new order must list every page once (1..{total}).")
    elif len(set(out)) != len(out):
        raise PageToolError("A page is listed twice.")
    return out


def reorder_pages(data: bytes, order: list[int]) -> bytes:
    """`order` lists the old 1-based page numbers in their new order (a permutation of every page)."""
    writer = _clone(data)
    total = len(writer.pages)
    order = _check_order(order, total, permutation=True)
    if order == list(range(1, total + 1)):
        return bytes(data)
    pages = list(writer.pages)
    _set_pages(writer, [pages[p - 1] for p in order])
    return _bytes(writer)


def delete_pages(data: bytes, page_numbers: list[int]) -> bytes:
    writer = _clone(data)
    total = len(writer.pages)
    drop = set(_check_order(list(page_numbers), total, permutation=False))
    if len(drop) >= total:
        raise PageToolError("A document must keep at least one page.")
    pages = list(writer.pages)
    _set_pages(writer, [pg for i, pg in enumerate(pages, 1) if i not in drop])
    return _bytes(writer)


def delete_page(data: bytes, page_number: int) -> bytes:
    return delete_pages(data, [page_number])


def extract_pages(data: bytes, page_numbers: list[int]) -> bytes:
    """A new document holding these pages, in this order, with the source's catalog (layers included)."""
    writer = _clone(data)
    total = len(writer.pages)
    keep = _check_order(list(page_numbers), total, permutation=False)
    pages = list(writer.pages)
    _set_pages(writer, [pages[p - 1] for p in keep])
    return _bytes(writer)


def _ocg_off_names(reader: PdfReader) -> set[str]:
    try:
        ocp = reader.trailer["/Root"].get("/OCProperties")
        if ocp is None:
            return set()
        d = ocp.get_object().get("/D")
        off = d.get_object().get("/OFF", []) if d is not None else []
        return {str(o.get_object().get("/Name", "")) for o in off}
    except Exception:  # noqa: BLE001
        return set()


def _page_ocgs(page) -> list:
    """Indirect references of every optional-content group (direct, or inside an OCMD) a page's resources name."""
    found = []
    seen = set()

    def visit(res, depth=0):
        if res is None or depth > 8:
            return
        res = res.get_object()
        props = res.get("/Properties")
        if props is not None:
            for _, v in props.get_object().items():
                for ref in _ocg_refs(v):
                    if ref.idnum not in seen:
                        seen.add(ref.idnum)
                        found.append(ref)
        xo = res.get("/XObject")
        if xo is not None:
            for _, v in xo.get_object().items():
                obj = v.get_object()
                if "/OC" in obj:
                    for ref in _ocg_refs(obj.raw_get("/OC")):
                        if ref.idnum not in seen:
                            seen.add(ref.idnum)
                            found.append(ref)
                if obj.get("/Subtype") == "/Form":
                    visit(obj.get("/Resources"), depth + 1)

    visit(page.get("/Resources"))
    return found


def _ocg_refs(v) -> list:
    ref = getattr(v, "indirect_reference", None) if not hasattr(v, "idnum") else v
    obj = v.get_object()
    if not isinstance(obj, DictionaryObject):
        return []
    if obj.get("/Type") == "/OCG" and ref is not None and hasattr(ref, "idnum"):
        return [ref]
    if obj.get("/Type") == "/OCMD":
        ocgs = obj.raw_get("/OCGs") if "/OCGs" in obj else None
        if ocgs is None:
            return []
        ocgs_obj = ocgs.get_object()
        items = ocgs_obj if isinstance(ocgs_obj, ArrayObject) else [ocgs]
        return [r for r in items if hasattr(r, "idnum") and r.get_object().get("/Type") == "/OCG"]
    return []


def _adopt_layers(writer: PdfWriter, new_pages: list, off_names: set[str]) -> None:
    """Register the optional-content groups the imported pages use in the target's /OCProperties."""
    refs = []
    for page in new_pages:
        refs.extend(_page_ocgs(page))
    if not refs:
        return
    root = writer._root_object
    if "/OCProperties" not in root:
        root[NameObject("/OCProperties")] = writer._add_object(DictionaryObject({
            NameObject("/OCGs"): ArrayObject(),
            NameObject("/D"): DictionaryObject({NameObject("/OFF"): ArrayObject()}),
        }))
    ocp = root["/OCProperties"].get_object()
    if "/OCGs" not in ocp:
        ocp[NameObject("/OCGs")] = ArrayObject()
    ocgs = ocp["/OCGs"].get_object()
    if "/D" not in ocp:
        ocp[NameObject("/D")] = DictionaryObject()
    d = ocp["/D"].get_object()
    if "/OFF" not in d:
        d[NameObject("/OFF")] = ArrayObject()
    off = d["/OFF"].get_object()
    have = {getattr(r, "idnum", None) for r in ocgs}
    for ref in refs:
        if ref.idnum in have:
            continue
        have.add(ref.idnum)
        ocgs.append(ref)
        if str(ref.get_object().get("/Name", "")) in off_names:
            off.append(ref)
    order = d.get("/Order")
    if order is not None:
        order = order.get_object()
        listed = {getattr(r, "idnum", None) for r in order if hasattr(r, "idnum")}
        for ref in refs:
            if ref.idnum not in listed:
                order.append(ref)


def _import_pages(writer: PdfWriter, src: bytes) -> list:
    reader = _reader(src)
    before = len(writer.pages)
    writer.append(reader, import_outline=False)
    _push_down_inherited(writer)
    new_pages = list(writer.pages)[before:]
    _adopt_layers(writer, new_pages, _ocg_off_names(reader))
    return new_pages


def insert_pages(target: bytes, source: bytes, insert_after_page: int) -> tuple[bytes, int]:
    """Insert every page of `source` after page `insert_after_page` of `target` (0 = at the start). Returns
    (bytes, pages inserted)."""
    writer = _clone(target)
    total = len(writer.pages)
    at = max(0, min(total, int(insert_after_page)))
    old = list(writer.pages)
    new_pages = _import_pages(writer, source)
    _set_pages(writer, old[:at] + new_pages + old[at:])
    return _bytes(writer), len(new_pages)


def merge_documents(pdfs: list[bytes]) -> bytes:
    """One document: the first file's catalog (and layers), every file's pages in order, every file's layers."""
    if not isinstance(pdfs, (list, tuple)) or not pdfs:
        raise PageToolError("Choose at least one PDF to merge.")
    if len(pdfs) == 1:
        _reader(pdfs[0])
        return bytes(pdfs[0])
    writer = _clone(pdfs[0])
    pages = list(writer.pages)
    for src in pdfs[1:]:
        pages += _import_pages(writer, src)
    _set_pages(writer, pages)
    return _bytes(writer)
