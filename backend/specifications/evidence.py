"""Small server-owned citation packets persisted with checked chat answers."""
from __future__ import annotations

from pydantic import Field, model_validator

from .contracts import Contract, digest


class Span(Contract):
    source_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    generation_id: str = Field(pattern=r'^generation-[a-f0-9]{64}$')
    clause_id: str = Field(pattern=r'^clause-[a-f0-9]{64}$')
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)
    quote: str = Field(min_length=1, max_length=4000)

    @model_validator(mode='after')
    def length(self):
        if self.end_offset-self.start_offset != len(self.quote):
            raise ValueError('span offsets must match exact quoted characters')
        return self


class Packet(Contract):
    schema_version: str = Field(default='opentakeoff.spec_chat_evidence.v1', pattern=r'^opentakeoff\.spec_chat_evidence\.v1$')
    id: str = Field(pattern=r'^spec-evidence-[a-f0-9]{64}$')
    project_id: str = Field(min_length=1, max_length=120)
    work_package_id: str = Field(pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$')
    work_package_stamp: str = Field(pattern=r'^[a-f0-9]{64}$')
    spans: tuple[Span, ...] = Field(min_length=1, max_length=20)
    warnings: tuple[str, ...] = Field(default=(), max_length=20)

    @model_validator(mode='after')
    def identity(self):
        payload=self.model_dump(mode='json',exclude={'id'})
        if self.id!='spec-evidence-'+digest(payload):
            raise ValueError('evidence packet does not match its digest')
        if sum(len(s.quote.encode()) for s in self.spans)>8000 or any(len(w)>1000 for w in self.warnings):
            raise ValueError('evidence packet exceeds bounded quote/notice envelope')
        if len({(s.source_sha256,s.generation_id,s.clause_id,s.start_offset,s.end_offset) for s in self.spans})!=len(self.spans):
            raise ValueError('duplicate evidence span')
        return self


def create(project_id, package, spans, warnings):
    payload={'schema_version':'opentakeoff.spec_chat_evidence.v1','project_id':project_id,
             'work_package_id':package['id'],'work_package_stamp':digest(package),
             'spans':[{k:span[k] for k in Span.model_fields} for span in spans],
             'warnings':sorted(warnings)}
    return Packet(id='spec-evidence-'+digest(payload),**payload).model_dump(mode='json')


def clean(value):
    if value is None:return None
    try:return Packet.model_validate(value).model_dump(mode='json')
    except (ValueError,TypeError):return None
