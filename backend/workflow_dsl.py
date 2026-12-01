"""Versioned, finite workflow language. Parameters are data, never executable text.

This module builds native Op proposals in memory. It cannot apply them.
"""
from copy import deepcopy
import math
from typing import Annotated, Literal
import uuid

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator, model_validator

from agent_runtime.receipts import digest
from collab.apply import Op
import learning_events as learning

MAX_TARGETS = 20
MAX_ROWS = 100
MAX_OUTPUT_BYTES = 128 * 1024
Trade = Literal['general','flooring','paint','drywall','ceiling','wallcovering','casework']
Percent = Annotated[StrictFloat | StrictInt, Field(ge=0, le=100, allow_inf_nan=False)]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class VersionedStep(Strict):
    version: Literal[1] = 1

    @field_validator('version', mode='before')
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('Unsupported action version')
        return value


class Rename(VersionedStep):
    action: Literal['condition.set_finish_tag']
    targets: Literal['$inputs.condition_ids'] = '$inputs.condition_ids'
    value: Literal['$inputs.finish_tags'] = '$inputs.finish_tags'


class Waste(VersionedStep):
    action: Literal['condition.set_waste']
    targets: Literal['$inputs.condition_ids'] = '$inputs.condition_ids'
    rows: Literal['$inputs.row_keys'] = '$inputs.row_keys'
    value: Literal['$inputs.waste_percent'] = '$inputs.waste_percent'


Step = Annotated[Rename | Waste, Field(discriminator='action')]


class Definition(Strict):
    dsl_version: Literal[1] = 1
    trade: Trade
    region: str = Field(default='unspecified', max_length=16, pattern=r'^(unspecified|[A-Z]{2}(?:-[A-Z0-9]{1,8})?)$')
    steps: list[Step] = Field(min_length=1, max_length=8)
    default_waste_percent: Percent | None = None
    approval_policy: Literal['human_required_for_all_writes'] = 'human_required_for_all_writes'

    @field_validator('dsl_version', mode='before')
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('Unsupported workflow version')
        return value

    @model_validator(mode='after')
    def unambiguous(self):
        actions = [s.action for s in self.steps]
        if len(actions) != len(set(actions)):
            raise ValueError('Use each supported action once per workflow; repeated edits need separate workflows')
        if 'condition.set_waste' not in actions and self.default_waste_percent is not None:
            raise ValueError('A waste default requires a waste step')
        return self


class MemoryReference(Strict):
    kind: Literal['personal','company']
    id: uuid.UUID
    revision: StrictInt = Field(ge=1)
    version: StrictInt = Field(ge=1)


class Inputs(Strict):
    condition_ids: list[str] = Field(min_length=1, max_length=MAX_TARGETS)
    finish_tags: dict[str, str] = Field(default_factory=dict, max_length=MAX_TARGETS)
    row_keys: dict[str, list[str]] = Field(default_factory=dict, max_length=MAX_TARGETS)
    waste_percent: Percent | None = None
    region: str = Field(default='unspecified', max_length=16)
    specifications_reviewed: Literal[True]
    memory_reference: MemoryReference | None = None

    @field_validator('specifications_reviewed', mode='before')
    @classmethod
    def explicit_review(cls, value):
        if value is not True:
            raise ValueError('Explicit review is required')
        return value

    @field_validator('condition_ids')
    @classmethod
    def distinct_ids(cls, value):
        if len(value) != len(set(value)) or any(not s or len(s) > 256 for s in value):
            raise ValueError('Choose distinct condition IDs')
        return value

    @field_validator('row_keys')
    @classmethod
    def bounded_rows(cls, value):
        if sum(map(len, value.values())) > MAX_ROWS or any(len(v) != len(set(v)) or
                any(not key or len(key) > 256 for key in v) for v in value.values()):
            raise ValueError('Choose at most 100 distinct material rows')
        return value

    @field_validator('finish_tags')
    @classmethod
    def tags(cls, value):
        if any(not tag.strip() or len(tag) > 80 or any(ord(c) < 32 for c in tag) for tag in value.values()):
            raise ValueError('Finish tags must be 1–80 visible characters')
        return {key: tag.strip() for key, tag in value.items()}


REGISTRY = {
    'condition.set_finish_tag': {'version': 1, 'label': 'Rename the finish tag', 'inputs': ['condition_ids','finish_tags'],
        'effect': 'Changes the identifier only; it does not select a product or change its assembly.'},
    'condition.set_waste': {'version': 1, 'label': 'Set waste on selected material rows', 'inputs': ['condition_ids','row_keys','waste_percent'],
        'effect': 'Sets an explicit row override; existing estimating math remains authoritative.'},
}


def source_action(event):
    if event['action_version'] != 1:
        return None, 'This action version is unsupported'
    if event['event_type'] == 'condition.waste_changed':
        return 'condition.set_waste', None
    if event['event_type'] == 'condition.finish_changed' and event['parameters'].get('changed_fields') == ['finish_tag']:
        return 'condition.set_finish_tag', None
    return None, 'Select a finish-tag-only edit or a waste edit; this action needs another adapter or more recorded detail'


def compile_events(events, region):
    if not events or len(events) > 8:
        raise HTTPException(422, 'Select between one and eight consecutive actions')
    if len({(e['project_id'],e['entity_id'],e['capture_scope']) for e in events}) != 1:
        raise HTTPException(422, 'A workflow source must use one condition and one consent scope')
    steps, trades, waste = [], set(), None
    for event in events:
        action, error = source_action(event)
        if error:
            raise HTTPException(422, error)
        trades.add(event['parameters'].get('trade'))
        steps.append({'action': action})
        if action == 'condition.set_waste':
            waste = event['parameters'].get('waste_percent')
    if len(trades) != 1 or next(iter(trades)) not in learning.TRADES:
        raise HTTPException(422, 'A single known trade is required')
    try:
        definition = Definition(trade=next(iter(trades)), region=region, steps=steps, default_waste_percent=waste)
    except ValueError as exc:
        raise HTTPException(422, 'Selected actions do not form a supported, unambiguous workflow') from exc
    provenance = digest([{'id':str(e['id']), 'seq':e['project_seq'], 'type':e['event_type'],
                         'parameters':e['parameters']} for e in events])
    return definition, provenance


def propose(definition: Definition, inputs: Inputs, conditions: list[dict], project_id, user):
    """Construct exact native update operations and a field-level public diff.

    Keep this pure with respect to storage: never call apply_ops, save, or an HTTP
    route. Native condition guards run against copied values only.
    """
    import json
    import main
    from assisted_walls import edit as validate_condition
    from waste_rules import ROLL_TYPES, NO_DEFAULT_TYPES

    if inputs.region != definition.region:
        raise HTTPException(422, 'The selected region must match the workflow; edit its scope before use')
    actions = {s.action for s in definition.steps}
    rename, waste = 'condition.set_finish_tag' in actions, 'condition.set_waste' in actions
    ids = set(inputs.condition_ids)
    if set(inputs.finish_tags) != (ids if rename else set()) or set(inputs.row_keys) != (ids if waste else set()):
        raise HTTPException(422, 'Provide exactly the per-condition inputs used by this workflow')
    if waste != (inputs.waste_percent is not None):
        raise HTTPException(422, 'An explicit waste percentage is required only for a waste step')
    by_id = {c['id']: c for c in conditions}
    if not ids <= by_id.keys():
        raise HTTPException(422, 'A selected condition no longer exists in this project')
    proposed, changes, after_conditions = [], [], deepcopy(conditions)
    after_by_id = {c['id']: c for c in after_conditions}
    for identifier in inputs.condition_ids:
        before = by_id[identifier]
        if before.get('trade') != definition.trade:
            raise HTTPException(422, 'Every selected condition must match the workflow trade')
        if any(before.get(k) for k in ('drywall','variant_of','family_id','material_groups','edits')) or (before.get('origin') or {}).get('reviewed') is False:
            raise HTTPException(422, 'Linked, assisted or pending conditions need their dedicated native review tools')
        after = after_by_id[identifier]
        fields, diff = {}, []
        for step in definition.steps:
            if step.action == 'condition.set_finish_tag':
                value = inputs.finish_tags[identifier]
                if value != before.get('finish_tag'):
                    fields['finish_tag'] = after['finish_tag'] = value
                    diff.append({'field':'finish_tag','before':before.get('finish_tag',''),'after':value})
            else:
                rows = before.get('buildup') or []
                keys = inputs.row_keys[identifier]
                if not keys or len({r.get('key') for r in rows}) != len(rows) or not set(keys) <= {r.get('key') for r in rows}:
                    raise HTTPException(422, 'Choose existing, unambiguous material rows on every condition')
                if before.get('flooring_type') in ROLL_TYPES | NO_DEFAULT_TYPES or any(before.get(k) for k in ('roll_setup','tile_setup')):
                    raise HTTPException(422, 'Layout-derived waste needs its dedicated native tool')
                updated = deepcopy(rows)
                for row in updated:
                    if row['key'] not in keys:
                        continue
                    if (row.get('origin') or {}).get('reviewed') is False or row.get('roll_profile'):
                        raise HTTPException(422, 'Selected rows must be accepted and use ordinary percentage waste')
                    if type(row.get('waste_pct',0)) not in (int,float) or not math.isfinite(row.get('waste_pct',0)):
                        raise HTTPException(422, 'Correct the selected row waste value before previewing')
                    # Same explicit-row provenance used by the native waste editor.
                    if row.get('waste_pct') != inputs.waste_percent/100 or row.get('waste_src') != 'condition':
                        diff.append({'field':'waste_percent','row_key':row['key'],
                                     'row_label':str(row.get('item') or 'Material row')[:120],
                                     'before':(row.get('waste_pct') or 0)*100,'after':inputs.waste_percent})
                    row.update(waste_pct=inputs.waste_percent/100, waste_src='condition', waste_by='')
                if updated != rows:
                    fields['buildup'] = after['buildup'] = updated
        validate_condition(project_id, before, after, 'condition', user)
        if fields:
            proposed.append(Op(kind='condition', id=identifier, op='update', fields=fields).model_dump(mode='json'))
            changes.append({'condition_id':identifier,'finish_tag':before.get('finish_tag',''),'fields':diff})
    # Native finish-tag identity rules prevent accidental scope merges on rename.
    seen = set()
    for c in after_conditions:
        key = (c.get('work_package_id',''), c.get('trade',''), main._norm_finish_tag(c.get('finish_tag')))
        if key in seen and c['id'] in ids:
            raise HTTPException(422, 'The proposed finish tag collides with another condition')
        seen.add(key)
    for c in after_conditions:
        if c['id'] in ids:
            key = (c.get('work_package_id',''),c.get('trade',''),main._norm_finish_tag(c.get('finish_tag')))
            if sum((x.get('work_package_id',''),x.get('trade',''),main._norm_finish_tag(x.get('finish_tag'))) == key for x in after_conditions) > 1:
                raise HTTPException(422, 'The proposed finish tag collides with another condition')
    if len(json.dumps(proposed, allow_nan=False).encode()) > MAX_OUTPUT_BYTES:
        raise HTTPException(422, 'Preview is too large; choose fewer conditions or rows')
    return proposed, changes
