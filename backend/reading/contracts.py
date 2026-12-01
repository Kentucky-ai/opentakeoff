"""Typed shared coverage envelope for read-only reading APIs."""
from pydantic import BaseModel, ConfigDict, Field


class CoverageIssue(BaseModel):
    model_config = ConfigDict(extra="allow")
    reason: str
    sheet: str | None = None
    file: str | None = None
    engine: str | None = None


class ReadingCoverage(BaseModel):
    model_config = ConfigDict(extra="allow")
    complete: bool
    searched: list[str] = Field(default_factory=list)
    not_searched: list[CoverageIssue] = Field(default_factory=list)
    failed: list[CoverageIssue] = Field(default_factory=list)
    absence_claimed: bool = False
    reader_modes: dict[str, str] = Field(default_factory=dict)


class ReadingReply(BaseModel):
    model_config = ConfigDict(extra="allow")
    coverage: ReadingCoverage


class ReadingCell(BaseModel):
    model_config = ConfigDict(extra="allow")
    text: str
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    sheet: str | None = None


class QueryRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    key: str
    cells: dict[str, ReadingCell]


class QueryMatch(BaseModel):
    model_config = ConfigDict(extra="allow")
    sheet: str
    kind: str
    row: QueryRow


class QueryTableReply(ReadingReply):
    count: int | None = None
    matches: list[QueryMatch] | None = None
    truncated: bool | None = None
    offset: int | None = Field(default=None, ge=0)
    has_more: bool | None = None
    next_offset: int | None = Field(default=None, ge=0)


class FoundSchedule(BaseModel):
    model_config = ConfigDict(extra="allow")
    sheet: str
    kind: str
    title: str | None
    source: str
    confidence: float | None


class FindScheduleReply(ReadingReply):
    count: int | None = None
    schedules: list[FoundSchedule] | None = None
    truncated: bool | None = None


class NamedSheet(BaseModel):
    model_config = ConfigDict(extra="allow")
    sheet: str
    number: str | None
    title: str | None
    status: str


class NameSheetsReply(ReadingReply):
    sheets: list[NamedSheet] | None = None
    count: int | None = Field(default=None, ge=0)
    offset: int | None = Field(default=None, ge=0)
    has_more: bool | None = None
    next_offset: int | None = Field(default=None, ge=0)
    truncated: bool | None = None


class SheetReferencesReply(ReadingReply):
    missing: list[str] | None = None
    unverifiable: list[str] | None = None


class ScheduleMatchRow(BaseModel):
    model_config = ConfigDict(extra="allow")
    tag: str
    scheduled_count: int | None
    found_count: float | None
    status: str
    locations: list[dict]


class ScheduleMatchReply(ReadingReply):
    rows: list[ScheduleMatchRow] | None = None


class TypedQuantityDelta(BaseModel):
    basis: str
    unit: str
    before: float | None
    after: float | None
    delta: float | None


class TakeoffChange(BaseModel):
    model_config = ConfigDict(extra="allow")
    condition_id: str
    status: str
    delta: dict[str, float] | None
    typed_quantity_deltas: list[TypedQuantityDelta]


class CompareTakeoffsReply(ReadingReply):
    changes: list[TakeoffChange] | None = None
