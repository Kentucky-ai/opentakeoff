"""Editable Word proposals from the same safe template rendering as the PDF.

Only Premium's generated HTML vocabulary is interpreted. No remote fetches,
scripts, template expressions or HTML from customer text are executed.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from html.parser import HTMLParser

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

import csv_export
import proposal_export


@dataclass
class Node:
    tag: str
    attrs: dict = field(default_factory=dict)
    children: list = field(default_factory=list)


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs))
        self.stack[-1].children.append(node)
        if tag not in ("br", "hr", "img", "meta", "link"):
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                self.stack = self.stack[:i]
                break

    def handle_data(self, value):
        self.stack[-1].children.append(csv_export.xml_safe(value))


def _text(node):
    if isinstance(node, str):
        return node
    if node.tag == "br":
        return "\n"
    return "".join(_text(child) for child in node.children)


def _inline(paragraph, node, *, bold=False, italic=False):
    if isinstance(node, str):
        run = paragraph.add_run(node)
        run.bold, run.italic = bold, italic
    elif node.tag == "br":
        paragraph.add_run().add_break()
    elif node.tag == "img":
        src = node.attrs.get("src", "")
        if src.startswith(("data:image/png;base64,", "data:image/jpeg;base64,")) and len(src) < 3_000_000:
            from docx.image.exceptions import UnrecognizedImageError
            try:
                paragraph.add_run().add_picture(io.BytesIO(base64.b64decode(src.split(",", 1)[1], validate=True)), width=Inches(1.5))
            except (ValueError, UnrecognizedImageError):
                pass
    else:
        for index, child in enumerate(node.children):
            if index and isinstance(child, Node) and child.tag == "div":
                paragraph.add_run().add_break()
            _inline(paragraph, child, bold=bold or node.tag in ("b", "strong", "th"), italic=italic or node.tag in ("i", "em"))


def _descendants(node, tag):
    for child in node.children:
        if isinstance(child, Node):
            if child.tag == tag:
                yield child
            else:
                yield from _descendants(child, tag)


def _table(doc, node):
    rows = list(_descendants(node, "tr"))
    if not rows:
        return
    cells = [[c for c in row.children if isinstance(c, Node) and c.tag in ("td", "th")] for row in rows]
    count = max(len(row) for row in cells)
    if not count:
        return
    table = doc.add_table(rows=0, cols=count)
    table.autofit = False
    # Long descriptions receive most of the printable width; numeric cells fit cents.
    widths = ([3.1, 0.65, 0.6, 0.45, 0.85, 0.85] if count == 6 else
              [0.7, 2.3, 3.5] if count == 3 else [6.5 / count] * count)
    for col, width in zip(table.columns, widths):
        col.width = Inches(width)
    for row_index, source in enumerate(cells):
        row = table.add_row()
        properties = row._tr.get_or_add_trPr()
        properties.append(OxmlElement("w:cantSplit"))
        if source and all(c.tag == "th" for c in source):
            properties.append(OxmlElement("w:tblHeader"))
        for index, element in enumerate(source):
            cell = row.cells[index]
            cell.width = Inches(widths[index])
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(3)
            if count == 2 and len(rows) <= 12 and row_index < len(rows) - 1:
                p.paragraph_format.keep_with_next = True
            _inline(p, element, bold=element.tag == "th" or "total-row" in rows[row_index].attrs.get("class", ""))
            for run in p.runs:
                run.font.size = Pt(9 if count >= 4 else 10)
            tcpr = cell._tc.get_or_add_tcPr()
            margins = OxmlElement("w:tcMar")
            for edge in ("top", "bottom", "left", "right"):
                margin = OxmlElement("w:" + edge)
                margin.set(qn("w:w"), "70")
                margin.set(qn("w:type"), "dxa")
                margins.append(margin)
            tcpr.append(margins)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "bottom", "left", "right", "insideH", "insideV"):
        border = OxmlElement("w:" + edge)
        for key, value in (("val", "single"), ("sz", "4"), ("color", "D9D9D9")):
            border.set(qn("w:" + key), value)
        borders.append(border)
    table._tbl.tblPr.append(borders)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def _blocks(doc, node):
    if isinstance(node, str):
        if node.strip():
            doc.add_paragraph(node.strip())
        return
    if node.tag in ("head", "style", "script", "hr"):
        return
    if any(name in node.attrs.get("class", "").split() for name in ("page-break", "pagebreak")):
        doc.add_page_break()
    elif node.tag == "header" or "cols" in node.attrs.get("class", "").split():
        columns = [child for child in node.children if isinstance(child, Node)]
        table = doc.add_table(rows=1, cols=max(1, len(columns)))
        table.autofit = False
        for cell, child in zip(table.rows[0].cells, columns):
            cell.width = Inches(6.5 / len(columns))
            _blocks(cell, child)
            if not cell.paragraphs[0].text and len(cell.paragraphs) > 1:
                cell._tc.remove(cell.paragraphs[0]._p)
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_after = Pt(3)
        doc.add_paragraph().paragraph_format.space_after = Pt(2)
    elif node.tag == "table":
        _table(doc, node)
    elif node.tag in ("h1", "h2", "h3", "p", "li"):
        style = {"h1": "Title", "h2": "Heading 1", "h3": "Heading 2", "li": "List Bullet"}.get(node.tag)
        p = doc.add_paragraph(style=style)
        _inline(p, node)
    elif node.tag == "img":
        _inline(doc.add_paragraph(), node)
    elif node.tag in ("div", "span") and not any(isinstance(c, Node) and c.tag in
            ("div", "header", "footer", "section", "table", "p", "ul", "ol", "h1", "h2", "h3") for c in node.children):
        if _text(node).strip():
            p = doc.add_paragraph()
            _inline(p, node, bold=node.attrs.get("class") in ("brand", "kind", "label"))
    else:
        for child in node.children:
            _blocks(doc, child)


def build(ctx, template=None, logo_uri=""):
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = Inches(0.6)
    section.left_margin = section.right_margin = Inches(1)
    for name in ("Normal", "Title", "Heading 1", "Heading 2"):
        style = doc.styles[name]
        style.font.name = "Arial"
        style.font.color.rgb = RGBColor(0, 0, 0)
        # A runtime's default template may carry a decorative heading border.
        if style.element.pPr is not None:
            for border in list(style.element.pPr.findall(qn("w:pBdr"))):
                style.element.pPr.remove(border)
    doc.styles["Normal"].font.size = Pt(11)
    doc.styles["Normal"].paragraph_format.space_after = Pt(4)
    doc.styles["Normal"].paragraph_format.line_spacing = 1.0
    doc.styles["Title"].font.size = Pt(20)
    doc.styles["Heading 1"].font.size = Pt(13)
    doc.styles["Heading 2"].font.size = Pt(12)
    parser = Parser()
    parser.feed(proposal_export.render_html(ctx, template, logo_uri))
    _blocks(doc, parser.root)
    doc.core_properties.title = csv_export.xml_safe(ctx["project"]["name"] + " — Bid Proposal")
    doc.core_properties.author = csv_export.xml_safe(ctx["company"].get("name") or "")
    output = io.BytesIO()
    doc.save(output)
    return output.getvalue()
