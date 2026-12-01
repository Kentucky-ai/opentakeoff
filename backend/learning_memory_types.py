"""Small typed vocabulary: no free-form instructions, prices or inferred scope."""
from typing import Annotated, Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt
from workflow_dsl import Percent, Trade

Region = Annotated[str, Field(max_length=16, pattern=r'^[A-Z]{2}(?:-[A-Z0-9]{1,8})?$')]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Scope(Strict):
    trade: Trade
    region: Region


class PreferenceCreate(Scope):
    value: Percent
    request_id: uuid.UUID
    pattern_id: uuid.UUID | None = None
    pattern_revision: StrictInt | None = Field(default=None, ge=1)


class PreferenceEdit(Strict):
    revision: StrictInt = Field(ge=1)
    value: Percent


class Publication(Strict):
    source_kind: Literal['preference','workflow']
    source_id: uuid.UUID
    source_revision: StrictInt = Field(ge=1)
    request_id: uuid.UUID


class Decision(Strict):
    revision: StrictInt = Field(ge=1)
    request_id: uuid.UUID
    decision: Literal['approve','reject']
    standard_id: uuid.UUID | None = None
    standard_revision: StrictInt | None = Field(default=None, ge=1)


class StandardPin(Strict):
    revision: StrictInt = Field(ge=1)
    version: StrictInt = Field(ge=1)
    enabled: StrictBool


class Adopt(Strict):
    revision: StrictInt = Field(ge=1)
    request_id: uuid.UUID
