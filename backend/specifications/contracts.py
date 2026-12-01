"""Canonical parser evidence, independent of a trade or parser's private IDs."""
from __future__ import annotations

import hashlib
import json
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Box(Contract):
    coordinates: tuple[float, float, float, float]

    @model_validator(mode="after")
    def ordered(self):
        a, b, c, d = self.coordinates
        if not all(math.isfinite(v) for v in self.coordinates) or not (0 <= a <= c <= 1 and 0 <= b <= d <= 1):
            raise ValueError("citation box must be ordered finite page fractions")
        return self


class Citation(Contract):
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    page_ordinal: int = Field(ge=1)
    bbox: Box
    reader: Literal["opendataloader", "docling"]
    reading_origin: Literal["native", "ocr", "mixed", "unknown"]
    observation_id: str = Field(min_length=1)
    reader_box: tuple[float, float, float, float]
    reader_origin: Literal["bottom_left", "top_left"]


class TableCell(Contract):
    row: int = Field(ge=0)
    column: int = Field(ge=0)
    row_span: int = Field(default=1,ge=1)
    column_span: int = Field(default=1,ge=1)
    text_raw: str
    bbox: Box | None = None
    column_header: bool = False
    row_header: bool = False


class Block(Contract):
    id: str = Field(pattern=r"^block-[a-f0-9]{64}$")
    kind: str
    text_raw: str
    order: int = Field(ge=0)
    citations: tuple[Citation, ...] = Field(min_length=1)
    content_layer: Literal["body", "furniture", "unknown"] = "body"
    parent_observation_id: str | None = None
    list_marker: str | None = None
    quality_flags: tuple[str, ...] = ()
    equivalent_observation_ids: tuple[str, ...] = ()
    conflicting_block_ids: tuple[str, ...] = ()
    table_cells: tuple[TableCell, ...] = ()


class Page(Contract):
    ordinal: int = Field(ge=1)
    width_points: float = Field(gt=0, allow_inf_nan=False)
    height_points: float = Field(gt=0, allow_inf_nan=False)
    rotation: Literal[0, 90, 180, 270] = 0
    printed_label: str | None = None
    route: Literal["native", "ocr", "both", "blank", "unresolved"]
    route_reasons: tuple[str, ...]
    status: Literal["pending", "read", "partial", "failed", "verified_blank"]
    block_ids: tuple[str, ...] = ()
    quality_flags: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()


class Section(Contract):
    id: str
    number: str | None = None
    title: str
    block_ids: tuple[str, ...]
    boundary_status: Literal["observed", "inferred", "unresolved"] = "unresolved"


class Reference(Contract):
    kind: Literal['section','standard']
    text_raw: str
    identifier: str
    start_offset: int = Field(ge=0)
    end_offset: int = Field(ge=0)
    status: Literal['resolved_in_source','ambiguous_in_source','unresolved_in_source','external']
    target_section_ids: tuple[str,...] = ()


class Clause(Contract):
    id: str
    section_id: str | None = None
    path: tuple[str, ...] = ()
    text_raw: str
    block_ids: tuple[str, ...] = Field(min_length=1)
    parent_id: str | None = None
    related_clause_ids: tuple[str, ...] = ()
    references: tuple[Reference,...] = ()
    quality_flags: tuple[str, ...] = ()


class Generation(Contract):
    schema_version: Literal["opentakeoff.spec_generation.v1"] = "opentakeoff.spec_generation.v1"
    id: str = Field(pattern=r"^generation-[a-f0-9]{64}$")
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_bytes: int = Field(gt=0)
    page_count: int = Field(ge=1)
    parser_manifest: dict
    pages: tuple[Page, ...]
    blocks: tuple[Block, ...]
    sections: tuple[Section, ...] = ()
    clauses: tuple[Clause, ...] = ()
    interpretation_complete: Literal[False] = False

    @model_validator(mode="after")
    def ownership(self):
        ordinals = [p.ordinal for p in self.pages]
        if sorted(ordinals) != list(range(1, self.page_count + 1)):
            raise ValueError("every original page must be accounted exactly once")
        blocks = {b.id: b for b in self.blocks}
        if len(blocks) != len(self.blocks):
            raise ValueError("duplicate block identity")
        referenced = set()
        page_blocks={p.ordinal:set(p.block_ids) for p in self.pages}
        for page in self.pages:
            if len(page.block_ids)!=len(set(page.block_ids)):
                raise ValueError('duplicate page block reference')
            if page.status=='verified_blank' and page.block_ids:
                raise ValueError('verified blank page cannot contain source blocks')
            for block_id in page.block_ids:
                if block_id not in blocks:
                    raise ValueError("page references an unknown block")
                block = blocks[block_id]
                if not any(c.page_ordinal == page.ordinal for c in block.citations):
                    raise ValueError("page does not own block citation")
                referenced.add(block_id)
        if referenced != set(blocks):
            raise ValueError("orphan source blocks")
        for block in self.blocks:
            for cite in block.citations:
                if cite.source_sha256 != self.source_sha256 or cite.page_ordinal > self.page_count:
                    raise ValueError("citation belongs to another source or page")
                if block.id not in page_blocks[cite.page_ordinal]:
                    raise ValueError('citation page does not reference its block')
            if not set(block.conflicting_block_ids) <= blocks.keys():
                raise ValueError("unknown conflicting block")
        sections = {s.id for s in self.sections}
        clauses = {c.id for c in self.clauses}
        clause_map={c.id:c for c in self.clauses}
        if len(sections) != len(self.sections) or len(clauses) != len(self.clauses):
            raise ValueError("duplicate structural identity")
        for item in (*self.sections, *self.clauses):
            if not set(item.block_ids) <= blocks.keys():
                raise ValueError("structure references unknown source blocks")
        for clause in self.clauses:
            for reference in clause.references:
                if reference.end_offset<=reference.start_offset or clause.text_raw[reference.start_offset:reference.end_offset]!=reference.text_raw:
                    raise ValueError('reference span does not match original clause')
                if not set(reference.target_section_ids)<=sections:
                    raise ValueError('reference targets an unknown section')
            if clause.section_id is not None and clause.section_id not in sections:
                raise ValueError("unknown section")
            if clause.parent_id is not None and clause.parent_id not in clauses:
                raise ValueError("unknown parent clause")
            if not set(clause.related_clause_ids) <= clauses:
                raise ValueError("unknown related clause")
            seen={clause.id};parent=clause.parent_id
            while parent is not None:
                if parent not in clause_map:raise ValueError('unknown parent clause')
                if parent in seen:raise ValueError('cyclic clause hierarchy')
                seen.add(parent)
                ancestor=clause_map[parent]
                if ancestor.section_id!=clause.section_id:raise ValueError('parent belongs to another section')
                parent=ancestor.parent_id
        return self

    def coverage(self) -> dict:
        incomplete = [p.ordinal for p in self.pages if p.status not in ("read", "verified_blank")]
        review_pages=sorted({p.ordinal for p in self.pages if p.quality_flags}
            | {c.page_ordinal for b in self.blocks if b.quality_flags or b.conflicting_block_ids for c in b.citations})
        return {"all_source_pages_accounted": True, "pages_total": self.page_count,
                "pages_read": sum(p.status == "read" for p in self.pages),
                "unread_or_partial_pages": incomplete,
                "quality_review_required_pages":review_pages,
                "conflicting_blocks": sum(bool(b.conflicting_block_ids) for b in self.blocks),
                "text_read_attempts_complete":not incomplete,
                "source_read_complete": not incomplete and not review_pages,
                "interpretation_complete": False, "absence_claimed": False}

    def coverage_summary(self,limit=20) -> dict:
        summary=self.coverage()
        for name in ('unread_or_partial_pages','quality_review_required_pages'):
            summary[name+'_total']=len(summary[name])
            summary[name+'_truncated']=len(summary[name])>limit
            summary[name]=summary[name][:limit]
        return summary
