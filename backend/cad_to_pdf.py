#!/usr/bin/env python3
"""A DXF drawing's sheets as a vector PDF whose every CAD text entity is live text (ported from OpenTakeoff).

Every reader here (the canvas's vector geometry and One-Click, the text layer, find/plan search, the sheet
vectors the MCP reads) reads vector PDF. A CAD drawing enters as one more such PDF, written here at upload
(main._store_cad), so nothing downstream forks.

  WHAT A PLOT SHOWS. ezdxf's drawing frontend (MIT) resolves it: each paper-space layout that holds more than its
  own main viewport is a sheet, in tab order (model space only when no layout has content); viewports (model ->
  paper transform and clip); blocks and their attributes; dimensions; MTEXT formatting; layer visibility;
  linetypes. This file records what the frontend draws instead of painting it.

  LINES AND FILLS become PDF paths, black, as a monochrome plot would draw them.

  LAYERS are kept: each CAD layer is a PDF optional content group (a PDF layer) of the same name, and every line,
  fill and text line is drawn inside its own layer's group, as an entity inside a block takes its block's layer
  where it sits on layer 0. The readers that read a PDF's layers (layer roles for the room mask, MEP systems, the
  sheet's layer table) read a CAD drawing's the same way. Layers the plot leaves out (off, frozen) draw nothing and
  are not written.

  TEXT stays text. A plotted PDF often keeps AutoCAD's SHX lettering only as strokes; here each text line becomes
  PDF text (Courier, every glyph 600/1000 em, so its width is set exactly to the width CAD gives the line with
  horizontal scaling) under the transform CAD placed it with: rotated, mirrored and inside viewports alike.
  Formatted MTEXT is laid out word by word; one line of one entity is joined back into one string, its words parted
  by the spaces of the entity's own text. Text outside the WinAnsi code page is written as "?".

  PICTURES (raster IMAGE entities) are not drawn; they are counted in the report.

  VIEWPORTS. A layout's own paper viewport is found before drawing (mark_paper_viewport): DWG readers often mark
  every viewport active, and the frontend would otherwise leave out the drawing's real view.

Usage: cad_to_pdf.py IN.dxf OUT.pdf [--texts OUT.json] [--evidence PRIVATE.json] [--max-paths N]
Prints one JSON object: dxf version, entities recovered by ezdxf's auditor, and per sheet its layout, text lines,
line paths, fills, pictures and size. With --texts, every sheet's text lines are written to OUT.json.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import zlib

import ezdxf
from ezdxf import recover
from ezdxf.addons.drawing.backend import Backend
from ezdxf.addons.drawing.config import Configuration, ImagePolicy, LineweightPolicy
from ezdxf.addons.drawing.frontend import UniversalFrontend
from ezdxf.addons.drawing.pipeline import RenderPipeline2d, prepare_string_for_rendering
from ezdxf.addons.drawing.properties import RenderContext
from ezdxf.math import Vec2
from ezdxf.addons.drawing import text as _drawing_text
from ezdxf.tools.text import text_wrap as _ezdxf_text_wrap

COURIER_ADVANCE = 0.6     # every Courier glyph is 600/1000 em wide
COURIER_CAP = 0.571       # Courier's cap height, 571/1000 em
PAPER_PT = {0: 72.0, 1: 72.0 / 25.4}   # a layout's plot paper units: inches, millimetres
MODEL_SHEET_IN = 36       # model space with no layout: its long side drawn 36 in long
PDF_MAX_PT = 14000        # PDF's largest page side
MARGIN_PT = 18.0


def text_wrap_per_paragraph(text, box_width, get_text_width):
    """ezdxf's MTEXT wrap, one paragraph at a time. ezdxf 1.4.4 drops a manual line break that follows a line it has
    just wrapped, joining the next paragraph's first word to the wrapped word with no space ("FLEXIBLE
    CONNECTORS\\PIF REQUIRED" in a narrow box became "CONNECTORSIF", VA SD236400-01); AutoCAD keeps the break. Each
    paragraph is wrapped alone, so no break is lost; a later paragraph's leading spaces are dropped, as ezdxf drops
    them."""
    if not text or text.isspace():
        return []
    paras = text.split("\n")
    lines: list[str] = []
    for i, para in enumerate(paras):
        wrapped = _ezdxf_text_wrap(para if i == 0 else para.lstrip(), box_width, get_text_width)
        # an empty paragraph is an empty line, but for the last: text ending in a break ends there
        lines.extend(wrapped or ([""] if i < len(paras) - 1 else []))
    return lines


_drawing_text.text_wrap = text_wrap_per_paragraph


class TooComplex(Exception):
    """The drawing emits more paths than the cap: nested blocks multiply ~10x per level, and the frontend would
    otherwise hold every path in memory before a byte is written."""


MAX_PATHS = 0   # 0 = no cap; set from --max-paths (main.py passes the server's cap)


class Recorder(Backend):
    """The frontend's lines and fills, in paper units."""

    def __init__(self) -> None:
        super().__init__()
        self.count = 0
        self.lines: list[tuple[float, list[tuple[float, float]], str]] = []    # lineweight (mm), polyline, layer
        self.fills: list[tuple[list[list[tuple[float, float]]], str]] = []    # one fill = its rings (even-odd), layer
        self.pictures = 0
        self.skipped: list[str] = []

    def set_background(self, color) -> None: pass
    def clear(self) -> None: pass
    def draw_point(self, pos, properties) -> None: pass

    def draw_image(self, image_data, properties) -> None: pass

    def _tick(self) -> None:
        self.count += 1
        if MAX_PATHS and self.count > MAX_PATHS:
            raise TooComplex(f"the drawing is too complex: more than {MAX_PATHS:,} lines and fills")

    def draw_line(self, start, end, properties) -> None:
        self._tick()
        self.lines.append((properties.lineweight, [(start.x, start.y), (end.x, end.y)], properties.layer))

    def draw_path(self, path, properties) -> None:
        self._tick()
        if len(path):
            pts = [(v.x, v.y) for v in path.flattening(distance=self.config.max_flattening_distance)]
            if len(pts) >= 2:
                self.lines.append((properties.lineweight, pts, properties.layer))

    def draw_filled_polygon(self, points, properties) -> None:
        self._tick()
        pts = [(v.x, v.y) for v in points.vertices()]
        if len(pts) >= 3:
            self.fills.append(([pts], properties.layer))

    def draw_filled_paths(self, paths, properties) -> None:
        self._tick()
        # A hatch's boundary paths are one fill: the frontend picks the paths its hatch style fills, and the holes
        # between them (lettering cut out of a solid box) stay open by the even-odd rule. ezdxf's default fills each
        # path alone, which paints the holes over.
        rings = []
        for path in paths:
            for sub in (path.sub_paths() if path.has_sub_paths else [path]):
                pts = [(v.x, v.y) for v in sub.flattening(distance=self.config.max_flattening_distance)]
                if len(pts) >= 3:
                    rings.append(pts)
        if rings:
            self.fills.append((rings, properties.layer))


class TextPipeline(RenderPipeline2d):
    """The frontend's render pipeline, recording each text line with its paper transform instead of its glyphs."""

    def __init__(self, backend: Recorder) -> None:
        super().__init__(backend)
        self.texts: list[dict] = []
        self.blocks = []
        self._inserts = []
        self.truncated = False

    def enter_entity(self, entity, properties):
        super().enter_entity(entity, properties)
        if entity.dxftype() != "INSERT":
            return
        # At this point ezdxf has resolved nested INSERT transforms, but has
        # not exploded the block into unrelated strokes. Keep viewport clipping.
        self._inserts.append(None)
        if len(self.blocks) >= 5000 or len(self._inserts) > 16:
            self.truncated = True
            return
        if entity.mcount != 1:
            self.truncated = True  # no one-to-one attribution for array copies
            return
        insert = entity.ocs().to_wcs(entity.dxf.insert)
        paper = self.clipping_portal.clip_point(Vec2(insert))
        if paper is None:
            return
        source = entity.origin_of_copy or entity
        attrs = [{"key": str(a.dxf.tag or "")[:100], "value": str(a.dxf.text or "")[:256], "hidden": a.is_invisible}
                 for a in entity.attribs[:32]]
        if len(entity.attribs) > len(attrs) or any(len(a.dxf.text or "") > 256 for a in entity.attribs):
            self.truncated = True
        self._inserts[-1] = (len(self.backend.lines), len(self.backend.fills), len(self.texts), {
            "name": entity.dxf.name[:256], "handle": source.dxf.handle,
            "rotation": entity.dxf.rotation, "insert": list(insert), "paper": list(paper),
            "layer": properties.layer[:256], "attributes": attrs,
        })

    def exit_entity(self, entity):
        super().exit_entity(entity)
        if entity.dxftype() != "INSERT":
            return
        context = self._inserts.pop()
        if context is None:
            return
        start, fill, text, block = context
        rec = self.backend
        if len(rec.lines) == start and len(rec.fills) == fill and len(self.texts) == text:
            return
        if len(self.blocks) >= 5000:
            self.truncated = True
            return
        # Geometry only. A remote tag must not stretch a device's footprint.
        pts = [p for _, line, _ in rec.lines[start:] for p in line]
        pts.extend(p for rings, _ in rec.fills[fill:] for ring in rings for p in ring)
        if pts:
            block["bounds"] = [min(p[0] for p in pts), min(p[1] for p in pts),
                               max(p[0] for p in pts), max(p[1] for p in pts)]
        self.blocks.append(block)

    def evidence(self, k, ox, oy, w, h, texts):
        def norm(x, y):
            return [((x - ox) * k + MARGIN_PT) / w, 1 - ((y - oy) * k + MARGIN_PT) / h]

        for i, block in enumerate(self.blocks):
            block["instance"] = i  # unique per plotted page, including viewport repeats
            block["point"] = norm(*block.pop("paper"))
            if "bounds" in block:
                x, y, r, b = block.pop("bounds")
                block["box"] = norm(x, b) + norm(r, y)
        labels = []
        for item in texts:
            value = item["text"].strip()
            if not re.fullmatch(r'\d{1,3}(?:\s*[x×]\s*\d{1,3}|"?[Øø])\s+(?:SA|RA|EA|OA)', value, re.I):
                continue
            if len(labels) >= 5000:
                self.truncated = True
                break
            # Use the printed text's anchor. A long label can extend well beyond the duct edge.
            labels.append({"text": value, "point": norm(*item["m"][-2:])})
        return {"blocks": self.blocks, "truncated": self.truncated, "duct_labels": labels}

    def draw_text(self, text, transform, properties, cap_height, dxftype="TEXT") -> None:
        if not text.strip():
            return
        if MAX_PATHS and len(self.texts) > MAX_PATHS:
            raise TooComplex(f"the drawing is too complex: more than {MAX_PATHS:,} text lines")
        text = prepare_string_for_rendering(text, dxftype)
        font_face = properties.font or self.default_font_face
        try:
            width = self.text_engine.get_text_line_width(text, font_face, cap_height)
        except Exception:
            width = len(text) * cap_height * 0.9
        # Into paper space through every clipping stage (a viewport's model -> paper transform); text whose
        # insertion point the viewport clips away is not on the sheet.
        m = transform
        if self.clipping_portal.is_active and self.clipping_portal.clip_point(Vec2(m.transform((0, 0, 0)))) is None:
            return
        stages = []
        self.clipping_portal.foreach_stage(lambda st: stages.append(st) or True)
        for st in stages:
            if st.transform is not None:
                m = m * st.transform
        self.texts.append({"text": text, "m": [m[0, 0], m[0, 1], m[1, 0], m[1, 1], m[3, 0], m[3, 1]],
                           "cap": cap_height, "width": width, "handle": self._current_entity_handle, "layer": properties.layer})


def plain_lookup(doc):
    """An MTEXT's (or an attribute's embedded MTEXT's) plain text by handle, whitespace collapsed."""
    cache: dict[str, str] = {}

    def plain_of(handle: str) -> str:
        if handle not in cache:
            e = doc.entitydb.get(handle)
            txt = ""
            try:
                if e is not None and e.dxftype() == "MTEXT":
                    txt = e.plain_text()
                elif e is not None and getattr(e, "has_embedded_mtext_entity", False):
                    txt = e.virtual_mtext_entity().plain_text()
            except Exception:
                txt = ""
            cache[handle] = " ".join(txt.split())
        return cache[handle]
    return plain_of


def merge_words(texts: list[dict], plain_of) -> list[dict]:
    """One line of one entity as one string: consecutive pieces of the same entity, same size and direction, on one
    baseline, are joined; whether a space parts them is read from the entity's own text (ezdxf's measured word
    widths are too rough to tell a space from a style change inside a word)."""
    out: list[dict] = []
    for t in texts:
        prev = out[-1] if out else None
        if prev is not None and prev["handle"] and prev["handle"] == t["handle"] and prev.get("layer") == t.get("layer") \
                and abs(prev["cap"] - t["cap"]) < 1e-6 * max(1.0, t["cap"]) \
                and all(abs(x - y) < 1e-6 * max(1.0, abs(x)) for x, y in zip(prev["m"][:4], t["m"][:4])):
            a, b, c, d, e, f = prev["m"]
            dx, dy = t["m"][4] - e, t["m"][5] - f
            along = (dx * a + dy * b) / (a * a + b * b)                    # glyph units along the line
            across = abs(dx * c + dy * d) / max(c * c + d * d, 1e-12)       # glyph units off it
            if across < 0.2 * t["cap"] and along > 0:
                plain = plain_of(t["handle"])
                tail = prev["text"].split(" ")[-1]
                sep = "" if (tail + t["text"]) in plain and (tail + " " + t["text"]) not in plain else " "
                prev["text"] = prev["text"] + sep + t["text"]
                prev["width"] = along + t["width"]
                continue
        out.append(dict(t))
    return out


def text_corners(t: dict) -> list[tuple[float, float]]:
    """A text line's four corners in paper units: its width along the line, its cap height across it."""
    a, b, c, d, e, f = t["m"]
    w, h = t["width"], t["cap"]
    return [(e, f), (e + a * w, f + b * w), (e + c * h, f + d * h), (e + a * w + c * h, f + b * w + d * h)]


def pdf_string(s: str) -> bytes:
    b = s.encode("cp1252", errors="replace")
    return b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def mark_paper_viewport(layout) -> None:
    """The frontend leaves out the one viewport marked active (status 1), taking it for the sheet's own paper view,
    and draws the rest. DWG readers often mark every viewport active, so the first, which may be the drawing's real
    view, was left out (VA SD211313-02 lost its detail). Mark the sheet's own viewport, found as: the one its layout
    names; else the one whose view is its own frame (centre and height unscaled); else the first. The rest are
    numbered after it."""
    vps = [vp for vp in layout.query("VIEWPORT") if vp.dxf.get("status", 1) > 0]
    if len(vps) < 2:
        return
    named = layout.dxf_layout.dxf.get("viewport_handle")
    def frames_itself(vp) -> bool:
        c, v = vp.dxf.center, vp.dxf.view_center_point
        h, vh = vp.dxf.height, vp.dxf.view_height
        tol = 1e-6 * max(1.0, abs(h))
        return abs(c.x - v.x) < tol and abs(c.y - v.y) < tol and abs(h - vh) < tol
    paper = next((vp for vp in vps if vp.dxf.handle == named), None) or next((vp for vp in vps if frames_itself(vp)), None) or vps[0]
    paper.dxf.status = 1
    for i, vp in enumerate(v for v in vps if v is not paper):
        vp.dxf.status = 2 + i


def unwrap_degenerate_mtext(doc) -> None:
    """An MTEXT frame whose width is (nearly) zero means "do not wrap" to AutoCAD; ezdxf's layout takes it as a frame
    with no room and leaves the text out (VA SD233100-13 lost its whole duct-bracing table). Such a width is set to 0,
    which ezdxf, too, reads as no wrapping."""
    for e in doc.entitydb.values():
        if e.dxftype() == "MTEXT" and e.dxf.hasattr("width"):
            w, h = e.dxf.width, e.dxf.get("char_height", 1.0) or 1.0
            if 0 < w < 1e-6 * max(1.0, abs(h)):
                e.dxf.width = 0


def render_layout(doc, layout) -> tuple[Recorder, TextPipeline]:
    if layout.name != "Model":
        mark_paper_viewport(layout)
    rec = Recorder()
    pipe = TextPipeline(rec)
    # Pictures are left out (a missing one would otherwise be drawn as its file's path, which the sheet does not print)
    # and counted.
    cfg = Configuration(lineweight_policy=LineweightPolicy.ABSOLUTE, image_policy=ImagePolicy.IGNORE)
    # ezdxf prints what it skips ("skipping MTEXT(#2A836) - …") to stdout; it is kept as the sheet's report instead.
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        UniversalFrontend(RenderContext(doc), pipe, cfg).draw_layout(layout, finalize=True)
    rec.skipped = [line.strip() for line in printed.getvalue().splitlines() if line.strip()]
    rec.pictures = len(layout.query("IMAGE")) + (len(doc.modelspace().query("IMAGE")) if layout.name != "Model" and len(layout.query("VIEWPORT")) > 1 else 0)
    return rec, pipe


def page_stream(rec: Recorder, texts: list[dict], k: float, ox: float, oy: float, layer_tag) -> bytes:
    """The sheet's content: fills, lines, then text, each run of one layer inside that layer's optional content group
    (`layer_tag` names a layer's group on the page)."""
    X = lambda x: (x - ox) * k + MARGIN_PT
    Y = lambda y: (y - oy) * k + MARGIN_PT
    out: list[bytes] = [b"1 J 1 j 0 g 0 G\n"]
    current = [None]

    def enter(layer: str) -> None:
        if layer != current[0]:
            if current[0] is not None:
                out.append(b"EMC\n")
            out.append(b"/OC /%s BDC\n" % layer_tag(layer))
            current[0] = layer

    for rings, layer in rec.fills:
        enter(layer)
        out.append(b"".join(b"%.2f %.2f m " % (X(pts[0][0]), Y(pts[0][1])) + b" ".join(b"%.2f %.2f l" % (X(x), Y(y)) for x, y in pts[1:]) + b" h "
                            for pts in rings) + b"f*\n")
    last = None
    for lw, pts, layer in rec.lines:
        enter(layer)
        if lw != last:
            out.append(b"%.2f w\n" % max(0.1, (lw if lw and lw > 0 else 0.25) / 25.4 * 72))
            last = lw
        out.append(b"%.2f %.2f m " % (X(pts[0][0]), Y(pts[0][1])) + b" ".join(b"%.2f %.2f l" % (X(x), Y(y)) for x, y in pts[1:]) + b" S\n")
    # Text in one text object per run of a layer: a marked-content sequence holds whole text objects.
    for i, t in enumerate(texts):
        if t["layer"] != current[0] or i == 0:
            if i > 0:
                out.append(b"ET\n")
            enter(t["layer"])
            out.append(b"BT /F1 1 Tf\n")
        a, b, c, d, e, f = t["m"]
        # The transform maps glyph units, in which the cap height is `cap`, to paper; Courier at size s has cap height
        # 0.571 s, so s = cap / 0.571 glyph units, and paper -> PDF points is the uniform scale k.
        size = t["cap"] / COURIER_CAP
        n = len(t["text"])
        tz = 100.0 if n == 0 else max(1.0, 100.0 * t["width"] / (n * COURIER_ADVANCE * size))
        out.append(b"%.2f Tz %.6f %.6f %.6f %.6f %.3f %.3f Tm (" % (
            tz, a * k * size, b * k * size, c * k * size, d * k * size, X(e), Y(f)) + pdf_string(t["text"]) + b") Tj\n")
    if texts:
        out.append(b"ET\n")
    if current[0] is not None:
        out.append(b"EMC\n")
    return b"".join(out)


def write_pdf(path: str, pages: list[tuple[float, float, bytes, str, list[str]]], title: str, layers: list[str]) -> None:
    """A minimal PDF 1.5: one standard font (Courier, not embedded), Flate content streams, a page label per sheet
    naming its CAD layout, and one optional content group per CAD layer (`layers`, in the order the drawing first
    draws them; every one on, as plotted), each page naming the layers it draws in (`/L<n>`)."""
    objs: list[bytes] = []
    n_fixed = 4
    first_ocg = n_fixed + 2 * len(pages) + 1
    ocg_ref = {name: b"%d 0 R" % (first_ocg + j) for j, name in enumerate(layers)}
    kids = " ".join(f"{n_fixed + 1 + 2 * i} 0 R" for i in range(len(pages))).encode()
    labels = b" ".join(b"%d << /P (%s) >>" % (i, pdf_string(name)) for i, (_w, _h, _s, name, _l) in enumerate(pages))
    refs = b" ".join(ocg_ref[name] for name in layers)
    oc = b" /OCProperties << /OCGs [" + refs + b"] /D << /Order [" + refs + b"] /ON [" + refs + b"] >> >>" if layers else b""
    objs.append(b"<< /Type /Catalog /Pages 2 0 R /PageLabels << /Nums [" + labels + b"] >>" + oc + b" >>")
    objs.append(b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % len(pages))
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    objs.append(b"<< /Title (" + pdf_string(title) + b") /Producer (OpenTakeoff cad_to_pdf, ezdxf) >>")
    for i, (w, h, stream, _name, used) in enumerate(pages):
        data = zlib.compress(stream)
        props = b" ".join(b"/L%d %s" % (layers.index(name), ocg_ref[name]) for name in used)
        res = b"<< /Font << /F1 3 0 R >>" + (b" /Properties << " + props + b" >>" if used else b"") + b" >>"
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.2f %.2f] /Resources " % (w, h) + res + b" /Contents %d 0 R >>" % (n_fixed + 2 + 2 * i))
        objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")
    for name in layers:
        objs.append(b"<< /Type /OCG /Name (" + pdf_string(name) + b") >>")
    buf = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for num, body in enumerate(objs, 1):
        offsets.append(len(buf))
        buf += b"%d 0 obj\n" % num + body + b"\nendobj\n"
    xref = len(buf)
    buf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    buf += b"trailer\n<< /Size %d /Root 1 0 R /Info 4 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as fh:
        fh.write(buf)


def sheets_of(doc) -> list:
    """Paper-space layouts holding more than their own main viewport, in tab order; else model space."""
    layouts = [doc.layouts.get(name) for name in doc.layouts.names_in_taborder() if name != "Model"]
    layouts = [lay for lay in layouts if len(lay) > 1]
    return layouts or [doc.modelspace()]


def convert(src: str, dst: str, texts_out: str | None = None, evidence_out: str | None = None) -> dict:
    recovered = 0
    try:
        doc = ezdxf.readfile(src)
    except Exception:
        doc, auditor = recover.readfile(src)
        recovered = len(auditor.errors)
    unwrap_degenerate_mtext(doc)
    plain_of = plain_lookup(doc)
    pages, report, dumped, evidence = [], [], [], []
    layers: list[str] = []   # every layer drawn on any sheet, in the order the drawing first draws them

    def layer_tag(name: str) -> bytes:
        if name not in layers:
            layers.append(name)
        return b"L%d" % layers.index(name)

    for lay in sheets_of(doc):
        rec, pipe = render_layout(doc, lay)
        texts = merge_words(pipe.texts, plain_of)
        corners = [c for t in texts for c in text_corners(t)]   # a line's whole extent is on the sheet, not only its start
        xs = [x for _w, pts, _l in rec.lines for x, _y in pts] + [x for rings, _l in rec.fills for pts in rings for x, _y in pts] + [x for x, _y in corners]
        ys = [y for _w, pts, _l in rec.lines for _x, y in pts] + [y for rings, _l in rec.fills for pts in rings for _x, y in pts] + [y for _x, y in corners]
        if not xs:
            report.append({"layout": lay.name, "empty": True})
            continue
        ox, oy, mx, my = min(xs), min(ys), max(xs), max(ys)
        span = max(mx - ox, my - oy, 1e-9)
        if lay.name == "Model":
            k = MODEL_SHEET_IN * 72 / span
        else:
            k = PAPER_PT.get(lay.dxf_layout.dxf.get("plot_paper_units", 0), 72.0)
        k = min(k, (PDF_MAX_PT - 2 * MARGIN_PT) / span)
        w, h = (mx - ox) * k + 2 * MARGIN_PT, (my - oy) * k + 2 * MARGIN_PT
        stream = page_stream(rec, texts, k, ox, oy, layer_tag)
        used = list(dict.fromkeys([layer for _r, layer in rec.fills] + [layer for _w, _p, layer in rec.lines] + [t["layer"] for t in texts]))
        pages.append((w, h, stream, lay.name, used))
        if evidence_out:
            evidence.append({"layout": lay.name, **pipe.evidence(k, ox, oy, w, h, texts)})
        dumped.append({"layout": lay.name, "texts": [t["text"] for t in texts]})
        report.append({"layout": lay.name, "text_lines": len(texts), "line_paths": len(rec.lines), "fills": len(rec.fills), "layers": len(used),
                       "pictures": rec.pictures, "width_in": round(w / 72, 2), "height_in": round(h / 72, 2),
                       **({"skipped": rec.skipped[:20], "skipped_count": len(rec.skipped)} if rec.skipped else {})})
    if not pages:
        raise ValueError("the drawing has nothing to draw on any layout or in model space")
    write_pdf(dst, pages, src.replace("\\", "/").rsplit("/", 1)[-1], layers)
    if evidence_out:
        with open(evidence_out, "w") as fh:
            json.dump({"version": 1, "pages": evidence}, fh)
    if texts_out:
        with open(texts_out, "w") as fh:
            json.dump(dumped, fh)
    return {"dxf_version": doc.dxfversion, "recovered_errors": recovered, "sheets": report}


def main() -> None:
    args = sys.argv[1:]
    evidence_out = None
    if "--evidence" in args:
        i = args.index("--evidence")
        evidence_out = args[i + 1]
        del args[i:i + 2]
    texts_out = None
    if "--texts" in args:
        i = args.index("--texts")
        texts_out = args[i + 1]
        del args[i:i + 2]
    global MAX_PATHS
    if "--max-paths" in args:
        i = args.index("--max-paths")
        MAX_PATHS = int(args[i + 1])
        del args[i:i + 2]
    try:
        print(json.dumps({"ok": True, **convert(args[0], args[1], texts_out, evidence_out)}))
    except TooComplex as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(1)
    except MemoryError:
        print(json.dumps({"ok": False, "error": "the drawing is too complex to draw within the memory limit"}))
        sys.exit(1)
    except Exception as e:  # reported to the caller in words, not as a trace
        print(json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}))
        sys.exit(1)


if __name__ == "__main__":
    main()
